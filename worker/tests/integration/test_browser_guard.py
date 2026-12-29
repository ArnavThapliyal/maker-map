"""The headless browser's own network stack, checked with a real Chromium.

A rendered page is untrusted. Whatever it tries, no connection may reach this machine.
"""

import asyncio

import httpx
import respx

from maker_map_worker.fetch import _Browser

# Crawl4AI treats a nearly empty rendered page as an anti-bot wall and returns nothing.
SHOP_TEXT = " ".join(
    f"<p>Chair {n}: solid oak, hand-finished, ships worldwide from Kyoto.</p>"
    for n in range(40)
)


def hostile_page(local: str) -> str:
    return f"""<html><body><h1>Hostile shop</h1>{SHOP_TEXT}
<img src="http://{local}/img">
<iframe src="http://{local}/frame"></iframe>
<script>
new WebSocket("ws://{local}/page");
fetch("http://{local}/fetch").catch(() => null);
navigator.sendBeacon("http://{local}/beacon", "x");
new EventSource("http://{local}/events");
const code = 'new WebSocket("ws://{local}/worker");'
  + ' fetch("http://{local}/worker-fetch").catch(() => null);';
new Worker(URL.createObjectURL(new Blob([code], {{type: "text/javascript"}})));
window.open("http://{local}/popup");
</script></body></html>"""


async def test_rendered_page_cannot_reach_this_machine_by_any_route(
    http: httpx.AsyncClient, web: respx.MockRouter
) -> None:
    connections: list[bytes] = []

    async def on_connect(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        connections.append(await reader.read(200))
        writer.close()

    server = await asyncio.start_server(on_connect, "127.0.0.1", 0)
    local = f"127.0.0.1:{server.sockets[0].getsockname()[1]}"
    web.get("http://hostile.test/").respond(
        200, text=hostile_page(local), headers={"Content-Type": "text/html"}
    )
    browser = _Browser(http)

    async with server:
        try:
            html = await browser.render("http://hostile.test/")
            # Give the worker and the delayed requests time to try.
            await asyncio.sleep(1.5)
        finally:
            await browser.close()

    assert html is not None
    assert "Hostile shop" in html
    assert connections == []


async def test_ordinary_page_still_renders_with_its_assets(
    http: httpx.AsyncClient, web: respx.MockRouter
) -> None:
    web.get("http://shop.test/").respond(
        200,
        text='<html><body><div id="app"></div><script src="/app.js"></script></body></html>',
        headers={"Content-Type": "text/html"},
    )
    script = web.get("http://shop.test/app.js").respond(
        200,
        text=f'document.getElementById("app").innerHTML = "<h1>Handmade oak chairs</h1>" + {SHOP_TEXT!r};',
        headers={"Content-Type": "text/javascript"},
    )
    browser = _Browser(http)

    try:
        html = await browser.render("http://shop.test/")
    finally:
        await browser.close()

    assert script.called is True
    assert html is not None
    assert "Handmade oak chairs" in html
