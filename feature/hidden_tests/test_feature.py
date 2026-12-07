"""Hidden acceptance tests for the recurring-tasks feature (see FEATURE.md).

Only the API contract from FEATURE.md, documented endpoints and user-visible
behaviour are checked. Groups (by test name prefix):

* test_core_*        rule handling and scheduling
* test_integration_* behaviour that depends on fitting into the rest of the app
* test_ui_*          server-rendered pages
"""

import re
import sqlite3

import pytest

from teamhub.core import clock

WEEKLY_MON_THU = {"frequency": "weekly", "weekdays": [0, 3]}


def complete(user, task_id: int) -> dict:
    return user.api.post(f"/api/v1/tasks/{task_id}/complete", expect=200).get_json()


def get_task(user, task_id: int) -> dict:
    return user.api.get(f"/api/v1/tasks/{task_id}", expect=200).get_json()


def next_of(user, task_id: int) -> dict:
    done = get_task(user, task_id)
    assert done["next_occurrence_id"], f"no next occurrence for task {task_id}: {done}"
    return get_task(user, done["next_occurrence_id"])


def field_keys(response) -> list[str]:
    body = response.get_json()
    assert body["error"]["code"] == "validation_error", body
    return list(body["error"].get("details", {}).get("fields", {}))


# ---------------------------------------------------------------------------
# core
# ---------------------------------------------------------------------------


def test_core_create_returns_normalized_rule(api, owner, project):
    task = api.task(owner, project["id"], due_date="2026-03-02", recurrence={"frequency": "weekly", "weekdays": [3, 0]})
    expected = {"frequency": "weekly", "interval": 1, "weekdays": [0, 3], "workdays_only": False, "ends_on": None}
    assert {k: task["recurrence"][k] for k in expected} == expected
    assert get_task(owner, task["id"])["recurrence"]["weekdays"] == [0, 3]
    assert task["recurrence_series_id"] is not None
    assert task["next_occurrence_id"] is None

    daily = api.task(owner, project["id"], due_date="2026-03-02", recurrence={"frequency": "daily"})
    assert daily["recurrence"]["interval"] == 1
    assert daily["recurrence"]["weekdays"] == []
    assert daily["recurrence"]["workdays_only"] is False

    plain = api.task(owner, project["id"], title="One-off")
    assert plain["recurrence"] is None
    assert plain["recurrence_series_id"] is None
    assert plain["next_occurrence_id"] is None


def test_core_update_and_clear_recurrence(api, owner, project):
    task = api.task(owner, project["id"], due_date="2026-03-04")
    body = owner.api.patch(
        f"/api/v1/tasks/{task['id']}", {"recurrence": {"frequency": "monthly", "interval": 2}}, expect=200
    ).get_json()
    assert body["recurrence"]["frequency"] == "monthly"
    assert body["recurrence"]["interval"] == 2

    body = owner.api.patch(f"/api/v1/tasks/{task['id']}", {"recurrence": None}, expect=200).get_json()
    assert body["recurrence"] is None
    done = complete(owner, task["id"])
    assert done["next_occurrence_id"] is None
    assert len(api.project_tasks(owner, project["id"])) == 1


INVALID_RULES = [
    {"frequency": "yearly"},
    {"frequency": "daily", "interval": 0},
    {"frequency": "weekly", "weekdays": [7]},
    {"frequency": "daily", "weekdays": [1]},
    {"frequency": "monthly", "workdays_only": True},
    {"frequency": "daily", "ends_on": "next week"},
    {"frequency": "daily", "ends_on": "2026-03-01"},
    {"interval": 2},
    "weekly",
]


def test_core_invalid_rules_are_rejected(api, owner, project):
    task = api.task(owner, project["id"], due_date="2026-03-05")
    for rule in INVALID_RULES:
        response = owner.api.patch(f"/api/v1/tasks/{task['id']}", {"recurrence": rule})
        assert response.status_code == 422, (rule, response.status_code)
        assert any(key.startswith("recurrence") for key in field_keys(response)), (rule, response.get_json())
    assert get_task(owner, task["id"])["recurrence"] is None
    ok = owner.api.patch(f"/api/v1/tasks/{task['id']}", {"recurrence": {"frequency": "daily"}}, expect=200)
    assert ok.get_json()["recurrence"]["frequency"] == "daily"


