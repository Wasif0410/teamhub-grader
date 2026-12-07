import pytest

from teamhub.core import events
from teamhub.core.errors import Conflict, Forbidden, ValidationError
from teamhub.modules.comments import service
from teamhub.modules.comments.mentions import extract_handles
from teamhub.modules.projects import service as projects
from tests.factories import add_member, make_project, make_task, make_user, make_workspace, owner_of

# -- mention parsing -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "handles"),
    [
        ("@ana can you look?", ["ana"]),
        ("Thanks @Zoé and @ZOÉ!", ["zoé"]),
        ("cc @marie-claire, @bruno.", ["marie-claire", "bruno"]),
        ("(@ana) and @ana again", ["ana"]),
        ("mail ana@example.com or @@ana", []),
        ("trailing dash @bob- here", ["bob"]),
        ("no mentions at all", []),
        ("@ｆｕｌｌｗｉｄｔｈ", ["fullwidth"]),
    ],
)
def test_extract_handles(text, handles):
    assert extract_handles(text) == handles


@pytest.fixture
def thread(ctx):
    workspace = make_workspace()
    owner = owner_of(workspace)
    zoe = add_member(workspace, "member", user=make_user(name="Zoé Faure"))
    marc = add_member(workspace, "member", user=make_user(name="Marc Petit"))
    project = make_project(workspace, key="WEB")
    task = make_task(project)
    return workspace, owner, zoe, marc, project, task


def test_comment_created_event_lists_resolved_mentions(thread):
    workspace, owner, zoe, marc, project, task = thread
    outsider = make_user(name="Olga Outsider")
    body = f"@zoé @ZOÉ @{marc.handle} @{owner.handle} @{outsider.handle} @nobody please review"
    with events.capture("comment.*") as captured:
        comment = service.add_comment(owner, task, {"body": f"  {body}  "})
    assert comment.body == body
    assert comment.mentioned_user_ids == [zoe.id, marc.id]
    assert [(e.name, e.entity_type, e.entity_id) for e in captured] == [("comment.created", "comment", comment.id)]
    assert captured[0].data == {
        "task_id": task.id,
        "project_id": project.id,
        "body": body,
        "mentions": [zoe.id, marc.id],
    }


def test_mentions_skip_people_who_cannot_see_the_project(thread):
    workspace, owner, zoe, _marc, _project, _task = thread
    private = make_project(workspace, private=True)
    guest = add_member(workspace, "guest", user=make_user(name="Gina Guest"))
    task = make_task(private)
    comment = service.add_comment(owner, task, {"body": f"@{zoe.handle} @{guest.handle}"})
    assert comment.mentioned_user_ids == []
    projects.add_member(owner, private, guest.id)
    comment = service.add_comment(owner, task, {"body": f"@{guest.handle}"})
    assert comment.mentioned_user_ids == [guest.id]


def test_comment_validation_and_roles(thread):
    workspace, owner, _zoe, _marc, _project, task = thread
    with pytest.raises(ValidationError):
        service.add_comment(owner, task, {"body": "   "})
    with pytest.raises(ValidationError):
        service.add_comment(owner, task, {"body": "x" * 10001})
    viewer = add_member(workspace, "viewer")
    with pytest.raises(Forbidden):
        service.add_comment(viewer, task, {"body": "Viewers only read"})
    assert service.list_comments(viewer, task) == []


