import json
import sqlite3
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from conftest import load_example
from maker_map_api.main import create_app
from maker_map_api.nl import parse_with_rules

MAKER = "example-oak-workshop"
GLOBAL = "example-global-handmade-market"
DECANTS = "example-decant-store"


def _make_seeded_client(
    db_path: Path, transport: httpx.BaseTransport | None = None
) -> TestClient:
    app = create_app(db_path, llm_transport=transport)
    client = TestClient(app)
    for name in ("maker", "platform-international", "platform-domestic"):
        assert client.post("/entities", json=load_example(name)).status_code == 201
    return client


def test_nl_search_no_llm_configured_uses_rules(
    seeded: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LLM_MODEL", raising=False)

    response = seeded.post(
        "/search/nl", json={"query": "cheap perfume decants in india"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["parser"] == "rules"
    assert body["note"] == "No LLM configured"
    assert body["applied_filters"] == {
        "q": None,
        "entity_type": None,
        "category": "perfume",
        "shipping_scope": None,
        "origin_country": "IN",
        "price_tier": "budget",
        "format": "decants",
    }
    assert [e["id"] for e in body["results"]] == [DECANTS]

    # Parity check: GET /entities with applied_filters minus nulls matches results.
    params = {k: v for k, v in body["applied_filters"].items() if v is not None}
    assert seeded.get("/entities", params=params).json() == body["results"]


def test_nl_search_rules_international_and_demonyms(
    seeded: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LLM_MODEL", raising=False)

    response = seeded.post(
        "/search/nl",
        json={"query": "premium swedish furniture, don't care about import costs"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["parser"] == "rules"
    assert body["applied_filters"] == {
        "q": None,
        "entity_type": None,
        "category": "furniture",
        "shipping_scope": "international",
        "origin_country": "SE",
        "price_tier": "premium",
        "format": None,
    }
    assert [e["id"] for e in body["results"]] == [MAKER]


@pytest.mark.parametrize(
    ("query", "country", "q"),
    [
        ("french perfume in uk", "GB", "french perfume"),
        ("dutch oven", None, "dutch oven"),
        ("french press from india", "IN", "french press"),
        ("french perfume in the uk", "GB", "french perfume"),
        ("french perfume in US", "US", "french perfume"),
        ("swedish chairs made in the usa", "US", "swedish chairs"),
        ("tell us about candles", None, "tell us candles"),
    ],
)
def test_rules_take_the_stated_location_and_keep_other_words(
    query: str, country: str | None, q: str
) -> None:
    filters = parse_with_rules(query)

    assert filters["origin_country"] == country
    assert filters["q"] == q


def test_rules_match_singular_words_to_plural_facets(
    seeded: TestClient, db_path: Path
) -> None:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        filters = parse_with_rules("cheap perfume decant in india", conn)
    finally:
        conn.close()

    assert filters["format"] == "decants"
    assert filters["category"] == "perfume"


def test_second_page_past_exact_matches_is_empty_not_relaxed(
    seeded: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LLM_MODEL", raising=False)

    first = seeded.post("/search/nl", json={"query": "swedish", "limit": 1})
    second = seeded.post(
        "/search/nl", json={"query": "swedish", "limit": 1, "offset": 1}
    )

    assert [e["id"] for e in first.json()["results"]] == [MAKER]
    assert second.json()["results"] == []
    assert second.json()["applied_filters"]["origin_country"] == "SE"


def test_second_page_of_a_relaxed_search_is_empty_not_relaxed_further(
    seeded: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LLM_MODEL", raising=False)
    # No Indian store ships internationally, so page 1 relaxes the shipping scope and
    # finds the one Indian store; page 2 must not relax the country instead.
    query = {"query": "indian international", "limit": 1}

    first = seeded.post("/search/nl", json=query).json()
    second = seeded.post("/search/nl", json=query | {"offset": 1}).json()

    assert [e["id"] for e in first["results"]] == ["example-decant-store"]
    assert second["results"] == []
    assert second["applied_filters"] == first["applied_filters"]


def test_nl_search_llm_ok(db_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_MODEL", "qwen2.5-7b")
    monkeypatch.setenv("LLM_BASE_URL", "http://llm.local/v1")
    monkeypatch.setenv("LLM_API_KEY", "secret-key")
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "keywords": "perfume decants",
                                    "entity_type": None,
                                    "category": "perfume",
                                    "shipping_scope": "domestic",
                                    "origin_country": "IN",
                                    "price_tier": "budget",
                                    "format": "decants",
                                }
                            )
                        }
                    }
                ]
            },
        )

    with _make_seeded_client(db_path, httpx.MockTransport(handler)) as client:
        response = client.post(
            "/search/nl", json={"query": "cheap perfume decants in india"}
        )

    assert response.status_code == 200
    body = response.json()
    assert captured["url"] == "http://llm.local/v1/chat/completions"
    assert captured["auth"] == "Bearer secret-key"
    assert captured["body"]["response_format"]["type"] == "json_schema"
    assert body["parser"] == "llm"
    assert body["note"] is None
    assert body["applied_filters"] == {
        "q": "perfume decants",
        "entity_type": None,
        "category": "perfume",
        "shipping_scope": "domestic",
        "origin_country": "IN",
        "price_tier": "budget",
        "format": "decants",
    }
    assert [e["id"] for e in body["results"]] == [DECANTS]


def test_nl_search_llm_drops_invalid_fields(
    db_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLM_MODEL", "local-model")

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "keywords": "decant",
                                    "entity_type": "invalid_type",
                                    "category": "perfume",
                                    "shipping_scope": "mars",
                                    "origin_country": "india",
                                    "price_tier": "free",
                                    "format": None,
                                }
                            )
                        }
                    }
                ]
            },
        )

    with _make_seeded_client(db_path, httpx.MockTransport(handler)) as client:
        response = client.post("/search/nl", json={"query": "decant"})

    body = response.json()
    assert response.status_code == 200
    assert body["parser"] == "llm"
    assert body["applied_filters"] == {
        "q": "decant",
        "entity_type": None,
        "category": "perfume",
        "shipping_scope": None,
        "origin_country": None,
        "price_tier": None,
        "format": None,
    }
    assert [e["id"] for e in body["results"]] == [DECANTS]


