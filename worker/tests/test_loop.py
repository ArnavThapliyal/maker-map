import asyncio
import json

import httpx
import pytest
import respx
from conftest import (
    API,
    SCHEMA,
    WORKER,
    Rig,
    no_existing_entities,
    search_results,
    serve_clay_studio,
)

from maker_map_worker.api_client import Job, JobResult
from maker_map_worker.config import Settings
from maker_map_worker.fetch import RobotsDisallowed
from maker_map_worker.loop import Worker
from maker_map_worker.resolve import BadInput

QUICK_ADD_JOB = {
    "id": 7,
    "kind": "quick_add",
    "payload": {
        "input_kind": "website",
        "raw": "example.com",
        "domain": "example.com",
        "url": "https://example.com/",
    },
    "status": "running",
    "attempts": 1,
}


def make_worker(rig: Rig, settings: Settings, process=None) -> Worker:
    return Worker(
        rig.api,
        process or rig.collector.run,
        settings.heartbeat_seconds,
        settings.idle_min_seconds,
        settings.idle_max_seconds,
    )


def body(route: respx.Route, index: int = -1) -> dict[str, object]:
    return json.loads(route.calls[index].request.content)


async def test_claim_204_means_idle(
    rig: Rig, settings: Settings, web: respx.MockRouter
) -> None:
    claim = web.post(f"{API}/jobs/claim").respond(204)

    handled = await make_worker(rig, settings).run_once()

    assert handled is False
    assert body(claim) == {
        "worker_id": WORKER,
        "kinds": ["quick_add", "reverify", "ig_export_import"],
    }


async def test_idle_loop_backs_off_and_stops_on_request(
    rig: Rig, settings: Settings, web: respx.MockRouter
) -> None:
    worker = make_worker(rig, settings)
    claims = 0

    def claim(request: httpx.Request) -> httpx.Response:
        nonlocal claims
        claims += 1
        if claims == 4:
            worker.stop()
        return httpx.Response(204)

    web.post(f"{API}/jobs/claim").mock(side_effect=claim)

    await asyncio.wait_for(worker.run_forever(), timeout=2)

    assert claims == 4


async def test_claimed_job_completes_with_valid_draft(
    rig: Rig, settings: Settings, web: respx.MockRouter
) -> None:
    web.post(f"{API}/jobs/claim").respond(200, json=QUICK_ADD_JOB)
    web.post(f"{API}/jobs/7/heartbeat").respond(200, json={})
    complete = web.post(f"{API}/jobs/7/complete").respond(
        200, json={"job": {}, "draft": {"id": 1}}
    )
    serve_clay_studio(web)
    search_results(web, [])
    no_existing_entities(web)

    handled = await make_worker(rig, settings).run_once()

    sent = body(complete)
    assert handled is True
    assert sent["worker_id"] == WORKER
    assert sent["result"]["resolved_kind"] == "website"
    assert SCHEMA.errors(sent["result"]["draft"]) == []
    assert sent["result"]["evidence"][0] == {
        "url": "https://example.com/",
        "method": "site_crawl",
        "retrieved_at": sent["result"]["evidence"][0]["retrieved_at"],
    }


async def test_heartbeat_409_cancels_work_and_reports_nothing(
    rig: Rig, settings: Settings, web: respx.MockRouter
) -> None:
    web.post(f"{API}/jobs/7/heartbeat").respond(409, json={"detail": "not owned"})
    complete = web.post(f"{API}/jobs/7/complete").respond(200, json={})
    fail = web.post(f"{API}/jobs/7/fail").respond(200, json={})
    cancelled = asyncio.Event()

    async def slow(job: Job) -> JobResult:
        try:
            await asyncio.sleep(5)
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return {"evidence": [], "notes": []}

    await asyncio.wait_for(
        make_worker(rig, settings, slow).handle(Job(7, "quick_add", {}, 1)), timeout=2
    )

    assert cancelled.is_set()
    assert complete.called is False
    assert fail.called is False


