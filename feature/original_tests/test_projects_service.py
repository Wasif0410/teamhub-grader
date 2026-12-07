import pytest

from teamhub.core import events
from teamhub.core.db import session
from teamhub.core.errors import Conflict, Forbidden, NotFound, PlanLimitReached, ValidationError
from teamhub.modules.plans import service as plans
from teamhub.modules.projects import service
from teamhub.modules.workspaces import service as workspaces
from tests.factories import add_member, make_project, make_workspace, owner_of


def end_trial(workspace):
    row = plans.subscription_for(workspace)
    row.trial_ends_at = row.trial_started_at
    session.flush()


@pytest.fixture
def team(ctx):
    """A workspace with one member of each role and a public and a private project."""
    workspace = make_workspace()
    people = {"owner": owner_of(workspace)}
    for role in ("admin", "member", "viewer", "guest"):
        people[role] = add_member(workspace, role)
    people["other_member"] = add_member(workspace, "member")
    public = make_project(workspace, name="Website", key="WEB")
    private = make_project(workspace, people["member"], name="Payroll", key="PAY", private=True)
    return workspace, people, public, private


# -- visibility ----------------------------------------------------------------------


def test_visible_project_ids_by_role(team):
    workspace, people, public, private = team
    assert service.visible_project_ids(people["owner"], workspace.id) == [public.id, private.id]
    assert service.visible_project_ids(people["admin"], workspace.id) == [public.id, private.id]
    assert service.visible_project_ids(people["member"], workspace.id) == [public.id, private.id]
    assert service.visible_project_ids(people["other_member"], workspace.id) == [public.id]
    assert service.visible_project_ids(people["viewer"], workspace.id) == [public.id]
    assert service.visible_project_ids(people["guest"], workspace.id) == []


def test_guests_see_only_projects_they_were_added_to(team):
    workspace, people, public, private = team
    service.add_member(people["member"], private, people["guest"].id)
    assert service.visible_project_ids(people["guest"], workspace.id) == [private.id]
    assert service.can_view_project(people["guest"], private)
    assert not service.can_view_project(people["guest"], public)
    with pytest.raises(NotFound):
        service.get_visible_project(people["guest"], public.id)


def test_visible_project_ids_can_skip_archived_projects(team):
    workspace, people, public, private = team
    service.archive_project(people["owner"], public)
    assert service.visible_project_ids(people["viewer"], workspace.id) == [public.id]
    assert service.visible_project_ids(people["viewer"], workspace.id, include_archived=False) == []


def test_users_who_can_view(team):
    workspace, people, public, private = team
    service.add_member(people["owner"], public, people["guest"].id)
    public_ids = {user.id for user in service.users_who_can_view(public)}
    assert public_ids == {u.id for u in people.values()}
    private_ids = {user.id for user in service.users_who_can_view(private)}
    assert private_ids == {people["owner"].id, people["admin"].id, people["member"].id}


def test_leaving_the_workspace_drops_project_memberships(team):
    workspace, people, _public, private = team
    service.add_member(people["member"], private, people["guest"].id)
    workspaces.remove_member(people["owner"], workspace, people["guest"].id)
    assert people["guest"].id not in service.member_user_ids(private.id)


# -- create / update ------------------------------------------------------------------


@pytest.mark.parametrize("key", ["A", "TOOLONG", "W3B", "WÉB", "W-B", ""])
def test_project_key_must_be_two_to_six_letters(ctx, key):
    workspace = make_workspace()
    with pytest.raises(ValidationError) as excinfo:
        service.create_project(owner_of(workspace), workspace, {"name": "Website", "key": key})
    assert "key" in excinfo.value.details["fields"]


def test_project_key_is_unique_per_workspace(ctx):
    workspace = make_workspace()
    make_project(workspace, key="WEB")
    with pytest.raises(Conflict) as excinfo:
        make_project(workspace, key="web")
    assert excinfo.value.details["fields"] == {"key": "is already used by another project"}
    assert make_project(make_workspace(), key="WEB").key == "WEB"


