import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from conftest import canonical, load_example

EXAMPLES = ("maker", "platform-international", "platform-domestic")


@pytest.mark.parametrize("name", EXAMPLES)
def test_example_round_trips_through_post_and_get(
    client: TestClient, name: str
) -> None:
    record = load_example(name)

    created = client.post("/entities", json=record)
    fetched = client.get(f"/entities/{record['id']}")

    assert created.status_code == 201
    assert fetched.status_code == 200
    assert _without_flag_ids(fetched.json()) == canonical(record)


def test_stored_flags_get_database_ids(client: TestClient) -> None:
    record = load_example("platform-domestic")

    body = client.post("/entities", json=record).json()

    assert [f["id"] for f in body["flags"]] == [1]


@pytest.mark.parametrize(
    ("change", "path", "message_part"),
    [
        ({"shipping_scope": "worldwide"}, "$.shipping_scope", "is not one of"),
        ({"origin_country": "india"}, "$.origin_country", "does not match"),
        ({"website": "not a uri"}, "$.website", "is not a 'uri'"),
        (
            {"shipping_scope": "single_state"},
            "$",
            "'origin_region' is a required property",
        ),
    ],
)
def test_invalid_record_is_rejected_with_path(
    client: TestClient, change: dict, path: str, message_part: str
) -> None:
    record = load_example("maker") | change

    response = client.post("/entities", json=record)

    assert response.status_code == 422
    assert {"path": path, "message": _message(response, path)} in response.json()[
        "detail"
    ]
    assert message_part in _message(response, path)


def test_record_without_sources_is_rejected(client: TestClient) -> None:
    record = load_example("maker")
    del record["sources"]

    response = client.post("/entities", json=record)

    assert response.status_code == 422
    assert _message(response, "$") == "'sources' is a required property"


def test_non_object_body_is_rejected(client: TestClient) -> None:
    response = client.post("/entities", json=["not", "an", "object"])

    assert response.status_code == 422


def test_rejected_record_is_not_stored(client: TestClient) -> None:
    record = load_example("maker") | {"shipping_scope": "worldwide"}

    client.post("/entities", json=record)

    assert client.get(f"/entities/{record['id']}").status_code == 404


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


@pytest.mark.parametrize("method", ["get", "delete"])
def test_missing_entity_is_404(client: TestClient, method: str) -> None:
    response = getattr(client, method)("/entities/nope")

    assert response.status_code == 404


def test_put_missing_entity_is_404(client: TestClient) -> None:
    record = load_example("maker")

    response = client.put(f"/entities/{record['id']}", json=record)

    assert response.status_code == 404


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


def _message(response, path: str) -> str:
    return next(
        issue["message"] for issue in response.json()["detail"] if issue["path"] == path
    )


def _without_flag_ids(record: dict) -> dict:
    for flag in record.get("flags", []):
        flag.pop("id", None)
    return record