async def test_heartbeats_renew_the_lease_while_working(
    rig: Rig, settings: Settings, web: respx.MockRouter
) -> None:
    beat = web.post(f"{API}/jobs/7/heartbeat").respond(200, json={})
    web.post(f"{API}/jobs/7/complete").respond(200, json={"job": {}, "draft": None})

    async def slow(job: Job) -> JobResult:
        await asyncio.sleep(0.05)
        return {"evidence": [], "notes": []}

    await make_worker(rig, settings, slow).handle(Job(7, "quick_add", {}, 1))

    assert beat.call_count >= 2
    assert body(beat) == {"worker_id": WORKER}


@pytest.mark.parametrize(
    ("error", "retryable", "message"),
    [
        (httpx.ConnectError("refused"), True, "ConnectError: refused"),
        (
            BadInput("payload is missing 'username'"),
            False,
            "bad input: payload is missing 'username'",
        ),
        (
            RobotsDisallowed("https://example.com/"),
            False,
            "https://example.com/: disallowed by robots.txt",
        ),
        (KeyError("boom"), False, "KeyError: 'boom'"),
    ],
)
async def test_failures_are_reported_as_retryable_or_not(
    rig: Rig,
    settings: Settings,
    web: respx.MockRouter,
    error: Exception,
    retryable: bool,
    message: str,
) -> None:
    fail = web.post(f"{API}/jobs/7/fail").respond(200, json={})

    async def broken(job: Job) -> JobResult:
        raise error

    await make_worker(rig, settings, broken).handle(Job(7, "quick_add", {}, 1))

    assert body(fail) == {"worker_id": WORKER, "error": message, "retryable": retryable}


async def test_draft_rejected_by_api_fails_the_job_permanently(
    rig: Rig, settings: Settings, web: respx.MockRouter
) -> None:
    detail = [{"path": "$.result.draft.name", "message": "'' is too short"}]
    web.post(f"{API}/jobs/7/complete").respond(422, json={"detail": detail})
    fail = web.post(f"{API}/jobs/7/fail").respond(200, json={})

    async def done(job: Job) -> JobResult:
        return {"evidence": [], "notes": [], "draft": {"id": "x"}}

    await make_worker(rig, settings, done).handle(Job(7, "quick_add", {}, 1))

    assert body(fail)["retryable"] is False
    assert "$.result.draft.name" in str(body(fail)["error"])


async def test_complete_409_is_treated_as_lost_job(
    rig: Rig, settings: Settings, web: respx.MockRouter
) -> None:
    web.post(f"{API}/jobs/7/complete").respond(409, json={"detail": "not owned"})
    fail = web.post(f"{API}/jobs/7/fail").respond(200, json={})

    async def done(job: Job) -> JobResult:
        return {"evidence": [], "notes": []}

    await make_worker(rig, settings, done).handle(Job(7, "quick_add", {}, 1))

    assert fail.called is False


async def test_unsupported_job_kind_fails_permanently(
    rig: Rig, settings: Settings, web: respx.MockRouter
) -> None:
    fail = web.post(f"{API}/jobs/9/fail").respond(200, json={})

    await make_worker(rig, settings).handle(Job(9, "link_check", {}, 1))

    assert body(fail) == {
        "worker_id": WORKER,
        "error": "bad input: unsupported job kind 'link_check'",
        "retryable": False,
    }


async def test_api_server_errors_do_not_stop_the_loop(
    rig: Rig, settings: Settings, web: respx.MockRouter
) -> None:
    worker = make_worker(rig, settings)
    claims = 0

    def claim(request: httpx.Request) -> httpx.Response:
        nonlocal claims
        claims += 1
        if claims == 3:
            worker.stop()
            return httpx.Response(204)
        return httpx.Response(503)

    web.post(f"{API}/jobs/claim").mock(side_effect=claim)

    await asyncio.wait_for(worker.run_forever(), timeout=2)

    assert claims == 3


async def test_failed_result_report_is_logged_not_raised(
    rig: Rig, settings: Settings, web: respx.MockRouter
) -> None:
    complete = web.post(f"{API}/jobs/7/complete").respond(500)

    async def done(job: Job) -> JobResult:
        return {"evidence": [], "notes": []}

    await make_worker(rig, settings, done).handle(Job(7, "quick_add", {}, 1))

    assert complete.call_count == 1
