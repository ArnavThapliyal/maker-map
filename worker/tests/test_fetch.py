import asyncio
from types import SimpleNamespace

import httpcore
import httpx
import pytest
import respx
from conftest import NOMINATIM, PUBLIC_IP, Rig, fixture_html

from maker_map_worker.config import Settings
from maker_map_worker.extract import parse_page, profiles, social_profile
from maker_map_worker.fetch import (
    MAX_BODY_BYTES,
    BlockedAddress,
    BlockedHost,
    Fetcher,
    FetchError,
    Page,
    RobotsDisallowed,
    _PublicOnlyBackend,
    check_target,
    looks_like_js_shell,
    public_only_transport,
    same_site,
    serve_browser_request,
)
from maker_map_worker.geocode import Geocoder
from maker_map_worker.score import link_confidence


async def test_robots_disallow_blocks_fetch_without_requesting_page(
    rig: Rig, web: respx.MockRouter
) -> None:
    web.get("https://example.com/robots.txt").respond(
        200, text=fixture_html("site/robots.txt")
    )
    page = web.get("https://example.com/private/orders.html").respond(
        200, html="<html></html>"
    )

    with pytest.raises(RobotsDisallowed):
        await rig.fetcher.get("https://example.com/private/orders.html")

    assert page.called is False


async def test_robots_403_disallows_everything(rig: Rig, web: respx.MockRouter) -> None:
    web.get("https://example.net/robots.txt").respond(403)

    assert await rig.fetcher.allowed("https://example.net/") is False


async def test_robots_is_fetched_once_per_origin(
    rig: Rig, web: respx.MockRouter
) -> None:
    robots = web.get("https://example.com/robots.txt").respond(404)
    web.get("https://example.com/a").respond(200, html="<html>a</html>")
    web.get("https://example.com/b").respond(200, html="<html>b</html>")

    await rig.fetcher.get("https://example.com/a")
    await rig.fetcher.get("https://example.com/b")

    assert robots.call_count == 1


async def test_instagram_is_never_fetched(rig: Rig, web: respx.MockRouter) -> None:
    route = web.get(url__regex=r".*instagram\.com.*").respond(200)

    with pytest.raises(BlockedHost):
        await rig.fetcher.get("https://m.instagram.com/example.studio/")

    assert route.called is False


async def test_server_errors_are_retried_then_reported_retryable(
    settings: Settings, http: httpx.AsyncClient, web: respx.MockRouter
) -> None:
    fetcher = Fetcher(Settings(**{**settings.__dict__, "fetch_retries": 2}), http)
    web.get("https://example.com/robots.txt").respond(404)
    page = web.get("https://example.com/").mock(
        side_effect=[httpx.Response(503), httpx.Response(503), httpx.Response(503)]
    )

    with pytest.raises(FetchError) as caught:
        await fetcher.get("https://example.com/")

    assert page.call_count == 3
    assert caught.value.retryable is True
    assert caught.value.reason == "HTTP 503"


async def test_404_is_not_retryable(rig: Rig, web: respx.MockRouter) -> None:
    web.get("https://example.com/robots.txt").respond(404)
    web.get("https://example.com/gone").respond(404)

    with pytest.raises(FetchError) as caught:
        await rig.fetcher.get("https://example.com/gone")

    assert caught.value.retryable is False


def test_js_shell_detection() -> None:
    shell = "<html><body><div id=root></div><script src=app.js></script></body></html>"
    assert looks_like_js_shell(shell) is True
    assert looks_like_js_shell(fixture_html("site/index.html")) is False
    assert looks_like_js_shell("<html><body>short</body></html>") is False


def test_profiles_come_from_links_and_same_as() -> None:
    data = parse_page(
        Page(
            "https://example.com/",
            200,
            fixture_html("site/index.html"),
            "2026-12-26T00:00:00Z",
        )
    )

    assert profiles(data) == {("instagram", "example.studio")}


