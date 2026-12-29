import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from conftest import canonical, load_example, new_maker


@pytest.mark.parametrize(
    ("name", "flag_ids"),
    [("maker", []), ("platform-international", []), ("platform-domestic", [1])],
)
def test_example_round_trips_and_stored_flags_get_database_ids(
    client: TestClient, name: str, flag_ids: list[int]
) -> None:
    record = load_example(name)

    created = client.post("/entities", json=record)
    fetched = client.get(f"/entities/{record['id']}")

    assert created.status_code == 201
    assert [f["id"] for f in created.json()["flags"]] == flag_ids
    assert fetched.status_code == 200
    assert _without_flag_ids(fetched.json()) == canonical(record)


def test_minimal_record_with_city_only_location_round_trips(
    client: TestClient,
) -> None:
    record = load_example("maker")
    for optional in (
        "offering_summary",
        "price_tier",
        "bio",
        "website",
        "link_confidence",
    ):
        del record[optional]
    record["location"] = {"city": "Umeå"}

    client.post("/entities", json=record)
    fetched = client.get(f"/entities/{record['id']}")

    assert fetched.json() == canonical(record)


def _maker_without_sources() -> dict:
    record = load_example("maker")
    del record["sources"]
    return record


@pytest.mark.parametrize(
    ("body", "path", "message_part"),
    [
        (
            load_example("maker") | {"shipping_scope": "worldwide"},
            "$.shipping_scope",
            "is not one of",
        ),
        (
            load_example("maker") | {"origin_country": "india"},
            "$.origin_country",
            "does not match",
        ),
        (
            load_example("maker") | {"website": "not a uri"},
            "$.website",
            "is not a 'uri'",
        ),
        (
            load_example("maker") | {"shipping_scope": "single_state"},
            "$",
            "'origin_region' is a required property",
        ),
        (_maker_without_sources(), "$", "'sources' is a required property"),
        (["not", "an", "object"], "$", "is not of type 'object'"),
    ],
)
def test_invalid_record_is_rejected_with_path_and_not_stored(
    client: TestClient, body: dict | list, path: str, message_part: str
) -> None:
    response = client.post("/entities", json=body)

    assert response.status_code == 422
    assert message_part in _message(response, path)
    assert client.get("/entities").json() == []


def test_duplicate_id_conflicts(seeded: TestClient) -> None:
    response = seeded.post("/entities", json=load_example("maker"))

    assert response.status_code == 409


def test_handle_owned_by_another_entity_conflicts_and_rolls_back(
    seeded: TestClient,
) -> None:
    copycat = load_example("maker") | {"id": "copycat", "name": "Copycat"}

    response = seeded.post("/entities", json=copycat)

    assert response.status_code == 409
    assert seeded.get("/entities/copycat").status_code == 404


def test_missing_entity_is_404(client: TestClient) -> None:
    record = load_example("maker")

    assert client.get(f"/entities/{record['id']}").status_code == 404
    assert client.put(f"/entities/{record['id']}", json=record).status_code == 404
    assert client.delete(f"/entities/{record['id']}").status_code == 404


def test_put_with_handle_owned_by_another_entity_is_409(seeded: TestClient) -> None:
    record = load_example("platform-domestic")
    record["handles"] = load_example("maker")["handles"]

    response = seeded.put(f"/entities/{record['id']}", json=record)

    assert response.status_code == 409
    assert (
        seeded.get(f"/entities/{record['id']}").json()["handles"]
        == (load_example("platform-domestic")["handles"])
    )


def test_put_replaces_fields_and_refreshes_search(seeded: TestClient) -> None:
    record = load_example("maker") | {
        "name": "Renamed Birch Studio",
        "bio": "Birch only now.",
    }

    response = seeded.put(f"/entities/{record['id']}", json=record)

    assert response.status_code == 200
    assert response.json()["name"] == "Renamed Birch Studio"
    assert [e["id"] for e in seeded.get("/entities", params={"q": "birch"}).json()] == [
        record["id"]
    ]


def test_put_without_flags_keeps_existing_flags(seeded: TestClient) -> None:
    record = load_example("platform-domestic")
    del record["flags"]

    body = seeded.put(f"/entities/{record['id']}", json=record).json()

    assert [(f["type"], f["status"]) for f in body["flags"]] == [
        ("wrong_scope", "open")
    ]


def test_put_with_mismatched_id_is_422(seeded: TestClient) -> None:
    record = load_example("maker")

    response = seeded.put("/entities/example-decant-store", json=record)

    assert response.status_code == 422
    assert response.json()["detail"][0]["path"] == "$.id"


def test_delete_removes_entity_and_all_child_rows(
    seeded: TestClient, db_path: Path
) -> None:
    entity_id = "example-decant-store"

    response = seeded.delete(f"/entities/{entity_id}")

    assert response.status_code == 204
    conn = sqlite3.connect(db_path)
    try:
        counts = [
            conn.execute(
                f"SELECT count(*) FROM {table} WHERE entity_id = ?", (entity_id,)
            ).fetchone()[0]
            for table in ("handles", "sources", "flags", "entities_fts")
        ]
    finally:
        conn.close()
    assert counts == [0, 0, 0, 0]
    assert seeded.get(f"/entities/{entity_id}").status_code == 404


@pytest.mark.parametrize(
    "change",
    [
        {"website": "javascript:alert(1)"},
        {"website": "file:///etc/passwd"},
        {
            "sources": [
                {
                    "url": "data:text/html,x",
                    "retrieved_at": "2026-12-25T00:00:00Z",
                    "method": "quick_add",
                }
            ]
        },
        {"shipping_scope": "single_state", "origin_region": ""},
        {"location": {"city": "Pune", "lat": 18.52}},
        {"size_options": [""]},
        {"name": "x" * 201},
    ],
)
def test_unsafe_or_incomplete_values_are_rejected(
    client: TestClient, change: dict
) -> None:
    record = {**new_maker(), **change}

    response = client.post("/entities", json=record)

    assert response.status_code == 422
    assert client.get("/entities").json() == []


def test_record_listing_one_handle_twice_is_422_not_409(client: TestClient) -> None:
    record = new_maker() | {
        "handles": [
            {"platform": "instagram", "username": "new.maker"},
            {"platform": "instagram", "username": "New.Maker"},
        ]
    }

    response = client.post("/entities", json=record)

    assert response.status_code == 422
    assert "listed twice" in _message(response, "$.handles[1]")


def _message(response, path: str) -> str:
    return next(
        issue["message"] for issue in response.json()["detail"] if issue["path"] == path
    )


def _without_flag_ids(record: dict) -> dict:
    for flag in record.get("flags", []):
        flag.pop("id", None)
    return record