def test_nl_search_llm_invalid_json_falls_back_to_rules(
    db_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLM_MODEL", "local-model")

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "not valid json{"}}]},
        )

    with _make_seeded_client(db_path, httpx.MockTransport(handler)) as client:
        response = client.post(
            "/search/nl", json={"query": "cheap perfume decants in india"}
        )

    body = response.json()
    assert response.status_code == 200
    assert body["parser"] == "rules"
    assert body["note"] == "LLM unreachable: invalid JSON"
    assert [e["id"] for e in body["results"]] == [DECANTS]


def test_nl_search_llm_timeout_falls_back_to_rules(
    db_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLM_MODEL", "local-model")
    monkeypatch.setenv("LLM_TIMEOUT", "1.5")

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    with _make_seeded_client(db_path, httpx.MockTransport(handler)) as client:
        response = client.post(
            "/search/nl", json={"query": "cheap perfume decants in india"}
        )

    body = response.json()
    assert response.status_code == 200
    assert body["parser"] == "rules"
    assert body["note"] == "LLM unreachable: timed out"
    assert [e["id"] for e in body["results"]] == [DECANTS]


def test_nl_search_explicit_filter_overrides_parsed_filter(
    db_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLM_MODEL", "local-model")

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "keywords": None,
                                    "entity_type": "website_platform",
                                    "category": "woodcraft",
                                    "shipping_scope": "domestic",
                                    "origin_country": "US",
                                    "price_tier": "budget",
                                    "format": None,
                                }
                            )
                        }
                    }
                ]
            },
        )

    with _make_seeded_client(db_path, httpx.MockTransport(handler)) as client:
        response = client.post(
            "/search/nl",
            json={
                "query": "woodcraft",
                "filters": {
                    "entity_type": "maker",
                    "shipping_scope": "international",
                    "origin_country": "SE",
                    "price_tier": "premium",
                },
            },
        )

    body = response.json()
    assert response.status_code == 200
    assert body["applied_filters"] == {
        "q": None,
        "entity_type": "maker",
        "category": "woodcraft",
        "shipping_scope": "international",
        "origin_country": "SE",
        "price_tier": "premium",
        "format": None,
    }
    assert [e["id"] for e in body["results"]] == [MAKER]