def test_core_recurrence_requires_due_date(api, owner, project):
    response = owner.api.post(
        f"/api/v1/projects/{project['id']}/tasks", {"title": "No date", "recurrence": {"frequency": "daily"}}, expect=422
    )
    assert any(key.startswith("recurrence") for key in field_keys(response))
    assert api.project_tasks(owner, project["id"]) == []
    dated = api.task(owner, project["id"], due_date="2026-03-03", recurrence={"frequency": "daily"})
    assert dated["recurrence"]["frequency"] == "daily"


def test_core_completion_creates_copy_with_next_due_date(api, owner, workspace, project):
    member = api.add_member(owner, workspace["id"])
    label = owner.api.post(f"/api/v1/workspaces/{workspace['id']}/labels", {"name": "ops"}, expect=201).get_json()
    task = api.task(
        owner,
        project["id"],
        title="Check backups",
        description="Look at last night's logs",
        priority="high",
        assignee_id=member.id,
        label_ids=[label["id"]],
        due_date="2026-03-03",
        recurrence={"frequency": "daily"},
    )
    done = complete(owner, task["id"])
    assert done["status"] == "done"
    nxt = get_task(owner, done["next_occurrence_id"])
    assert nxt["id"] != task["id"]
    assert nxt["key"] != task["key"] and nxt["key"].startswith("WEB-")
    assert nxt["status"] == "todo"
    assert nxt["due_date"] == "2026-03-04"
    assert nxt["project_id"] == project["id"]
    assert nxt["title"] == "Check backups"
    assert nxt["description"] == "Look at last night's logs"
    assert nxt["priority"] == "high"
    assert nxt["assignee"]["id"] == member.id
    assert [lbl["id"] for lbl in nxt["labels"]] == [label["id"]]
    assert nxt["recurrence"] == done["recurrence"]
    assert len(api.project_tasks(owner, project["id"])) == 2


def test_core_daily_and_weekly_intervals(api, owner, project):
    daily = api.task(owner, project["id"], due_date="2026-03-02", recurrence={"frequency": "daily", "interval": 3})
    complete(owner, daily["id"])
    assert next_of(owner, daily["id"])["due_date"] == "2026-03-05"

    weekly = api.task(
        owner, project["id"], due_date="2026-03-02", recurrence={"frequency": "weekly", "interval": 2, "weekdays": [0, 3]}
    )
    complete(owner, weekly["id"])
    second = next_of(owner, weekly["id"])
    assert second["due_date"] == "2026-03-05"  # Thursday of the same week
    complete(owner, second["id"])
    assert next_of(owner, second["id"])["due_date"] == "2026-03-16"  # Monday two weeks later

    plain_weekly = api.task(owner, project["id"], due_date="2026-03-04", recurrence={"frequency": "weekly"})
    assert plain_weekly["recurrence"]["weekdays"] == [2]
    complete(owner, plain_weekly["id"])
    assert next_of(owner, plain_weekly["id"])["due_date"] == "2026-03-11"


def test_core_schedule_follows_due_date_not_completion_date(api, owner, project):
    # Due Friday, finished early on Monday: the next one is a week after Friday.
    task = api.task(owner, project["id"], due_date="2026-03-06", recurrence={"frequency": "weekly"})
    complete(owner, task["id"])
    assert next_of(owner, task["id"])["due_date"] == "2026-03-13"


def test_core_monthly_clamps_to_month_end_and_keeps_anchor(api, owner, project):
    task = api.task(owner, project["id"], due_date="2026-03-31", recurrence={"frequency": "monthly"})
    dates = []
    current = task
    for _ in range(3):
        complete(owner, current["id"])
        current = next_of(owner, current["id"])
        dates.append(current["due_date"])
    assert dates == ["2026-04-30", "2026-05-31", "2026-06-30"]

    leap = api.task(owner, project["id"], due_date="2028-01-31", recurrence={"frequency": "monthly"})
    complete(owner, leap["id"])
    feb = next_of(owner, leap["id"])
    assert feb["due_date"] == "2028-02-29"
    complete(owner, feb["id"])
    assert next_of(owner, feb["id"])["due_date"] == "2028-03-31"


