import pytest
from fastapi.testclient import TestClient

from maker_map_api.quick_add import QuickAddError, normalise

MAKER = "example-oak-workshop"


def test_flag_creates_open_flag_and_queued_reverify_job(seeded: TestClient) -> None:
    response = seeded.post(
        f"/entities/{MAKER}/flags",
        json={"type": "wrong_link", "note": "IG is someone else"},
    )

    assert response.status_code == 201
    flag, job = response.json()["flag"], response.json()["job"]
    assert (flag["entity_id"], flag["type"], flag["status"], flag["note"]) == (
        MAKER,
        "wrong_link",
        "open",
        "IG is someone else",
    )
    assert (job["kind"], job["status"], job["attempts"]) == ("reverify", "queued", 0)
    assert job["payload"] == {
        "entity_id": MAKER,
        "flag_id": flag["id"],
        "flag_type": "wrong_link",
    }
    assert [
        j["id"] for j in seeded.get("/jobs", params={"kind": "reverify"}).json()
    ] == [job["id"]]


def test_missing_flag_or_entity_is_404(client: TestClient) -> None:
    flag_response = client.post("/entities/nope/flags", json={"type": "other"})
    patch_response = client.patch("/flags/999", json={"status": "resolved"})

    assert flag_response.status_code == 404
    assert patch_response.status_code == 404
    assert client.get("/jobs").json() == []


@pytest.mark.parametrize(
    ("method", "path", "kwargs"),
    [
        ("post", f"/entities/{MAKER}/flags", {"json": {"type": "spam"}}),
        ("post", f"/entities/{MAKER}/flags", {"json": {}}),
        (
            "post",
            f"/entities/{MAKER}/flags",
            {"json": {"type": "other", "note": "x" * 2001}},
        ),
        ("patch", "/flags/1", {"json": {"status": "fixed"}}),
        ("get", "/jobs", {"params": {"status": "stuck"}}),
    ],
)
def test_invalid_flag_or_queue_request_is_422(
    client: TestClient, method: str, path: str, kwargs: dict
) -> None:
    response = client.request(method, path, **kwargs)

    assert response.status_code == 422


def test_patch_flag_status_persists_and_shows_on_entity(seeded: TestClient) -> None:
    flag_id = seeded.post(
        f"/entities/{MAKER}/flags", json={"type": "wrong_scope"}
    ).json()["flag"]["id"]

    response = seeded.patch(f"/flags/{flag_id}", json={"status": "resolved"})

    assert response.status_code == 200
    assert response.json()["status"] == "resolved"
    assert [
        f["id"] for f in seeded.get("/flags", params={"status": "resolved"}).json()
    ] == [flag_id]
    assert flag_id not in [
        f["id"] for f in seeded.get("/flags", params={"status": "open"}).json()
    ]
    entity_flags = seeded.get(f"/entities/{MAKER}").json()["flags"]
    assert [(f["id"], f["type"], f["status"]) for f in entity_flags] == [
        (flag_id, "wrong_scope", "resolved")
    ]
    assert "note" not in entity_flags[0]


def test_dismissing_a_flag_cancels_its_queued_recheck(seeded: TestClient) -> None:
    flag_id = seeded.post(f"/entities/{MAKER}/flags", json={"type": "dead_url"}).json()[
        "flag"
    ]["id"]

    seeded.patch(f"/flags/{flag_id}", json={"status": "dismissed"})
    claimed = seeded.post("/jobs/claim", json={"worker_id": "w"})

    assert claimed.status_code == 204
    assert [j["status"] for j in seeded.get("/jobs").json()] == ["failed"]
    assert _flag_status(seeded, flag_id) == "dismissed"


def test_recheck_finishing_after_dismissal_leaves_flag_dismissed(
    seeded: TestClient,
) -> None:
    flag_id = seeded.post(f"/entities/{MAKER}/flags", json={"type": "dead_url"}).json()[
        "flag"
    ]["id"]
    job = seeded.post("/jobs/claim", json={"worker_id": "w"}).json()
    seeded.patch(f"/flags/{flag_id}", json={"status": "dismissed"})

    seeded.post(
        f"/jobs/{job['id']}/complete", json={"worker_id": "w", "result": {"notes": []}}
    )

    assert _flag_status(seeded, flag_id) == "dismissed"


def _running_recheck_then_dismissed(client: TestClient) -> int:
    flag_id = client.post(f"/entities/{MAKER}/flags", json={"type": "dead_url"}).json()[
        "flag"
    ]["id"]
    job_id = client.post("/jobs/claim", json={"worker_id": "w"}).json()["id"]
    client.patch(f"/flags/{flag_id}", json={"status": "dismissed"})
    return job_id


def test_recheck_finishing_after_dismissal_files_no_draft(seeded: TestClient) -> None:
    job_id = _running_recheck_then_dismissed(seeded)
    record = seeded.get(f"/entities/{MAKER}").json()

    response = seeded.post(
        f"/jobs/{job_id}/complete",
        json={"worker_id": "w", "result": {"draft": record}},
    )

    assert response.status_code == 200
    assert seeded.get("/drafts").json() == []


def test_recheck_failing_after_dismissal_is_not_retried(seeded: TestClient) -> None:
    job_id = _running_recheck_then_dismissed(seeded)

    seeded.post(
        f"/jobs/{job_id}/fail",
        json={"worker_id": "w", "error": "timeout", "retryable": True},
    )

    assert [j["status"] for j in seeded.get("/jobs").json()] == ["failed"]