def test_link_text_stops_at_the_closing_tag() -> None:
    html = (
        "<html><head><title>Oak Shop</title></head><body>"
        '<a href="/products/chair">Oak Chair</a>'
        "<p>See our shipping policy and story.</p>"
        "<script>var about = 'policy';</script>"
        "<svg><title>icon</title></svg>"
        '<a href="/shipping">Shipping</a></body></html>'
    )

    data = parse_page(Page("https://example.com/", 200, html, "2026-12-26T00:00:00Z"))

    assert [(link.url, link.text) for link in data.links] == [
        ("https://example.com/products/chair", "Oak Chair"),
        ("https://example.com/shipping", "Shipping"),
    ]
    assert data.title == "Oak Shop"


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        ("https://ko-fi.com/maker_a", "https://ko-fi.com/maker_b", False),
        # A host's root is not every page under it: ko-fi.com/ would match all its sellers.
        ("https://ko-fi.com/", "https://ko-fi.com/maker_a", False),
        ("https://example.com/", "https://www.example.com/about", False),
        ("https://example.com", "https://www.example.com/", True),
        ("https://example.com/oak-workshop", "https://example.com/oak-workshop/", True),
        ("https://example.com/oak", "https://example.com/oak-workshop", False),
        ("https://example.com/", "https://example.org/", False),
    ],
)
def test_same_site_needs_matching_host_and_path(a: str, b: str, expected: bool) -> None:
    assert same_site(a, b) is expected


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://www.instagram.com/example.studio/", ("instagram", "example.studio")),
        ("https://www.tiktok.com/@example.studio", ("tiktok", "example.studio")),
        ("https://www.etsy.com/shop/ExampleShop", ("etsy", "ExampleShop")),
        ("https://www.instagram.com/p/abc123/", None),
        ("https://www.facebook.com/sharer.php?u=x", None),
        ("https://www.instagram.com/", None),
        ("https://example.com/instagram", None),
        # Same prefix and non-seller rules as the API's Quick-Add parser.
        ("https://www.youtube.com/c/ExampleClay", ("youtube", "ExampleClay")),
        ("https://www.youtube.com/user/exampleclay", ("youtube", "exampleclay")),
        (
            "https://www.instagram.com/stories/example.studio/",
            ("instagram", "example.studio"),
        ),
        ("https://www.instagram.com/stories/highlights/17890001/", None),
        ("https://www.youtube.com/channel/UC123", None),
        ("https://www.tiktok.com/video/123", None),
        ("https://www.etsy.com/shop/", None),
        ("https://mobile.twitter.com/oakworkshop", ("x", "oakworkshop")),
    ],
)
def test_social_profile(url: str, expected: tuple[str, str] | None) -> None:
    assert social_profile(url) == expected


@pytest.mark.parametrize(
    ("site_links", "bio_links", "expected"),
    [(True, True, 0.9), (True, False, 0.6), (False, True, 0.6), (False, False, 0.3)],
)
def test_link_confidence(site_links: bool, bio_links: bool, expected: float) -> None:
    assert link_confidence(site_links, bio_links) == expected


async def test_geocoder_rounds_to_city_level_and_caches(
    http: httpx.AsyncClient, web: respx.MockRouter
) -> None:
    route = web.get(f"{NOMINATIM}/search").respond(
        200, json=[{"lat": "26.9124336", "lon": "75.7872709"}]
    )
    geocoder = Geocoder(NOMINATIM, http)

    first = await geocoder.city("Jaipur", "IN")
    second = await geocoder.city("jaipur", "in")

    assert first == (26.91, 75.79)
    assert second == (26.91, 75.79)
    assert route.call_count == 1
    assert route.calls[0].request.url.params["countrycodes"] == "in"


async def test_geocoder_error_is_skipped(
    http: httpx.AsyncClient, web: respx.MockRouter
) -> None:
    web.get(f"{NOMINATIM}/search").respond(500)

    assert await Geocoder(NOMINATIM, http).city("Jaipur", "IN") is None


async def test_geocoder_error_is_not_remembered(
    http: httpx.AsyncClient, web: respx.MockRouter
) -> None:
    web.get(f"{NOMINATIM}/search").mock(
        side_effect=[
            httpx.Response(429),
            httpx.Response(200, json=[{"lat": "26.91", "lon": "75.79"}]),
        ]
    )
    geocoder = Geocoder(NOMINATIM, http)

    first = await geocoder.city("Jaipur", "IN")
    second = await geocoder.city("Jaipur", "IN")

    assert (first, second) == (None, (26.91, 75.79))


async def test_robots_server_error_is_not_remembered(
    rig: Rig, web: respx.MockRouter
) -> None:
    web.get("https://example.com/robots.txt").mock(
        side_effect=[httpx.Response(503), httpx.Response(404)]
    )

    first = await rig.fetcher.allowed("https://example.com/")
    second = await rig.fetcher.allowed("https://example.com/")

    assert (first, second) == (False, True)


async def test_redirect_to_instagram_is_not_followed(
    rig: Rig, web: respx.MockRouter
) -> None:
    web.get("https://example.com/robots.txt").respond(404)
    web.get("https://example.com/shop").respond(
        301, headers={"Location": "https://www.instagram.com/example.studio/"}
    )
    instagram = web.get(url__regex=r".*instagram\.com.*").respond(200)

    with pytest.raises(BlockedHost):
        await rig.fetcher.get("https://example.com/shop")

    assert instagram.called is False


