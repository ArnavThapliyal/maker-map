import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from conftest import load_example
from maker_map_api.main import create_app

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


def test_nl_search_llm_ok(
    db_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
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
        response = client.post(
            "/search/nl", json={"query": "rare perfume from japan"}
        )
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
        note = (body["note"] or "").lower()
        assert "retried" in note
        assert "rare" in note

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
