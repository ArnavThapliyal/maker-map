"""Polite page fetching: robots.txt, per-host rate limit, timeouts, retries, JS fallback."""

import asyncio
import ipaddress
import logging
import re
import socket
import time
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpcore
import httpx

from .config import USER_AGENT, Settings

if TYPE_CHECKING:
    from crawl4ai import AsyncWebCrawler
    from playwright.async_api import BrowserContext, Route, WebSocketRoute
    from playwright.async_api import Page as BrowserPage

log = logging.getLogger(__name__)

# Instagram forbids automated collection; handles are resolved through the open web only.
BLOCKED_HOSTS = ("instagram.com",)
MAX_REDIRECTS = 5
ROBOTS_TTL_SECONDS = 6 * 60 * 60
MAX_ROBOTS_CACHED = 1000
# Shop pages are small; anything bigger is a download (catalogue PDF, video) not worth parsing.
MAX_BODY_BYTES = 5 * 1024 * 1024
# robots.txt is text/plain; a missing Content-Type is accepted as many small sites omit it.
PAGE_CONTENT_TYPES = ("text/html", "application/xhtml+xml", "text/plain")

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


class BlockedAddress(FetchError):
    """The URL points at this machine or a private network, which the collector never reads."""

    def __init__(self, url: str, reason: str) -> None:
        super().__init__(url, reason, retryable=False)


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


def _path_segments(url: str) -> tuple[str, ...]:
    return tuple(part for part in urlsplit(url).path.split("/") if part)


def same_site(a: str, b: str) -> bool:
    """Same host (ignoring www.) and the same path (ignoring a trailing slash).

    Mirrors the API's draft matching. A prefix is not enough: ko-fi.com/ would then
    match every seller on ko-fi.com, and a URL alone cannot tell a platform's home page
    from a seller's own domain.
    """
    return host_of(a) == host_of(b) and _path_segments(a) == _path_segments(b)


def entry_url(url: str) -> str:
    """The URL without query or fragment, so tracking parameters never become the website."""
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}{parts.path or '/'}"


def host_in(url: str, domains: Iterable[str]) -> bool:
    """True when the URL's host (ignoring www. and m.) is one of the domains or under one."""
    host = host_of(url).removeprefix("m.")
    return any(host == domain or host.endswith(f".{domain}") for domain in domains)


def is_blocked(url: str) -> bool:
    return host_in(url, BLOCKED_HOSTS)


async def resolve_host(host: str) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(
        host, None, type=socket.SOCK_STREAM
    )
    return [str(info[4][0]) for info in infos]


_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_LOCAL_NAT64 = ipaddress.ip_network("64:ff9b:1::/48")
_TRANSLATED = ipaddress.ip_network("::ffff:0:0:0/96")
_COMPATIBLE = ipaddress.ip_network("::/96")


