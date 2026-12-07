"""Hidden acceptance tests for the task dependencies feature (see FEATURE.md).

Only the API contract from FEATURE.md, documented endpoints and user-visible
behaviour are checked. Groups (by test name prefix):

* test_core_*        links, fields and rules
* test_integration_* behaviour that depends on fitting into the rest of the app
* test_ui_*          server-rendered pages
"""

import json
import re
import sqlite3


def get_task(user, task_id: int) -> dict:
    return user.api.get(f"/api/v1/tasks/{task_id}", expect=200).get_json()


def block(user, task_id: int, blocker_id: int, expect: int = 201):
    return user.api.post(f"/api/v1/tasks/{task_id}/blockers", {"task_id": blocker_id}, expect=expect)


def unblock(user, task_id: int, blocker_id: int, expect: int = 200):
    return user.api.delete(f"/api/v1/tasks/{task_id}/blockers/{blocker_id}", expect=expect)


def error_code(response) -> str:
    body = response.get_json()
    assert set(body) == {"error"}, body
    assert isinstance(body["error"].get("message"), str), body
    assert isinstance(body["error"].get("details", {}), dict), body
    return body["error"]["code"]


def blocked_by_ids(task: dict) -> list[int]:
    return [b["id"] for b in task["blocked_by"]]


def notifications(user, kind: str | None = None) -> list[dict]:
    data = user.api.get("/api/v1/notifications?limit=100", expect=200).get_json()["data"]
    return [n for n in data if kind is None or n["kind"] == kind]


def feed(user, project_id: int) -> list[dict]:
    return user.api.get(f"/api/v1/projects/{project_id}/activity?limit=100", expect=200).get_json()["data"]


def feed_events(user, project_id: int, task_id: int) -> list[str]:
    return [e["event"] for e in feed(user, project_id) if e.get("task_id") == task_id]


# ---------------------------------------------------------------------------
# core
# ---------------------------------------------------------------------------


def test_core_add_blocker_returns_task_with_dependency_fields(api, owner, project):
    blocker = api.task(owner, project["id"], title="Design the form")
    task = api.task(owner, project["id"], title="Build the form")
    assert task["blocked_by"] == [] and task["blocking"] == [] and task["is_blocked"] is False

    body = block(owner, task["id"], blocker["id"]).get_json()
    assert body["id"] == task["id"]
    assert body["blocked_by"] == [{"id": blocker["id"], "key": "WEB-1", "title": "Design the form", "status": "todo"}]
    assert body["is_blocked"] is True
    assert get_task(owner, task["id"])["blocked_by"] == body["blocked_by"]
    other_side = get_task(owner, blocker["id"])
    assert other_side["blocking"] == [task["id"]]
    assert other_side["blocked_by"] == [] and other_side["is_blocked"] is False
    listed = {t["id"]: t for t in api.project_tasks(owner, project["id"])}
    assert listed[task["id"]]["is_blocked"] is True
    assert listed[blocker["id"]]["blocking"] == [task["id"]]


def test_core_blockers_ordered_by_id_and_removable(api, owner, project):
    task = api.task(owner, project["id"], title="Release")
    first = api.task(owner, project["id"], title="QA")
    second = api.task(owner, project["id"], title="Docs")
    block(owner, task["id"], second["id"])
    body = block(owner, task["id"], first["id"]).get_json()
    assert blocked_by_ids(body) == [first["id"], second["id"]]

    body = unblock(owner, task["id"], first["id"]).get_json()
    assert blocked_by_ids(body) == [second["id"]]
    assert get_task(owner, first["id"])["blocking"] == []
    response = unblock(owner, task["id"], first["id"], expect=404)
    assert error_code(response) == "not_found"
    body = unblock(owner, task["id"], second["id"]).get_json()
    assert body["blocked_by"] == [] and body["is_blocked"] is False


