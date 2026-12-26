import os
from pathlib import Path

# src/maker_map_api/config.py -> repo root is three levels above the package.
REPO_ROOT = Path(__file__).resolve().parents[3]

# The Vite dev server; the dashboard is the only browser client.
CORS_ORIGINS = ("http://localhost:5173", "http://127.0.0.1:5173")


def db_path() -> Path:
    return Path(os.environ.get("MAKER_MAP_DB", REPO_ROOT / "var" / "maker-map.db"))


def schema_path() -> Path:
    default = REPO_ROOT / "data" / "schema" / "entity.schema.json"
    return Path(os.environ.get("MAKER_MAP_SCHEMA", default))