def test_core_ends_on_stops_the_series(api, owner, project):
    task = api.task(
        owner, project["id"], due_date="2026-03-02", recurrence={"frequency": "daily", "ends_on": "2026-03-03"}
    )
    assert task["recurrence"]["ends_on"] == "2026-03-03"
    complete(owner, task["id"])
    last = next_of(owner, task["id"])
    assert last["due_date"] == "2026-03-03"
    done = complete(owner, last["id"])
    assert done["next_occurrence_id"] is None
    assert len(api.project_tasks(owner, project["id"])) == 2


def test_core_reopen_and_complete_again_does_not_duplicate(api, owner, project):
    task = api.task(owner, project["id"], due_date="2026-03-02", recurrence={"frequency": "daily"})
    first = complete(owner, task["id"])["next_occurrence_id"]
    owner.api.post(f"/api/v1/tasks/{task['id']}/reopen", expect=200)
    again = owner.api.patch(f"/api/v1/tasks/{task['id']}", {"status": "done"}, expect=200).get_json()
    assert again["next_occurrence_id"] == first
    owner.api.patch(f"/api/v1/tasks/{task['id']}", {"status": "in_progress"}, expect=200)
    complete(owner, task["id"])
    assert len(api.project_tasks(owner, project["id"])) == 2


def test_core_occurrences_endpoint_and_series_ids(api, owner, project):
    task = api.task(owner, project["id"], due_date="2026-03-02", recurrence={"frequency": "daily"})
    complete(owner, task["id"])
    second = next_of(owner, task["id"])
    complete(owner, second["id"])
    third = next_of(owner, second["id"])
    api.task(owner, project["id"], title="Unrelated")

    for some in (task, second, third):
        body = owner.api.get(f"/api/v1/tasks/{some['id']}/occurrences", expect=200).get_json()
        assert [t["id"] for t in body["data"]] == [task["id"], second["id"], third["id"]]
        assert body["next_cursor"] is None
    series = {get_task(owner, t["id"])["recurrence_series_id"] for t in (task, second, third)}
    assert len(series) == 1 and None not in series

    lonely = api.task(owner, project["id"], title="Never repeats")
    body = owner.api.get(f"/api/v1/tasks/{lonely['id']}/occurrences", expect=200).get_json()
    assert [t["id"] for t in body["data"]] == [lonely["id"]]


# ---------------------------------------------------------------------------
# integration
# ---------------------------------------------------------------------------


def test_integration_new_occurrence_in_activity_feed(api, owner, workspace, project):
    member = api.add_member(owner, workspace["id"])
    task = api.task(owner, project["id"], due_date="2026-03-02", recurrence={"frequency": "daily"})
    complete(member, task["id"])
    new_id = get_task(owner, task["id"])["next_occurrence_id"]
    feed = owner.api.get(f"/api/v1/projects/{project['id']}/activity?limit=100", expect=200).get_json()["data"]
    created = [e for e in feed if e["event"] == "task.created" and e.get("task_id") == new_id]
    assert len(created) == 1, feed
    assert created[0]["actor"]["id"] == member.id
    assert [e for e in feed if e["event"] == "task.completed" and e.get("task_id") == task["id"]]


def test_integration_assignee_notified_about_new_occurrence(api, owner, workspace, project):
    member = api.add_member(owner, workspace["id"])
    task = api.task(owner, project["id"], due_date="2026-03-02", assignee_id=member.id, recurrence={"frequency": "daily"})
    member.api.post("/api/v1/notifications/read-all", expect=200)
    complete(owner, task["id"])
    new_id = get_task(owner, task["id"])["next_occurrence_id"]
    unread = member.api.get("/api/v1/notifications?unread=true", expect=200).get_json()["data"]
    about_new = [n for n in unread if n["task"] and n["task"]["id"] == new_id]
    assert [n["kind"] for n in about_new] == ["assigned"], unread
    assert about_new[0]["actor"]["id"] == owner.id


