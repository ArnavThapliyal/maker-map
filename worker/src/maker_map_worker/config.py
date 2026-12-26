import math
import os
import socket
from dataclasses import dataclass
from pathlib import Path

# src/maker_map_worker/config.py -> repo root is three levels above the package.
REPO_ROOT = Path(__file__).resolve().parents[3]

# Identifies the collector honestly without pretending to be a browser.
USER_AGENT = "Mozilla/5.0 (compatible; maker-map-collector/0.1)"


@dataclass(frozen=True)
class Settings:
    api_url: str = "http://localhost:8000"
    searxng_url: str = "http://searxng:8080"
    llm_base_url: str = "http://host.docker.internal:1234/v1"
    llm_api_key: str = ""
    llm_model: str = ""
    llm_timeout: float = 120.0
    nominatim_url: str = "https://nominatim.openstreetmap.org"
    worker_id: str = "worker"
    schema_path: Path = REPO_ROOT / "data" / "schema" / "entity.schema.json"
    browser_fallback: bool = True
    heartbeat_seconds: float = 60.0
    idle_min_seconds: float = 2.0
    idle_max_seconds: float = 30.0
    per_host_interval: float = 1.0
    fetch_retries: int = 2
    retry_backoff: float = 1.0
    request_timeout: float = 15.0
    max_pages_per_site: int = 5

    @property
    def llm_enabled(self) -> bool:
        return bool(self.llm_model)


class ConfigError(ValueError):
    """Invalid environment configuration."""


def _flag(value: str) -> bool:
    return value.strip().lower() not in ("", "0", "false", "no", "off")


def _positive_float(raw: str, name: str, default: float) -> float:
    text = raw.strip()
    if not text:
        return default
    try:
        value = float(text)
    except ValueError as exc:
        raise ConfigError(
            f"{name} must be a positive number of seconds, got {raw!r}"
        ) from exc
    if not math.isfinite(value) or value <= 0:
        raise ConfigError(f"{name} must be a positive number of seconds, got {raw!r}")
    return value


def from_env() -> Settings:
    env = os.environ
    default = Settings()
    return Settings(
        api_url=env.get("MAKER_MAP_API", default.api_url),
        searxng_url=env.get("SEARXNG_URL", default.searxng_url),
        llm_base_url=env.get("LLM_BASE_URL", default.llm_base_url),
        llm_api_key=env.get("LLM_API_KEY", ""),
        llm_model=env.get("LLM_MODEL", ""),
        llm_timeout=_positive_float(
            env.get("LLM_TIMEOUT", ""), "LLM_TIMEOUT", default.llm_timeout
        ),
        nominatim_url=env.get("NOMINATIM_URL", default.nominatim_url),
        worker_id=env.get("WORKER_ID") or f"{socket.gethostname()}-{os.getpid()}",
        schema_path=Path(env.get("MAKER_MAP_SCHEMA", str(default.schema_path))),
        browser_fallback=_flag(env.get("BROWSER_FALLBACK", "1")),
    )
