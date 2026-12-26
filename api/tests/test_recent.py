import pytest
from fastapi.testclient import TestClient

from conftest import load_example

MAKER = "example-oak-workshop"
GLOBAL = "example-global-handmade-market"
DECANTS = "example-decant-store"


def test_recent_view_records_orders_and_moves_reviewed_to_front(
    seeded: TestClient,
) -> None:
    assert seeded.post("/recent", json={"entity_id": MAKER}).status_code == 204
    assert seeded.post("/recent", json={"entity_id": GLOBAL}).status_code == 204
    assert seeded.post("/recent", json={"entity_id": DECANTS}).status_code == 204

    ids = [e["id"] for e in seeded.get("/recent").json()]
    assert ids == [DECANTS, GLOBAL, MAKER]

    # Re-viewing MAKER moves it to the front.
    assert seeded.post("/recent", json={"entity_id": MAKER}).status_code == 204
    ids_after = [e["id"] for e in seeded.get("/recent").json()]
    assert ids_after == [MAKER, DECANTS, GLOBAL]


def test_recent_missing_entity_is_404(client: TestClient) -> None:
    response = client.post("/recent", json={"entity_id": "does-not-exist"})

    assert response.status_code == 404
    assert "detail" in response.json()


@pytest.mark.parametrize("limit", [0, 51])
def test_recent_limit_bounds_are_422(client: TestClient, limit: int) -> None:
    assert client.get("/recent", params={"limit": limit}).status_code == 422


def test_recent_keeps_only_latest_50_and_cascades_on_delete(
    client: TestClient,
) -> None:
    template = load_example("platform-international")
    for idx in range(55):
        record = dict(template)
        record["id"] = f"maker-{idx:02d}"
        record["name"] = f"Maker {idx}"
        assert client.post("/entities", json=record).status_code == 201
        assert client.post("/recent", json={"entity_id": record["id"]}).status_code == 204

    recent = client.get("/recent", params={"limit": 50}).json()
    assert len(recent) == 50
    assert recent[0]["id"] == "maker-54"
    assert recent[-1]["id"] == "maker-05"

    assert client.delete("/entities/maker-54").status_code == 204
    after_delete = client.get("/recent", params={"limit": 50}).json()
    assert len(after_delete) == 49
    assert after_delete[0]["id"] == "maker-53"
