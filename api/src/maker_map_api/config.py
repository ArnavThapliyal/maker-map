import os
from pathlib import Path

# src/maker_map_api/config.py -> repo root is three levels above the package.
REPO_ROOT = Path(__file__).resolve().parents[3]

# The Vite dev server; the dashboard is the only browser client.
CORS_ORIGINS = ("http://localhost:5173", "http://127.0.0.1:5173")

DEFAULT_LLM_BASE_URL = "http://localhost:1234/v1"
DEFAULT_LLM_TIMEOUT = 20.0


def db_path() -> Path:
    return Path(os.environ.get("MAKER_MAP_DB", REPO_ROOT / "var" / "maker-map.db"))


def schema_path() -> Path:
    default = REPO_ROOT / "data" / "schema" / "entity.schema.json"
    return Path(os.environ.get("MAKER_MAP_SCHEMA", default))


def duty_dir() -> Path:
    default = REPO_ROOT / "data" / "duty"
    return Path(os.environ.get("MAKER_MAP_DUTY_DIR", default))


def llm_base_url() -> str:
    raw = os.environ.get("LLM_BASE_URL", "").strip()
    return (raw or DEFAULT_LLM_BASE_URL).rstrip("/")


def llm_model() -> str | None:
    return os.environ.get("LLM_MODEL", "").strip() or None


def llm_api_key() -> str | None:
    return os.environ.get("LLM_API_KEY", "").strip() or None


def llm_timeout() -> float:
    raw = os.environ.get("LLM_TIMEOUT", "").strip()
    if not raw:
        return DEFAULT_LLM_TIMEOUT
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_LLM_TIMEOUT
    return value if value > 0 else DEFAULT_LLM_TIMEOUT
