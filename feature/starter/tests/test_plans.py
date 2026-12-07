from datetime import timedelta

import pytest

from teamhub.core import events, jobs
from teamhub.core.db import session
from teamhub.core.errors import PlanLimitReached
from teamhub.modules.plans import service as plans
from teamhub.modules.plans.catalog import GB, MB, format_bytes
from teamhub.modules.workspaces import service as workspaces
from tests.factories import add_member, make_user, make_workspace, owner_of


def plan_url(workspace):
    return f"/api/v1/workspaces/{workspace['id']}/plan"


def end_trial(workspace):
    row = plans.subscription_for(workspace)
    row.trial_ends_at = row.trial_started_at
    session.flush()


# -- trials -------------------------------------------------------------------------------


def test_new_workspace_starts_team_trial(ctx):
    with events.capture("plan.*") as captured:
        workspace = make_workspace()
    trial = plans.trial_status(workspace)
    assert trial.active and trial.plan == "team" and trial.days_left == 14
    assert plans.effective_plan(workspace).code == "team"
    assert plans.subscription_for(workspace).plan == "free"
    assert [(e.name, e.data) for e in captured] == [("plan.trial_started", {"ends_at": "2026-03-16T09:00:00Z"})]


def test_trial_falls_back_to_free_at_end(ctx, frozen_clock):
    workspace = make_workspace()
    frozen_clock.advance(days=13, hours=23)
    assert plans.trial_status(workspace).days_left == 1
    frozen_clock.advance(hours=1)
    assert not plans.trial_status(workspace).active
    assert plans.effective_plan(workspace).code == "free"


def test_trial_can_only_be_used_once(ctx):
    workspace = make_workspace()
    with pytest.raises(Exception) as excinfo:
        plans.start_trial(workspace)
    assert excinfo.value.status_code == 409


def test_expire_trials_job_emits_trial_ended_once(ctx, frozen_clock):
    first = make_workspace()
    frozen_clock.advance(days=3)
    second = make_workspace()
    session.commit()

    with events.capture("plan.trial_ended") as captured:
        jobs.run_due_jobs()
        assert captured == []
        frozen_clock.advance(days=11, minutes=1)
        results = jobs.run_due_jobs()
        assert [r.status for r in results if r.name == "plans.expire_trials"] == ["done"]
        assert [e.workspace_id for e in captured] == [first.id]
        frozen_clock.advance(days=3)
        jobs.run_due_jobs()
        assert [e.workspace_id for e in captured] == [first.id, second.id]
        frozen_clock.advance(days=3)
        jobs.run_due_jobs()
        assert len(captured) == 2
    assert plans.subscription_for(first).trial_ended_at is not None


def test_deleted_workspaces_are_skipped_by_trial_expiry(ctx, frozen_clock):
    workspace = make_workspace()
    workspaces.delete_workspace(owner_of(workspace), workspace)
    frozen_clock.advance(days=15)
    assert plans.expire_trials() == []


# -- limits -------------------------------------------------------------------------------


def test_seats_count_owner_admins_and_members_only(ctx):
    workspace = make_workspace()
    add_member(workspace, "admin")
    add_member(workspace, "member")
    add_member(workspace, "viewer")
    add_member(workspace, "guest")
    assert plans.seat_count(workspace.id) == 3
    assert plans.guest_count(workspace.id) == 1
    usage = plans.usage_summary(workspace)
    assert usage["members"] == {"used": 3, "limit": 50}
    assert usage["guests"] == {"used": 1, "limit": None}
    assert usage["projects"] == {"used": 0, "limit": 50}
    assert usage["storage"] == {"used": 0, "limit": 10 * GB}


def test_free_plan_member_limit_blocks_invitations(ctx):
    workspace = make_workspace()
    end_trial(workspace)
    for _ in range(4):
        add_member(workspace, "member")
    owner = owner_of(workspace)
    with pytest.raises(PlanLimitReached) as excinfo:
        workspaces.invite_member(owner, workspace, email="sixth@example.com", role="member")
    assert excinfo.value.details == {"resource": "members", "plan": "free", "limit": 5, "used": 5, "requested": 1}
    # Viewers do not need a seat.
    workspaces.invite_member(owner, workspace, email="viewer@example.com", role="viewer")


def test_pending_seat_invitations_count_against_the_limit(ctx):
    workspace = make_workspace()
    end_trial(workspace)
    owner = owner_of(workspace)
    for n in range(4):
        workspaces.invite_member(owner, workspace, email=f"pending{n}@example.com", role="member")
    with pytest.raises(PlanLimitReached):
        workspaces.invite_member(owner, workspace, email="one-too-many@example.com", role="admin")


def test_accepting_is_rechecked_against_current_plan(ctx):
    workspace = make_workspace()
    owner = owner_of(workspace)
    invitees = [make_user() for _ in range(6)]
    tokens = [workspaces.invite_member(owner, workspace, email=u.email, role="member")[1] for u in invitees]
    plans.change_plan(owner, workspace, "free")  # ends the trial: 5 seats
    for user, token in zip(invitees[:4], tokens[:4], strict=True):
        workspaces.accept_invitation(user, token)
    with pytest.raises(PlanLimitReached):
        workspaces.accept_invitation(invitees[4], tokens[4])


