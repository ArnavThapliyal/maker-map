import httpx
import pytest
import respx
from conftest import (
    API,
    SCHEMA,
    SEARX,
    Rig,
    make_rig,
    no_existing_entities,
    search_results,
    serve_clay_studio,
    serve_site,
)

from maker_map_worker.config import Settings
from maker_map_worker.fetch import FetchError
from maker_map_worker.resolve import BadInput

CLAY_HANDLE = {
    "platform": "instagram",
    "username": "example.studio",
    "url": "https://www.instagram.com/example.studio/",
}
LINKTREE_HIT = {
    "url": "https://linktr.ee/example.studio",
    "title": "example.studio | Linktree",
    "content": "",
}


def website_payload(url: str = "https://example.com/") -> dict[str, object]:
    return {"input_kind": "website", "raw": url, "domain": "example.com", "url": url}


def handle_payload(raw: str) -> dict[str, object]:
    return {
        "input_kind": "handle",
        "raw": raw,
        "platform": None,
        "username": raw.removeprefix("@"),
    }


async def test_website_without_bio_link_is_one_way_with_schema_valid_draft(
    rig: Rig, web: respx.MockRouter
) -> None:
    serve_clay_studio(web)
    search_results(web, [])
    no_existing_entities(web)

    result = await rig.collector.quick_add(website_payload())

    draft = result["draft"]
    assert result["resolved_kind"] == "website"
    assert SCHEMA.errors(draft) == []
    assert draft["id"] == "example-clay-studio"
    assert draft["name"] == "Example Clay Studio"
    assert draft["origin_country"] == "IN"
    assert draft["origin_region"] == "Rajasthan"
    assert draft["shipping_scope"] == "international"
    assert draft["categories"] == ["ceramics", "stoneware"]
    assert draft["website"] == "https://example.com/"
    assert draft["handles"] == [CLAY_HANDLE]
    assert draft["location"] == {"city": "Jaipur"}
    assert draft["link_confidence"] == 0.6
    assert {s["url"] for s in draft["sources"]} == {
        "https://example.com/",
        "https://example.com/about.html",
        "https://example.com/shipping.html",
    }


async def test_website_whose_handle_bio_links_back_is_two_way(
    rig: Rig, web: respx.MockRouter
) -> None:
    serve_clay_studio(web)
    serve_site(web, "https://linktr.ee", {"/example.studio": "linktree.html"})
    search_results(web, [LINKTREE_HIT])
    no_existing_entities(web)

    result = await rig.collector.quick_add(website_payload())

    assert result["draft"]["link_confidence"] == 0.9
    assert SCHEMA.errors(result["draft"]) == []


async def test_robots_disallowed_page_is_never_fetched(
    rig: Rig, web: respx.MockRouter
) -> None:
    serve_clay_studio(web)
    private = web.get("https://example.com/private/orders.html").respond(
        200, html="<html></html>"
    )
    search_results(web, [])
    no_existing_entities(web)

    await rig.collector.quick_add(website_payload())

    assert private.called is False


async def test_search_outage_degrades_to_a_draft_with_a_note(
    rig: Rig, web: respx.MockRouter
) -> None:
    serve_clay_studio(web)
    web.get(f"{SEARX}/search").mock(side_effect=httpx.ConnectError("refused"))
    no_existing_entities(web)

    result = await rig.collector.quick_add(website_payload())

    assert SCHEMA.errors(result["draft"]) == []
    assert any(
        note.startswith("search unavailable: ConnectError") for note in result["notes"]
    )


async def test_handle_job_is_retried_while_search_is_down(
    rig: Rig, web: respx.MockRouter
) -> None:
    web.get(f"{SEARX}/search").mock(side_effect=httpx.ConnectError("refused"))

    with pytest.raises(FetchError) as caught:
        await rig.collector.quick_add(handle_payload("@example.studio"))

    assert caught.value.retryable is True


