import json

import httpx
import pytest
import respx
from conftest import API, WORKER, Rig, fixture_html

from maker_map_worker.api_client import Job
from maker_map_worker.config import Settings
from maker_map_worker.ig_import import parse_ig_export
from maker_map_worker.loop import Worker


def _worker(rig: Rig, settings: Settings) -> Worker:
    return Worker(
        rig.api,
        rig.collector.run,
        settings.heartbeat_seconds,
        settings.idle_min_seconds,
        settings.idle_max_seconds,
    )


def _body(route: respx.Route, index: int = -1) -> dict[str, object]:
    return json.loads(route.calls[index].request.content)


async def test_worker_claims_and_completes_json_ig_export(
    rig: Rig, settings: Settings, web: respx.MockRouter
) -> None:
    claim = web.post(f"{API}/jobs/claim").respond(
        200,
        json={
            "id": 11,
            "kind": "ig_export_import",
            "payload": {
                "filename": "saved_posts.json",
                "content": fixture_html("ig_saved.json"),
            },
            "status": "running",
            "attempts": 1,
        },
    )
    web.post(f"{API}/jobs/11/heartbeat").respond(200, json={})
    quick_add = web.post(f"{API}/quick-add").respond(201, json=[])
    complete = web.post(f"{API}/jobs/11/complete").respond(
        200, json={"job": {}, "draft": None}
    )

    handled = await _worker(rig, settings).run_once()

    assert handled is True
    assert _body(claim) == {
        "worker_id": WORKER,
        "kinds": ["quick_add", "reverify", "ig_export_import"],
    }
    assert _body(quick_add) == {
        "items": ["@example.studio", "@second.maker", "@third_atelier"]
    }
    sent = _body(complete)
    assert sent["result"] == {
        "resolved_kind": None,
        "evidence": [],
        "notes": [
            "queued 3 handles",
            "skipped 3 links that are not profiles",
            "skipped 1 duplicates",
        ],
    }


async def test_worker_completes_html_ig_export(
    rig: Rig, settings: Settings, web: respx.MockRouter
) -> None:
    web.post(f"{API}/jobs/claim").respond(
        200,
        json={
            "id": 12,
            "kind": "ig_export_import",
            "payload": {
                "filename": "saved_posts.html",
                "content": fixture_html("ig_saved.html"),
            },
            "status": "running",
            "attempts": 1,
        },
    )
    web.post(f"{API}/jobs/12/heartbeat").respond(200, json={})
    quick_add = web.post(f"{API}/quick-add").respond(201, json=[])
    complete = web.post(f"{API}/jobs/12/complete").respond(
        200, json={"job": {}, "draft": None}
    )

    handled = await _worker(rig, settings).run_once()

    assert handled is True
    assert _body(quick_add) == {"items": ["@example.studio", "@fourth.pottery"]}
    assert _body(complete)["result"] == {
        "resolved_kind": None,
        "evidence": [],
        "notes": [
            "queued 2 handles",
            "skipped 4 links that are not profiles",
            "skipped 1 duplicates",
        ],
    }


async def test_worker_completes_real_html_ig_export(
    rig: Rig, settings: Settings, web: respx.MockRouter
) -> None:
    web.post(f"{API}/jobs/claim").respond(
        200,
        json={
            "id": 17,
            "kind": "ig_export_import",
            "payload": {
                "filename": "saved_posts.html",
                "content": fixture_html("ig_saved_real.html"),
            },
            "status": "running",
            "attempts": 1,
        },
    )
    web.post(f"{API}/jobs/17/heartbeat").respond(200, json={})
    quick_add = web.post(f"{API}/quick-add").respond(201, json=[])
    complete = web.post(f"{API}/jobs/17/complete").respond(
        200, json={"job": {}, "draft": None}
    )

    handled = await _worker(rig, settings).run_once()

    assert handled is True
    assert _body(quick_add) == {
        "items": ["@example.studio", "@reel.maker", "@direct.profile"]
    }
    assert _body(complete)["result"] == {
        "resolved_kind": None,
        "evidence": [],
        "notes": [
            "queued 3 handles",
            "skipped 2 links that are not profiles",
            "skipped 1 duplicates",
        ],
    }


async def test_ig_export_batches_by_at_most_100(
    rig: Rig, settings: Settings, web: respx.MockRouter
) -> None:
    entries = [
        {
            "title": f"maker_{i}",
            "string_map_data": {
                "Saved on": {"href": f"https://www.instagram.com/p/P{i}/"}
            },
        }
        for i in range(205)
    ]
    quick_add = web.post(f"{API}/quick-add").respond(201, json=[])
    complete = web.post(f"{API}/jobs/13/complete").respond(
        200, json={"job": {}, "draft": None}
    )

    await _worker(rig, settings).handle(
        Job(
            13,
            "ig_export_import",
            {
                "filename": "saved_posts.json",
                "content": json.dumps({"saved_saved_media": entries}),
            },
            1,
        )
    )

    assert [len(_body(quick_add, i)["items"]) for i in range(3)] == [100, 100, 5]
    assert _body(complete)["result"]["notes"] == [
        "queued 205 handles",
        "skipped 0 links that are not profiles",
        "skipped 0 duplicates",
    ]