def test_edit_window(thread, frozen_clock):
    _workspace, owner, zoe, marc, _project, task = thread
    comment = service.add_comment(zoe, task, {"body": "First draft"})
    frozen_clock.advance(minutes=14, seconds=59)
    with events.capture("comment.*") as captured:
        service.edit_comment(zoe, comment, {"body": f"Second draft @{marc.handle}"})
        service.edit_comment(zoe, comment, {"body": f"Second draft @{marc.handle}"})
    assert [(e.name, e.data) for e in captured] == [
        ("comment.edited", {"task_id": task.id, "project_id": task.project_id, "body": f"Second draft @{marc.handle}"})
    ]
    assert comment.edited_at is not None and comment.mentioned_user_ids == [marc.id]
    with pytest.raises(Forbidden):
        service.edit_comment(owner, comment, {"body": "Admins cannot rewrite others"})
    frozen_clock.advance(seconds=1)
    with pytest.raises(Forbidden) as excinfo:
        service.edit_comment(zoe, comment, {"body": "Too late"})
    assert excinfo.value.details["reason"] == "edit_window_expired"


def test_delete_rules(thread, frozen_clock):
    workspace, owner, zoe, marc, _project, task = thread
    comment = service.add_comment(zoe, task, {"body": "Mine"})
    with pytest.raises(Forbidden):
        service.delete_comment(marc, comment)
    frozen_clock.advance(days=3)
    with events.capture("comment.deleted") as captured:
        service.delete_comment(zoe, comment)
    assert captured[0].data == {"task_id": task.id, "project_id": task.project_id}
    other = service.add_comment(marc, task, {"body": "Admins may delete this"})
    admin = add_member(workspace, "admin")
    service.delete_comment(admin, other)
    assert service.list_comments(owner, task) == []


def test_archived_projects_freeze_comments(thread):
    _workspace, owner, zoe, _marc, project, task = thread
    comment = service.add_comment(zoe, task, {"body": "Before archiving"})
    projects.archive_project(owner, project)
    for call in (
        lambda: service.add_comment(zoe, task, {"body": "After"}),
        lambda: service.edit_comment(zoe, comment, {"body": "Changed"}),
        lambda: service.delete_comment(owner, comment),
    ):
        with pytest.raises(Conflict):
            call()
    assert [c.body for c in service.list_comments(zoe, task)] == ["Before archiving"]


# -- API ----------------------------------------------------------------------------------------


def comments_url(task):
    return f"/api/v1/tasks/{task['id']}/comments"


def test_comments_api(api, owner, workspace, project, frozen_clock):
    member = api.add_member(owner, workspace["id"], "member", name="Zoé Faure")
    task = api.create_task(owner, project["id"])
    body = owner.api.post(comments_url(task), {"body": "Hello @zoé"}, expect=201).get_json()
    assert body["author"]["id"] == owner.id
    assert [m["id"] for m in body["mentions"]] == [member.id]
    assert body["created_at"] == "2026-03-02T09:00:00Z"
    assert body["editable_until"] == "2026-03-02T09:15:00Z"
    assert body["edited_at"] is None

    frozen_clock.advance(minutes=1)
    member.api.post(comments_url(task), {"body": "Second"}, expect=201)
    frozen_clock.advance(minutes=1)
    member.api.post(comments_url(task), {"body": "Third"}, expect=201)
    page = owner.api.get(f"{comments_url(task)}?limit=2", expect=200).get_json()
    assert [c["body"] for c in page["data"]] == ["Hello @zoé", "Second"]
    rest = owner.api.get(f"{comments_url(task)}?limit=2&cursor={page['next_cursor']}").get_json()
    assert [c["body"] for c in rest["data"]] == ["Third"]

    url = f"/api/v1/comments/{body['id']}"
    edited = owner.api.patch(url, {"body": "Hello again"}, expect=200).get_json()
    assert edited["edited_at"] == "2026-03-02T09:02:00Z" and edited["mentions"] == []
    member.api.patch(url, {"body": "Not mine"}, expect=403)
    member.api.delete(url, expect=403)
    owner.api.patch(url, {"text": "wrong field"}, expect=422)
    frozen_clock.advance(minutes=20)
    response = owner.api.patch(url, {"body": "Late"}, expect=403)
    assert response.get_json()["error"]["details"]["reason"] == "edit_window_expired"
    owner.api.delete(url, expect=204)
    owner.api.get(url, expect=404)