def _embedded_ipv4(ip: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    """The IPv4 address a mapped, translated, compatible, 6to4, Teredo or NAT64 address carries."""
    if ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    if ip.sixtofour is not None:
        return ip.sixtofour
    if ip.teredo is not None:
        return ip.teredo[1]
    if ip in _NAT64 or ip in _TRANSLATED or ip in _COMPATIBLE:
        return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return None


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    if not ip.is_global or ip.is_multicast:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        # Python calls these global, yet they reach whatever IPv4 address they carry.
        if ip in _LOCAL_NAT64:
            return False
        embedded = _embedded_ipv4(ip)
        if embedded is not None:
            return _is_public(str(embedded))
    return True


async def _public_addresses(host: str, url: str) -> list[str]:
    try:
        addresses = [str(ipaddress.ip_address(host.strip("[]")))]
    except ValueError:
        try:
            addresses = await resolve_host(host)
        except OSError as exc:
            raise FetchError(url, f"DNS lookup failed: {exc}") from exc
    if not addresses or not all(_is_public(address) for address in addresses):
        raise BlockedAddress(url, "host resolves to a private or local address")
    return addresses


async def check_target(url: str) -> None:
    """Refuse non-web schemes and any host that resolves to loopback, private or link-local.

    Quick-Add input, redirects and links found on pages are all untrusted, and the worker
    runs next to the API, SearXNG and the host's LM Studio, so none of those may be read.
    This check gives a clear error early; `public_only_transport` enforces it again on
    the address the connection actually uses.
    """
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise BlockedAddress(
            url, f"scheme {parts.scheme or '(none)'!r} is never fetched"
        )
    host = parts.hostname
    if not host:
        raise BlockedAddress(url, "URL has no host")
    await _public_addresses(host, url)


class _PublicOnlyBackend(httpcore.AsyncNetworkBackend):
    """Resolves and checks the host itself, then connects to that very address.

    Letting the socket layer resolve again would let a domain answer with a public
    address for the check and a private one for the connection (DNS rebinding).
    """

    def __init__(self) -> None:
        self._inner = httpcore.AnyIOBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        addresses = await _public_addresses(host, f"//{host}:{port}")
        failure: httpcore.ConnectError | httpcore.ConnectTimeout | None = None
        # Every address was checked above, so any of them may be tried. A host's first
        # answer is often IPv6, which a container without an IPv6 route cannot reach.
        for address in addresses:
            try:
                return await self._inner.connect_tcp(
                    address,
                    port,
                    timeout=timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                failure = exc
        assert failure is not None
        raise failure

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


def public_only_transport() -> httpx.AsyncHTTPTransport:
    """An httpx transport that only ever opens connections to public addresses.

    TLS still verifies the certificate against the URL's host name, as httpcore takes
    the server name from the request, not from the address connected to.
    """
    transport = httpx.AsyncHTTPTransport()
    # httpx has no public way to pass a network backend; replacing its pool is pinned by
    # test_connection_goes_to_the_checked_address_so_dns_cannot_rebind.
    transport._pool = httpcore.AsyncConnectionPool(
        ssl_context=httpx.create_ssl_context(),
        network_backend=_PublicOnlyBackend(),
    )
    return transport


class Throttle:
    """Spaces the starts of calls that share a key at least `interval` seconds apart."""

    def __init__(self, interval: float) -> None:
        self._interval = interval
        self._locks: dict[str, asyncio.Lock] = {}
        self._last: dict[str, float] = {}

    async def wait(self, key: str = "") -> None:
        async with self._locks.setdefault(key, asyncio.Lock()):
            last = self._last.get(key)
            if last is not None:
                delay = self._interval - (time.monotonic() - last)
                if delay > 0:
                    await asyncio.sleep(delay)
            self._last[key] = time.monotonic()


def looks_like_js_shell(html: str) -> bool:
    if not _SCRIPT.search(html):
        return False
    text = " ".join(_TAGS.sub(" ", html).split())
    return len(text) < JS_SHELL_TEXT_CHARS


class Fetcher:
    def __init__(self, settings: Settings, client: httpx.AsyncClient) -> None:
        self._settings = settings
        self._http = client
        self._robots: dict[str, tuple[RobotFileParser, float]] = {}
        self._throttle = Throttle(settings.per_host_interval)
        self._browser = _Browser(client)

    async def aclose(self) -> None:
        await self._browser.close()

    async def get(self, url: str, render: bool = True) -> Page:
        """Fetch a page; raises FetchError for robots refusals, blocked hosts and dead URLs.

        `render=False` skips the headless-browser fallback, for callers that only need
        to know the page answers.
        """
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
        if (
            render
            and self._settings.browser_fallback
            and looks_like_js_shell(page.html)
        ):
            rendered = await self._browser.render(page.url)
            if rendered is not None:
                return Page(page.url, page.status, rendered, now_iso())
        return page

    async def allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        cached = self._robots.get(origin)
        if cached is not None and time.monotonic() - cached[1] < ROBOTS_TTL_SECONDS:
            return cached[0].can_fetch(USER_AGENT, url)
        parser, lasting = await self._load_robots(origin)
        if lasting:
            if len(self._robots) >= MAX_ROBOTS_CACHED:
                self._robots.pop(next(iter(self._robots)))
            self._robots[origin] = (parser, time.monotonic())
        return parser.can_fetch(USER_AGENT, url)

    async def _load_robots(self, origin: str) -> tuple[RobotFileParser, bool]:
        """The parsed rules, and whether they may be cached (not a passing outage)."""
        parser = RobotFileParser(f"{origin}/robots.txt")
        try:
            response = await self._request(f"{origin}/robots.txt")
        except FetchError:
            # An unreachable robots.txt usually means the site is down; let the page fetch fail.
            parser.parse([])
            return parser, False
        # Same reading of status codes as urllib.robotparser.RobotFileParser.read:
        # 401/403 and server errors forbid everything, other 4xx allow everything.
        status = response.status_code
        if status in (401, 403) or status >= 500:
            parser.parse(["User-agent: *", "Disallow: /"])
        elif status >= 400:
            parser.parse([])
        else:
            parser.parse(response.text.splitlines())
        return parser, status < 500

    async def _request(self, url: str) -> httpx.Response:
        attempts = self._settings.fetch_retries + 1
        last_error = "no attempt made"
        for attempt in range(attempts):
            if attempt:
                await asyncio.sleep(self._settings.retry_backoff * 2 ** (attempt - 1))
            await check_target(url)
            await self._throttle.wait(host_of(url))
            try:
                response = await self._get_capped(url)
            except httpx.TransportError as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                continue
            if response.status_code < 500 or attempt == attempts - 1:
                return response
            last_error = f"HTTP {response.status_code}"
        raise FetchError(url, last_error)

    async def _get_capped(self, url: str) -> httpx.Response:
        """GET without following redirects, refusing non-page content and oversized bodies."""
        return await _send_capped(
            self._http, self._http.build_request("GET", url), pages_only=True
        )


async def _send_capped(
    client: httpx.AsyncClient, request: httpx.Request, pages_only: bool
) -> httpx.Response:
    """Send without following redirects, refusing oversized bodies (and, with
    `pages_only`, anything that is not a web page)."""
    url = str(request.url)
    streamed = await client.send(request, stream=True, follow_redirects=False)
    try:
        media_type = streamed.headers.get("content-type", "").split(";")[0].strip()
        if (
            pages_only
            and streamed.status_code < 300
            and media_type
            and (media_type.lower() not in PAGE_CONTENT_TYPES)
        ):
            raise FetchError(url, f"not a web page ({media_type})", retryable=False)
        declared = streamed.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > MAX_BODY_BYTES:
            raise FetchError(url, "page is larger than 5 MB", retryable=False)
        body = bytearray()
        async for chunk in streamed.aiter_bytes():
            body.extend(chunk)
            if len(body) > MAX_BODY_BYTES:
                raise FetchError(url, "page is larger than 5 MB", retryable=False)
    finally:
        await streamed.aclose()
    # aiter_bytes already undid any gzip/br, so the copy must not claim an encoding.
    headers = [
        (name, value)
        for name, value in streamed.headers.multi_items()
        if name.lower() not in ("content-encoding", "content-length")
    ]
    response = httpx.Response(
        streamed.status_code,
        headers=headers,
        content=bytes(body),
        request=streamed.request,
    )
    response.next_request = streamed.next_request
    return response


# Request headers Chromium sets that httpx must work out itself for each hop.
_HOP_HEADERS = {"host", "content-length", "connection", "accept-encoding"}


async def serve_browser_request(client: httpx.AsyncClient, route: "Route") -> None:
    """Answer one request of the headless browser through `client`, or abort it.

    Chromium never opens a connection itself: page.route does not see redirect hops, so
    a script or image could otherwise be redirected to a private address. Here every hop
    goes through the same address check and size cap as a page fetch.
    """
    browser_request = route.request
    request = client.build_request(
        browser_request.method,
        browser_request.url,
        headers={
            name: value
            for name, value in browser_request.headers.items()
            if name.lower() not in _HOP_HEADERS
        },
        content=browser_request.post_data_buffer,
    )
    try:
        for _ in range(MAX_REDIRECTS + 1):
            if is_blocked(str(request.url)):
                raise BlockedHost(str(request.url))
            await check_target(str(request.url))
            response = await _send_capped(client, request, pages_only=False)
            if not response.is_redirect or response.next_request is None:
                break
            request = response.next_request
        else:
            raise FetchError(browser_request.url, "too many redirects", retryable=False)
    except (FetchError, httpx.HTTPError) as exc:
        log.info("browser request refused: %s", exc)
        await route.abort()
        return
    await route.fulfill(
        status=response.status_code,
        headers=dict(response.headers),
        body=response.content,
    )


# Service workers fetch outside page.route, so pages never get to register one.
_NO_SERVICE_WORKERS = "Object.defineProperty(Navigator.prototype, 'serviceWorker', {get: () => undefined});"


# Every request is fulfilled by serve_browser_request, so Chromium itself needs no
# network. Anything it would still open on its own (speculative preconnects, requests
# Playwright cannot route) goes to a proxy that does not exist, loopback included, and
# WebRTC and QUIC, which no proxy carries, are turned off.
_ISOLATED_CHROMIUM = [
    "--proxy-server=http://127.0.0.1:9",
    "--proxy-bypass-list=<-loopback>",
    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
    "--disable-quic",
]


async def _refuse_web_socket(socket: "WebSocketRoute") -> None:
    await socket.close(code=1008, reason="the collector opens no WebSockets")


class _Browser:
    """One headless Chromium, started on the first JS-shell page and kept for the run."""

    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client
        self._crawler: AsyncWebCrawler | None = None
        self._guarded: set[int] = set()

    async def _guard_context(self, page: "BrowserPage", **_: object) -> None:
        # Routing the context, not the page, also covers popups and frames it opens.
        context: BrowserContext = page.context
        if id(context) in self._guarded:
            return
        self._guarded.add(id(context))
        await context.add_init_script(_NO_SERVICE_WORKERS)
        await context.route(
            "**/*", lambda route: serve_browser_request(self._client, route)
        )
        # context.route never sees WebSocket handshakes; they need their own route.
        await context.route_web_socket("**/*", _refuse_web_socket)

    async def render(self, url: str) -> str | None:
        """The rendered HTML, or None when the browser extra is missing or rendering fails."""
        try:
            from crawl4ai import (
                AsyncWebCrawler,
                BrowserConfig,
                CacheMode,
                CrawlerRunConfig,
            )
        except ImportError:
            return None
        crawler = self._crawler
        if crawler is None:
            crawler = AsyncWebCrawler(
                config=BrowserConfig(
                    headless=True, user_agent=USER_AGENT, extra_args=_ISOLATED_CHROMIUM
                )
            )
            crawler.crawler_strategy.set_hook(
                "on_page_context_created", self._guard_context
            )
            await crawler.start()
            self._crawler = crawler
        run = CrawlerRunConfig(
            cache_mode=CacheMode.BYPASS,
            # Fetcher.get has already applied robots.txt to this URL.
            check_robots_txt=False,
            user_agent=USER_AGENT,
            page_timeout=30000,
        )
        result = await crawler.arun(url=url, config=run)
        if not result.success:
            log.warning("browser render failed for %s: %s", url, result.error_message)
            return None
        return result.html

    async def close(self) -> None:
        if self._crawler is not None:
            await self._crawler.close()
            self._crawler = None
