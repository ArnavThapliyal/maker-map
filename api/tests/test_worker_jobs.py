from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from maker_map_api import db, repository
from conftest import WORKER, claim, new_maker, queue_one

MAKER = "example-oak-workshop"


def test_cors_preflight_allows_vite_dev_server(client: TestClient) -> None:
    response = client.options(
        "/entities",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_cors_ignores_unknown_origin(client: TestClient) -> None:
    response = client.get("/health", headers={"Origin": "http://evil.example"})

    assert response.status_code == 200
    assert "access-control-allow-origin" not in response.headers


def test_claim_on_empty_queue_is_204(client: TestClient) -> None:
    response = claim(client)

    assert response.status_code == 204
    assert response.content == b""


def test_claim_marks_job_running_for_that_worker(client: TestClient) -> None:
    job_id = queue_one(client)

    job = claim(client).json()

    assert (job["id"], job["status"], job["attempts"], job["claimed_by"]) == (
        job_id,
        "running",
        1,
        WORKER,
    )
    assert job["lease_expires_at"] is not None


def test_a_job_is_claimed_only_once(client: TestClient) -> None:
    queue_one(client)

    first = claim(client, "worker-a")
    second = claim(client, "worker-b")

    assert first.status_code == 200
    assert second.status_code == 204


def test_claim_takes_oldest_job_of_requested_kind(seeded: TestClient) -> None:
    queue_one(seeded)
    reverify_id = seeded.post(
        f"/entities/{MAKER}/flags", json={"type": "dead_url"}
    ).json()["job"]["id"]

    job = claim(seeded, kinds=["reverify"]).json()

    assert job["id"] == reverify_id


def test_claiming_reverify_moves_flag_to_rechecking(seeded: TestClient) -> None:
    flag_id = seeded.post(f"/entities/{MAKER}/flags", json={"type": "dead_url"}).json()[
        "flag"
    ]["id"]

    claim(seeded)

    assert [f["status"] for f in seeded.get("/flags").json() if f["id"] == flag_id] == [
        "rechecking"
    ]


def test_expired_lease_is_reclaimed_by_another_worker(
    client: TestClient, db_path: Path
) -> None:
    job_id = queue_one(client)
    conn = db.connect(db_path)
    try:
        repository.claim_job(conn, "worker-a", None, now=lambda: "2026-01-01T00:00:00Z")

        job = repository.claim_job(
            conn, "worker-b", None, now=lambda: "2026-01-01T00:10:01Z"
        )
    finally:
        conn.close()

    assert job is not None
    assert (job["id"], job["claimed_by"], job["attempts"]) == (job_id, "worker-b", 2)
    assert job["lease_expires_at"] == "2026-01-01T00:20:01Z"


def test_lease_still_valid_is_not_reclaimed(client: TestClient, db_path: Path) -> None:
    queue_one(client)
    conn = db.connect(db_path)
    try:
        repository.claim_job(conn, "worker-a", None, now=lambda: "2026-01-01T00:00:00Z")

        job = repository.claim_job(
            conn, "worker-b", None, now=lambda: "2026-01-01T00:09:59Z"
        )
    finally:
        conn.close()

    assert job is None


def test_expired_lease_on_final_attempt_fails_job_and_reopens_flag(
    seeded: TestClient, db_path: Path
) -> None:
    created = seeded.post(f"/entities/{MAKER}/flags", json={"type": "dead_url"}).json()
    conn = db.connect(db_path)
    try:
        for minute in ("00", "11", "22"):
            repository.claim_job(
                conn, "worker-a", None, now=lambda m=minute: f"2026-01-01T00:{m}:00Z"
            )

        job = repository.claim_job(
            conn, "worker-a", None, now=lambda: "2026-01-01T00:33:00Z"
        )
    finally:
        conn.close()

    assert job is None
    failed = seeded.get("/jobs", params={"status": "failed"}).json()
    assert [(j["id"], j["attempts"], j["error"]) for j in failed] == [
        (created["job"]["id"], 3, "lease expired on final attempt")
    ]
    flags = {f["id"]: f["status"] for f in seeded.get("/flags").json()}
    assert flags[created["flag"]["id"]] == "open"


def test_heartbeat_extends_lease(client: TestClient, db_path: Path) -> None:
    job_id = queue_one(client)
    conn = db.connect(db_path)
    try:
        repository.claim_job(conn, WORKER, None, now=lambda: "2026-01-01T00:00:00Z")

        job = repository.heartbeat_job(
            conn, job_id, WORKER, now=lambda: "2026-01-01T00:05:00Z"
        )
    finally:
        conn.close()

    assert job["lease_expires_at"] == "2026-01-01T00:15:00Z"


@pytest.mark.parametrize("action", ["heartbeat", "complete", "fail"])
def test_another_worker_cannot_touch_a_claimed_job(
    client: TestClient, action: str
) -> None:
    job_id = queue_one(client)
    claim(client, "worker-a")
    bodies = {
        "heartbeat": {"worker_id": "worker-b"},
        "complete": {"worker_id": "worker-b", "result": {}},
        "fail": {"worker_id": "worker-b", "error": "x", "retryable": True},
    }

    response = client.post(f"/jobs/{job_id}/{action}", json=bodies[action])

    assert response.status_code == 409


def test_unclaimed_job_cannot_be_completed(client: TestClient) -> None:
    job_id = queue_one(client)

    response = client.post(
        f"/jobs/{job_id}/complete", json={"worker_id": WORKER, "result": {}}
    )

    assert response.status_code == 409


def test_missing_job_is_404(client: TestClient) -> None:
    response = client.post("/jobs/999/heartbeat", json={"worker_id": WORKER})

    assert response.status_code == 404


def test_blank_worker_id_is_422(client: TestClient) -> None:
    assert claim(client, "").status_code == 422


def test_retryable_failure_requeues_the_job(client: TestClient) -> None:
    job_id = queue_one(client)
    claim(client)

    job = client.post(
        f"/jobs/{job_id}/fail",
        json={"worker_id": WORKER, "error": "timeout", "retryable": True},
    ).json()

    assert (job["status"], job["error"], job["claimed_by"]) == (
        "queued",
        "timeout",
        None,
    )
    assert claim(client).json()["attempts"] == 2


def test_third_failure_leaves_job_failed(client: TestClient) -> None:
    job_id = queue_one(client)
    responses = []
    for _ in range(3):
        claim(client)
        response = client.post(
            f"/jobs/{job_id}/fail",
            json={"worker_id": WORKER, "error": "timeout", "retryable": True},
        )
        responses.append(response.json())

    job = responses[-1]
    assert (job["status"], job["attempts"]) == ("failed", 3)
    assert claim(client).status_code == 204


def test_non_retryable_failure_reopens_reverify_flag(seeded: TestClient) -> None:
    created = seeded.post(f"/entities/{MAKER}/flags", json={"type": "dead_url"}).json()
    claim(seeded)

    job = seeded.post(
        f"/jobs/{created['job']['id']}/fail",
        json={"worker_id": WORKER, "error": "site gone", "retryable": False},
    ).json()

    assert job["status"] == "failed"
    flags = {f["id"]: f["status"] for f in seeded.get("/flags").json()}
    assert flags[created["flag"]["id"]] == "open"


def test_complete_without_draft_stores_result(client: TestClient) -> None:
    job_id = queue_one(client)
    claim(client)
    result = {
        "resolved_kind": "unresolved",
        "evidence": [],
        "notes": ["nothing links to this handle"],
    }

    body = client.post(
        f"/jobs/{job_id}/complete", json={"worker_id": WORKER, "result": result}
    ).json()

    assert body["draft"] is None
    assert body["job"]["status"] == "done"
    assert body["job"]["result"] == {**result, "draft": None}
    assert client.get("/drafts").json() == []


def test_complete_with_draft_creates_pending_draft(client: TestClient) -> None:
    job_id = queue_one(client)
    claim(client)
    draft = new_maker()

    body = client.post(
        f"/jobs/{job_id}/complete",
        json={
            "worker_id": WORKER,
            "result": {"resolved_kind": "handle", "draft": draft},
        },
    ).json()

    created = body["draft"]
    assert (created["job_id"], created["status"], created["target_entity_id"]) == (
        job_id,
        "pending",
        None,
    )
    assert created["record"] == draft
    assert created["link_confidence"] == draft["link_confidence"]


def test_complete_with_invalid_draft_is_422_and_keeps_job_running(
    client: TestClient,
) -> None:
    job_id = queue_one(client)
    claim(client)
    draft = new_maker()
    draft["shipping_scope"] = "worldwide"

    response = client.post(
        f"/jobs/{job_id}/complete",
        json={"worker_id": WORKER, "result": {"draft": draft}},
    )

    assert response.status_code == 422
    assert [i["path"] for i in response.json()["detail"]] == [
        "$.result.draft.shipping_scope"
    ]
    assert client.get("/jobs").json()[0]["status"] == "running"


def test_complete_with_unknown_resolved_kind_is_422(client: TestClient) -> None:
    job_id = queue_one(client)
    claim(client)

    response = client.post(
        f"/jobs/{job_id}/complete",
        json={"worker_id": WORKER, "result": {"resolved_kind": "guess"}},
    )

    assert response.status_code == 422


def test_existing_stage_1_database_gains_job_columns(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    conn = db.connect(path)
    conn.execute(
        "CREATE TABLE jobs (id INTEGER PRIMARY KEY, kind TEXT NOT NULL, payload TEXT NOT NULL, "
        "status TEXT NOT NULL DEFAULT 'queued', attempts INTEGER NOT NULL DEFAULT 0, error TEXT, "
        "created_at TEXT NOT NULL, updated_at TEXT NOT NULL)"
    )
    conn.close()

    db.migrate(path)
    db.migrate(path)

    conn = db.connect(path)
    try:
        columns = {r["name"] for r in conn.execute("PRAGMA table_info(jobs)")}
    finally:
        conn.close()
    assert {"claimed_by", "lease_expires_at", "result"} <= columns