def test_viewers_and_guests_cannot_create_projects(ctx):
    workspace = make_workspace()
    for role in ("viewer", "guest"):
        with pytest.raises(Forbidden):
            make_project(workspace, add_member(workspace, role))
    assert make_project(workspace, add_member(workspace, "member")).created_by_id is not None


def test_update_project_records_changes(ctx):
    workspace = make_workspace()
    owner = owner_of(workspace)
    project = make_project(workspace, name="Website", key="WEB")
    with events.capture("project.updated") as captured:
        service.update_project(owner, project, {"name": "Website 2", "key": "SITE", "private": False})
    assert captured[0].data == {"changes": {"name": ["Website", "Website 2"], "key": ["WEB", "SITE"]}}
    with events.capture("project.updated") as captured:
        service.update_project(owner, project, {"name": "Website 2"})
    assert captured == []


def test_only_admins_and_the_creator_manage_a_project(ctx):
    workspace = make_workspace()
    creator = add_member(workspace, "member")
    colleague = add_member(workspace, "member")
    project = make_project(workspace, creator)
    service.update_project(creator, project, {"description": "Ours"})
    with pytest.raises(Forbidden):
        service.update_project(colleague, project, {"description": "Mine now"})
    with pytest.raises(Forbidden):
        service.archive_project(colleague, project)
    with pytest.raises(Forbidden):
        service.add_member(colleague, project, colleague.id)


# -- plan limit -------------------------------------------------------------------------


def test_project_limit_counts_active_projects_only(ctx):
    workspace = make_workspace()
    owner = owner_of(workspace)
    end_trial(workspace)
    first, _second, _third = (make_project(workspace) for _ in range(3))
    assert plans.usage_of(workspace, "projects") == 3
    with pytest.raises(PlanLimitReached) as excinfo:
        make_project(workspace)
    assert excinfo.value.details == {"resource": "projects", "plan": "free", "limit": 3, "used": 3, "requested": 1}

    service.archive_project(owner, first)
    assert plans.usage_of(workspace, "projects") == 2
    fourth = make_project(workspace)
    with pytest.raises(PlanLimitReached):
        service.unarchive_project(owner, first)
    service.archive_project(owner, fourth)
    service.unarchive_project(owner, first)
    assert not first.is_archived


# -- archive / delete --------------------------------------------------------------------


def test_archived_projects_are_read_only(ctx):
    workspace = make_workspace()
    owner = owner_of(workspace)
    project = make_project(workspace)
    with events.capture("project.*") as captured:
        service.archive_project(owner, project)
    assert [e.name for e in captured] == ["project.archived"]
    with pytest.raises(Conflict) as excinfo:
        service.update_project(owner, project, {"name": "Renamed"})
    assert excinfo.value.details["reason"] == "archived"
    with pytest.raises(Conflict):
        service.add_member(owner, project, add_member(workspace).id)
    with pytest.raises(Conflict):
        service.archive_project(owner, project)
    with events.capture("project.*") as captured:
        service.unarchive_project(owner, project)
    assert [e.name for e in captured] == ["project.unarchived"]
    with pytest.raises(Conflict):
        service.unarchive_project(owner, project)


# -- members ---------------------------------------------------------------------------


def test_project_members(ctx):
    workspace = make_workspace()
    owner = owner_of(workspace)
    project = make_project(workspace, private=True)
    guest = add_member(workspace, "guest")
    with events.capture("project.*") as captured:
        service.add_member(owner, project, guest.id)
        with pytest.raises(Conflict):
            service.add_member(owner, project, guest.id)
        service.remove_member(owner, project, guest.id)
    assert [(e.name, e.data) for e in captured] == [
        ("project.member_added", {"user_id": guest.id}),
        ("project.member_removed", {"user_id": guest.id}),
    ]
    with pytest.raises(NotFound):
        service.remove_member(owner, project, guest.id)
    stranger = add_member(make_workspace())
    with pytest.raises(ValidationError):
        service.add_member(owner, project, stranger.id)
