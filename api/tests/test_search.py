import pytest
from fastapi.testclient import TestClient

MAKER = "example-oak-workshop"
GLOBAL = "example-global-handmade-market"
DECANTS = "example-decant-store"


def _ids(client: TestClient, **params: str | int) -> list[str]:
    response = client.get("/entities", params=params)
    assert response.status_code == 200, response.text
    return [e["id"] for e in response.json()]


def test_no_filters_returns_everything_by_confidence(seeded: TestClient) -> None:
    assert _ids(seeded) == [GLOBAL, MAKER, DECANTS]


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"shipping_scope": "international"}, [GLOBAL, MAKER]),
        ({"shipping_scope": "domestic"}, [DECANTS]),
        ({"shipping_scope": "domestic_only"}, [DECANTS]),
        ({"shipping_scope": "single_state"}, []),
        ({"category": "perfume"}, [DECANTS]),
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
        ("decants", [DECANTS]),
        ("decant", [DECANTS]),
        ("oak", [MAKER]),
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


@pytest.mark.parametrize("q", ['"', "*", "(", "-", 'NEAR( "x', "a AND OR NOT"])
def test_fts_syntax_in_query_never_errors(seeded: TestClient, q: str) -> None:
    response = seeded.get("/entities", params={"q": q})

    assert response.status_code == 200


@pytest.mark.parametrize("q", ["", "   ", "!!!"])
def test_query_without_words_is_ignored(seeded: TestClient, q: str) -> None:
    assert _ids(seeded, q=q) == [GLOBAL, MAKER, DECANTS]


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
def test_invalid_filter_values_are_422(seeded: TestClient, params: dict) -> None:
    assert seeded.get("/entities", params=params).status_code == 422
