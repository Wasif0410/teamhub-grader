from teamhub.core import events


def tasks_url(project, suffix=""):
    return f"/api/v1/projects/{project['id']}/tasks{suffix}"


def test_create_task_returns_full_object(api, owner, workspace, project):
    label = owner.api.post(f"/api/v1/workspaces/{workspace['id']}/labels", {"name": "bug"}, expect=201).get_json()
    body = api.create_task(
        owner,
        project["id"],
        "Fix the login form",
        description="Safari only",
        priority="urgent",
        due_date="2026-03-04",
        start_date="2026-03-02",
        estimate=3,
        assignee_id=owner.id,
        label_ids=[label["id"]],
    )
    assert body["key"] == "WEB-1" and body["number"] == 1
    assert body["project_id"] == project["id"] and body["workspace_id"] == workspace["id"]
    assert body["status"] == "todo" and body["priority"] == "urgent"
    assert body["assignee"] == {"id": owner.id, "name": owner.name, "handle": owner.handle, "email": owner.email}
    assert body["labels"] == [{"id": label["id"], "name": "bug", "color": label["color"]}]
    assert (body["due_date"], body["start_date"], body["estimate"]) == ("2026-03-04", "2026-03-02", 3)
    assert body["overdue"] is False and body["completed_at"] is None
    assert body["watcher_ids"] == [owner.id]
    assert owner.api.get(f"/api/v1/tasks/{body['id']}", expect=200).get_json() == body


def test_task_by_key(api, owner, workspace, project):
    task = api.create_task(owner, project["id"])
    base = f"/api/v1/workspaces/{workspace['id']}/tasks"
    assert owner.api.get(f"{base}/web-1", expect=200).get_json()["id"] == task["id"]
    owner.api.get(f"{base}/WEB-2", expect=404)
    owner.api.get(f"{base}/nonsense", expect=404)


def test_overdue_flag_uses_workspace_timezone(api, owner, workspace, project, frozen_clock):
    task = api.create_task(owner, project["id"], due_date="2026-03-02")
    url = f"/api/v1/tasks/{task['id']}"
    # 22:30 UTC on Monday is already Tuesday in Paris.
    frozen_clock.set("2026-03-02T22:30:00Z")
    assert owner.api.get(url).get_json()["overdue"] is False
    frozen_clock.set("2026-03-02T23:30:00Z")
    assert owner.api.get(url).get_json()["overdue"] is True
    owner.api.post(f"{url}/complete", expect=200)
    assert owner.api.get(url).get_json()["overdue"] is False


def test_complete_and_reopen(api, owner, project, app):
    task = api.create_task(owner, project["id"])
    url = f"/api/v1/tasks/{task['id']}"
    with app.app_context():
        with events.capture("task.*") as captured:
            body = owner.api.post(f"{url}/complete", expect=200).get_json()
            owner.api.post(f"{url}/complete", expect=409)
            reopened = owner.api.post(f"{url}/reopen", expect=200).get_json()
    assert body["status"] == "done" and body["completed_at"] == "2026-03-02T09:00:00Z"
    assert reopened["status"] == "todo" and reopened["completed_at"] is None
    assert [e.name for e in captured] == ["task.updated", "task.completed", "task.updated", "task.reopened"]
    owner.api.post(f"{url}/reopen", expect=409)


def test_delete_task(api, owner, workspace, project):
    member = api.add_member(owner, workspace["id"], "member")
    task = api.create_task(owner, project["id"])
    member.api.delete(f"/api/v1/tasks/{task['id']}", expect=403)
    owner.api.delete(f"/api/v1/tasks/{task['id']}", expect=204)
    owner.api.get(f"/api/v1/tasks/{task['id']}", expect=404)
    assert api.create_task(owner, project["id"])["key"] == "WEB-2"


def test_list_tasks_filters_sorting_and_pagination(api, owner, workspace, project):
    for n, priority in enumerate(["low", "urgent", "medium", "high", "none"], start=1):
        api.create_task(owner, project["id"], f"Task {n}", priority=priority)
    page = owner.api.get(tasks_url(project, "?sort=priority&limit=2"), expect=200).get_json()
    assert [t["priority"] for t in page["data"]] == ["urgent", "high"]
    rest = owner.api.get(tasks_url(project, f"?sort=priority&limit=2&cursor={page['next_cursor']}")).get_json()
    assert [t["priority"] for t in rest["data"]] == ["medium", "low"]
    last = owner.api.get(tasks_url(project, f"?sort=priority&limit=2&cursor={rest['next_cursor']}")).get_json()
    assert [t["priority"] for t in last["data"]] == ["none"] and last["next_cursor"] is None

    default = owner.api.get(tasks_url(project)).get_json()["data"]
    assert [t["key"] for t in default] == ["WEB-1", "WEB-2", "WEB-3", "WEB-4", "WEB-5"]
    filtered = owner.api.get(tasks_url(project, "?priority=high,low&q=task")).get_json()["data"]
    assert [t["key"] for t in filtered] == ["WEB-1", "WEB-4"]
    response = owner.api.get(tasks_url(project, "?sort=title"), expect=422)
    assert "sort" in response.get_json()["error"]["details"]["fields"]
    owner.api.get(tasks_url(project, "?cursor=garbage"), expect=422)