def test_nl_search_zero_result_retry_drops_parsed_filters_keeps_q_and_explicit(
    db_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLM_MODEL", "local-model")

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "keywords": "perfume",
                                    "entity_type": None,
                                    "category": "perfume",
                                    "shipping_scope": "international",
                                    "origin_country": "JP",
                                    "price_tier": None,
                                    "format": None,
                                }
                            )
                        }
                    }
                ]
            },
        )

    with _make_seeded_client(db_path, httpx.MockTransport(handler)) as client:
        response = client.post(
            "/search/nl",
            json={
                "query": "perfume in japan",
                "filters": {"entity_type": "website_platform"},
            },
        )

    body = response.json()
    assert response.status_code == 200
    assert body["applied_filters"] == {
        "q": "perfume",
        "entity_type": "website_platform",
        "category": None,
        "shipping_scope": None,
        "origin_country": None,
        "price_tier": None,
        "format": None,
    }
    assert "retried" in (body["note"] or "").lower()
    assert [e["id"] for e in body["results"]] == [DECANTS]


@pytest.mark.parametrize(
    "payload",
    [
        {"query": ""},
        {"query": "   "},
        {"query": "x" * 501},
        {"query": "wood", "limit": 0},
        {"query": "wood", "limit": 201},
        {"query": "wood", "offset": -1},
        {"query": "wood", "filters": {"origin_country": "se"}},
    ],
)
def test_nl_search_422_cases(client: TestClient, payload: dict) -> None:
    assert client.post("/search/nl", json=payload).status_code == 422


@pytest.mark.parametrize(
    ("llm_keywords", "expected_q"),
    [
        ("handmade wood furniture", "furniture"),
        ("handmade wood", None),
    ],
)
def test_nl_search_prunes_unmatched_words_for_handmade_wood_furniture_with_llm(
    db_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    llm_keywords: str,
    expected_q: str | None,
) -> None:
    monkeypatch.setenv("LLM_MODEL", "local-model")

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "keywords": llm_keywords,
                                    "entity_type": None,
                                    "category": "furniture",
                                    "shipping_scope": "international",
                                    "origin_country": None,
                                    "price_tier": None,
                                    "format": None,
                                }
                            )
                        }
                    }
                ]
            },
        )

    query = "handmade wood furniture, dont care about import costs"
    with _make_seeded_client(db_path, httpx.MockTransport(handler)) as client:
        response = client.post("/search/nl", json={"query": query})
        body = response.json()
        assert response.status_code == 200
        assert body["parser"] == "llm"
        assert body["applied_filters"] == {
            "q": expected_q,
            "entity_type": None,
            "category": "furniture",
            "shipping_scope": "international",
            "origin_country": None,
            "price_tier": None,
            "format": None,
        }
        assert [e["id"] for e in body["results"]] == [MAKER]
        assert "handmade" in (body["note"] or "")
        assert "wood" in (body["note"] or "")

        params = {k: v for k, v in body["applied_filters"].items() if v is not None}
        assert client.get("/entities", params=params).json() == body["results"]


def test_nl_search_rules_prunes_unmatched_words_on_example_records(
    seeded: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LLM_MODEL", raising=False)

    response = seeded.post(
        "/search/nl",
        json={"query": "handmade wood furniture, dont care about import costs"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["parser"] == "rules"
    assert body["applied_filters"] == {
        "q": None,
        "entity_type": None,
        "category": "furniture",
        "shipping_scope": "international",
        "origin_country": None,
        "price_tier": None,
        "format": None,
    }
    assert [e["id"] for e in body["results"]] == [MAKER]
    assert "No LLM configured" in (body["note"] or "")
    assert "handmade" in (body["note"] or "")
    assert "wood" in (body["note"] or "")

    params = {k: v for k, v in body["applied_filters"].items() if v is not None}
    assert seeded.get("/entities", params=params).json() == body["results"]


def test_nl_search_rules_handmade_furniture_and_plural_stripping(
    seeded: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LLM_MODEL", raising=False)

    response = seeded.post("/search/nl", json={"query": "handmade furniture"})
    assert response.status_code == 200
    body = response.json()
    assert body["parser"] == "rules"
    assert body["applied_filters"] == {
        "q": None,
        "entity_type": None,
        "category": "furniture",
        "shipping_scope": None,
        "origin_country": None,
        "price_tier": None,
        "format": None,
    }
    assert [e["id"] for e in body["results"]] == [MAKER]
    assert "handmade" in (body["note"] or "")

    plural = seeded.post("/search/nl", json={"query": "cheap perfumes in india"})
    assert plural.status_code == 200
    pbody = plural.json()
    assert pbody["applied_filters"]["category"] == "perfume"
    assert pbody["applied_filters"]["price_tier"] == "budget"
    assert pbody["applied_filters"]["origin_country"] == "IN"
    assert [e["id"] for e in pbody["results"]] == [DECANTS]


def test_nl_search_keywords_only_retry_also_prunes_unmatched_words(
    db_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLM_MODEL", "local-model")

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "keywords": "rare perfume",
                                    "entity_type": None,
                                    "category": "perfume",
                                    "shipping_scope": "international",
                                    "origin_country": "JP",
                                    "price_tier": None,
                                    "format": None,
                                }
                            )
                        }
                    }
                ]
            },
        )

    with _make_seeded_client(db_path, httpx.MockTransport(handler)) as client:
        response = client.post("/search/nl", json={"query": "rare perfume from japan"})
        body = response.json()
        assert response.status_code == 200
        assert body["applied_filters"] == {
            "q": "perfume",
            "entity_type": None,
            "category": None,
            "shipping_scope": None,
            "origin_country": None,
            "price_tier": None,
            "format": None,
        }
        assert [e["id"] for e in body["results"]] == [DECANTS]
        note = body["note"] or ""
        assert "retried" in note.lower()
        assert "rare" in note.lower()
        assert ".." not in note

        params = {k: v for k, v in body["applied_filters"].items() if v is not None}
        assert client.get("/entities", params=params).json() == body["results"]