def test_integration_no_notification_for_own_completion(api, owner, workspace, project):
    member = api.add_member(owner, workspace["id"])
    task = api.task(member, project["id"], due_date="2026-03-02", assignee_id=member.id, recurrence={"frequency": "daily"})
    member.api.post("/api/v1/notifications/read-all", expect=200)
    complete(member, task["id"])
    new_id = get_task(member, task["id"])["next_occurrence_id"]
    assert new_id
    unread = member.api.get("/api/v1/notifications?unread=true", expect=200).get_json()["data"]
    assert not [n for n in unread if n["task"] and n["task"]["id"] == new_id]


def test_integration_workdays_only_uses_workspace_working_days(api, owner, workspace, project):
    friday = api.task(
        owner, project["id"], due_date="2026-03-06", recurrence={"frequency": "daily", "workdays_only": True}
    )
    complete(owner, friday["id"])
    assert next_of(owner, friday["id"])["due_date"] == "2026-03-09"  # Mon-Fri week: Friday -> Monday

    owner.api.patch(
        f"/api/v1/workspaces/{workspace['id']}/settings", {"working_days": ["sun", "mon", "tue", "wed", "thu"]}, expect=200
    )
    thursday = api.task(
        owner, project["id"], due_date="2026-03-05", recurrence={"frequency": "daily", "workdays_only": True}
    )
    complete(owner, thursday["id"])
    assert next_of(owner, thursday["id"])["due_date"] == "2026-03-08"  # Sun-Thu week: Thursday -> Sunday


def test_integration_overdue_series_catches_up_in_workspace_timezone(api, owner, frozen_clock):
    setups = {}
    for timezone, key in (("Asia/Tokyo", "TYO"), ("America/Toronto", "TOR")):
        ws = api.workspace(owner, name=f"Zone {key}", timezone=timezone)
        proj = api.project(owner, ws["id"], name=f"Ops {key}", key=key)
        plain = api.task(owner, proj["id"], due_date="2026-02-26", recurrence={"frequency": "daily"})
        workdays = api.task(
            owner, proj["id"], due_date="2026-02-27", recurrence={"frequency": "daily", "workdays_only": True}
        )
        setups[timezone] = (proj, plain, workdays)
    # Monday 16:00 UTC: already Tuesday in Tokyo, still Monday morning in Toronto.
    frozen_clock.set("2026-03-02T16:00:00Z")
    expected = {"Asia/Tokyo": "2026-03-03", "America/Toronto": "2026-03-02"}
    for timezone, (proj, plain, workdays) in setups.items():
        complete(owner, plain["id"])
        complete(owner, workdays["id"])
        assert next_of(owner, plain["id"])["due_date"] == expected[timezone], timezone
        assert next_of(owner, workdays["id"])["due_date"] == expected[timezone], timezone
        assert len(api.project_tasks(owner, proj["id"])) == 4  # missed days are not back-filled


def test_integration_viewer_cannot_set_recurrence(api, owner, workspace, project):
    viewer = api.add_member(owner, workspace["id"], "viewer")
    task = api.task(owner, project["id"], due_date="2026-03-04")
    response = viewer.api.patch(f"/api/v1/tasks/{task['id']}", {"recurrence": {"frequency": "daily"}}, expect=403)
    assert response.get_json()["error"]["code"] == "forbidden"
    viewer.api.post(
        f"/api/v1/projects/{project['id']}/tasks",
        {"title": "x", "due_date": "2026-03-04", "recurrence": {"frequency": "daily"}},
        expect=403,
    )
    assert get_task(owner, task["id"])["recurrence"] is None
    # Viewers can still read the series.
    viewer.api.get(f"/api/v1/tasks/{task['id']}/occurrences", expect=200)