def test_core_is_blocked_follows_blocker_status(api, owner, project):
    blocker = api.task(owner, project["id"], title="Backend")
    task = api.task(owner, project["id"], title="Frontend")
    block(owner, task["id"], blocker["id"])

    owner.api.post(f"/api/v1/tasks/{blocker['id']}/complete", expect=200)
    body = get_task(owner, task["id"])
    assert body["is_blocked"] is False
    assert body["blocked_by"][0]["status"] == "done"

    owner.api.post(f"/api/v1/tasks/{blocker['id']}/reopen", expect=200)
    body = get_task(owner, task["id"])
    assert body["is_blocked"] is True
    assert body["blocked_by"][0]["status"] == "todo"


def test_core_task_cannot_block_itself(api, owner, project):
    task = api.task(owner, project["id"])
    response = block(owner, task["id"], task["id"], expect=422)
    assert error_code(response) == "validation_error"
    assert get_task(owner, task["id"])["blocked_by"] == []


def test_core_direct_cycle_is_rejected(api, owner, project):
    a = api.task(owner, project["id"], title="A")
    b = api.task(owner, project["id"], title="B")
    block(owner, a["id"], b["id"])
    response = block(owner, b["id"], a["id"], expect=422)
    assert error_code(response) == "validation_error"
    assert get_task(owner, b["id"])["blocked_by"] == []
    assert blocked_by_ids(get_task(owner, a["id"])) == [b["id"]]


def test_core_longer_cycle_is_rejected_but_diamond_is_fine(api, owner, project):
    a, b, c, d = (api.task(owner, project["id"], title=name) for name in "ABCD")
    block(owner, a["id"], b["id"])  # B blocks A
    block(owner, b["id"], c["id"])  # C blocks B
    block(owner, c["id"], d["id"])  # D blocks C
    response = block(owner, d["id"], a["id"], expect=422)  # A blocks D would close the loop
    assert error_code(response) == "validation_error"
    assert get_task(owner, d["id"])["blocked_by"] == []
    # Shared ancestors without a loop are allowed.
    block(owner, a["id"], c["id"])
    block(owner, a["id"], d["id"])
    assert blocked_by_ids(get_task(owner, a["id"])) == sorted([b["id"], c["id"], d["id"]])


def test_core_duplicate_link_is_a_conflict(api, owner, project):
    blocker = api.task(owner, project["id"])
    task = api.task(owner, project["id"])
    block(owner, task["id"], blocker["id"])
    response = block(owner, task["id"], blocker["id"], expect=409)
    assert error_code(response) == "conflict"
    assert blocked_by_ids(get_task(owner, task["id"])) == [blocker["id"]]
    assert get_task(owner, blocker["id"])["blocking"] == [task["id"]]


def test_core_blocker_from_another_project_of_the_workspace(api, owner, workspace, project):
    other = api.project(owner, workspace["id"], name="Mobile app", key="APP")
    blocker = api.task(owner, other["id"], title="API endpoint")
    task = api.task(owner, project["id"], title="Web page")
    body = block(owner, task["id"], blocker["id"]).get_json()
    assert body["blocked_by"] == [{"id": blocker["id"], "key": "APP-1", "title": "API endpoint", "status": "todo"}]
    assert get_task(owner, blocker["id"])["blocking"] == [task["id"]]


def test_core_blocker_must_exist_in_the_same_workspace(api, owner, project):
    task = api.task(owner, project["id"])
    elsewhere_ws = api.workspace(owner, name="Side project")
    elsewhere = api.project(owner, elsewhere_ws["id"], name="Side", key="SIDE")
    foreign = api.task(owner, elsewhere["id"])
    for blocker_id in (foreign["id"], 999999):
        response = block(owner, task["id"], blocker_id, expect=404)
        assert error_code(response) == "not_found"
    for bad in ({}, {"task_id": "abc"}):
        response = owner.api.post(f"/api/v1/tasks/{task['id']}/blockers", bad, expect=422)
        assert error_code(response) == "validation_error"
        assert "task_id" in response.get_json()["error"]["details"].get("fields", {})
    assert get_task(owner, task["id"])["blocked_by"] == []


