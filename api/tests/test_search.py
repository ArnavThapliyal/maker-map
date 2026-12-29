import pytest
from fastapi.testclient import TestClient

from conftest import load_example

MAKER = "example-oak-workshop"
GLOBAL = "example-global-handmade-market"
DECANTS = "example-decant-store"


def _ids(client: TestClient, **params: str | int) -> list[str]:
    response = client.get("/entities", params=params)
    assert response.status_code == 200, response.text
    return [e["id"] for e in response.json()]


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"shipping_scope": "international"}, [GLOBAL, MAKER]),
        ({"shipping_scope": "domestic"}, [DECANTS]),
        ({"shipping_scope": "domestic_only"}, [DECANTS]),
        ({"category": "PERFUME"}, [DECANTS]),
        ({"format": "decants"}, [DECANTS]),
        ({"origin_country": "SE"}, [MAKER]),
        ({"entity_type": "website_platform"}, [GLOBAL, DECANTS]),
        ({"price_tier": "premium"}, [MAKER]),
        ({"category": "woodcraft", "shipping_scope": "international"}, [GLOBAL, MAKER]),
        ({"category": "honey"}, []),
    ],
)
def test_filters(seeded: TestClient, params: dict, expected: list[str]) -> None:
    assert _ids(seeded, **params) == expected


@pytest.mark.parametrize(
    ("q", "expected"),
    [
        ("decant", [DECANTS]),
        ("example.oak.workshop", [MAKER]),
        ("marketplace", [GLOBAL]),
        ("oak decants", []),
    ],
)
def test_keyword_search(seeded: TestClient, q: str, expected: list[str]) -> None:
    assert _ids(seeded, q=q) == expected


def test_keyword_search_combines_with_filters(seeded: TestClient) -> None:
    assert _ids(seeded, q="handmade", shipping_scope="domestic") == []
    assert _ids(seeded, q="handmade", shipping_scope="international") == [GLOBAL]


def test_single_state_shop_keeps_its_region_and_counts_as_domestic(
    seeded: TestClient,
) -> None:
    record = load_example("platform-domestic") | {
        "id": "example-kerala-store",
        "name": "Example Kerala Store",
        "shipping_scope": "single_state",
        "origin_region": "Kerala",
        "handles": [],
        "flags": [],
        "link_confidence": 0.5,
    }

    seeded.post("/entities", json=record)

    assert seeded.get(f"/entities/{record['id']}").json()["origin_region"] == "Kerala"
    # DECANTS carries an open flag in its example, so it ranks after the new store.
    assert _ids(seeded, shipping_scope="domestic") == [record["id"], DECANTS]
    assert _ids(seeded, shipping_scope="single_state") == [record["id"]]


# Punctuation-only input never reaches FTS5 (see the no-words case below); these mix
# words with operators so the quoted MATCH string is actually executed.
@pytest.mark.parametrize("q", ['NEAR( "x* ) -', "a AND OR NOT"])
def test_fts_syntax_in_query_is_treated_as_plain_words(
    seeded: TestClient, q: str
) -> None:
    assert _ids(seeded, q=q) == []


@pytest.mark.parametrize("params", [{}, {"q": ""}, {"q": "!!!"}])
def test_query_without_words_returns_everything_by_confidence(
    seeded: TestClient, params: dict
) -> None:
    assert _ids(seeded, **params) == [GLOBAL, MAKER, DECANTS]


def test_open_flag_ranks_a_record_below_unflagged_ones_until_it_is_closed(
    seeded: TestClient,
) -> None:
    created = seeded.post(f"/entities/{GLOBAL}/flags", json={"type": "other"})
    flag_id = created.json()["flag"]["id"]

    flagged_order = _ids(seeded)
    seeded.patch(f"/flags/{flag_id}", json={"status": "dismissed"})

    assert flagged_order == [MAKER, GLOBAL, DECANTS]
    assert _ids(seeded) == [GLOBAL, MAKER, DECANTS]


def test_limit_and_offset_page_results(seeded: TestClient) -> None:
    assert _ids(seeded, limit=1) == [GLOBAL]
    assert _ids(seeded, limit=1, offset=2) == [DECANTS]
    assert _ids(seeded, offset=10) == []


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 0},
        {"limit": 201},
        {"offset": -1},
        {"shipping_scope": "worldwide"},
        {"origin_country": "se"},
        {"price_tier": "cheap"},
    ],
)
def test_invalid_filter_values_are_422(client: TestClient, params: dict) -> None:
    assert client.get("/entities", params=params).status_code == 422