def test_free_plan_allows_three_guests_per_seat(ctx):
    workspace = make_workspace()
    end_trial(workspace)
    for _ in range(3):
        add_member(workspace, "guest")
    assert plans.limit_of(workspace, "guests") == 3
    with pytest.raises(PlanLimitReached) as excinfo:
        workspaces.invite_member(owner_of(workspace), workspace, email="guest4@example.com", role="guest")
    assert excinfo.value.details["resource"] == "guests"
    add_member(workspace, "member")
    assert plans.limit_of(workspace, "guests") == 6
    add_member(workspace, "guest")


def test_role_change_into_a_seat_checks_the_limit(ctx):
    workspace = make_workspace()
    end_trial(workspace)
    for _ in range(4):
        add_member(workspace, "member")
    viewer = add_member(workspace, "viewer")
    with pytest.raises(PlanLimitReached):
        workspaces.change_member_role(owner_of(workspace), workspace, viewer.id, "member")


def test_check_limit_uses_registered_counters(ctx):
    workspace = make_workspace()
    plans.register_usage_counter("projects", lambda workspace_id: 50)
    plans.register_usage_counter("storage", lambda workspace_id: 10 * GB - 10)
    with pytest.raises(PlanLimitReached) as excinfo:
        plans.check_limit(workspace, "projects")
    assert "50 projects" in excinfo.value.message
    plans.check_limit(workspace, "storage", increment=10)
    with pytest.raises(PlanLimitReached):
        plans.check_limit(workspace, "storage", increment=11)
    with pytest.raises(ValueError):
        plans.check_limit(workspace, "widgets")
    with pytest.raises(ValueError):
        plans.register_usage_counter("widgets", lambda workspace_id: 0)


def test_business_plan_has_unlimited_projects(ctx):
    workspace = make_workspace()
    plans.change_plan(owner_of(workspace), workspace, "business")
    plans.register_usage_counter("projects", lambda workspace_id: 10_000)
    plans.check_limit(workspace, "projects")
    assert plans.limit_of(workspace, "members") == 500
    assert not plans.is_over_limit(workspace, "projects")


def test_downgrade_keeps_data_but_reports_overage(ctx):
    workspace = make_workspace()
    for _ in range(6):
        add_member(workspace, "member")
    plans.change_plan(owner_of(workspace), workspace, "free")
    assert plans.seat_count(workspace.id) == 7
    assert plans.is_over_limit(workspace, "members")
    with pytest.raises(PlanLimitReached):
        plans.check_limit(workspace, "members", increment=0)


def test_format_bytes():
    assert format_bytes(100 * MB) == "100 MB"
    assert format_bytes(10 * GB) == "10 GB"
    assert format_bytes(1536) == "1.5 KB"
    assert format_bytes(12) == "12 B"
    assert format_bytes(None) == "unlimited"


# -- API ----------------------------------------------------------------------------------


def test_plan_endpoint(api, owner, workspace):
    body = owner.api.get(plan_url(workspace), expect=200).get_json()
    assert body["plan"]["code"] == "team"
    assert body["base_plan"] == "free"
    assert body["trial"]["active"] is True
    assert body["trial"]["ends_at"] == "2026-03-16T09:00:00Z"
    assert body["usage"]["members"] == {"used": 1, "limit": 50}


def test_plan_catalog_endpoint(owner):
    data = owner.api.get("/api/v1/plans", expect=200).get_json()["data"]
    assert [p["code"] for p in data] == ["free", "team", "business"]
    assert data[0]["limits"] == {"projects": 3, "members": 5, "storage_bytes": 100 * MB, "guests_per_seat": 3}
    assert data[2]["limits"]["projects"] is None


def test_owner_changes_plan_and_ends_trial(api, owner, workspace, app):
    with app.app_context():
        with events.capture("plan.*") as captured:
            body = owner.api.put(plan_url(workspace), {"plan": "business"}, expect=200).get_json()
    assert body["plan"]["code"] == "business"
    assert body["base_plan"] == "business"
    assert body["trial"]["active"] is False
    assert [(e.name, e.data) for e in captured] == [
        ("plan.trial_ended", {}),
        ("plan.changed", {"old_plan": "team", "new_plan": "business"}),
    ]
    owner.api.put(plan_url(workspace), {"plan": "business"}, expect=409)
    owner.api.put(plan_url(workspace), {"plan": "platinum"}, expect=422)


def test_only_owner_changes_plan(api, owner, workspace):
    admin = api.add_member(owner, workspace["id"], "admin")
    admin.api.put(plan_url(workspace), {"plan": "team"}, expect=403)
    admin.api.get(plan_url(workspace), expect=200)


def test_guests_cannot_see_plan(api, owner, workspace):
    guest = api.add_member(owner, workspace["id"], "guest")
    guest.api.get(plan_url(workspace), expect=403)
    api.signup().api.get(plan_url(workspace), expect=404)


def test_plan_limit_error_shape(api, owner, workspace, frozen_clock):
    frozen_clock.advance(timedelta(days=15))
    for _ in range(4):
        api.add_member(owner, workspace["id"], "member")
    response = owner.api.post(
        f"/api/v1/workspaces/{workspace['id']}/invitations", {"email": "x@example.com", "role": "member"}, expect=402
    )
    error = response.get_json()["error"]
    assert error["code"] == "plan_limit_reached"
    assert error["details"]["limit"] == 5
    assert "Free plan allows up to 5 members" in error["message"]
