from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
import respx

from maker_map_worker.api_client import ApiClient
from maker_map_worker.collector import Collector
from maker_map_worker.config import REPO_ROOT, Settings
from maker_map_worker.fetch import Fetcher
from maker_map_worker.geocode import Geocoder
from maker_map_worker.llm import LlmExtractor
from maker_map_worker.resolve import Resolver
from maker_map_worker.schema import EntitySchema
from maker_map_worker.search import SearxClient

FIXTURES = Path(__file__).parent / "fixtures"
API = "http://api.test"
SEARX = "http://searx.test"
LLM = "http://llm.test/v1"
NOMINATIM = "http://nominatim.test"
WORKER = "worker-test"
SCHEMA = EntitySchema(REPO_ROOT / "data" / "schema" / "entity.schema.json")


def fixture_html(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def serve_site(
    mock: respx.MockRouter,
    origin: str,
    pages: dict[str, str],
    robots: str | None = None,
) -> None:
    """Serve fixture files at origin paths; robots.txt is 404 (allow all) unless given."""
    if robots is None:
        mock.get(f"{origin}/robots.txt").respond(404)
    else:
        mock.get(f"{origin}/robots.txt").respond(200, text=fixture_html(robots))
    for path, name in pages.items():
        mock.get(f"{origin}{path}").respond(200, html=fixture_html(name))


def serve_clay_studio(
    mock: respx.MockRouter, origin: str = "https://example.com"
) -> None:
    serve_site(
        mock,
        origin,
        {
            "/": "site/index.html",
            "/about.html": "site/about.html",
            "/shipping.html": "site/shipping.html",
        },
        robots="site/robots.txt",
    )


def search_results(
    mock: respx.MockRouter, results: list[dict[str, str]]
) -> respx.Route:
    return mock.get(f"{SEARX}/search").respond(200, json={"results": results})


def no_existing_entities(mock: respx.MockRouter) -> respx.Route:
    return mock.get(f"{API}/entities").respond(200, json=[])


PUBLIC_IP = "93.184.215.14"


@pytest.fixture(autouse=True)
def public_dns(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[str]]:
    """Every test host resolves to a public address unless a test maps it elsewhere."""
    answers: dict[str, list[str]] = {}

    async def resolve(host: str) -> list[str]:
        return answers.get(host, [PUBLIC_IP])

    monkeypatch.setattr("maker_map_worker.fetch.resolve_host", resolve)
    return answers


@pytest.fixture
def web() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_called=False) as mock:
        yield mock


@pytest.fixture
def settings() -> Settings:
    return Settings(
        api_url=API,
        searxng_url=SEARX,
        llm_base_url=LLM,
        nominatim_url="",
        worker_id=WORKER,
        browser_fallback=False,
        heartbeat_seconds=0.01,
        idle_min_seconds=0.001,
        idle_max_seconds=0.004,
        per_host_interval=0,
        fetch_retries=0,
        retry_backoff=0,
    )


@dataclass
class Rig:
    api: ApiClient
    fetcher: Fetcher
    resolver: Resolver
    collector: Collector
    http: httpx.AsyncClient


def make_rig(
    settings: Settings,
    http: httpx.AsyncClient,
    dns_answers: bool = False,
    llm_model: str = "",
    nominatim_url: str = "",
) -> Rig:
    async def dns_lookup(domain: str) -> bool:
        return dns_answers

    api = ApiClient(settings.api_url, settings.worker_id, http)
    fetcher = Fetcher(settings, http)
    resolver = Resolver(
        settings, fetcher, SearxClient(settings.searxng_url, http), dns_lookup
    )
    llm = (
        LlmExtractor(settings.llm_base_url, llm_model, "", SCHEMA, http)
        if llm_model
        else None
    )
    collector = Collector(api, resolver, SCHEMA, Geocoder(nominatim_url, http), llm)
    return Rig(api, fetcher, resolver, collector, http)


@pytest.fixture
async def http() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(follow_redirects=True) as client:
        yield client


@pytest.fixture
def rig(settings: Settings, http: httpx.AsyncClient) -> Rig:
    return make_rig(settings, http)