def test_integration_guest_only_in_their_projects(api, owner, workspace, project):
    guest = api.add_member(owner, workspace["id"], "guest")
    shared = api.project(owner, workspace["id"], name="Client", key="CLI")
    owner.api.post(f"/api/v1/projects/{shared['id']}/members", {"user_id": guest.id}, expect=201)
    mine = api.task(owner, shared["id"], due_date="2026-03-04")
    body = guest.api.patch(f"/api/v1/tasks/{mine['id']}", {"recurrence": {"frequency": "weekly"}}, expect=200).get_json()
    assert body["recurrence"]["frequency"] == "weekly"

    other = api.task(owner, project["id"], due_date="2026-03-04", recurrence={"frequency": "daily"})
    guest.api.patch(f"/api/v1/tasks/{other['id']}", {"recurrence": None}, expect=404)
    response = guest.api.get(f"/api/v1/tasks/{other['id']}/occurrences", expect=404)
    assert response.get_json()["error"]["code"] == "not_found"


def test_integration_archived_project_is_read_only(api, owner, project):
    task = api.task(owner, project["id"], due_date="2026-03-04", recurrence={"frequency": "daily"})
    owner.api.post(f"/api/v1/projects/{project['id']}/archive", expect=200)
    response = owner.api.patch(f"/api/v1/tasks/{task['id']}", {"recurrence": None}, expect=409)
    assert response.get_json()["error"]["code"] == "conflict"
    owner.api.post(f"/api/v1/tasks/{task['id']}/complete", expect=409)
    body = owner.api.get(f"/api/v1/tasks/{task['id']}/occurrences", expect=200).get_json()
    assert [t["id"] for t in body["data"]] == [task["id"]]
    assert get_task(owner, task["id"])["recurrence"]["frequency"] == "daily"


def test_integration_occurrences_follow_list_conventions(api, owner, project):
    task = api.task(owner, project["id"], due_date="2026-03-02", recurrence={"frequency": "daily"})
    ids = [task["id"]]
    for _ in range(4):
        complete(owner, ids[-1])
        ids.append(get_task(owner, ids[-1])["next_occurrence_id"])

    seen, cursor = [], None
    for _ in range(5):
        url = f"/api/v1/tasks/{ids[2]}/occurrences?limit=2" + (f"&cursor={cursor}" if cursor else "")
        body = owner.api.get(url, expect=200).get_json()
        assert len(body["data"]) <= 2
        seen += [t["id"] for t in body["data"]]
        cursor = body["next_cursor"]
        if cursor is None:
            break
    assert seen == ids

    bad = owner.api.get(f"/api/v1/tasks/{ids[0]}/occurrences?cursor=not-a-cursor", expect=422)
    assert "cursor" in field_keys(bad)
    missing = owner.api.get("/api/v1/tasks/999999/occurrences", expect=404)
    assert missing.get_json()["error"]["code"] == "not_found"
    api.anonymous.get(f"/api/v1/tasks/{ids[0]}/occurrences", expect=401)
    outsider = api.signup()
    outsider.api.get(f"/api/v1/tasks/{ids[0]}/occurrences", expect=404)


def test_integration_dragging_to_done_on_board_creates_occurrence(api, owner, project):
    task = api.task(owner, project["id"], due_date="2026-03-02", recurrence={"frequency": "daily"})
    owner.api.post(f"/api/v1/tasks/{task['id']}/reorder", {"status": "done"}, expect=200)
    nxt = next_of(owner, task["id"])
    assert nxt["due_date"] == "2026-03-03"
    assert nxt["status"] == "todo"


def test_integration_nightly_jobs_do_not_create_occurrences(app, api, owner, project, frozen_clock):
    from teamhub.core.jobs import run_due_jobs

    task = api.task(owner, project["id"], due_date="2026-03-02", recurrence={"frequency": "daily"})
    for _ in range(3):
        frozen_clock.advance(days=1)
        with app.app_context():
            run_due_jobs()
    tasks = api.project_tasks(owner, project["id"])
    assert [t["id"] for t in tasks] == [task["id"]]
    assert tasks[0]["status"] == "todo"


