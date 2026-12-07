from datetime import date

import pytest

from teamhub.core import events
from teamhub.core.db import session
from teamhub.core.errors import Conflict, Forbidden, ValidationError
from teamhub.modules.projects import service as projects
from teamhub.modules.tasks import dashboard, labels, ordering, service
from teamhub.modules.workspaces import service as workspaces
from tests.factories import add_member, make_label, make_project, make_task, make_workspace, owner_of


@pytest.fixture
def setup(ctx):
    workspace = make_workspace()
    owner = owner_of(workspace)
    project = make_project(workspace, name="Website", key="WEB")
    return workspace, owner, project


def names(captured):
    return [event.name for event in captured]


# -- creation ----------------------------------------------------------------------------


def test_task_numbers_are_sequential_and_never_reused(setup):
    workspace, owner, project = setup
    first, second = make_task(project), make_task(project)
    assert (first.key, second.key) == ("WEB-1", "WEB-2")
    service.delete_task(owner, second)
    assert make_task(project).key == "WEB-3"
    other = make_project(workspace, key="APP")
    assert make_task(other).key == "APP-1"


def test_create_task_emits_created_and_assigned(setup):
    workspace, owner, project = setup
    dev = add_member(workspace, "member")
    bug = make_label(workspace, "bug")
    with events.capture("task.*") as captured:
        task = service.create_task(
            owner,
            project,
            {
                "title": "  Fix login ",
                "description": "Steps to reproduce",
                "assignee_id": dev.id,
                "due_date": "2026-03-06",
                "priority": "high",
                "label_ids": [bug.id],
            },
        )
    assert names(captured) == ["task.created", "task.assigned"]
    assert captured[0].data == {
        "project_id": project.id,
        "key": "WEB-1",
        "title": "Fix login",
        "description": "Steps to reproduce",
        "assignee_id": dev.id,
        "due_date": "2026-03-06",
        "priority": "high",
        "status": "todo",
        "label_ids": [bug.id],
        "parent_id": None,
    }
    assert captured[1].data == {
        "project_id": project.id,
        "key": "WEB-1",
        "title": "Fix login",
        "old_assignee_id": None,
        "assignee_id": dev.id,
    }
    assert captured[0].entity_type == "task" and captured[0].entity_id == task.id
    assert task.watcher_ids == sorted([owner.id, dev.id])


def test_new_tasks_go_to_the_bottom_of_their_column(setup):
    _workspace, _owner, project = setup
    a, b = make_task(project), make_task(project)
    done = make_task(project, status="done")
    assert (a.position, b.position) == (ordering.GAP, 2 * ordering.GAP)
    assert done.position == ordering.GAP
    assert done.completed_at is not None


@pytest.mark.parametrize(
    ("data", "field"),
    [
        ({"title": ""}, "title"),
        ({"title": "x" * 201}, "title"),
        ({"title": "Ok", "status": "blocked"}, "status"),
        ({"title": "Ok", "priority": "critical"}, "priority"),
        ({"title": "Ok", "due_date": "06/03/2026"}, "due_date"),
        ({"title": "Ok", "estimate": -1}, "estimate"),
        ({"title": "Ok", "estimate": 1001}, "estimate"),
        ({"title": "Ok", "label_ids": "1,2"}, "label_ids"),
        ({"title": "Ok", "start_date": "2026-03-10", "due_date": "2026-03-09"}, "start_date"),
        ({"title": "Ok", "label_ids": [999]}, "label_ids"),
        ({"title": "Ok", "assignee_id": 999}, "assignee_id"),
        ({"title": "Ok", "colour": "red"}, "colour"),
    ],
)
def test_create_task_validation(setup, data, field):
    _workspace, owner, project = setup
    with pytest.raises(ValidationError) as excinfo:
        service.create_task(owner, project, data)
    assert field in excinfo.value.details["fields"]


def test_assignee_must_see_the_project(setup):
    workspace, owner, _project = setup
    private = make_project(workspace, private=True)
    member, guest = add_member(workspace, "member"), add_member(workspace, "guest")
    outsider = add_member(make_workspace())
    for person in (member, guest, outsider):
        with pytest.raises(ValidationError):
            make_task(private, assignee_id=person.id)
    projects.add_member(owner, private, guest.id)
    assert make_task(private, assignee_id=guest.id).assignee_id == guest.id


# -- permissions ---------------------------------------------------------------------------