async def test_same_site_redirect_is_followed(rig: Rig, web: respx.MockRouter) -> None:
    web.get("https://example.com/robots.txt").respond(404)
    web.get("https://example.com/old").respond(301, headers={"Location": "/new"})
    web.get("https://example.com/new").respond(200, html="<html>new</html>")

    page = await rig.fetcher.get("https://example.com/old")

    assert page.url == "https://example.com/new"
    assert page.html == "<html>new</html>"


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8000/jobs",
        "http://[::1]/",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/",
        "http://192.168.1.10/",
        "file:///etc/passwd",
    ],
)
async def test_local_and_private_targets_are_never_requested(
    rig: Rig, web: respx.MockRouter, url: str
) -> None:
    route = web.route().respond(200, html="<html>secret</html>")

    with pytest.raises(BlockedAddress) as caught:
        await rig.fetcher.get(url)

    assert route.called is False
    assert caught.value.retryable is False


async def test_hostname_resolving_to_private_address_is_blocked(
    rig: Rig, web: respx.MockRouter, public_dns: dict[str, list[str]]
) -> None:
    public_dns["host.docker.internal"] = ["192.168.65.254"]
    route = web.route().respond(200, html="<html>models</html>")

    with pytest.raises(BlockedAddress):
        await rig.fetcher.get("http://host.docker.internal:1234/v1/models")

    assert route.called is False


async def test_redirect_to_private_address_is_not_followed(
    rig: Rig, web: respx.MockRouter
) -> None:
    web.get("https://example.com/robots.txt").respond(404)
    web.get("https://example.com/go").respond(
        302, headers={"Location": "http://169.254.169.254/latest/meta-data/"}
    )
    metadata = web.get(url__regex=r"http://169\.254\.169\.254/.*").respond(200)

    with pytest.raises(BlockedAddress):
        await rig.fetcher.get("https://example.com/go")

    assert metadata.called is False


async def test_non_page_content_is_refused(rig: Rig, web: respx.MockRouter) -> None:
    web.get("https://example.com/robots.txt").respond(404)
    web.get("https://example.com/catalogue.pdf").respond(
        200, content=b"%PDF-1.7", headers={"Content-Type": "application/pdf"}
    )

    with pytest.raises(FetchError) as caught:
        await rig.fetcher.get("https://example.com/catalogue.pdf")

    assert "not a web page" in caught.value.reason
    assert caught.value.retryable is False


async def test_oversized_page_is_refused(rig: Rig, web: respx.MockRouter) -> None:
    web.get("https://example.com/robots.txt").respond(404)
    web.get("https://example.com/huge").respond(
        200, html="<html>" + "x" * (MAX_BODY_BYTES + 1) + "</html>"
    )

    with pytest.raises(FetchError) as caught:
        await rig.fetcher.get("https://example.com/huge")

    assert "larger than 5 MB" in caught.value.reason


@pytest.mark.parametrize(
    "url",
    [
        # NAT64 and 6to4 addresses carry an IPv4 address inside a "global" IPv6 one.
        "http://[64:ff9b::a9fe:a9fe]/latest/meta-data/",
        "http://[64:ff9b::7f00:1]/",
        "http://[64:ff9b:1::a00:5]/",
        "http://[2002:a9fe:a9fe::]/",
        # Every other form that carries an IPv4 address, each wrapping a private one.
        "http://[::ffff:127.0.0.1]/",
        "http://[::ffff:10.0.0.1]/",
        "http://[::ffff:0:127.0.0.1]/",
        "http://[::ffff:0:a9fe:a9fe]/",
        "http://[::127.0.0.1]/",
        "http://[::a00:1]/",
        "http://[2001:0:4136:e378:8000:63bf:80ff:fffe]/",
        # Plain IPv6 ranges that are never public.
        "http://[::1]/",
        "http://[::]/",
        "http://[fe80::1]/",
        "http://[fd00::1]/",
        "http://[ff02::1]/",
        "http://[100::1]/",
        "http://[2001:db8::1]/",
    ],
)
async def test_ipv6_wrapping_a_private_ipv4_is_blocked(url: str) -> None:
    with pytest.raises(BlockedAddress):
        await check_target(url)


@pytest.mark.parametrize(
    "address", ["8.8.8.8", "2606:4700:4700::1111", "64:ff9b::808:808"]
)
async def test_public_address_in_any_form_is_allowed(address: str) -> None:
    await check_target(
        f"http://[{address}]/" if ":" in address else f"http://{address}/"
    )


class FakeSocketLayer:
    """Stands in for the network: connecting to an address in `down` fails."""

    def __init__(self, down: set[str]) -> None:
        self.down = down
        self.tried: list[str] = []

    async def connect_tcp(self, host: str, port: int, **_: object) -> object:
        self.tried.append(host)
        if host in self.down:
            raise httpcore.ConnectError(f"{host} unreachable")
        return f"stream to {host}"