def test_core_blocked_task_cannot_be_set_to_done(api, owner, project):
    blocker = api.task(owner, project["id"], title="Approve budget")
    task = api.task(owner, project["id"], title="Order laptops")
    block(owner, task["id"], blocker["id"])

    response = owner.api.patch(f"/api/v1/tasks/{task['id']}", {"status": "done"}, expect=409)
    assert error_code(response) == "task_blocked"
    assert response.get_json()["error"]["details"]["blocked_by"] == ["WEB-1"]
    assert get_task(owner, task["id"])["status"] == "todo"

    # Other changes still work while blocked.
    body = owner.api.patch(f"/api/v1/tasks/{task['id']}", {"status": "in_progress", "title": "Order 3 laptops"}, expect=200).get_json()
    assert body["status"] == "in_progress" and body["title"] == "Order 3 laptops"

    owner.api.patch(f"/api/v1/tasks/{blocker['id']}", {"status": "done"}, expect=200)
    body = owner.api.patch(f"/api/v1/tasks/{task['id']}", {"status": "done"}, expect=200).get_json()
    assert body["status"] == "done"


def test_core_done_tasks_stay_done(api, owner, project):
    task = api.task(owner, project["id"], title="Shipped")
    blocker = api.task(owner, project["id"], title="Late finding")
    owner.api.post(f"/api/v1/tasks/{task['id']}/complete", expect=200)
    block(owner, task["id"], blocker["id"])
    body = get_task(owner, task["id"])
    assert body["status"] == "done"
    assert blocked_by_ids(body) == [blocker["id"]]
    owner.api.patch(f"/api/v1/tasks/{task['id']}", {"title": "Shipped (v2)"}, expect=200)
    assert get_task(owner, task["id"])["status"] == "done"


def test_core_deleting_a_task_removes_its_links(api, owner, project):
    blocker = api.task(owner, project["id"], title="Obsolete")
    task = api.task(owner, project["id"], title="Main")
    downstream = api.task(owner, project["id"], title="Downstream")
    block(owner, task["id"], blocker["id"])
    block(owner, downstream["id"], task["id"])

    owner.api.delete(f"/api/v1/tasks/{blocker['id']}", expect=204)
    body = get_task(owner, task["id"])
    assert body["blocked_by"] == [] and body["is_blocked"] is False
    owner.api.delete(f"/api/v1/tasks/{task['id']}", expect=204)
    assert get_task(owner, downstream["id"])["blocked_by"] == []
    owner.api.post(f"/api/v1/tasks/{downstream['id']}/complete", expect=200)


# ---------------------------------------------------------------------------
# integration
# ---------------------------------------------------------------------------


def test_integration_complete_endpoint_rejects_blocked_task(api, owner, project):
    done_blocker = api.task(owner, project["id"], title="Done already")
    open_blocker = api.task(owner, project["id"], title="Still open")
    task = api.task(owner, project["id"], title="Blocked")
    block(owner, task["id"], done_blocker["id"])
    block(owner, task["id"], open_blocker["id"])
    owner.api.post(f"/api/v1/tasks/{done_blocker['id']}/complete", expect=200)

    response = owner.api.post(f"/api/v1/tasks/{task['id']}/complete", expect=409)
    assert error_code(response) == "task_blocked"
    assert response.get_json()["error"]["details"]["blocked_by"] == ["WEB-2"]
    body = get_task(owner, task["id"])
    assert body["status"] == "todo" and body["completed_at"] is None