def test_roles_and_task_permissions(setup):
    workspace, owner, project = setup
    viewer, guest, member = (add_member(workspace, role) for role in ("viewer", "guest", "member"))
    with pytest.raises(Forbidden):
        make_task(project, viewer)
    with pytest.raises(Forbidden):
        make_task(project, guest)
    projects.add_member(owner, project, guest.id)
    guest_task = make_task(project, guest)
    owner_task = make_task(project)
    service.update_task(member, owner_task, {"priority": "low"})
    with pytest.raises(Forbidden):
        service.delete_task(member, owner_task)
    service.delete_task(guest, guest_task)
    service.delete_task(owner, owner_task)


def test_archived_project_tasks_are_read_only(setup):
    _workspace, owner, project = setup
    task = make_task(project)
    projects.archive_project(owner, project)
    for call in (
        lambda: make_task(project),
        lambda: service.update_task(owner, task, {"title": "New"}),
        lambda: service.complete_task(owner, task),
        lambda: service.delete_task(owner, task),
        lambda: service.reorder_task(owner, task, {}),
    ):
        with pytest.raises(Conflict) as excinfo:
            call()
        assert excinfo.value.details["reason"] == "archived"


# -- updates and events -------------------------------------------------------------------------


def test_update_records_old_and_new_values(setup):
    workspace, owner, project = setup
    task = make_task(project, title="Draft", due_date="2026-03-05")
    with events.capture("task.*") as captured:
        service.update_task(owner, task, {"title": "Final", "due_date": None, "estimate": 3, "priority": "none"})
    assert names(captured) == ["task.updated"]
    assert captured[0].data == {
        "project_id": project.id,
        "key": "WEB-1",
        "changes": {"title": ["Draft", "Final"], "due_date": ["2026-03-05", None], "estimate": [None, 3]},
    }
    with events.capture("task.*") as captured:
        service.update_task(owner, task, {"title": "Final"})
    assert captured == []


def test_reassignment_emits_assigned_and_auto_watches(setup):
    workspace, owner, project = setup
    first, second = add_member(workspace), add_member(workspace)
    task = make_task(project, assignee_id=first.id)
    with events.capture("task.*") as captured:
        service.update_task(owner, task, {"assignee_id": second.id})
    assert names(captured) == ["task.updated", "task.assigned"]
    assert captured[0].data["changes"] == {"assignee_id": [first.id, second.id]}
    assert captured[1].data["old_assignee_id"] == first.id
    assert captured[1].data["assignee_id"] == second.id
    assert second.id in task.watcher_ids and first.id in task.watcher_ids
    with events.capture("task.assigned") as captured:
        service.update_task(owner, task, {"assignee_id": None})
    assert captured[0].data["assignee_id"] is None


def test_completed_at_follows_done_transitions(setup, frozen_clock):
    _workspace, owner, project = setup
    task = make_task(project, assignee_id=owner.id)
    service.update_task(owner, task, {"status": "in_progress"})
    assert task.completed_at is None
    frozen_clock.advance(hours=2)
    with events.capture("task.*") as captured:
        service.complete_task(owner, task)
    assert names(captured) == ["task.updated", "task.completed"]
    assert captured[1].data == {"project_id": project.id, "key": "WEB-1", "title": task.title, "assignee_id": owner.id}
    assert task.completed_at.isoformat() == "2026-03-02T11:00:00+00:00"
    with pytest.raises(Conflict):
        service.complete_task(owner, task)

    with events.capture("task.*") as captured:
        service.reopen_task(owner, task)
    assert names(captured) == ["task.updated", "task.reopened"]
    assert captured[0].data["changes"] == {"status": ["done", "todo"]}
    assert task.status == "todo" and task.completed_at is None
    with pytest.raises(Conflict):
        service.reopen_task(owner, task)


def test_label_changes_are_sorted_lists(setup):
    workspace, owner, project = setup
    a, b, c = make_label(workspace, "a"), make_label(workspace, "b"), make_label(workspace, "c")
    task = make_task(project, label_ids=[b.id, a.id])
    with events.capture("task.updated") as captured:
        service.update_task(owner, task, {"label_ids": [c.id, a.id]})
    assert captured[0].data["changes"] == {"label_ids": [[a.id, b.id], [a.id, c.id]]}
    assert [label.name for label in task.labels] == ["a", "c"]
    service.update_task(owner, task, {"label_ids": None})
    assert task.labels == []


# -- board ordering --------------------------------------------------------------------------------


def column_keys(project, status="todo"):
    return [t.key for t in service.board_columns(owner_of(project.workspace), project)[status]]