def test_due_date_sort_paginates_past_undated_tasks(api, owner, project):
    api.create_task(owner, project["id"], "No date")
    api.create_task(owner, project["id"], "Later", due_date="2026-03-20")
    api.create_task(owner, project["id"], "Sooner", due_date="2026-03-03")
    titles = []
    cursor = ""
    while True:
        page = owner.api.get(tasks_url(project, f"?sort=due_date&limit=1{cursor}"), expect=200).get_json()
        titles += [t["title"] for t in page["data"]]
        if not page["next_cursor"]:
            break
        cursor = f"&cursor={page['next_cursor']}"
    assert titles == ["Sooner", "Later", "No date"]


def test_workspace_task_list_respects_visibility(api, owner, workspace, project):
    member = api.add_member(owner, workspace["id"], "member")
    secret = api.create_project(owner, workspace["id"], name="Secret", key="SEC", private=True)
    old = api.create_project(owner, workspace["id"], name="Old", key="OLD")
    api.create_task(owner, project["id"], "Public", assignee_id=member.id)
    api.create_task(owner, secret["id"], "Hidden")
    api.create_task(owner, old["id"], "Archived")
    owner.api.post(f"/api/v1/projects/{old['id']}/archive", expect=200)

    url = f"/api/v1/workspaces/{workspace['id']}/tasks"
    assert [t["title"] for t in member.api.get(url).get_json()["data"]] == ["Public"]
    assert [t["title"] for t in member.api.get(f"{url}?assignee=me").get_json()["data"]] == ["Public"]
    assert sorted(t["title"] for t in owner.api.get(url).get_json()["data"]) == ["Hidden", "Public"]
    everything = owner.api.get(f"{url}?include_archived=true").get_json()["data"]
    assert len(everything) == 3
    only_secret = owner.api.get(f"{url}?project={secret['id']}").get_json()["data"]
    assert [t["title"] for t in only_secret] == ["Hidden"]


def test_reorder_endpoint(api, owner, project):
    a, b, c = (api.create_task(owner, project["id"], title) for title in ("A", "B", "C"))
    owner.api.post(f"/api/v1/tasks/{c['id']}/reorder", {"after_id": a["id"], "before_id": b["id"]}, expect=200)
    keys = [t["title"] for t in owner.api.get(tasks_url(project, "?status=todo")).get_json()["data"]]
    assert keys == ["A", "C", "B"]
    body = owner.api.post(f"/api/v1/tasks/{a['id']}/reorder", {"status": "in_review"}, expect=200).get_json()
    assert body["status"] == "in_review"
    response = owner.api.post(f"/api/v1/tasks/{b['id']}/reorder", {"after_id": a["id"]}, expect=422)
    assert response.get_json()["error"]["details"]["fields"] == {"after_id": "must be a task in the target column"}


def test_watch_endpoints(api, owner, workspace, project):
    parent = api.create_task(owner, project["id"], "Parent")
    viewer = api.add_member(owner, workspace["id"], "viewer")
    body = viewer.api.post(f"/api/v1/tasks/{parent['id']}/watch", expect=200).get_json()
    assert viewer.id in body["watcher_ids"]
    body = viewer.api.delete(f"/api/v1/tasks/{parent['id']}/watch", expect=200).get_json()
    assert viewer.id not in body["watcher_ids"]


def test_guest_works_only_in_member_projects(api, owner, workspace, project):
    guest = api.add_member(owner, workspace["id"], "guest")
    task = api.create_task(owner, project["id"])
    guest.api.get(f"/api/v1/tasks/{task['id']}", expect=404)
    owner.api.post(f"/api/v1/projects/{project['id']}/members", {"user_id": guest.id}, expect=201)
    guest.api.patch(f"/api/v1/tasks/{task['id']}", {"status": "in_progress"}, expect=200)
    created = api.create_task(guest, project["id"], "From the guest", assignee_id=guest.id)
    assert created["assignee"]["id"] == guest.id


def test_labels_api(api, owner, workspace):
    base = f"/api/v1/workspaces/{workspace['id']}/labels"
    created = owner.api.post(base, {"name": "Design", "color": "#0E7490"}, expect=201).get_json()
    assert created["color"] == "#0e7490" and created["workspace_id"] == workspace["id"]
    owner.api.post(base, {"name": "design"}, expect=409)
    owner.api.post(base, {"name": "Bad", "color": "blue"}, expect=422)
    owner.api.post(base, {"name": "Backend"}, expect=201)
    assert [lbl["name"] for lbl in owner.api.get(base).get_json()["data"]] == ["Backend", "Design"]

    member = api.add_member(owner, workspace["id"], "member")
    member.api.delete(f"/api/v1/labels/{created['id']}", expect=403)
    api.signup().api.delete(f"/api/v1/labels/{created['id']}", expect=404)
    owner.api.delete(f"/api/v1/labels/{created['id']}", expect=204)
    assert [lbl["name"] for lbl in owner.api.get(base).get_json()["data"]] == ["Backend"]