def test_integration_board_drag_to_done_rejects_blocked_task(api, owner, project):
    blocker = api.task(owner, project["id"], title="Blocker")
    task = api.task(owner, project["id"], title="Blocked")
    block(owner, task["id"], blocker["id"])

    response = owner.api.post(f"/api/v1/tasks/{task['id']}/reorder", {"status": "done"}, expect=409)
    assert error_code(response) == "task_blocked"
    assert response.get_json()["error"]["details"]["blocked_by"] == ["WEB-1"]
    assert get_task(owner, task["id"])["status"] == "todo"
    owner.api.post(f"/api/v1/tasks/{task['id']}/reorder", {"status": "in_review"}, expect=200)

    owner.api.post(f"/api/v1/tasks/{blocker['id']}/reorder", {"status": "done"}, expect=200)
    body = owner.api.post(f"/api/v1/tasks/{task['id']}/reorder", {"status": "done"}, expect=200).get_json()
    assert body["status"] == "done"


def test_integration_assignee_notified_when_last_blocker_completes(api, owner, workspace, project):
    dev = api.add_member(owner, workspace["id"], "member")
    first = api.task(owner, project["id"], title="First")
    second = api.task(owner, project["id"], title="Second")
    task = api.task(owner, project["id"], title="Waiting", assignee_id=dev.id)
    block(owner, task["id"], first["id"])
    block(owner, task["id"], second["id"])

    owner.api.post(f"/api/v1/tasks/{first['id']}/complete", expect=200)
    assert notifications(dev, "unblocked") == []
    owner.api.post(f"/api/v1/tasks/{second['id']}/complete", expect=200)
    unblocked = notifications(dev, "unblocked")
    assert len(unblocked) == 1
    assert unblocked[0]["task"]["id"] == task["id"]
    assert notifications(owner, "unblocked") == []


def test_integration_no_unblocked_notification_for_own_action(api, owner, workspace, project):
    dev = api.add_member(owner, workspace["id"], "member")
    blocker = api.task(owner, project["id"], title="Mine to finish")
    task = api.task(owner, project["id"], title="Next for me", assignee_id=dev.id)
    block(owner, task["id"], blocker["id"])
    dev.api.post(f"/api/v1/tasks/{blocker['id']}/complete", expect=200)
    assert get_task(dev, task["id"])["is_blocked"] is False
    assert notifications(dev, "unblocked") == []


def test_integration_unblocked_by_board_drag_and_status_change(api, owner, workspace, project):
    dev = api.add_member(owner, workspace["id"], "member")
    dragged = api.task(owner, project["id"], title="Dragged blocker")
    patched = api.task(owner, project["id"], title="Patched blocker")
    t1 = api.task(owner, project["id"], title="Waits on drag", assignee_id=dev.id)
    t2 = api.task(owner, project["id"], title="Waits on patch", assignee_id=dev.id)
    block(owner, t1["id"], dragged["id"])
    block(owner, t2["id"], patched["id"])

    owner.api.post(f"/api/v1/tasks/{dragged['id']}/reorder", {"status": "done"}, expect=200)
    owner.api.patch(f"/api/v1/tasks/{patched['id']}", {"status": "done"}, expect=200)
    ids = sorted(n["task"]["id"] for n in notifications(dev, "unblocked"))
    assert ids == sorted([t1["id"], t2["id"]])


def test_integration_activity_feed_records_link_changes(api, owner, project):
    blocker = api.task(owner, project["id"], title="Blocker")
    task = api.task(owner, project["id"], title="Blocked")
    block(owner, task["id"], blocker["id"])
    assert "task.blocker_added" in feed_events(owner, project["id"], task["id"])
    unblock(owner, task["id"], blocker["id"])
    assert "task.blocker_removed" in feed_events(owner, project["id"], task["id"])


def test_integration_activity_feed_records_unblocked(api, owner, workspace, project):
    other = api.project(owner, workspace["id"], name="Platform", key="PLT")
    blocker = api.task(owner, other["id"], title="Platform work")
    task = api.task(owner, project["id"], title="Web work")
    block(owner, task["id"], blocker["id"])
    assert "task.unblocked" not in feed_events(owner, project["id"], task["id"])
    owner.api.post(f"/api/v1/tasks/{blocker['id']}/complete", expect=200)
    assert "task.unblocked" in feed_events(owner, project["id"], task["id"])


