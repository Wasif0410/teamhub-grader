import pytest

from teamhub.core import jobs
from teamhub.core.errors import Forbidden, NotFound
from teamhub.modules.workspaces import service
from tests.factories import add_member, make_user, make_workspace, owner_of


def test_find_member_by_handle_is_case_insensitive_and_scoped(ctx):
    workspace = make_workspace()
    other = make_workspace()
    zoe = add_member(workspace, user=make_user(name="Zoé Faure"))
    outsider = add_member(other, user=make_user(name="Marc Petit"))
    assert service.find_member_by_handle(workspace.id, "@ZOÉ") == zoe
    assert service.find_member_by_handle(workspace.id, outsider.handle) is None


def test_member_user_ids_and_counts(ctx):
    workspace = make_workspace()
    owner = owner_of(workspace)
    viewer = add_member(workspace, "viewer")
    guest = add_member(workspace, "guest")
    assert service.member_user_ids(workspace.id) == sorted([owner.id, viewer.id, guest.id])
    assert service.member_user_ids(workspace.id, roles=["guest"]) == [guest.id]
    assert service.count_members(workspace.id) == 3
    assert service.count_members(workspace.id, roles=["owner", "admin", "member"]) == 1


def test_get_workspace_for_user_hides_foreign_and_deleted(ctx):
    workspace = make_workspace()
    owner = owner_of(workspace)
    stranger = make_user()
    with pytest.raises(NotFound):
        service.get_workspace_for_user(stranger, workspace.id)
    assert service.get_workspace_for_user(owner, workspace.id) == workspace
    service.delete_workspace(owner, workspace)
    with pytest.raises(NotFound):
        service.get_workspace_for_user(owner, workspace.id)
    assert service.active_workspace_timezones() == []


def test_delete_revokes_pending_invitations(ctx):
    workspace = make_workspace()
    owner = owner_of(workspace)
    invitation, _token = service.invite_member(owner, workspace, email="pending@example.com", role="member")
    service.delete_workspace(owner, workspace)
    assert invitation.status == "revoked"


def test_workspace_source_feeds_periodic_jobs(ctx, app):
    first = make_workspace(timezone="Asia/Tokyo")
    second = make_workspace(timezone="America/Chicago")
    assert service.active_workspace_timezones() == [(first.id, "Asia/Tokyo"), (second.id, "America/Chicago")]
    assert jobs.get_registry(app).workspace_source is service.active_workspace_timezones


def test_working_day_numbers_and_today(ctx):
    workspace = make_workspace(timezone="Pacific/Auckland")
    owner = owner_of(workspace)
    service.update_settings(owner, workspace, {"working_days": "sun,mon,tue,wed,thu"})
    assert workspace.working_day_numbers == (0, 1, 2, 3, 6)
    # 09:00 UTC on Monday is 22:00 on Monday in Auckland (UTC+13 in March).
    assert workspace.today().isoformat() == "2026-03-02"


def test_viewers_cannot_manage_members(ctx):
    workspace = make_workspace()
    viewer = add_member(workspace, "viewer")
    member = add_member(workspace, "member")
    with pytest.raises(Forbidden):
        service.change_member_role(viewer, workspace, member.id, "guest")
    with pytest.raises(Forbidden):
        service.invite_member(viewer, workspace, email="x@example.com", role="viewer")
    assert len(service.list_members(viewer, workspace)) == 3