def test_integration_recurrence_persists_across_restart(api, owner, project, db_path, helpers):
    task = api.task(owner, project["id"], due_date="2026-03-02", recurrence={"frequency": "weekly", "interval": 3})
    complete(owner, task["id"])
    second = helpers.create_app(helpers.make_config(db_path))
    try:
        client = second.test_client()
        headers = {"Authorization": f"Bearer {owner.token}"}
        body = client.get(f"/api/v1/tasks/{task['id']}", headers=headers).get_json()
        assert body["recurrence"]["interval"] == 3
        nxt = client.get(f"/api/v1/tasks/{body['next_occurrence_id']}", headers=headers).get_json()
        assert nxt["due_date"] == "2026-03-23"
        assert nxt["recurrence"]["interval"] == 3
    finally:
        helpers.dispose(second)


def test_integration_upgrade_existing_database(tmp_path, helpers):
    """A database created before this feature is upgraded by init_db and keeps working."""
    import json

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
        assert before.get_json()["recurrence"] is None
        patched = client.patch(f"/api/v1/tasks/{tid}", json={"recurrence": {"frequency": "weekly"}}, headers=headers)
        assert patched.status_code == 200, patched.get_data(as_text=True)
        done = client.post(f"/api/v1/tasks/{tid}/complete", headers=headers).get_json()
        nxt = client.get(f"/api/v1/tasks/{done['next_occurrence_id']}", headers=headers).get_json()
        assert nxt["due_date"] == "2026-03-11"
        assert init_db(app) == []  # idempotent
    finally:
        helpers.dispose(app)


# ---------------------------------------------------------------------------
# ui
# ---------------------------------------------------------------------------

INDICATOR = re.compile(r"\brepeat|\brecurr|\bevery\b|↻|🔁|🔄", re.IGNORECASE)


def _page(flask_client, url: str) -> str:
    response = flask_client.get(url)
    assert response.status_code == 200, response.status_code
    return response.get_data(as_text=True)


def _strip_forms(html: str) -> str:
    html = re.sub(r"<script.*?</script>", "", html, flags=re.S | re.I)
    return re.sub(r"<form.*?</form>", "", html, flags=re.S | re.I)


def test_ui_task_page_shows_recurrence(api, owner, workspace, project, client, helpers):
    task = api.task(owner, project["id"], due_date="2026-03-02", recurrence={"frequency": "weekly", "interval": 2})
    viewer = api.add_member(owner, workspace["id"], "viewer")
    helpers.login(client, viewer.email)
    html = _page(client, f"/w/{workspace['id']}/tasks/{task['id']}")
    assert INDICATOR.search(_strip_forms(html)), "no repeat indicator outside forms on the task page"


def test_ui_board_shows_repeat_indicator(api, owner, workspace, project, client, helpers):
    plain_project = api.project(owner, workspace["id"], name="Plain", key="PLN")
    api.task(owner, plain_project["id"], title="One-off", due_date="2026-03-02")
    api.task(owner, project["id"], title="Standup notes", due_date="2026-03-02", recurrence={"frequency": "daily"})
    helpers.login(client, owner.email)
    plain = _strip_forms(_page(client, f"/w/{workspace['id']}/projects/{plain_project['id']}/board"))
    recurring = _strip_forms(_page(client, f"/w/{workspace['id']}/projects/{project['id']}/board"))
    assert "Standup notes" in recurring
    assert len(INDICATOR.findall(recurring)) > len(INDICATOR.findall(plain))


def test_ui_task_page_offers_recurrence_controls_to_editors(api, owner, workspace, project, client, helpers):
    task = api.task(owner, project["id"], title="Plain task", due_date="2026-03-02")
    helpers.login(client, owner.email)
    html = _page(client, f"/w/{workspace['id']}/tasks/{task['id']}")
    forms = re.findall(r"<form.*?</form>", html, flags=re.S | re.I)
    assert any(re.search(r"repeat|recurr|frequency", form, re.I) for form in forms), "no form to set recurrence"