def test_integration_viewer_cannot_change_links(api, owner, workspace, project):
    viewer = api.add_member(owner, workspace["id"], "viewer")
    a = api.task(owner, project["id"], title="A")
    b = api.task(owner, project["id"], title="B")
    c = api.task(owner, project["id"], title="C")
    block(owner, a["id"], b["id"])

    response = block(viewer, a["id"], c["id"], expect=403)
    assert error_code(response) == "forbidden"
    response = unblock(viewer, a["id"], b["id"], expect=403)
    assert error_code(response) == "forbidden"
    body = get_task(viewer, a["id"])
    assert blocked_by_ids(body) == [b["id"]] and body["is_blocked"] is True


def test_integration_guest_only_links_tasks_they_can_see(api, owner, workspace, project):
    guest = api.add_member(owner, workspace["id"], "guest")
    shared = api.project(owner, workspace["id"], name="Client", key="CLI")
    owner.api.post(f"/api/v1/projects/{shared['id']}/members", {"user_id": guest.id}, expect=201)
    mine = api.task(owner, shared["id"], title="Client task")
    mine_too = api.task(owner, shared["id"], title="Client prerequisite")
    hidden = api.task(owner, project["id"], title="Internal task")

    response = block(guest, mine["id"], hidden["id"], expect=404)
    assert error_code(response) == "not_found"
    response = block(guest, hidden["id"], mine["id"], expect=404)
    assert error_code(response) == "not_found"
    body = block(guest, mine["id"], mine_too["id"]).get_json()
    assert blocked_by_ids(body) == [mine_too["id"]]
    assert get_task(owner, hidden["id"])["blocking"] == []


def test_integration_archived_project_is_read_only(api, owner, project):
    a = api.task(owner, project["id"], title="A")
    b = api.task(owner, project["id"], title="B")
    c = api.task(owner, project["id"], title="C")
    block(owner, a["id"], b["id"])
    owner.api.post(f"/api/v1/projects/{project['id']}/archive", expect=200)

    response = block(owner, a["id"], c["id"], expect=409)
    assert error_code(response) == "conflict"
    response = unblock(owner, a["id"], b["id"], expect=409)
    assert error_code(response) == "conflict"
    assert blocked_by_ids(get_task(owner, a["id"])) == [b["id"]]


def test_integration_error_envelopes(api, owner, project, client):
    task = api.task(owner, project["id"])
    response = block(owner, 999999, task["id"], expect=404)
    assert error_code(response) == "not_found"
    response = unblock(owner, 999999, task["id"], expect=404)
    assert error_code(response) == "not_found"
    response = client.post(f"/api/v1/tasks/{task['id']}/blockers", json={"task_id": task["id"]})
    assert response.status_code == 401
    assert error_code(response) == "unauthorized"
    response = client.delete(f"/api/v1/tasks/{task['id']}/blockers/1")
    assert response.status_code == 401