def backend_resolving_to(
    monkeypatch: pytest.MonkeyPatch, addresses: list[str], down: set[str]
) -> tuple[_PublicOnlyBackend, FakeSocketLayer]:
    async def resolve(_host: str) -> list[str]:
        return addresses

    monkeypatch.setattr("maker_map_worker.fetch.resolve_host", resolve)
    backend = _PublicOnlyBackend()
    network = FakeSocketLayer(down)
    monkeypatch.setattr(backend, "_inner", network)
    return backend, network


async def test_connection_falls_back_to_the_next_checked_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A container with no IPv6 route cannot reach the AAAA answer that comes first.
    backend, network = backend_resolving_to(
        monkeypatch, ["2606:4700:4700::1111", PUBLIC_IP], down={"2606:4700:4700::1111"}
    )

    stream = await backend.connect_tcp("dual.test", 443)

    assert stream == f"stream to {PUBLIC_IP}"
    assert network.tried == ["2606:4700:4700::1111", PUBLIC_IP]


async def test_connection_stops_at_the_first_address_that_answers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backend, network = backend_resolving_to(
        monkeypatch, [PUBLIC_IP, "8.8.4.4"], down=set()
    )

    await backend.connect_tcp("dual.test", 443)

    assert network.tried == [PUBLIC_IP]


async def test_connection_fails_when_every_checked_address_is_down(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backend, network = backend_resolving_to(
        monkeypatch, [PUBLIC_IP, "8.8.4.4"], down={PUBLIC_IP, "8.8.4.4"}
    )

    with pytest.raises(httpcore.ConnectError, match="8.8.4.4 unreachable"):
        await backend.connect_tcp("dual.test", 443)

    assert network.tried == [PUBLIC_IP, "8.8.4.4"]


async def test_connection_is_refused_when_any_answer_is_private(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backend, network = backend_resolving_to(
        monkeypatch, [PUBLIC_IP, "10.0.0.5"], down=set()
    )

    with pytest.raises(BlockedAddress):
        await backend.connect_tcp("mixed.test", 443)

    assert network.tried == []


async def test_connection_goes_to_the_checked_address_so_dns_cannot_rebind(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connections = 0

    async def on_connect(
        _reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        nonlocal connections
        connections += 1
        writer.close()

    # Public when first checked, this machine by the time the connection opens.
    answers = iter([[PUBLIC_IP], ["127.0.0.1"]])

    async def rebinding(_host: str) -> list[str]:
        return next(answers)

    monkeypatch.setattr("maker_map_worker.fetch.resolve_host", rebinding)
    server = await asyncio.start_server(on_connect, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    url = f"http://rebind.test:{port}/"

    async with server, httpx.AsyncClient(transport=public_only_transport()) as client:
        await check_target(url)
        with pytest.raises(BlockedAddress):
            await client.get(url)

    assert connections == 0


class FakeRoute:
    """The parts of a Playwright Route that the browser guard uses."""

    def __init__(self, url: str) -> None:
        self.request = SimpleNamespace(
            url=url, method="GET", headers={}, post_data_buffer=None
        )
        self.fulfilled: dict[str, object] | None = None
        self.aborted = False

    async def fulfill(self, **response: object) -> None:
        self.fulfilled = response

    async def abort(self, *_: object) -> None:
        self.aborted = True


async def test_browser_request_redirected_to_a_private_address_is_aborted(
    http: httpx.AsyncClient, web: respx.MockRouter
) -> None:
    web.get("https://example.com/app.js").respond(
        302, headers={"Location": "http://169.254.169.254/latest/meta-data/"}
    )
    metadata = web.get(url__regex=r"http://169\.254\.169\.254/.*").respond(200)
    route = FakeRoute("https://example.com/app.js")

    await serve_browser_request(http, route)

    assert route.aborted is True
    assert route.fulfilled is None
    assert metadata.called is False


async def test_browser_request_to_instagram_is_aborted(
    http: httpx.AsyncClient, web: respx.MockRouter
) -> None:
    instagram = web.get(url__regex=r"https://www\.instagram\.com/.*").respond(200)
    route = FakeRoute("https://www.instagram.com/embed.js")

    await serve_browser_request(http, route)

    assert route.aborted is True
    assert instagram.called is False


async def test_browser_request_to_a_public_address_is_answered(
    http: httpx.AsyncClient, web: respx.MockRouter
) -> None:
    web.get("https://example.com/app.js").respond(
        200, content=b"render()", headers={"Content-Type": "text/javascript"}
    )
    route = FakeRoute("https://example.com/app.js")

    await serve_browser_request(http, route)

    assert route.aborted is False
    assert route.fulfilled is not None
    assert route.fulfilled["status"] == 200
    assert route.fulfilled["body"] == b"render()"