async def test_ig_export_422_retries_line_by_line_and_skips_rejected(
    rig: Rig, settings: Settings, web: respx.MockRouter
) -> None:
    payload = {
        "filename": "saved_posts.json",
        "content": json.dumps(
            {
                "saved_saved_media": [
                    {
                        "title": "good.one",
                        "string_map_data": {
                            "Saved on": {"href": "https://www.instagram.com/p/1/"}
                        },
                    },
                    {
                        "title": "rejected.by.api",
                        "string_map_data": {
                            "Saved on": {"href": "https://www.instagram.com/p/2/"}
                        },
                    },
                    {
                        "title": "good.two",
                        "string_map_data": {
                            "Saved on": {"href": "https://www.instagram.com/p/3/"}
                        },
                    },
                ]
            }
        ),
    }

    def quick_add_handler(request: httpx.Request) -> httpx.Response:
        items = json.loads(request.content)["items"]
        if "@rejected.by.api" in items:
            return httpx.Response(
                422,
                json={
                    "detail": [
                        {
                            "path": "$.items[0]",
                            "message": "rejected by api",
                        }
                    ]
                },
            )
        return httpx.Response(201, json=[])

    quick_add = web.post(f"{API}/quick-add").mock(side_effect=quick_add_handler)
    complete = web.post(f"{API}/jobs/14/complete").respond(
        200, json={"job": {}, "draft": None}
    )

    await _worker(rig, settings).handle(Job(14, "ig_export_import", payload, 1))

    assert [json.loads(c.request.content)["items"] for c in quick_add.calls] == [
        ["@good.one", "@rejected.by.api", "@good.two"],
        ["@good.one"],
        ["@rejected.by.api"],
        ["@good.two"],
    ]
    assert _body(complete)["result"]["notes"] == [
        "queued 2 handles",
        "skipped 0 links that are not profiles",
        "skipped 0 duplicates",
        "rejected @rejected.by.api: rejected by api",
    ]


async def test_ig_export_skips_invalid_owner_usernames(
    rig: Rig, settings: Settings, web: respx.MockRouter
) -> None:
    payload = {
        "filename": "saved_posts.json",
        "content": json.dumps(
            {
                "saved_saved_media": [
                    {
                        "title": "valid.maker",
                        "string_map_data": {
                            "Saved on": {"href": "https://www.instagram.com/p/1/"}
                        },
                    },
                    {
                        "title": "not a username",
                        "string_map_data": {
                            "Saved on": {"href": "https://www.instagram.com/p/2/"}
                        },
                    },
                    {
                        "title": "too-has-hyphen",
                        "string_map_data": {
                            "Saved on": {"href": "https://www.instagram.com/p/3/"}
                        },
                    },
                    {
                        "title": "a" * 31,
                        "string_map_data": {
                            "Saved on": {"href": "https://www.instagram.com/p/4/"}
                        },
                    },
                ]
            }
        ),
    }
    quick_add = web.post(f"{API}/quick-add").respond(201, json=[])
    complete = web.post(f"{API}/jobs/18/complete").respond(
        200, json={"job": {}, "draft": None}
    )

    await _worker(rig, settings).handle(Job(18, "ig_export_import", payload, 1))

    assert _body(quick_add) == {"items": ["@valid.maker"]}
    assert _body(complete)["result"]["notes"] == [
        "queued 1 handles",
        "skipped 3 links that are not profiles",
        "skipped 0 duplicates",
    ]


