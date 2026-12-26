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


def test_flag_shows_on_the_entity_record(seeded: TestClient) -> None:
    seeded.post(f"/entities/{MAKER}/flags", json={"type": "dead_url"})

    flags = seeded.get(f"/entities/{MAKER}").json()["flags"]

    assert [(f["type"], f["status"]) for f in flags] == [("dead_url", "open")]
    assert "note" not in flags[0]


def test_flag_on_missing_entity_is_404(client: TestClient) -> None:
    response = client.post("/entities/nope/flags", json={"type": "other"})

    assert response.status_code == 404
    assert client.get("/jobs").json() == []


@pytest.mark.parametrize(
    "body", [{"type": "spam"}, {}, {"type": "other", "note": "x" * 2001}]
)
def test_invalid_flag_body_is_422(seeded: TestClient, body: dict) -> None:
    assert seeded.post(f"/entities/{MAKER}/flags", json=body).status_code == 422


def test_patch_flag_status_persists(seeded: TestClient) -> None:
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
    assert seeded.get(f"/entities/{MAKER}").json()["flags"][0]["status"] == "resolved"


def test_list_flags_includes_entity_name(seeded: TestClient) -> None:
    flags = seeded.get("/flags", params={"status": "open"}).json()

    assert [(f["entity_id"], f["entity_name"], f["type"]) for f in flags] == [
        ("example-decant-store", "Example Decant Store", "wrong_scope")
    ]


def test_patch_with_invalid_status_is_422(seeded: TestClient) -> None:
    assert seeded.patch("/flags/1", json={"status": "fixed"}).status_code == 422


def test_patch_missing_flag_is_404(seeded: TestClient) -> None:
    assert seeded.patch("/flags/999", json={"status": "resolved"}).status_code == 404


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
            "scentira.in",
            {
                "input_kind": "website",
                "domain": "scentira.in",
                "url": "https://scentira.in",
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
            {"input_kind": "social_url", "platform": "youtube", "username": "claystudio"},
        ),
        (
            "https://instagram.com",
            {
                "input_kind": "website",
                "domain": "instagram.com",
                "url": "https://instagram.com",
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
    ["", "   ", "@", "hello world", "@bad handle", "ftp://example.com", "https://"],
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


@pytest.mark.parametrize("items", [[], [""], ["ok", "   "], ["x"] * 101])
def test_quick_add_rejects_bad_batches_without_queueing(
    client: TestClient, items: list[str]
) -> None:
    response = client.post("/quick-add", json={"items": items})

    assert response.status_code == 422
    assert client.get("/jobs").json() == []


def test_quick_add_reports_index_of_bad_item(client: TestClient) -> None:
    response = client.post("/quick-add", json={"items": ["ok", "hello world"]})

    assert response.json()["detail"][0]["path"] == "$.items[1]"


def test_jobs_filter_by_unknown_status_is_422(client: TestClient) -> None:
    assert client.get("/jobs", params={"status": "stuck"}).status_code == 422
