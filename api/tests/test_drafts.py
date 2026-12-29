from fastapi.testclient import TestClient

from conftest import WORKER, claim, load_example, new_maker, queue_one

MAKER = "example-oak-workshop"


def submit(client: TestClient, draft: dict) -> dict:
    """Claim the next job and complete it with this draft; returns the stored draft."""
    job = claim(client).json()
    response = client.post(
        f"/jobs/{job['id']}/complete",
        json={"worker_id": WORKER, "result": {"draft": draft}},
    )
    assert response.status_code == 200, response.text
    return response.json()["draft"]


def flag_and_submit(client: TestClient, draft: dict) -> tuple[int, dict]:
    flag_id = client.post(
        f"/entities/{MAKER}/flags", json={"type": "wrong_link"}
    ).json()["flag"]["id"]
    return flag_id, submit(client, draft)


def flag_status(client: TestClient, flag_id: int) -> str:
    return next(f["status"] for f in client.get("/flags").json() if f["id"] == flag_id)


def test_new_draft_is_published_only_when_approved(client: TestClient) -> None:
    queue_one(client)
    draft = submit(client, new_maker())
    search_before = client.get("/entities", params={"q": "New Maker"}).json()
    fetch_before = client.get("/entities/example-new-maker")

    response = client.post(f"/drafts/{draft['id']}/approve")

    assert search_before == []
    assert fetch_before.status_code == 404
    assert response.status_code == 200
    assert response.json()["id"] == "example-new-maker"
    assert client.get("/entities/example-new-maker").json()["name"] == "New Maker"
    assert client.get(f"/drafts/{draft['id']}").json()["draft"]["status"] == "approved"


def test_reverify_draft_targets_flagged_entity_and_shows_current(
    seeded: TestClient,
) -> None:
    draft_record = load_example("maker")
    draft_record["bio"] = "Rechecked bio."
    draft_record.pop("flags", None)
    _, draft = flag_and_submit(seeded, draft_record)

    detail = seeded.get(f"/drafts/{draft['id']}").json()

    assert detail["draft"]["target_entity_id"] == MAKER
    assert detail["current"]["id"] == MAKER
    assert detail["current"]["bio"] != "Rechecked bio."


def test_approving_reverify_draft_replaces_entity_and_keeps_resolved_flag(
    seeded: TestClient,
) -> None:
    draft_record = load_example("maker")
    draft_record["bio"] = "Rechecked bio."
    # An empty flags list in the draft must not wipe the entity's own flags.
    draft_record["flags"] = []
    flag_id, draft = flag_and_submit(seeded, draft_record)

    seeded.post(f"/drafts/{draft['id']}/approve")

    entity = seeded.get(f"/entities/{MAKER}").json()
    assert entity["bio"] == "Rechecked bio."
    assert [(f["id"], f["status"]) for f in entity["flags"]] == [(flag_id, "resolved")]
    assert flag_status(seeded, flag_id) == "resolved"


def test_quick_add_draft_matching_existing_handle_targets_that_entity(
    seeded: TestClient,
) -> None:
    existing = load_example("maker")["handles"][0]
    record = new_maker()
    record["handles"] = [existing]
    queue_one(seeded)

    draft = submit(seeded, record)
    seeded.post(f"/drafts/{draft['id']}/approve")

    assert draft["target_entity_id"] == MAKER
    assert seeded.get(f"/entities/{MAKER}").json()["name"] == "New Maker"
    assert seeded.get("/entities/example-new-maker").status_code == 404


def test_quick_add_draft_matching_existing_website_targets_that_entity(
    seeded: TestClient,
) -> None:
    record = new_maker()
    record["website"] = load_example("maker")["website"].replace(
        "https://", "http://www."
    )
    queue_one(seeded)

    draft = submit(seeded, record)

    assert draft["target_entity_id"] == MAKER


def test_quick_add_draft_reusing_an_existing_id_targets_that_entity(
    seeded: TestClient,
) -> None:
    record = new_maker()
    record["id"] = MAKER
    queue_one(seeded)

    draft = submit(seeded, record)

    assert draft["target_entity_id"] == MAKER


def test_approving_new_draft_whose_id_was_taken_after_submission_is_409(
    client: TestClient,
) -> None:
    queue_one(client)
    draft = submit(client, new_maker())
    published = new_maker() | {"name": "Published Meanwhile"}
    client.post("/entities", json=published)

    response = client.post(f"/drafts/{draft['id']}/approve")

    assert draft["target_entity_id"] is None
    assert response.status_code == 409
    assert client.get(f"/drafts/{draft['id']}").json()["draft"]["status"] == "pending"
    assert client.get("/entities/example-new-maker").json()["name"] == (
        "Published Meanwhile"
    )


