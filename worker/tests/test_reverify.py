import copy
import json

import pytest
import respx
from conftest import API, SCHEMA, Rig, fixture_html, search_results, serve_clay_studio

from maker_map_worker.config import REPO_ROOT
from maker_map_worker.resolve import BadInput

CURRENT = {
    "id": "example-clay-studio",
    "entity_type": "maker",
    "name": "Example Clay Studio",
    "handles": [
        {
            "platform": "instagram",
            "username": "example.studio",
            "url": "https://www.instagram.com/example.studio/",
        },
        {
            "platform": "instagram",
            "username": "someone.else",
            "url": "https://www.instagram.com/someone.else/",
        },
    ],
    "origin_country": "IN",
    "origin_region": "Rajasthan",
    "shipping_scope": "domestic_only",
    "ships_to": ["IN"],
    "categories": ["ceramics", "stoneware"],
    "website": "https://example.com/",
    "sources": [
        {
            "url": "https://example.com/",
            "retrieved_at": "2026-12-01T00:00:00Z",
            "method": "quick_add",
        }
    ],
    "link_confidence": 0.6,
    "flags": [
        {
            "id": 3,
            "type": "wrong_link",
            "note": "second handle is not theirs",
            "created_at": "2026-12-20T00:00:00Z",
            "status": "rechecking",
        }
    ],
}


def serve_entity(web: respx.MockRouter, record: dict[str, object]) -> None:
    web.get(f"{API}/entities/{record['id']}").respond(200, json=record)


def reverify(flag_type: str) -> dict[str, object]:
    return {"entity_id": "example-clay-studio", "flag_id": 3, "flag_type": flag_type}


async def test_wrong_link_drops_unconfirmed_handle(
    rig: Rig, web: respx.MockRouter
) -> None:
    serve_entity(web, CURRENT)
    serve_clay_studio(web)
    search_results(web, [])

    result = await rig.collector.reverify(reverify("wrong_link"))

    draft = result["draft"]
    assert [h["username"] for h in draft["handles"]] == ["example.studio"]
    assert draft["link_confidence"] == 0.6
    assert "flags" not in draft
    assert draft["sources"][0] == CURRENT["sources"][0]
    assert "dropped unconfirmed handles: instagram:someone.else" in result["notes"]
    assert SCHEMA.errors(draft) == []


async def test_wrong_link_on_the_first_handle_still_bio_checks_the_second(
    rig: Rig, web: respx.MockRouter
) -> None:
    record = copy.deepcopy(CURRENT)
    record["handles"] = list(reversed(record["handles"]))
    serve_entity(web, record)
    serve_clay_studio(web)
    web.get("https://linktr.ee/robots.txt").respond(404)
    web.get("https://linktr.ee/example.studio").respond(
        200, html=fixture_html("linktree.html")
    )
    search_results(
        web,
        [{"url": "https://linktr.ee/example.studio", "title": "", "content": ""}],
    )

    result = await rig.collector.reverify(reverify("wrong_link"))

    draft = result["draft"]
    assert [h["username"] for h in draft["handles"]] == ["example.studio"]
    assert draft["link_confidence"] == 0.9


async def test_wrong_scope_re_extracts_shipping(
    rig: Rig, web: respx.MockRouter
) -> None:
    serve_entity(web, CURRENT)
    serve_clay_studio(web)
    search = search_results(web, [])

    result = await rig.collector.reverify(reverify("wrong_scope"))

    # A scope re-check reads only the site's pages; handle links are not re-confirmed.
    assert search.call_count == 0
    draft = result["draft"]
    assert draft["shipping_scope"] == "international"
    # The old domestic ships_to list would contradict the new scope.
    assert "ships_to" not in draft
    assert draft["handles"] == CURRENT["handles"]
    assert SCHEMA.errors(draft) == []


async def test_wrong_scope_with_nothing_new_completes_without_draft(
    rig: Rig, web: respx.MockRouter
) -> None:
    record = copy.deepcopy(CURRENT)
    record.update(shipping_scope="international", ships_to=[])
    serve_entity(web, record)
    serve_clay_studio(web)
    search_results(web, [])

    result = await rig.collector.reverify(reverify("wrong_scope"))

    assert "draft" not in result
    assert "re-check found nothing new; record left unchanged" in result["notes"]


async def test_dead_url_that_loads_again_changes_nothing(
    rig: Rig, web: respx.MockRouter
) -> None:
    serve_entity(web, CURRENT)
    serve_clay_studio(web)

    result = await rig.collector.reverify(reverify("dead_url"))

    assert "draft" not in result
    assert result["notes"] == [
        "https://example.com/ loads (HTTP 200); nothing to change"
    ]


async def test_dead_url_finds_new_site_through_handle(
    rig: Rig, web: respx.MockRouter
) -> None:
    record = copy.deepcopy(CURRENT)
    record["website"] = "https://old.example.net/"
    serve_entity(web, record)
    web.get("https://old.example.net/robots.txt").respond(404)
    web.get("https://old.example.net/").respond(410)
    serve_clay_studio(web)
    search_results(
        web,
        [
            {
                "url": "https://example.com/",
                "title": "Example Clay Studio",
                "content": "example.studio",
            }
        ],
    )

    result = await rig.collector.reverify(reverify("dead_url"))

    assert result["draft"]["website"] == "https://example.com/"
    assert result["draft"]["link_confidence"] == 0.6
    assert SCHEMA.errors(result["draft"]) == []


async def test_other_flag_reruns_pipeline_and_keeps_current_fields(
    rig: Rig, web: respx.MockRouter
) -> None:
    record = copy.deepcopy(CURRENT)
    record["bio"] = "Kept from the current record."
    serve_entity(web, record)
    serve_clay_studio(web)
    search_results(web, [])

    result = await rig.collector.reverify(reverify("other"))

    draft = result["draft"]
    assert draft["bio"] == "Kept from the current record."
    assert draft["shipping_scope"] == "international"
    assert draft["location"] == {"city": "Jaipur"}
    assert SCHEMA.errors(draft) == []


async def test_missing_entity_is_bad_input(rig: Rig, web: respx.MockRouter) -> None:
    web.get(f"{API}/entities/example-clay-studio").respond(404)

    with pytest.raises(BadInput, match="no longer exists"):
        await rig.collector.reverify(reverify("wrong_link"))


async def test_unknown_flag_type_is_bad_input(rig: Rig, web: respx.MockRouter) -> None:
    serve_entity(web, CURRENT)

    with pytest.raises(BadInput, match="unknown flag_type 'spam'"):
        await rig.collector.reverify(reverify("spam"))


def test_schema_examples_validate_with_worker_schema() -> None:
    for path in sorted((REPO_ROOT / "data" / "schema" / "examples").glob("*.json")):
        assert SCHEMA.errors(json.loads(path.read_text(encoding="utf-8"))) == [], (
            path.name
        )
