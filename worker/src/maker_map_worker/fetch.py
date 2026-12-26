"""Polite page fetching: robots.txt, per-host rate limit, timeouts, retries, JS fallback."""

import asyncio
import logging
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from .config import USER_AGENT, Settings

log = logging.getLogger(__name__)

# Instagram forbids automated collection; handles are resolved through the open web only.
BLOCKED_HOSTS = ("instagram.com",)
MAX_REDIRECTS = 5

# A page with this little visible text but scripts present was probably rendered client-side.
JS_SHELL_TEXT_CHARS = 200
_SCRIPT = re.compile(r"<script\b", re.IGNORECASE)
_TAGS = re.compile(
    r"<script\b.*?</script>|<style\b.*?</style>|<[^>]+>", re.IGNORECASE | re.DOTALL
)


class FetchError(Exception):
    """The page could not be fetched; `retryable` is False for permanent refusals."""

    def __init__(self, url: str, reason: str, retryable: bool = True) -> None:
        super().__init__(f"{url}: {reason}")
        self.url = url
        self.reason = reason
        self.retryable = retryable


class RobotsDisallowed(FetchError):
    def __init__(self, url: str) -> None:
        super().__init__(url, "disallowed by robots.txt", retryable=False)


class BlockedHost(FetchError):
    def __init__(self, url: str) -> None:
        super().__init__(url, "host is never fetched by the collector", retryable=False)


@dataclass(frozen=True)
class Page:
    url: str
    status: int
    html: str
    retrieved_at: str


def now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower().removeprefix("www.")


def is_blocked(url: str) -> bool:
    host = host_of(url).removeprefix("m.")
    return any(
        host == blocked or host.endswith(f".{blocked}") for blocked in BLOCKED_HOSTS
    )


def looks_like_js_shell(html: str) -> bool:
    if not _SCRIPT.search(html):
        return False
    text = " ".join(_TAGS.sub(" ", html).split())
    return len(text) < JS_SHELL_TEXT_CHARS


class Fetcher:
    def __init__(self, settings: Settings, client: httpx.AsyncClient) -> None:
        self._settings = settings
        self._http = client
        self._robots: dict[str, RobotFileParser] = {}
        self._host_locks: dict[str, asyncio.Lock] = {}
        self._last_request: dict[str, float] = {}

    async def get(self, url: str) -> Page:
        """Fetch a page; raises FetchError for robots refusals, blocked hosts and dead URLs."""
        # Redirects are followed here, not by httpx, so every hop gets the block-list
        # and robots.txt checks (a shop URL may redirect to instagram.com).
        for _ in range(MAX_REDIRECTS + 1):
            if is_blocked(url):
                raise BlockedHost(url)
            if not await self.allowed(url):
                raise RobotsDisallowed(url)
            response = await self._request(url)
            if not response.is_redirect or response.next_request is None:
                break
            url = str(response.next_request.url)
        else:
            raise FetchError(url, "too many redirects", retryable=False)
        if response.status_code >= 400:
            raise FetchError(
                url,
                f"HTTP {response.status_code}",
                retryable=response.status_code >= 500,
            )
        page = Page(str(response.url), response.status_code, response.text, now_iso())
        if self._settings.browser_fallback and looks_like_js_shell(page.html):
            rendered = await render_with_browser(page.url)
            if rendered is not None:
                return Page(page.url, page.status, rendered, now_iso())
        return page

    async def allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        parser = self._robots.get(origin)
        if parser is None:
            parser = await self._load_robots(origin)
            self._robots[origin] = parser
        return parser.can_fetch(USER_AGENT, url)

    async def _load_robots(self, origin: str) -> RobotFileParser:
        parser = RobotFileParser(f"{origin}/robots.txt")
        try:
            response = await self._request(f"{origin}/robots.txt")
        except FetchError:
            # An unreachable robots.txt usually means the site is down; let the page fetch fail.
            parser.parse([])
            return parser
        # Same reading of status codes as urllib.robotparser.RobotFileParser.read:
        # 401/403 and server errors forbid everything, other 4xx allow everything.
        status = response.status_code
        if status in (401, 403) or status >= 500:
            parser.parse(["User-agent: *", "Disallow: /"])
        elif status >= 400:
            parser.parse([])
        else:
            parser.parse(response.text.splitlines())
        return parser

    async def _request(self, url: str) -> httpx.Response:
        attempts = self._settings.fetch_retries + 1
        last_error = "no attempt made"
        for attempt in range(attempts):
            if attempt:
                await asyncio.sleep(self._settings.retry_backoff * 2 ** (attempt - 1))
            await self._wait_turn(host_of(url))
            try:
                response = await self._http.get(url, follow_redirects=False)
            except httpx.TransportError as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                continue
            if response.status_code < 500 or attempt == attempts - 1:
                return response
            last_error = f"HTTP {response.status_code}"
        raise FetchError(url, last_error)

    async def _wait_turn(self, host: str) -> None:
        lock = self._host_locks.setdefault(host, asyncio.Lock())
        async with lock:
            last = self._last_request.get(host)
            if last is not None:
                delay = self._settings.per_host_interval - (time.monotonic() - last)
                if delay > 0:
                    await asyncio.sleep(delay)
            self._last_request[host] = time.monotonic()


async def render_with_browser(url: str) -> str | None:
    """Render a JavaScript page with Crawl4AI, or None when the browser extra is missing."""
    try:
        from crawl4ai import AsyncWebCrawler, BrowserConfig, CacheMode, CrawlerRunConfig
    except ImportError:
        return None
    browser = BrowserConfig(headless=True, user_agent=USER_AGENT)
    run = CrawlerRunConfig(
        cache_mode=CacheMode.BYPASS,
        check_robots_txt=True,
        user_agent=USER_AGENT,
        page_timeout=30000,
    )
    async with AsyncWebCrawler(config=browser) as crawler:
        result = await crawler.arun(url=url, config=run)
    if not result.success:
        log.warning("browser render failed for %s: %s", url, result.error_message)
        return None
    return result.html