def test_reorder_within_and_across_columns(setup):
    _workspace, owner, project = setup
    a, b, c = make_task(project), make_task(project), make_task(project)
    service.reorder_task(owner, c, {"after_id": a.id, "before_id": b.id})
    assert column_keys(project) == ["WEB-1", "WEB-3", "WEB-2"]
    service.reorder_task(owner, b, {"before_id": a.id})
    assert column_keys(project) == ["WEB-2", "WEB-1", "WEB-3"]
    with events.capture("task.*") as captured:
        service.reorder_task(owner, a, {"after_id": c.id})
    assert captured == []
    assert column_keys(project) == ["WEB-2", "WEB-3", "WEB-1"]

    with events.capture("task.*") as captured:
        service.reorder_task(owner, c, {"status": "done"})
    assert names(captured) == ["task.updated", "task.completed"]
    assert column_keys(project, "done") == ["WEB-3"] and c.completed_at is not None


def test_reorder_rebalances_crowded_columns(setup):
    _workspace, owner, project = setup
    a, b, c = make_task(project), make_task(project), make_task(project)
    a.position, b.position = 1.0, 1.0 + ordering.MIN_GAP / 2
    session.flush()
    service.reorder_task(owner, c, {"after_id": a.id, "before_id": b.id})
    assert column_keys(project) == ["WEB-1", "WEB-3", "WEB-2"]
    assert (a.position, b.position) == (ordering.GAP, 2 * ordering.GAP)
    assert c.position == 1.5 * ordering.GAP


def test_reorder_validation(setup):
    workspace, owner, project = setup
    a, b = make_task(project), make_task(project)
    done = make_task(project, status="done")
    elsewhere = make_task(make_project(workspace))
    bad = [
        {"after_id": a.id},
        {"after_id": done.id},
        {"after_id": elsewhere.id},
        {"after_id": b.id, "before_id": done.id},
        {"status": "nope"},
        {"position": 3},
    ]
    for data in bad:
        with pytest.raises(ValidationError):
            service.reorder_task(owner, a, data)
    c = make_task(project)
    with pytest.raises(ValidationError):
        service.reorder_task(owner, c, {"after_id": b.id, "before_id": a.id})


# -- labels ---------------------------------------------------------------------------------------------


def test_labels_lifecycle(setup):
    workspace, owner, project = setup
    with events.capture("label.*") as captured:
        bug = labels.create_label(owner, workspace, {"name": "Bug", "color": "#C4320A"})
        auto = labels.create_label(owner, workspace, {"name": "Docs"})
    assert bug.color == "#c4320a" and auto.color == labels.PALETTE[1]
    with pytest.raises(Conflict):
        labels.create_label(owner, workspace, {"name": "bug"})
    with pytest.raises(ValidationError):
        labels.create_label(owner, workspace, {"name": "Red", "color": "red"})
    task = make_task(project, label_ids=[bug.id, auto.id])
    with events.capture("label.*") as deleted:
        labels.delete_label(owner, bug)
    assert [(e.name, e.data) for e in captured + deleted] == [
        ("label.created", {"name": "Bug", "color": "#c4320a"}),
        ("label.created", {"name": "Docs", "color": labels.PALETTE[1]}),
        ("label.deleted", {"name": "Bug"}),
    ]
    assert task.label_ids == [auto.id]


# -- filters and sorting -----------------------------------------------------------------------------------


def listed(owner, project, **args):
    query, keys, descending = service.project_tasks_query(owner, project, args)
    order = [k.column.desc() if descending else k.column.asc() for k in keys]
    return [t.key for t in session.scalars(query.order_by(*order))]


def test_filters(setup):
    workspace, owner, project = setup
    dev = add_member(workspace, "member")
    bug = make_label(workspace, "bug")
    make_task(project, title="Login button broken", label_ids=[bug.id], priority="urgent", due_date="2026-03-03")
    make_task(project, title="Pricing page", assignee_id=owner.id, status="in_review", due_date="2026-03-10")
    make_task(project, title="Footer links", description="the LOGIN link too", assignee_id=dev.id, priority="low")
    assert listed(owner, project, status="in_review,todo") == ["WEB-1", "WEB-2", "WEB-3"]
    assert listed(owner, project, status="todo") == ["WEB-1", "WEB-3"]
    assert listed(owner, project, assignee="me") == ["WEB-2"]
    assert listed(owner, project, assignee="none") == ["WEB-1"]
    assert listed(owner, project, assignee=str(dev.id)) == ["WEB-3"]
    assert listed(owner, project, label=str(bug.id)) == ["WEB-1"]
    assert listed(owner, project, priority="urgent,low") == ["WEB-1", "WEB-3"]
    assert listed(owner, project, due_before="2026-03-03") == ["WEB-1"]
    assert listed(owner, project, due_after="2026-03-04", due_before="2026-03-10") == ["WEB-2"]
    assert listed(owner, project, q="login") == ["WEB-1", "WEB-3"]
    assert listed(owner, project, q="web-2") == ["WEB-2"]
    assert listed(owner, project, q="100%") == []