async def test_search_hit_for_the_handle_matches_regardless_of_case(
    rig: Rig, web: respx.MockRouter
) -> None:
    search_results(
        web,
        [
            {
                "url": "https://www.instagram.com/example.studio/",
                "title": "Example Studio",
                "content": "",
            }
        ],
    )

    resolution = await rig.resolver.from_handle(
        ("instagram", "Example.Studio"), "handle"
    )

    assert resolution.search_confirmed == {("instagram", "Example.Studio")}


async def test_very_short_handle_does_not_claim_unrelated_sites(
    rig: Rig, web: respx.MockRouter
) -> None:
    search_results(
        web,
        [{"url": "https://www.something.com/", "title": "Some company", "content": ""}],
    )
    shop = web.get("https://www.something.com/").respond(200, html="<html></html>")

    resolution = await rig.resolver.from_handle(("instagram", "co"), "handle")

    assert resolution.pages == []
    assert shop.called is False


@pytest.mark.parametrize(
    ("handle", "url"),
    [
        # A handle that is also a URL part (TLD, www, second-level suffix) names no site.
        ("com", "https://www.something.com/"),
        ("www", "https://www.something.com/"),
        # Only ".uk" used to be cut, so "myshop.co" spelled "shopco".
        ("shopco", "https://www.myshop.co.uk/"),
    ],
)
async def test_handle_that_is_only_a_url_part_does_not_claim_the_site(
    rig: Rig, web: respx.MockRouter, handle: str, url: str
) -> None:
    search_results(web, [{"url": url, "title": "Some shop", "content": ""}])
    shop = web.get(url).respond(200, html="<html></html>")

    resolution = await rig.resolver.from_handle(("instagram", handle), "handle")

    assert resolution.pages == []
    assert shop.called is False


async def test_name_dot_word_handle_that_answers_dns_and_200_resolves_to_website(
    settings: Settings, http: httpx.AsyncClient, web: respx.MockRouter
) -> None:
    rig = make_rig(settings, http, dns_answers=True)
    serve_clay_studio(web, "https://example.workshop")
    search_results(web, [])
    no_existing_entities(web)

    result = await rig.collector.quick_add(handle_payload("example.workshop"))

    assert result["resolved_kind"] == "website"
    assert result["draft"]["website"] == "https://example.workshop/"
    assert SCHEMA.errors(result["draft"]) == []


async def test_name_dot_word_handle_without_dns_stays_a_handle_and_finds_two_way_site(
    rig: Rig, web: respx.MockRouter
) -> None:
    serve_clay_studio(web)
    serve_site(web, "https://linktr.ee", {"/example.studio": "linktree.html"})
    search_results(web, [LINKTREE_HIT])
    no_existing_entities(web)

    result = await rig.collector.quick_add(handle_payload("example.studio"))

    assert result["resolved_kind"] == "handle"
    assert result["draft"]["link_confidence"] == 0.9
    assert result["draft"]["handles"] == [CLAY_HANDLE]
    assert SCHEMA.errors(result["draft"]) == []


async def test_handle_matched_only_through_search_scores_low_and_uses_cctld(
    rig: Rig, web: respx.MockRouter
) -> None:
    serve_site(web, "https://www.example.in", {"/": "store-in.html"})
    search_results(
        web,
        [
            {
                "url": "https://www.example.in/",
                "title": "Example Decants",
                "content": "Follow us at example.decants",
            }
        ],
    )
    no_existing_entities(web)

    result = await rig.collector.quick_add(handle_payload("@example.decants"))

    draft = result["draft"]
    assert result["resolved_kind"] == "handle"
    assert draft["link_confidence"] == 0.3
    assert draft["origin_country"] == "IN"
    assert draft["shipping_scope"] == "domestic_only"
    assert draft["ships_to"] == ["IN"]
    assert draft["categories"] == ["perfume", "decants"]
    assert draft["name"] == "Example Decants"
    assert SCHEMA.errors(draft) == []


