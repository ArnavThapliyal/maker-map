import sqlite3
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from hypothesis import example, given, settings
from hypothesis import strategies as st

from maker_map_api import db, repository
from maker_map_api.quick_add import (
    NAME_PREFIXES,
    NOT_A_SELLER,
    SOCIAL_HOSTS,
    QuickAddError,
    normalise,
)

KEYS_BY_KIND = {
    "handle": {"input_kind", "raw", "platform", "username"},
    "social_url": {"input_kind", "raw", "platform", "username", "url"},
    "website": {"input_kind", "raw", "domain", "url"},
}


# Module scope because Hypothesis runs the test body once per example, and migrating
# a database for each of them would dominate the runtime.
@pytest.fixture(scope="module")
def fts_conn(tmp_path_factory: pytest.TempPathFactory) -> Iterator[sqlite3.Connection]:
    path = tmp_path_factory.mktemp("fts") / "fts.db"
    db.migrate(path)
    conn = db.connect(path)
    yield conn
    conn.close()


@settings(max_examples=200, deadline=None)
@given(q=st.text())
def test_any_search_text_is_a_valid_fts5_query(
    fts_conn: sqlite3.Connection, q: str
) -> None:
    match = repository._fts_query(q)

    if match is not None:
        count = fts_conn.execute(
            "SELECT count(*) FROM entities_fts WHERE entities_fts MATCH ?", (match,)
        ).fetchone()[0]
        assert count == 0


@settings(max_examples=300)
@given(text=st.text())
@example(text="[/")
def test_any_quick_add_line_is_rejected_or_has_the_keys_its_kind_needs(
    text: str,
) -> None:
    try:
        payload = normalise(text)
    except QuickAddError:
        return

    assert payload["input_kind"] in KEYS_BY_KIND
    assert set(payload) == KEYS_BY_KIND[str(payload["input_kind"])]
    assert payload["raw"] == text.strip()


# Hypothesis found "[/": urlsplit raises ValueError("Invalid IPv6 URL") for an
# unbalanced "[" in the host, and the route only turns QuickAddError into a 422.
@pytest.mark.parametrize("item", ["[/", "https://[x/"])
def test_unbalanced_bracket_in_host_is_rejected_as_422(
    client: TestClient, item: str
) -> None:
    response = client.post("/quick-add", json={"items": [item]})

    assert response.status_code == 422
    assert response.json()["detail"][0]["path"] == "$.items[0]"
    assert client.get("/jobs").json() == []


def _is_profile_name(platform: str, username: str) -> bool:
    return username not in NOT_A_SELLER[platform] | NAME_PREFIXES.get(platform, set())


@st.composite
def social_profile_urls(draw: st.DrawFn) -> tuple[str, str, str]:
    host = draw(st.sampled_from(sorted(SOCIAL_HOSTS)))
    platform = SOCIAL_HOSTS[host]
    username = draw(
        st.from_regex(r"[A-Za-z0-9._-]{1,64}", fullmatch=True).filter(
            lambda name: _is_profile_name(platform, name)
        )
    )
    prefix = draw(st.sampled_from(["", "www."]))
    url = f"https://{prefix}{host}/{username}/"
    return url, platform, username


@given(case=social_profile_urls())
def test_social_profile_url_keeps_platform_and_username(
    case: tuple[str, str, str],
) -> None:
    url, platform, username = case

    payload = normalise(url)

    assert (
        payload["input_kind"],
        payload["platform"],
        payload["username"],
        payload["url"],
    ) == ("social_url", platform, username, url)
