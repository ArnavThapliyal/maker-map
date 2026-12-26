"""The collector and re-verify loop, driven over HTTP the way the worker does it.

The draft fixture is a record the Stage 3 worker produced from worker/tests/fixtures/site
during a Docker Compose run, so these tests pin the API to real worker output.
"""

import json
from pathlib import Path

from fastapi.testclient import TestClient

from conftest import WORKER, claim

DRAFT = json.loads(
    (Path(__file__).parent / "fixtures" / "worker_draft.json").read_text(
        encoding="utf-8"
    )
)
ENTITY = DRAFT["id"]
EVIDENCE = [
    {
        "url": "http://clay-studio.test/",
        "method": "site_crawl",
        "retrieved_at": "2026-12-26T14:07:29Z",
    }
]
WORKER_KINDS = ["quick_add", "reverify"]


def worker_claim(client: TestClient) -> dict:
    response = claim(client, kinds=WORKER_KINDS)
    assert response.status_code == 200, response.text
    job = response.json()
    heartbeat = client.post(f"/jobs/{job['id']}/heartbeat", json={"worker_id": WORKER})
    assert heartbeat.status_code == 200, heartbeat.text
    return job


def complete(client: TestClient, job_id: int, result: dict) -> dict:
    response = client.post(
        f"/jobs/{job_id}/complete", json={"worker_id": WORKER, "result": result}
    )
    assert response.status_code == 200, response.text
    return response.json()


def flag_status(client: TestClient, flag_id: int) -> str:
    return next(f["status"] for f in client.get("/flags").json() if f["id"] == flag_id)


def ids(client: TestClient, **params: str) -> list[str]:
    response = client.get("/entities", params=params)
    assert response.status_code == 200, response.text
    return [e["id"] for e in response.json()]


def publish_worker_draft(client: TestClient) -> None:
    client.post("/quick-add", json={"items": ["http://clay-studio.test/"]})
    job = worker_claim(client)
    draft = complete(
        client,
        job["id"],
        {"resolved_kind": "website", "evidence": EVIDENCE, "notes": [], "draft": DRAFT},
    )["draft"]
    assert client.post(f"/drafts/{draft['id']}/approve").status_code == 200


def flag_and_claim(client: TestClient) -> tuple[int, dict]:
    flag_id = client.post(
        f"/entities/{ENTITY}/flags", json={"type": "wrong_scope"}
    ).json()["flag"]["id"]
    return flag_id, worker_claim(client)


def test_quick_add_worker_draft_is_published_only_after_approval(
    seeded: TestClient,
) -> None:
    queued = seeded.post(
        "/quick-add", json={"items": ["http://clay-studio.test/"]}
    ).json()
    job = worker_claim(seeded)

    done = complete(
        seeded,
        job["id"],
        {
            "resolved_kind": "website",
            "evidence": EVIDENCE,
            "notes": ["search unavailable"],
            "draft": DRAFT,
        },
    )

    assert job["id"] == queued[0]["id"]
    assert job["payload"]["input_kind"] == "website"
    assert done["job"]["status"] == "done"
    assert done["draft"]["status"] == "pending"
    assert done["draft"]["target_entity_id"] is None
    assert done["draft"]["link_confidence"] == 0.6
    assert seeded.get(f"/entities/{ENTITY}").status_code == 404
    assert ids(seeded, q="stoneware") == []

    approved = seeded.post(f"/drafts/{done['draft']['id']}/approve")

    assert approved.status_code == 200, approved.text
    assert approved.json()["website"] == "http://clay-studio.test/"
    assert ids(seeded, q="stoneware") == [ENTITY]
    assert ENTITY in ids(seeded, shipping_scope="international")
    assert ENTITY not in ids(seeded, shipping_scope="domestic")


def test_reverify_draft_with_new_scope_replaces_record_and_resolves_flag(
    client: TestClient,
) -> None:
    publish_worker_draft(client)
    flag_id, job = flag_and_claim(client)
    assert job["kind"] == "reverify"
    assert job["payload"]["flag_id"] == flag_id
    assert flag_status(client, flag_id) == "rechecking"
    changed = {**DRAFT, "shipping_scope": "domestic_only", "ships_to": ["IN"]}

    draft = complete(
        client, job["id"], {"evidence": EVIDENCE, "notes": [], "draft": changed}
    )["draft"]
    detail = client.get(f"/drafts/{draft['id']}").json()
    approved = client.post(f"/drafts/{draft['id']}/approve")

    assert detail["current"]["shipping_scope"] == "international"
    assert detail["draft"]["record"]["shipping_scope"] == "domestic_only"
    assert approved.status_code == 200, approved.text
    assert flag_status(client, flag_id) == "resolved"
    entity = client.get(f"/entities/{ENTITY}").json()
    assert entity["shipping_scope"] == "domestic_only"
    assert [(f["type"], f["status"]) for f in entity["flags"]] == [
        ("wrong_scope", "resolved")
    ]
    assert ENTITY in ids(client, shipping_scope="domestic")
    assert ENTITY not in ids(client, shipping_scope="international")


def test_rejecting_reverify_draft_reopens_flag_and_keeps_record(
    client: TestClient,
) -> None:
    publish_worker_draft(client)
    flag_id, job = flag_and_claim(client)
    changed = {**DRAFT, "shipping_scope": "domestic_only", "ships_to": ["IN"]}
    draft = complete(
        client, job["id"], {"evidence": EVIDENCE, "notes": [], "draft": changed}
    )["draft"]

    rejected = client.post(
        f"/drafts/{draft['id']}/reject", json={"note": "still ships worldwide"}
    )

    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["status"] == "rejected"
    assert flag_status(client, flag_id) == "open"
    assert client.get(f"/entities/{ENTITY}").json()["shipping_scope"] == "international"
    assert client.get("/drafts", params={"status": "pending"}).json() == []


def test_reverify_that_finds_nothing_new_reopens_flag_without_a_draft(
    client: TestClient,
) -> None:
    publish_worker_draft(client)
    flag_id, job = flag_and_claim(client)

    done = complete(
        client,
        job["id"],
        {
            "evidence": EVIDENCE,
            "notes": ["re-check found nothing new; record left unchanged"],
        },
    )

    assert done["draft"] is None
    assert done["job"]["status"] == "done"
    assert done["job"]["result"]["notes"] == [
        "re-check found nothing new; record left unchanged"
    ]
    assert flag_status(client, flag_id) == "open"
    assert client.get(f"/entities/{ENTITY}").json()["shipping_scope"] == "international"