def test_nl_search_all_unmatched_words_without_filters_returns_empty(
    seeded: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LLM_MODEL", raising=False)

    response = seeded.post("/search/nl", json={"query": "nonexistentxyz"})

    assert response.status_code == 200
    body = response.json()
    assert body["results"] == []
    assert body["applied_filters"]["q"] == "nonexistentxyz"


def test_nl_search_llm_normalizes_known_and_drops_unknown_facets_to_q(
    db_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLM_MODEL", "local-model")

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "keywords": "oak",
                                    "entity_type": None,
                                    "category": "furnitures",
                                    "shipping_scope": "international",
                                    "origin_country": "SE",
                                    "price_tier": "premium",
                                    "format": "crated",
                                }
                            )
                        }
                    }
                ]
            },
        )

    with _make_seeded_client(db_path, httpx.MockTransport(handler)) as client:
        response = client.post(
            "/search/nl", json={"query": "crated oak furnitures from sweden"}
        )
        body = response.json()
        assert response.status_code == 200
        assert body["parser"] == "llm"
        # "furnitures" -> "furniture" (known category); "crated" is unknown format -> pushed to q ("oak crated").
        # "crated" matches "shipped crated worldwide" in maker.json so both words match!
        assert body["applied_filters"] == {
            "q": "oak crated",
            "entity_type": None,
            "category": "furniture",
            "shipping_scope": "international",
            "origin_country": "SE",
            "price_tier": "premium",
            "format": None,
        }
        assert [e["id"] for e in body["results"]] == [MAKER]
        assert body["note"] is None


def test_nl_search_llm_unknown_category_moves_word_to_q_and_prunes_cleanly(
    db_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLM_MODEL", "local-model")

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "keywords": "cheap perfume decants",
                                    "entity_type": None,
                                    "category": "fragrances",
                                    "shipping_scope": None,
                                    "origin_country": "IN",
                                    "price_tier": "budget",
                                    "format": "vials",
                                }
                            )
                        }
                    }
                ]
            },
        )

    with _make_seeded_client(db_path, httpx.MockTransport(handler)) as client:
        response = client.post(
            "/search/nl", json={"query": "cheap perfume decants in india"}
        )
        body = response.json()
        assert response.status_code == 200
        assert body["applied_filters"] == {
            "q": "perfume decants",
            "entity_type": None,
            "category": None,
            "shipping_scope": None,
            "origin_country": "IN",
            "price_tier": "budget",
            "format": None,
        }
        assert [e["id"] for e in body["results"]] == [DECANTS]
        note = body["note"] or ""
        assert ".." not in note
        assert "cheap" in note and "fragrances" in note and "vials" in note


