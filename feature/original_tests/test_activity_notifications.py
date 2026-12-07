from teamhub.modules.activity import service as activity
from teamhub.modules.comments import service as comments
from teamhub.modules.notifications import service as notifications
from teamhub.modules.projects import service as projects
from teamhub.modules.tasks import service as tasks
from teamhub.modules.workspaces import service as workspaces
from tests.factories import add_member, make_project, make_task, make_user, make_workspace, owner_of

# -- activity ---------------------------------------------------------------------------------


def test_activity_records_project_task_and_comment_events(ctx, frozen_clock):
    workspace = make_workspace()
    owner = owner_of(workspace)
    project = make_project(workspace, key="WEB")
    task = make_task(project, title="Ship it", description="x" * 5000)
    frozen_clock.advance(minutes=5)
    tasks.complete_task(owner, task)
    comments.add_comment(owner, task, {"body": "Done!"})
    entries = activity.recent(owner, project)
    assert [e.event for e in entries] == [
        "comment.created",
        "task.completed",
        "task.updated",
        "task.created",
        "project.member_added",
        "project.created",
    ]
    created = entries[3]
    assert created.task_id == task.id and created.actor_id == owner.id
    assert created.data["key"] == "WEB-1" and "description" not in created.data
    assert entries[0].task_id == task.id and entries[0].data["body"] == "Done!"


def test_project_activity_api(api, owner, workspace, project):
    task = api.create_task(owner, project["id"])
    owner.api.post(f"/api/v1/tasks/{task['id']}/complete", expect=200)
    url = f"/api/v1/projects/{project['id']}/activity"
    page = owner.api.get(f"{url}?limit=2", expect=200).get_json()
    assert [e["event"] for e in page["data"]] == ["task.completed", "task.updated"]
    assert page["data"][0]["actor"]["id"] == owner.id
    assert page["data"][0]["created_at"] == "2026-03-02T09:00:00Z"
    rest = owner.api.get(f"{url}?cursor={page['next_cursor']}").get_json()
    assert [e["event"] for e in rest["data"]] == ["task.created", "project.member_added", "project.created"]

    guest = api.add_member(owner, workspace["id"], "guest")
    guest.api.get(url, expect=404)
    api.signup().api.get(url, expect=404)


# -- notifications --------------------------------------------------------------------------------


def test_assignment_mention_and_completion_notifications(ctx):
    workspace = make_workspace()
    owner = owner_of(workspace)
    zoe = add_member(workspace, "member", user=make_user(name="Zoé Faure"))
    marc = add_member(workspace, "member", user=make_user(name="Marc Petit"))
    project = make_project(workspace)

    task = make_task(project, assignee_id=zoe.id)
    tasks.update_task(owner, task, {"assignee_id": owner.id})
    comments.add_comment(owner, task, {"body": f"@zoé @{owner.handle} @{marc.handle} look"})
    tasks.watch_task(marc, task)
    tasks.complete_task(zoe, task)

    zoe_kinds = [n.kind for n in notifications.list_notifications(zoe)]
    assert zoe_kinds == ["mentioned", "assigned"]
    assert [n.kind for n in notifications.list_notifications(marc)] == ["completed", "mentioned"]
    owner_items = notifications.list_notifications(owner)
    assert [n.kind for n in owner_items] == ["completed"]
    assert owner_items[0].actor_id == zoe.id and owner_items[0].task_id == task.id


def test_notifications_respect_visibility_and_membership(ctx):
    workspace = make_workspace()
    owner = owner_of(workspace)
    member = add_member(workspace, "member")
    private = make_project(workspace, private=True)
    task = make_task(private)
    projects.add_member(owner, private, member.id)
    tasks.update_task(owner, task, {"assignee_id": member.id})
    assert notifications.unread_count(member) == 1
    projects.remove_member(owner, private, member.id)
    comments.add_comment(owner, task, {"body": f"@{member.handle}"})
    assert notifications.unread_count(member) == 1
    workspaces.remove_member(owner, workspace, member.id)
    assert notifications.list_notifications(member) == []


def test_notifications_api(api, owner, workspace, project):
    member = api.add_member(owner, workspace["id"], "member")
    task = api.create_task(owner, project["id"], "Review copy", assignee_id=member.id)
    api.create_task(member, project["id"], "Self assigned", assignee_id=member.id)
    body = member.api.get("/api/v1/notifications", expect=200).get_json()
    assert len(body["data"]) == 1 and body["next_cursor"] is None
    item = body["data"][0]
    assert item["kind"] == "assigned" and item["read"] is False
    assert item["task"] == {"id": task["id"], "key": "WEB-1", "title": "Review copy", "project_id": project["id"]}
    assert item["actor"]["id"] == owner.id

    read = member.api.post(f"/api/v1/notifications/{item['id']}/read", expect=200).get_json()
    assert read["read"] is True and read["read_at"] == "2026-03-02T09:00:00Z"
    assert member.api.get("/api/v1/notifications?unread=true").get_json()["data"] == []
    owner.api.post(f"/api/v1/notifications/{item['id']}/read", expect=404)
    assert member.api.post("/api/v1/notifications/read-all", expect=200).get_json() == {"updated": 0}


# -- pages -------------------------------------------------------------------------------------------


def test_pages_render(api, owner, workspace, project, client):
    member = api.add_member(owner, workspace["id"], "member")
    task = api.create_task(owner, project["id"], "Visible on the board", assignee_id=member.id, due_date="2026-03-03")
    client.post("/login", data={"email": member.email, "password": "correct-horse-battery"})
    ws = workspace["id"]
    overview = client.get(f"/w/{ws}/").get_data(as_text=True)
    assert "My open tasks" in overview and "Visible on the board" in overview
    assert "Visible on the board" in client.get(f"/w/{ws}/projects/{project['id']}/board").get_data(as_text=True)
    assert "Website" in client.get(f"/w/{ws}/projects").get_data(as_text=True)
    assert "WEB-1" in client.get(f"/w/{ws}/tasks/{task['id']}").get_data(as_text=True)
    assert "created WEB-1" in client.get(f"/w/{ws}/projects/{project['id']}/activity").get_data(as_text=True)
    assert "assigned WEB-1 Visible on the board to you" in client.get("/notifications").get_data(as_text=True)

    client.post(f"/w/{ws}/tasks/{task['id']}/comments", data={"body": "Looks good"})
    client.post(f"/w/{ws}/tasks/{task['id']}", data={"title": "Renamed", "status": "in_review", "priority": "high"})
    detail = owner.api.get(f"/api/v1/tasks/{task['id']}").get_json()
    assert (detail["title"], detail["status"], detail["priority"]) == ("Renamed", "in_review", "high")
    assert len(owner.api.get(f"/api/v1/tasks/{task['id']}/comments").get_json()["data"]) == 1
    client.post(f"/w/{ws}/projects/{project['id']}/tasks", data={"title": "Quick add"})
    assert owner.api.get(f"/api/v1/workspaces/{ws}/tasks/WEB-2", expect=200).get_json()["title"] == "Quick add"
