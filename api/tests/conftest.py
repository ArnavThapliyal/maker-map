import copy
import json
from collections.abc import Iterator
from pathlib import Path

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
