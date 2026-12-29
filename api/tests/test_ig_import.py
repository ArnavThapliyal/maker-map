import json
import sqlite3
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from conftest import claim


def test_instagram_saved_import_queues_and_redacts_in_list(
    client: TestClient,
) -> None:
    content = '{"saved_saved_media": [{"title": "oak.studio"}]}'
    response = client.post(
        "/imports/instagram-saved",
        json={"filename": "saved_posts.json", "content": content},
    )

    assert response.status_code == 201
    job = response.json()
    assert job["kind"] == "ig_export_import"
    assert job["status"] == "queued"
    assert job["payload"] == {
        "filename": "saved_posts.json",
        "size": len(content.encode("utf-8")),
    }

    listed = client.get("/jobs", params={"kind": "ig_export_import"}).json()
    assert len(listed) == 1
    assert listed[0]["payload"] == {
        "filename": "saved_posts.json",
        "size": len(content.encode("utf-8")),
    }
    assert "content" not in listed[0]["payload"]

    claimed = claim(client, kinds=["ig_export_import"])
    assert claimed.status_code == 200
    assert claimed.json()["payload"] == {
        "filename": "saved_posts.json",
        "content": content,
    }


def test_finished_import_no_longer_stores_the_upload(
    client: TestClient, db_path
) -> None:
    content = '{"saved_saved_media": [{"title": "oak.studio"}]}'
    client.post(
        "/imports/instagram-saved",
        json={"filename": "saved_posts.json", "content": content},
    )
    job = claim(client, kinds=["ig_export_import"]).json()

    client.post(
        f"/jobs/{job['id']}/complete",
        json={"worker_id": "worker-a", "result": {"notes": []}},
    )

    conn = sqlite3.connect(db_path)
    stored = json.loads(conn.execute("SELECT payload FROM jobs").fetchone()[0])
    conn.close()
    assert stored == {"filename": "saved_posts.json", "size": len(content)}
    assert client.get("/jobs").json()[0]["payload"] == stored


def test_oversized_upload_is_refused_from_its_header(client: TestClient) -> None:
    response = client.post(
        "/imports/instagram-saved",
        content=b"{}",
        headers={
            "Content-Type": "application/json",
            "Content-Length": str(25 * 1024 * 1024),
        },
    )

    assert response.status_code == 413


def test_oversized_chunked_upload_without_a_length_is_refused(
    client: TestClient,
) -> None:
    chunk = b" " * (1024 * 1024)

    def body() -> Iterator[bytes]:
        yield b'{"filename": "saved_posts.json", "content": "'
        for _ in range(21):
            yield chunk
        yield b'"}'

    response = client.post(
        "/imports/instagram-saved",
        content=body(),
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 413
    assert response.json()["detail"][0]["message"] == "upload is too large"


DASHBOARD = "http://localhost:5173"


def chunked_body(megabytes: int) -> Iterator[bytes]:
    yield b'{"filename": "saved_posts.json", "content": "'
    for _ in range(megabytes):
        yield b" " * (1024 * 1024)
    yield b'"}'


@pytest.mark.parametrize("declared", [True, False], ids=["from-header", "chunked"])
def test_refused_upload_can_be_read_by_the_dashboard(
    client: TestClient, declared: bool
) -> None:
    # Without the CORS header the browser hides the 413 behind a network error.
    headers = {"Content-Type": "application/json", "Origin": DASHBOARD}
    if declared:
        headers["Content-Length"] = str(25 * 1024 * 1024)
        content: bytes | Iterator[bytes] = b"{}"
    else:
        content = chunked_body(21)

    response = client.post("/imports/instagram-saved", content=content, headers=headers)

    assert response.status_code == 413
    assert response.headers["access-control-allow-origin"] == DASHBOARD


def test_upload_preflight_and_other_errors_keep_their_cors_headers(
    client: TestClient,
) -> None:
    preflight = client.options(
        "/imports/instagram-saved",
        headers={
            "Origin": DASHBOARD,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Content-Type",
        },
    )
    invalid = client.post(
        "/imports/instagram-saved",
        json={"filename": "saved_posts.json"},
        headers={"Origin": DASHBOARD},
    )

    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == DASHBOARD
    assert invalid.status_code == 422
    assert invalid.headers["access-control-allow-origin"] == DASHBOARD


def test_instagram_saved_accepts_html_and_counts_utf8_bytes(
    client: TestClient,
) -> None:
    content = '<a href="https://instagram.com/umeå.maker">umeå</a>'
    response = client.post(
        "/imports/instagram-saved",
        json={"filename": "saved.HTML", "content": content},
    )

    assert response.status_code == 201
    listed = client.get("/jobs").json()
    assert listed[0]["payload"]["size"] == len(content.encode("utf-8"))


@pytest.mark.parametrize(
    "payload",
    [
        {"filename": "saved_posts.txt", "content": "{}"},
        {"filename": ".json", "content": "{}"},
        {"filename": "", "content": "{}"},
        {"filename": "saved_posts.json", "content": ""},
        {"filename": "saved_posts.json", "content": "a" * (5 * 1024 * 1024 + 1)},
    ],
)
def test_instagram_saved_422_cases(client: TestClient, payload: dict) -> None:
    response = client.post("/imports/instagram-saved", json=payload)

    assert response.status_code == 422
    assert client.get("/jobs").json() == []