def test_integration_upgrade_existing_database(tmp_path, helpers):
    """A database created before this feature is upgraded by init_db and keeps working."""
    from teamhub.core.db import init_db

    dump = (helpers.here / "legacy_db.sql").read_text(encoding="utf-8")
    meta = json.loads(dump.splitlines()[0].removeprefix("-- META "))
    path = tmp_path / "legacy.db"
    conn = sqlite3.connect(path)
    conn.executescript(dump)
    conn.close()

    app = helpers.create_app(helpers.make_config(path))
    try:
        applied = init_db(app)
        assert applied, "expected at least one new migration for the feature"
        client = app.test_client()
        headers = {"Authorization": f"Bearer {meta['token']}"}
        tid = meta["task_id"]
        before = client.get(f"/api/v1/tasks/{tid}", headers=headers)
        assert before.status_code == 200
        assert before.get_json()["blocked_by"] == [] and before.get_json()["is_blocked"] is False
        new = client.post(f"/api/v1/projects/{meta['project_id']}/tasks", json={"title": "Prerequisite"}, headers=headers)
        assert new.status_code == 201, new.get_data(as_text=True)
        linked = client.post(f"/api/v1/tasks/{tid}/blockers", json={"task_id": new.get_json()["id"]}, headers=headers)
        assert linked.status_code == 201, linked.get_data(as_text=True)
        refused = client.post(f"/api/v1/tasks/{tid}/complete", headers=headers)
        assert refused.status_code == 409 and refused.get_json()["error"]["code"] == "task_blocked"
        assert client.post(f"/api/v1/tasks/{new.get_json()['id']}/complete", headers=headers).status_code == 200
        assert client.post(f"/api/v1/tasks/{tid}/complete", headers=headers).status_code == 200
        assert init_db(app) == []  # idempotent
    finally:
        helpers.dispose(app)


# ---------------------------------------------------------------------------
# ui
# ---------------------------------------------------------------------------

INDICATOR = re.compile(r"blocked|\block\b|🔒|🔐|⛔", re.IGNORECASE)


def _page(flask_client, url: str, **kw) -> str:
    response = flask_client.get(url, **kw)
    assert response.status_code == 200, response.status_code
    return response.get_data(as_text=True)


def _strip_scripts(html: str) -> str:
    html = re.sub(r"<script.*?</script>", "", html, flags=re.S | re.I)
    return re.sub(r"<style.*?</style>", "", html, flags=re.S | re.I)


def test_ui_task_page_lists_blockers(api, owner, workspace, project, client, helpers):
    blocker = api.task(owner, project["id"], title="Legal review")
    task = api.task(owner, project["id"], title="Publish terms")
    block(owner, task["id"], blocker["id"])
    viewer = api.add_member(owner, workspace["id"], "viewer")
    helpers.login(client, viewer.email)
    html = _strip_scripts(_page(client, f"/w/{workspace['id']}/tasks/{task['id']}"))
    assert re.search(r"blocked\s+by", html, re.I), "no 'Blocked by' on the task page"
    assert "WEB-1" in html and "Legal review" in html
    blocker_page = _strip_scripts(_page(client, f"/w/{workspace['id']}/tasks/{blocker['id']}"))
    assert "WEB-2" in blocker_page, "the blocker's page does not mention the task it blocks"


def test_ui_board_shows_lock_indicator(api, owner, workspace, project, client, helpers):
    blocker = api.task(owner, project["id"], title="Set up CI")
    task = api.task(owner, project["id"], title="Deploy previews")
    helpers.login(client, owner.email)
    url = f"/w/{workspace['id']}/projects/{project['id']}/board"
    before = _strip_scripts(_page(client, url))
    block(owner, task["id"], blocker["id"])
    after = _strip_scripts(_page(client, url))
    assert "Deploy previews" in after
    assert len(INDICATOR.findall(after)) > len(INDICATOR.findall(before)), "no blocked indicator on the board"


def test_ui_completing_blocked_task_shows_message(api, owner, workspace, project, client, helpers):
    blocker = api.task(owner, project["id"], title="Get sign-off")
    task = api.task(owner, project["id"], title="Launch")
    block(owner, task["id"], blocker["id"])
    helpers.login(client, owner.email)
    url = f"/w/{workspace['id']}/tasks/{task['id']}"
    plain = _strip_scripts(_page(client, url))
    response = client.post(f"{url}/complete", follow_redirects=True)
    assert response.status_code in (200, 409), response.status_code
    html = _strip_scripts(response.get_data(as_text=True))
    assert len(re.findall(r"block", html, re.I)) > len(re.findall(r"block", plain, re.I)), "no message about blockers"
    assert html.count("WEB-1") > plain.count("WEB-1"), "the message does not name the blocking task"
    assert get_task(owner, task["id"])["status"] == "todo"
