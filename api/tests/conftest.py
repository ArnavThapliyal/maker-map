import copy
import json
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from maker_map_api.config import REPO_ROOT
from maker_map_api.main import create_app

EXAMPLES_DIR = REPO_ROOT / "data" / "schema" / "examples"
EXAMPLE_FILES = sorted(EXAMPLES_DIR.glob("*.json"))


def load_example(name: str) -> dict:
    return json.loads((EXAMPLES_DIR / f"{name}.json").read_text(encoding="utf-8"))


def canonical(record: dict) -> dict:
    """The API always returns list fields (empty when absent) and DB-assigned flag ids."""
    out = copy.deepcopy(record)
    for key in ("handles", "ships_to", "formats", "size_options", "flags"):
        out.setdefault(key, [])
    for flag in out["flags"]:
        flag.pop("id", None)
    return out


WORKER = "worker-a"


def new_maker() -> dict:
    """A maker that matches nothing already in the seeded index."""
    record = load_example("maker")
    record.update(
        id="example-new-maker",
        name="New Maker",
        website="https://new-maker.example.org/",
        handles=[{"platform": "instagram", "username": "new.maker"}],
    )
    record.pop("flags", None)
    return record


def queue_one(client: TestClient, item: str = "@new.maker") -> int:
    return client.post("/quick-add", json={"items": [item]}).json()[0]["id"]


def claim(client: TestClient, worker: str = WORKER, **extra: object) -> httpx.Response:
    return client.post("/jobs/claim", json={"worker_id": worker, **extra})


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "test.db"


@pytest.fixture
def client(db_path: Path) -> Iterator[TestClient]:
    with TestClient(create_app(db_path)) as test_client:
        yield test_client


@pytest.fixture
def seeded(client: TestClient) -> TestClient:
    for name in ("maker", "platform-international", "platform-domestic"):
        response = client.post("/entities", json=load_example(name))
        assert response.status_code == 201, response.text
    return client