def test_dismissing_a_flag_rejects_its_pending_recheck_draft(
    seeded: TestClient,
) -> None:
    flag_id = seeded.post(f"/entities/{MAKER}/flags", json={"type": "dead_url"}).json()[
        "flag"
    ]["id"]
    job_id = seeded.post("/jobs/claim", json={"worker_id": "w"}).json()["id"]
    record = seeded.get(f"/entities/{MAKER}").json()
    seeded.post(
        f"/jobs/{job_id}/complete",
        json={"worker_id": "w", "result": {"draft": record}},
    )

    seeded.patch(f"/flags/{flag_id}", json={"status": "dismissed"})

    assert [d["status"] for d in seeded.get("/drafts").json()] == ["rejected"]


def _flag_status(client: TestClient, flag_id: int) -> str:
    return next(f["status"] for f in client.get("/flags").json() if f["id"] == flag_id)


def test_list_flags_includes_entity_name(seeded: TestClient) -> None:
    flags = seeded.get("/flags", params={"status": "open"}).json()

    assert [(f["entity_id"], f["entity_name"], f["type"]) for f in flags] == [
        ("example-decant-store", "Example Decant Store", "wrong_scope")
    ]


@pytest.mark.parametrize(
    ("item", "expected"),
    [
        (
            "@veter.atelier",
            {"input_kind": "handle", "platform": None, "username": "veter.atelier"},
        ),
        (
            "veter.atelier",
            {"input_kind": "handle", "platform": None, "username": "veter.atelier"},
        ),
        (
            "linjewelrart",
            {"input_kind": "handle", "platform": None, "username": "linjewelrart"},
        ),
        (
            "https://www.instagram.com/veter.atelier/",
            {
                "input_kind": "social_url",
                "platform": "instagram",
                "username": "veter.atelier",
            },
        ),
        (
            "instagram.com/linjewelrart",
            {
                "input_kind": "social_url",
                "platform": "instagram",
                "username": "linjewelrart",
            },
        ),
        (
            "  Scentira.IN  ",
            {
                "input_kind": "website",
                "domain": "scentira.in",
                "url": "https://scentira.in",
            },
        ),
        (
            "https://shop.example.co.uk/about",
            {
                "input_kind": "website",
                "domain": "shop.example.co.uk",
                "url": "https://shop.example.co.uk/about",
            },
        ),
        (
            "https://www.etsy.com/shop/OakAndAsh?ref=profile",
            {"input_kind": "social_url", "platform": "etsy", "username": "OakAndAsh"},
        ),
        (
            "https://www.instagram.com/stories/veter.atelier/3141/",
            {
                "input_kind": "social_url",
                "platform": "instagram",
                "username": "veter.atelier",
            },
        ),
        (
            "https://www.youtube.com/@claystudio",
            {
                "input_kind": "social_url",
                "platform": "youtube",
                "username": "claystudio",
            },
        ),
        (
            "https://mobile.twitter.com/oakworkshop",
            {"input_kind": "social_url", "platform": "x", "username": "oakworkshop"},
        ),
        (
            "https://www.instagram.com/_u/oak.workshop",
            {
                "input_kind": "social_url",
                "platform": "instagram",
                "username": "oak.workshop",
            },
        ),
    ],
)
def test_normalise(item: str, expected: dict) -> None:
    result = normalise(item)

    assert {k: result[k] for k in expected} == expected
    assert result["raw"] == item.strip()


@pytest.mark.parametrize(
    "item",
    [
        "   ",
        "@",
        "hello world",
        "ftp://example.com",
        "https://",
        # A social platform's own home page names no seller.
        "https://instagram.com",
        "https://www.etsy.com/",
        "etsy.com",
        "https://www.instagram.com/not a name/",
        # Subdomains of a social site are still that site.
        "m.instagram.com",
        "https://mobile.twitter.com/",
    ],
)
def test_normalise_rejects_unusable_items(item: str) -> None:
    with pytest.raises(QuickAddError):
        normalise(item)


@pytest.mark.parametrize(
    "item",
    [
        "https://www.instagram.com/p/ABC123/",
        "https://instagram.com/reel/XYZ/",
        "https://www.etsy.com/listing/123456/oak-bowl",
        "https://www.youtube.com/watch?v=abc",
        "https://x.com/i/status/1",
        "https://www.instagram.com/stories/",
    ],
)
def test_links_to_posts_are_rejected_with_a_hint(item: str) -> None:
    with pytest.raises(QuickAddError, match="profile link or @handle"):
        normalise(item)


def test_quick_add_queues_one_job_per_item(client: TestClient) -> None:
    response = client.post(
        "/quick-add", json={"items": ["@veter.atelier", "scentira.in"]}
    )

    assert response.status_code == 201
    jobs = response.json()
    assert [(j["kind"], j["status"], j["payload"]["input_kind"]) for j in jobs] == [
        ("quick_add", "queued", "handle"),
        ("quick_add", "queued", "website"),
    ]
    assert (
        client.get("/jobs", params={"kind": "quick_add", "status": "queued"}).json()
        == jobs
    )


@pytest.mark.parametrize("items", [[], ["x"] * 101])
def test_quick_add_rejects_empty_or_oversized_batches(
    client: TestClient, items: list[str]
) -> None:
    response = client.post("/quick-add", json={"items": items})

    assert response.status_code == 422
    assert client.get("/jobs").json() == []


def test_quick_add_reports_index_of_bad_item_and_queues_nothing(
    client: TestClient,
) -> None:
    response = client.post("/quick-add", json={"items": ["ok", "hello world"]})

    assert response.status_code == 422
    assert response.json()["detail"][0]["path"] == "$.items[1]"
    assert client.get("/jobs").json() == []