@pytest.mark.parametrize(
    ("args", "field"),
    [
        ({"status": "todo,blocked"}, "status"),
        ({"assignee": "someone"}, "assignee"),
        ({"label": "1,x"}, "label"),
        ({"due_before": "tomorrow"}, "due_before"),
        ({"due_after": "2026-03-10", "due_before": "2026-03-01"}, "due_after"),
        ({"sort": "title"}, "sort"),
    ],
)
def test_filter_validation(setup, args, field):
    _workspace, owner, project = setup
    with pytest.raises(ValidationError) as excinfo:
        listed(owner, project, **args)
    assert field in excinfo.value.details["fields"]


def test_sorting(setup):
    _workspace, owner, project = setup
    make_task(project, priority="low", due_date="2026-03-09")
    make_task(project, priority="urgent")
    make_task(project, priority="medium", due_date="2026-03-04")
    make_task(project, priority="none")
    assert listed(owner, project, sort="priority") == ["WEB-2", "WEB-3", "WEB-1", "WEB-4"]
    assert listed(owner, project, sort="-priority") == ["WEB-4", "WEB-1", "WEB-3", "WEB-2"]
    assert listed(owner, project, sort="due_date") == ["WEB-3", "WEB-1", "WEB-2", "WEB-4"]
    assert listed(owner, project, sort="created_at") == ["WEB-4", "WEB-3", "WEB-2", "WEB-1"]


# -- watchers, due soon and the dashboard ----------------------------------------------------------------------


def test_leaving_the_workspace_stops_watching(setup):
    workspace, owner, project = setup
    member = add_member(workspace, "member")
    task = make_task(project, member)
    workspaces.remove_member(owner, workspace, member.id)
    assert service.watcher_ids(task.id) == []


def test_due_soon_uses_workspace_working_days(ctx, frozen_clock):
    workspace = make_workspace(timezone="Asia/Tokyo")
    project = make_project(workspace)
    # 2026-03-06 09:00 UTC is Friday 18:00 in Tokyo; two working days later is Tuesday.
    frozen_clock.set("2026-03-06T09:00:00Z")
    assert service.due_soon_cutoff(workspace) == date(2026, 3, 10)
    # At 15:00 UTC it is already Saturday in Tokyo.
    frozen_clock.set("2026-03-06T15:00:00Z")
    assert workspace.today() == date(2026, 3, 7)
    assert service.due_soon_cutoff(workspace) == date(2026, 3, 10)
    six_days = {"working_days": ["mon", "tue", "wed", "thu", "fri", "sat"]}
    workspaces.update_settings(owner_of(workspace), workspace, six_days)
    assert service.due_soon_cutoff(workspace) == date(2026, 3, 10)
    task = make_task(project, due_date="2026-03-10")
    assert service.is_due_soon(task, workspace)
    service.complete_task(owner_of(workspace), task)
    assert not service.is_due_soon(task, workspace)


def test_dashboard(setup):
    workspace, owner, project = setup
    member = add_member(workspace, "member")
    private = make_project(workspace, key="SEC", private=True)
    make_task(project, title="Mine overdue", assignee_id=member.id, due_date="2026-02-27")
    make_task(project, title="Mine later", assignee_id=member.id, due_date="2026-03-20", priority="urgent")
    make_task(project, title="Due Wednesday", due_date="2026-03-04")
    make_task(project, title="Done already", assignee_id=member.id, status="done", due_date="2026-03-03")
    make_task(private, title="Secret", due_date="2026-03-03")
    archived = make_project(workspace, key="OLD")
    make_task(archived, title="Archived", assignee_id=member.id)
    projects.archive_project(owner, archived)

    board = dashboard.build(member, workspace)
    assert [t.title for t in board.my_tasks] == ["Mine overdue", "Mine later"]
    assert [t.title for t in board.due_soon] == ["Mine overdue", "Due Wednesday"]
    assert board.due_soon_until == date(2026, 3, 4)
    assert (board.open_count, board.overdue_count, board.my_open_count) == (3, 1, 2)
    assert board.recently_updated[0].title != "Secret"
    assert "Secret" in [t.title for t in dashboard.build(owner, workspace).due_soon]