async def test_handle_with_nothing_on_the_open_web_is_unresolved_without_draft(
    rig: Rig, web: respx.MockRouter
) -> None:
    search_results(web, [])

    result = await rig.collector.quick_add(handle_payload("@nobody.here"))

    assert result["resolved_kind"] == "unresolved"
    assert "draft" not in result
    assert "no website found for this input; no draft submitted" in result["notes"]


async def test_instagram_social_url_is_confirmed_by_search_without_fetching_instagram(
    rig: Rig, web: respx.MockRouter
) -> None:
    instagram = web.get(url__regex=r"https://www\.instagram\.com/.*").respond(
        200, html="<html></html>"
    )
    search_results(
        web,
        [
            {
                "url": "https://www.instagram.com/example.studio/",
                "title": "example.studio",
                "content": "",
            }
        ],
    )

    result = await rig.collector.quick_add(
        {
            "input_kind": "social_url",
            "raw": "https://www.instagram.com/example.studio/",
            "platform": "instagram",
            "username": "example.studio",
            "url": "https://www.instagram.com/example.studio/",
        }
    )

    assert result["resolved_kind"] == "social_url"
    assert instagram.called is False
    assert result["evidence"][0]["method"] == "web_search"


async def test_existing_entity_with_same_handle_keeps_its_id(
    rig: Rig, web: respx.MockRouter
) -> None:
    serve_clay_studio(web)
    search_results(web, [])
    existing = {
        "id": "clay-studio-original",
        "handles": [{"platform": "instagram", "username": "Example.Studio"}],
    }
    web.get(f"{API}/entities").respond(200, json=[existing])

    result = await rig.collector.quick_add(website_payload())

    assert result["draft"]["id"] == "clay-studio-original"
    assert SCHEMA.errors(result["draft"]) == []


async def test_second_seller_on_a_shared_platform_keeps_its_own_path_and_id(
    rig: Rig, web: respx.MockRouter
) -> None:
    serve_site(
        web,
        "https://ko-fi.com",
        {
            "/claystudio": "site/index.html",
            "/about.html": "site/about.html",
            "/shipping.html": "site/shipping.html",
        },
    )
    search_results(web, [])
    existing = {"id": "oak-workshop", "website": "https://ko-fi.com/oakworkshop"}
    web.get(f"{API}/entities").respond(200, json=[existing])
    url = "https://ko-fi.com/claystudio"

    result = await rig.collector.quick_add(
        {"input_kind": "website", "raw": url, "domain": "ko-fi.com", "url": url}
    )

    assert result["draft"]["website"] == "https://ko-fi.com/claystudio"
    assert result["draft"]["id"] == "example-clay-studio"


async def test_site_without_country_or_scope_gives_no_draft(
    rig: Rig, web: respx.MockRouter
) -> None:
    web.get("https://example.org/robots.txt").respond(404)
    web.get("https://example.org/").respond(
        200, html="<html><head><title>Example</title></head><body>Hi</body></html>"
    )
    search_results(web, [])
    no_existing_entities(web)

    result = await rig.collector.quick_add(
        {
            "input_kind": "website",
            "raw": "example.org",
            "domain": "example.org",
            "url": "https://example.org/",
        }
    )

    assert "draft" not in result
    assert (
        "could not determine origin_country, shipping_scope, categories from the pages"
        in result["notes"]
    )


async def test_dead_website_is_unresolved(rig: Rig, web: respx.MockRouter) -> None:
    web.get("https://example.com/robots.txt").respond(404)
    web.get("https://example.com/").respond(404)

    result = await rig.collector.quick_add(website_payload())

    assert result["resolved_kind"] == "unresolved"
    assert "draft" not in result


async def test_unknown_input_kind_is_bad_input(rig: Rig) -> None:
    with pytest.raises(BadInput, match="unknown input_kind 'email'"):
        await rig.collector.quick_add({"input_kind": "email", "raw": "x"})


async def test_handle_payload_without_username_is_bad_input(rig: Rig) -> None:
    with pytest.raises(BadInput, match="missing 'username'"):
        await rig.collector.quick_add({"input_kind": "handle", "raw": "@"})