def test_nl_search_relaxes_filters_one_at_a_time_in_order(
    db_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLM_MODEL", "local-model")

    # Seed a 4th entity that uses format "ready_made" in US so "ready_made" is a known format.
    # Then LLM returns format="ready_made" (mismatch for DECANTS), category="perfume",
    # price_tier="budget", origin_country="IN". Relaxing `format` first keeps category,
    # price_tier, and origin_country intact!
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "keywords": "cheap perfume",
                                    "entity_type": "website_platform",
                                    "category": "perfume",
                                    "shipping_scope": "domestic",
                                    "origin_country": "IN",
                                    "price_tier": "budget",
                                    "format": "ready_made",
                                }
                            )
                        }
                    }
                ]
            },
        )

    with _make_seeded_client(db_path, httpx.MockTransport(handler)) as client:
        response = client.post(
            "/search/nl", json={"query": "cheap perfume decants in india"}
        )
        body = response.json()
        assert response.status_code == 200
        assert body["applied_filters"] == {
            "q": "perfume",
            "entity_type": "website_platform",
            "category": "perfume",
            "shipping_scope": "domestic",
            "origin_country": "IN",
            "price_tier": "budget",
            "format": None,
        }
        assert [e["id"] for e in body["results"]] == [DECANTS]
        note = body["note"] or ""
        assert ".." not in note
        assert "format" in note
        assert "cheap" in note


def test_nl_search_relax_order_prefers_price_tier_before_origin_country(
    db_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLM_MODEL", "local-model")

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "keywords": "perfume",
                                    "entity_type": None,
                                    "category": "perfume",
                                    "shipping_scope": None,
                                    "origin_country": "IN",
                                    "price_tier": "premium",
                                    "format": "decants",
                                }
                            )
                        }
                    }
                ]
            },
        )

    with _make_seeded_client(db_path, httpx.MockTransport(handler)) as client:
        response = client.post(
            "/search/nl", json={"query": "premium perfume decants in india"}
        )
        body = response.json()
        assert response.status_code == 200
        # Relaxing `format` (still premium+IN -> 0) and `category` (still premium+IN -> 0)
        # finds nothing; relaxing `price_tier` next finds DECANTS while keeping IN, perfume, decants!
        assert body["applied_filters"] == {
            "q": "perfume",
            "entity_type": None,
            "category": "perfume",
            "shipping_scope": None,
            "origin_country": "IN",
            "price_tier": None,
            "format": "decants",
        }
        assert [e["id"] for e in body["results"]] == [DECANTS]
        assert "price_tier" in (body["note"] or "")
        assert ".." not in (body["note"] or "")


@pytest.mark.parametrize(
    "empty_payload",
    [
        {
            "keywords": None,
            "entity_type": None,
            "category": None,
            "shipping_scope": None,
            "origin_country": None,
            "price_tier": None,
            "format": None,
        },
        {
            "keywords": "   ",
            "entity_type": "",
            "category": "",
            "shipping_scope": None,
            "origin_country": "",
            "price_tier": None,
            "format": "",
        },
    ],
)
def test_nl_search_all_empty_llm_answer_falls_back_to_rules(
    db_path: Path, monkeypatch: pytest.MonkeyPatch, empty_payload: dict
) -> None:
    monkeypatch.setenv("LLM_MODEL", "local-model")

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": json.dumps(empty_payload)}}]},
        )

    with _make_seeded_client(db_path, httpx.MockTransport(handler)) as client:
        response = client.post(
            "/search/nl", json={"query": "cheap perfume decants in india"}
        )
        body = response.json()
        assert response.status_code == 200
        assert body["parser"] == "rules"
        assert body["note"] == "LLM returned no filters"
        assert [e["id"] for e in body["results"]] == [DECANTS]


@pytest.mark.parametrize(
    "fts_query", ['"a" OR b* NEAR(', 'NEAR( "x* ) -', "a AND OR NOT"]
)
def test_nl_search_fts_syntax_in_query_returns_200_rules(
    seeded: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    fts_query: str,
) -> None:
    monkeypatch.delenv("LLM_MODEL", raising=False)
    rules_resp = seeded.post("/search/nl", json={"query": fts_query})
    assert rules_resp.status_code == 200
    assert isinstance(rules_resp.json()["results"], list)


@pytest.mark.parametrize(
    "fts_query", ['"a" OR b* NEAR(', 'NEAR( "x* ) -', "a AND OR NOT"]
)
def test_nl_search_fts_syntax_in_query_returns_200_llm(
    db_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fts_query: str,
) -> None:
    monkeypatch.setenv("LLM_MODEL", "local-model")

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "keywords": fts_query,
                                    "entity_type": None,
                                    "category": None,
                                    "shipping_scope": None,
                                    "origin_country": None,
                                    "price_tier": None,
                                    "format": None,
                                }
                            )
                        }
                    }
                ]
            },
        )

    with _make_seeded_client(db_path, httpx.MockTransport(handler)) as client:
        llm_resp = client.post("/search/nl", json={"query": fts_query})
        assert llm_resp.status_code == 200
        assert isinstance(llm_resp.json()["results"], list)