@pytest.mark.parametrize(
    ("failure", "expected_error"),
    [
        (httpx.Response(503, text="unavailable"), "HTTPStatusError"),
        (httpx.ConnectError("connection reset"), "ConnectError"),
    ],
)
async def test_ig_export_stops_early_on_batch_2_of_3_failure(
    rig: Rig,
    settings: Settings,
    web: respx.MockRouter,
    failure: httpx.Response | Exception,
    expected_error: str,
) -> None:
    entries = [
        {
            "title": f"maker_{i}",
            "string_map_data": {
                "Saved on": {"href": f"https://www.instagram.com/p/P{i}/"}
            },
        }
        for i in range(250)
    ]
    calls = 0

    def quick_add_handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 2:
            if isinstance(failure, Exception):
                raise failure
            return failure
        return httpx.Response(201, json=[])

    quick_add = web.post(f"{API}/quick-add").mock(side_effect=quick_add_handler)
    complete = web.post(f"{API}/jobs/19/complete").respond(
        200, json={"job": {}, "draft": None}
    )
    fail = web.post(f"{API}/jobs/19/fail").respond(200, json={})

    await _worker(rig, settings).handle(
        Job(
            19,
            "ig_export_import",
            {
                "filename": "saved_posts.json",
                "content": json.dumps({"saved_saved_media": entries}),
            },
            1,
        )
    )

    assert quick_add.call_count == 2
    assert fail.called is False
    notes = _body(complete)["result"]["notes"]
    assert notes[:3] == [
        "queued 100 handles",
        "skipped 0 links that are not profiles",
        "skipped 0 duplicates",
    ]
    assert notes[3].startswith(f"stopped early: {expected_error}:")
    assert notes[3].endswith("; 150 handles not queued")


async def test_ig_export_note_order_rejected_before_stopped_early(
    rig: Rig, settings: Settings, web: respx.MockRouter
) -> None:
    entries = [
        {
            "title": f"maker_{i}",
            "string_map_data": {
                "Saved on": {"href": f"https://www.instagram.com/p/P{i}/"}
            },
        }
        for i in range(105)
    ]
    batch_calls = 0

    def quick_add_handler(request: httpx.Request) -> httpx.Response:
        nonlocal batch_calls
        batch_calls += 1
        items = json.loads(request.content)["items"]
        if batch_calls == 1:
            return httpx.Response(
                422,
                json={"detail": [{"path": "$.items[0]", "message": "bad item"}]},
            )
        if items == ["@maker_0"]:
            return httpx.Response(
                422,
                json={"detail": [{"path": "$.items[0]", "message": "rejected zero"}]},
            )
        if len(items) == 1:
            return httpx.Response(201, json=[])
        return httpx.Response(502, text="bad gateway")

    web.post(f"{API}/quick-add").mock(side_effect=quick_add_handler)
    complete = web.post(f"{API}/jobs/20/complete").respond(
        200, json={"job": {}, "draft": None}
    )

    await _worker(rig, settings).handle(
        Job(
            20,
            "ig_export_import",
            {
                "filename": "saved_posts.json",
                "content": json.dumps({"saved_saved_media": entries}),
            },
            1,
        )
    )

    notes = _body(complete)["result"]["notes"]
    assert notes[:4] == [
        "queued 99 handles",
        "skipped 0 links that are not profiles",
        "skipped 0 duplicates",
        "rejected @maker_0: rejected zero",
    ]
    assert notes[4].startswith("stopped early: HTTPStatusError:")
    assert notes[4].endswith("; 5 handles not queued")


async def test_ig_export_without_valid_handles_skips_quick_add(
    rig: Rig, settings: Settings, web: respx.MockRouter
) -> None:
    quick_add = web.post(f"{API}/quick-add").respond(201, json=[])
    complete = web.post(f"{API}/jobs/15/complete").respond(
        200, json={"job": {}, "draft": None}
    )

    await _worker(rig, settings).handle(
        Job(
            15,
            "ig_export_import",
            {
                "filename": "saved_posts.json",
                "content": json.dumps(
                    {
                        "saved_saved_media": [
                            {
                                "title": "",
                                "string_map_data": {
                                    "Saved on": {
                                        "href": "https://www.instagram.com/p/C1/"
                                    }
                                },
                            }
                        ]
                    }
                ),
            },
            1,
        )
    )

    assert quick_add.called is False
    assert _body(complete)["result"]["notes"] == [
        "queued 0 handles",
        "skipped 1 links that are not profiles",
        "skipped 0 duplicates",
    ]


GERMAN_HTML_EXPORT = """<html><body><main>
<div class="pam uiBoxWhite"><h2>example.studio</h2><div class="_2let"><div>
<div>Gespeichert</div>
<div><a href="https://www.instagram.com/p/C1/">https://www.instagram.com/p/C1/</a></div>
</div></div></div>
<div class="pam uiBoxWhite"><div class="_2let"><div>
<div>Gespeichert</div>
<div><a href="https://www.instagram.com/p/C2/">https://www.instagram.com/p/C2/</a></div>
</div></div></div>
</main></body></html>"""


def test_localised_label_next_to_the_link_is_not_taken_as_the_owner() -> None:
    parsed = parse_ig_export(GERMAN_HTML_EXPORT, "saved_posts.html")

    assert parsed.handles == ["example.studio"]


