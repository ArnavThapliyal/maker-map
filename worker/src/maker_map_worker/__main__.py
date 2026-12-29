"""`python -m maker_map_worker [--once]`: run the collector loop against the API."""

import argparse
import asyncio
import logging
import signal
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx

from . import config
from .api_client import ApiClient
from .collector import Collector
from .fetch import Fetcher, public_only_transport
from .geocode import Geocoder
from .llm import LlmExtractor
from .loop import Worker
from .resolve import Resolver
from .schema import EntitySchema
from .search import SearxClient

log = logging.getLogger("maker_map_worker")


@asynccontextmanager
async def build_worker(settings: config.Settings) -> AsyncIterator[Worker]:
    schema = EntitySchema(settings.schema_path)
    headers = {"User-Agent": config.USER_AGENT}
    timeout = httpx.Timeout(settings.request_timeout)
    async with (
        httpx.AsyncClient(timeout=timeout) as api_http,
        httpx.AsyncClient(
            timeout=timeout, headers=headers, follow_redirects=True
        ) as web_http,
        # Seller pages are untrusted URLs; SearXNG and Nominatim are configured services
        # (SearXNG lives on the Compose network), so only page fetches are restricted.
        httpx.AsyncClient(
            timeout=timeout, headers=headers, transport=public_only_transport()
        ) as page_http,
    ):
        api = ApiClient(settings.api_url, settings.worker_id, api_http)
        fetcher = Fetcher(settings, page_http)
        resolver = Resolver(
            settings, fetcher, SearxClient(settings.searxng_url, web_http)
        )
        llm = None
        if settings.llm_enabled:
            llm = LlmExtractor(
                settings.llm_base_url,
                settings.llm_model,
                settings.llm_api_key,
                schema,
                api_http,
                timeout=settings.llm_timeout,
            )
        collector = Collector(
            api, resolver, schema, Geocoder(settings.nominatim_url, web_http), llm
        )
        try:
            yield Worker(
                api,
                collector.run,
                settings.heartbeat_seconds,
                settings.idle_min_seconds,
                settings.idle_max_seconds,
            )
        finally:
            await fetcher.aclose()


async def main(once: bool) -> int:
    try:
        settings = config.from_env()
    except config.ConfigError as exc:
        log.error("%s", exc)
        return 2
    if not settings.schema_path.is_file():
        log.error(
            "entity schema not found at %s (set MAKER_MAP_SCHEMA)", settings.schema_path
        )
        return 2
    log.info(
        "worker %s: api=%s searxng=%s llm=%s",
        settings.worker_id,
        settings.api_url,
        settings.searxng_url or "off",
        settings.llm_model or "off (structured data only)",
    )
    async with build_worker(settings) as worker:
        if once:
            try:
                handled = await worker.run_once()
            except (httpx.HTTPError, ValueError) as exc:
                log.error("API request to %s failed: %s", settings.api_url, exc)
                return 1
            if not handled:
                log.info("no job to claim")
            return 0
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, worker.stop)
        await worker.run_forever()
        log.info("stopped")
    return 0


def cli() -> int:
    parser = argparse.ArgumentParser(prog="python -m maker_map_worker")
    parser.add_argument(
        "--once", action="store_true", help="process at most one job and exit"
    )
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    return asyncio.run(main(args.once))


if __name__ == "__main__":
    sys.exit(cli())