def test_rejecting_draft_reopens_flag_and_leaves_entity(seeded: TestClient) -> None:
    before = seeded.get(f"/entities/{MAKER}").json()
    draft_record = load_example("maker")
    draft_record["bio"] = "Wrong."
    flag_id, draft = flag_and_submit(seeded, draft_record)

    response = seeded.post(f"/drafts/{draft['id']}/reject", json={"note": "not them"})

    assert (response.json()["status"], response.json()["review_note"]) == (
        "rejected",
        "not them",
    )
    assert flag_status(seeded, flag_id) == "open"
    after = seeded.get(f"/entities/{MAKER}").json()
    assert after["bio"] == before["bio"]


def test_handle_conflict_on_approve_is_409_and_draft_stays_pending(
    seeded: TestClient,
) -> None:
    queue_one(seeded)
    draft = submit(seeded, new_maker())
    taken = seeded.get(f"/entities/{MAKER}").json()
    taken["handles"] = [{"platform": "instagram", "username": "new.maker"}]
    seeded.put(f"/entities/{MAKER}", json=taken)

    response = seeded.post(f"/drafts/{draft['id']}/approve")

    assert response.status_code == 409
    assert seeded.get(f"/drafts/{draft['id']}").json()["draft"]["status"] == "pending"
    assert seeded.get("/entities/example-new-maker").status_code == 404


def test_approving_after_target_deleted_is_409(seeded: TestClient) -> None:
    _, draft = flag_and_submit(seeded, load_example("maker"))
    seeded.delete(f"/entities/{MAKER}")

    response = seeded.post(f"/drafts/{draft['id']}/approve")

    assert response.status_code == 409
    assert seeded.get(f"/drafts/{draft['id']}").json()["current"] is None


def test_draft_can_only_be_reviewed_once(client: TestClient) -> None:
    queue_one(client)
    draft = submit(client, new_maker())
    client.post(f"/drafts/{draft['id']}/approve")

    assert client.post(f"/drafts/{draft['id']}/approve").status_code == 409
    assert client.post(f"/drafts/{draft['id']}/reject", json={}).status_code == 409


def test_list_drafts_filters_by_status(client: TestClient) -> None:
    queue_one(client, "@one")
    queue_one(client, "@two")
    first = submit(client, new_maker())
    second_record = new_maker()
    second_record.update(
        id="example-second",
        website="https://second.example.org/",
        handles=[{"platform": "instagram", "username": "second"}],
    )
    second = submit(client, second_record)
    client.post(f"/drafts/{first['id']}/reject", json={})

    pending = client.get("/drafts", params={"status": "pending"}).json()

    assert [d["id"] for d in pending] == [second["id"]]
    assert [d["id"] for d in client.get("/drafts").json()] == [
        first["id"],
        second["id"],
    ]


def test_missing_draft_is_404(client: TestClient) -> None:
    assert client.get("/drafts/9").status_code == 404
    assert client.post("/drafts/9/approve").status_code == 404
    assert client.post("/drafts/9/reject", json={}).status_code == 404


def test_invalid_draft_status_filter_is_422(client: TestClient) -> None:
    assert client.get("/drafts", params={"status": "maybe"}).status_code == 422


def _published_on(client: TestClient, website: str) -> None:
    record = new_maker() | {
        "id": "maker-a",
        "name": "Maker A",
        "website": website,
        "handles": [{"platform": "instagram", "username": "maker.a"}],
    }
    assert client.post("/entities", json=record).status_code == 201


def test_draft_for_another_seller_on_the_same_platform_is_new(
    client: TestClient,
) -> None:
    _published_on(client, "https://ko-fi.com/maker_a")
    queue_one(client)

    draft = submit(client, new_maker() | {"website": "https://ko-fi.com/maker_b"})

    assert draft["target_entity_id"] is None


def test_draft_for_a_platform_home_page_does_not_target_a_seller_on_it(
    client: TestClient,
) -> None:
    _published_on(client, "https://ko-fi.com/maker_a")
    queue_one(client)

    draft = submit(client, new_maker() | {"website": "https://ko-fi.com/"})

    assert draft["target_entity_id"] is None


def test_draft_for_the_same_site_ignores_www_and_trailing_slash(
    client: TestClient,
) -> None:
    _published_on(client, "https://maker-a.example.org")
    queue_one(client)

    draft = submit(
        client, new_maker() | {"website": "https://www.maker-a.example.org/"}
    )

    assert draft["target_entity_id"] == "maker-a"