def test_owner_is_found_when_a_single_card_is_wrapped_in_extra_containers() -> None:
    content = """<html><body><main><div class="_2ph_ _a6-p">
<div class="pam uiBoxWhite"><h2>example.studio</h2><div class="_2let"><div>
<div>Gespeichert</div>
<div><a href="https://www.instagram.com/p/C1/">https://www.instagram.com/p/C1/</a></div>
</div></div></div>
</div></main></body></html>"""

    parsed = parse_ig_export(content, "saved_posts.html")

    assert parsed.handles == ["example.studio"]


CARD = '<div class="card"><h2>maker.one</h2>{link}</div>'
LINK = '<a href="https://www.instagram.com/p/C1/">https://www.instagram.com/p/C1/</a>'
LABELLED_LINK = f"<div><div>Gespeichert</div><div>{LINK}</div></div>"


@pytest.mark.parametrize(
    "wrapped",
    [
        "{card}",
        "<div>{card}</div>",
        "<div><div>{card}</div></div>",
        "<div><div><div><div><div>{card}</div></div></div></div></div>",
        "<ul><li>{card}</li></ul>",
        "<section><article>{card}</article></section>",
    ],
    ids=["bare", "one", "two", "five", "list-item", "article"],
)
@pytest.mark.parametrize(
    "link",
    [LINK, f"<div>{LINK}</div>", LABELLED_LINK],
    ids=["link", "link-in-div", "labelled"],
)
def test_single_card_owner_is_found_at_any_wrapper_depth(
    wrapped: str, link: str
) -> None:
    card = CARD.format(link=link)
    content = f"<html><body><main>{wrapped.format(card=card)}</main></body></html>"

    parsed = parse_ig_export(content, "saved_posts.html")

    assert parsed.handles == ["maker.one"]


def test_wrapped_cards_side_by_side_each_keep_their_owner() -> None:
    cards = "".join(
        f'<li><div class="card"><h2>maker.{n}</h2><div>'
        f'<a href="https://www.instagram.com/p/C{n}/">post</a></div></div></li>'
        for n in (1, 2)
    )
    content = f"<html><body><main><ul>{cards}</ul></main></body></html>"

    parsed = parse_ig_export(content, "saved_posts.html")

    assert parsed.handles == ["maker.1", "maker.2"]


def test_card_with_no_header_does_not_take_its_label_as_the_owner() -> None:
    content = (
        f"<html><body><main><div><div>{LABELLED_LINK}</div></div></main></body></html>"
    )

    parsed = parse_ig_export(content, "saved_posts.html")

    assert parsed.handles == []


def test_json_entry_with_a_caption_title_falls_back_to_its_profile_link() -> None:
    content = json.dumps(
        {
            "saved_saved_media": [
                {
                    "title": "Lovely oak chairs!",
                    "string_map_data": {
                        "Profile": {"href": "https://www.instagram.com/_u/oak.workshop"}
                    },
                }
            ]
        }
    )

    parsed = parse_ig_export(content, "saved_posts.json")

    assert parsed.handles == ["oak.workshop"]


async def test_transient_error_after_a_rejected_first_item_retries_the_job(
    rig: Rig, settings: Settings, web: respx.MockRouter
) -> None:
    content = json.dumps(
        {
            "saved_saved_media": [
                {"title": name, "string_map_data": {"Saved on": {"href": url}}}
                for name, url in [
                    ("rejected.by.api", "https://www.instagram.com/p/1/"),
                    ("good.one", "https://www.instagram.com/p/2/"),
                ]
            ]
        }
    )
    calls = 0

    def quick_add_handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls <= 2:
            return httpx.Response(
                422, json={"detail": [{"path": "$.items[0]", "message": "no"}]}
            )
        raise httpx.ConnectError("api restarting")

    web.post(f"{API}/quick-add").mock(side_effect=quick_add_handler)
    fail = web.post(f"{API}/jobs/17/fail").respond(200, json={})
    payload = {"filename": "saved_posts.json", "content": content}

    await _worker(rig, settings).handle(Job(17, "ig_export_import", payload, 1))

    assert _body(fail)["retryable"] is True


@pytest.mark.parametrize(
    "payload",
    [
        {"filename": "saved_posts.json", "content": "{not json"},
        {"filename": "saved_posts.json", "content": '{"wrong": []}'},
        {"filename": "saved_posts.html", "content": "plain text without html tags"},
        {"filename": "saved_posts.json", "content": "   "},
        {"filename": "saved_posts.json"},
    ],
)
async def test_unparseable_ig_export_fails_permanently(
    rig: Rig, settings: Settings, web: respx.MockRouter, payload: dict[str, object]
) -> None:
    fail = web.post(f"{API}/jobs/16/fail").respond(200, json={})

    await _worker(rig, settings).handle(Job(16, "ig_export_import", payload, 1))

    sent = _body(fail)
    assert sent["worker_id"] == WORKER
    assert sent["retryable"] is False
    assert str(sent["error"]).startswith("bad input:")
