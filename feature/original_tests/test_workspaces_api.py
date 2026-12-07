from datetime import timedelta

import pytest

from teamhub.core import events


def ws_url(workspace, suffix=""):
    return f"/api/v1/workspaces/{workspace['id']}{suffix}"


# -- workspaces -------------------------------------------------------------------


def test_create_workspace_makes_creator_owner(api, owner):
    body = api.create_workspace(owner, name="  Design Team ", timezone="America/New_York")
    assert body["name"] == "Design Team"
    assert body["role"] == "owner"
    assert body["timezone"] == "America/New_York"
    assert body["working_days"] == ["mon", "tue", "wed", "thu", "fri"]
    assert body["week_start"] == "mon"
    assert body["locale"] == "en"


def test_create_workspace_defaults_timezone_from_user(api):
    user = api.signup()
    user.api.patch("/api/v1/me", {"timezone": "Asia/Kolkata", "locale": "fr"}, expect=200)
    body = api.create_workspace(user, name="Defaults")
    assert body["timezone"] == "Asia/Kolkata"
    assert body["locale"] == "fr"


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        ({"name": ""}, "name"),
        ({"name": "x"}, "name"),
        ({"name": "A" * 81}, "name"),
        ({"name": "Ok", "timezone": "Moon/Base"}, "timezone"),
        ({"name": "Ok", "locale": "xx"}, "locale"),
    ],
)
def test_create_workspace_validation(owner, payload, field):
    response = owner.api.post("/api/v1/workspaces", payload, expect=422)
    assert field in response.get_json()["error"]["details"]["fields"]


def test_list_workspaces_only_shows_memberships(api, owner, workspace):
    other = api.signup()
    api.create_workspace(other, name="Other")
    second = api.create_workspace(owner, name="Second")
    listing = owner.api.get("/api/v1/workspaces", expect=200).get_json()
    assert [w["name"] for w in listing["data"]] == ["Acme", "Second"]
    page = owner.api.get("/api/v1/workspaces?limit=1", expect=200).get_json()
    assert [w["id"] for w in page["data"]] == [workspace["id"]]
    rest = owner.api.get(f"/api/v1/workspaces?limit=1&cursor={page['next_cursor']}", expect=200).get_json()
    assert [w["id"] for w in rest["data"]] == [second["id"]]
    assert rest["next_cursor"] is None


def test_non_members_get_not_found(api, workspace):
    stranger = api.signup()
    stranger.api.get(ws_url(workspace), expect=404)
    stranger.api.patch(ws_url(workspace), {"name": "Hijack"}, expect=404)
    stranger.api.get(ws_url(workspace, "/members"), expect=404)
    stranger.api.get("/api/v1/workspaces/99999", expect=404)


def test_rename_workspace_emits_event(api, owner, workspace, app):
    with app.app_context():
        with events.capture("workspace.*") as captured:
            body = owner.api.patch(ws_url(workspace), {"name": "Acme Corp"}, expect=200).get_json()
    assert body["name"] == "Acme Corp"
    assert [(e.name, e.data) for e in captured] == [("workspace.updated", {"changes": {"name": ["Acme", "Acme Corp"]}})]


def test_rename_to_same_name_is_a_no_op(owner, workspace, app):
    with app.app_context():
        with events.capture() as captured:
            owner.api.patch(ws_url(workspace), {"name": "Acme"}, expect=200)
    assert captured == []


def test_update_settings(api, owner, workspace, app):
    with app.app_context():
        with events.capture("workspace.settings_changed") as captured:
            body = owner.api.patch(
                ws_url(workspace, "/settings"),
                {
                    "timezone": "Asia/Dubai",
                    "working_days": ["sun", "mon", "tue", "wed", "thu"],
                    "week_start": "sun",
                    "locale": "fr",
                },
                expect=200,
            ).get_json()
    assert body == {
        "timezone": "Asia/Dubai",
        "locale": "fr",
        "working_days": ["mon", "tue", "wed", "thu", "sun"],
        "week_start": "sun",
    }
    (event,) = captured
    assert event.data["changes"]["timezone"] == ["Europe/Paris", "Asia/Dubai"]
    assert event.data["changes"]["week_start"] == ["mon", "sun"]
    assert set(event.data["changes"]) == {"timezone", "working_days", "week_start", "locale"}
    assert owner.api.get(ws_url(workspace, "/settings")).get_json() == body


def test_update_settings_validation(owner, workspace):
    errors = owner.api.patch(
        ws_url(workspace, "/settings"),
        {"timezone": "Nope/Nope", "working_days": [], "week_start": "someday", "name": "x"},
        expect=422,
    ).get_json()["error"]["details"]["fields"]
    assert set(errors) == {"timezone", "working_days", "week_start", "name"}


def test_only_admins_change_workspace(api, owner, workspace):
    member = api.add_member(owner, workspace["id"], "member")
    admin = api.add_member(owner, workspace["id"], "admin")
    member.api.patch(ws_url(workspace), {"name": "Nope"}, expect=403)
    member.api.patch(ws_url(workspace, "/settings"), {"timezone": "UTC"}, expect=403)
    admin.api.patch(ws_url(workspace, "/settings"), {"timezone": "UTC"}, expect=200)
    assert member.api.get(ws_url(workspace, "/settings"), expect=200).get_json()["timezone"] == "UTC"


def test_delete_workspace_is_owner_only_and_soft(api, owner, workspace):
    admin = api.add_member(owner, workspace["id"], "admin")
    admin.api.delete(ws_url(workspace), expect=403)
    owner.api.delete(ws_url(workspace), expect=204)
    owner.api.get(ws_url(workspace), expect=404)
    assert owner.api.get("/api/v1/workspaces").get_json()["data"] == []


# -- invitations ----------------------------------------------------------------------


def test_invitation_flow(api, owner, workspace, app):
    invitee = api.signup(email="new.hire@example.com", name="New Hire")
    with app.app_context():
        with events.capture("member.*") as captured:
            body = api.invite(owner, workspace["id"], "New.Hire@Example.com", "member")
            invitation = body["invitation"]
            assert invitation["email"] == "new.hire@example.com"
            assert invitation["status"] == "pending"
            assert invitation["expires_at"] == "2026-03-09T09:00:00Z"
            assert body["accept_url"] == f"http://localhost/invitations/{body['token']}"

            preview = invitee.api.get(f"/api/v1/invitations/{body['token']}", expect=200).get_json()
            assert preview["workspace"]["name"] == "Acme"
            assert preview["invited_by"] == {"name": "Olivia Owner"}

            accepted = invitee.api.post(f"/api/v1/invitations/{body['token']}/accept", expect=200).get_json()
    assert accepted["workspace"]["id"] == workspace["id"]
    assert accepted["membership"]["role"] == "member"
    assert [e.name for e in captured] == ["member.invited", "member.joined"]
    assert captured[0].data == {"email": "new.hire@example.com", "role": "member"}
    assert captured[1].data == {"user_id": invitee.id, "role": "member"}
    assert captured[1].actor_id == invitee.id

    invitee.api.get(ws_url(workspace), expect=200)
    listing = owner.api.get(ws_url(workspace, "/invitations?status=all")).get_json()["data"]
    assert listing[0]["status"] == "accepted"
    assert owner.api.get(ws_url(workspace, "/invitations")).get_json()["data"] == []


def test_invitation_token_works_only_once(api, owner, workspace):
    invitee = api.signup(email="once@example.com")
    token = api.invite(owner, workspace["id"], "once@example.com")["token"]
    invitee.api.post(f"/api/v1/invitations/{token}/accept", expect=200)
    response = invitee.api.post(f"/api/v1/invitations/{token}/accept", expect=409)
    assert response.get_json()["error"]["details"]["reason"] == "accepted"


def test_invitation_requires_matching_email(api, owner, workspace):
    api.signup(email="intended@example.com")
    someone_else = api.signup(email="someone@example.com")
    token = api.invite(owner, workspace["id"], "intended@example.com")["token"]
    someone_else.api.post(f"/api/v1/invitations/{token}/accept", expect=403)


def test_invitation_expires_after_seven_days(api, owner, workspace, frozen_clock):
    invitee = api.signup(email="late@example.com")
    token = api.invite(owner, workspace["id"], "late@example.com")["token"]
    frozen_clock.advance(timedelta(days=7))
    response = invitee.api.post(f"/api/v1/invitations/{token}/accept", expect=409)
    assert response.get_json()["error"]["details"]["reason"] == "expired"
    # An expired invitation does not block a fresh one.
    api.invite(owner, workspace["id"], "late@example.com")


def test_revoked_invitation_cannot_be_used(api, owner, workspace):
    invitee = api.signup(email="revoked@example.com")
    body = api.invite(owner, workspace["id"], "revoked@example.com")
    owner.api.delete(ws_url(workspace, f"/invitations/{body['invitation']['id']}"), expect=204)
    owner.api.delete(ws_url(workspace, f"/invitations/{body['invitation']['id']}"), expect=409)
    response = invitee.api.post(f"/api/v1/invitations/{body['token']}/accept", expect=409)
    assert response.get_json()["error"]["details"]["reason"] == "revoked"


def test_duplicate_invitations_are_rejected(api, owner, workspace):
    member = api.add_member(owner, workspace["id"])
    owner.api.post(ws_url(workspace, "/invitations"), {"email": member.email, "role": "viewer"}, expect=409)
    api.invite(owner, workspace["id"], "pending@example.com")
    response = owner.api.post(
        ws_url(workspace, "/invitations"), {"email": "PENDING@example.com", "role": "viewer"}, expect=409
    )
    assert "invitation_id" in response.get_json()["error"]["details"]


def test_invitation_validation(owner, workspace):
    errors = owner.api.post(
        ws_url(workspace, "/invitations"), {"email": "nope", "role": "owner"}, expect=422
    ).get_json()["error"]["details"]["fields"]
    assert set(errors) == {"email", "role"}


def test_who_can_invite(api, owner, workspace):
    admin = api.add_member(owner, workspace["id"], "admin")
    member = api.add_member(owner, workspace["id"], "member")
    member.api.post(ws_url(workspace, "/invitations"), {"email": "x@example.com", "role": "member"}, expect=403)
    admin.api.post(ws_url(workspace, "/invitations"), {"email": "x@example.com", "role": "member"}, expect=201)
    admin.api.post(ws_url(workspace, "/invitations"), {"email": "y@example.com", "role": "admin"}, expect=403)
    owner.api.post(ws_url(workspace, "/invitations"), {"email": "y@example.com", "role": "admin"}, expect=201)
    member.api.get(ws_url(workspace, "/invitations"), expect=403)


def test_unknown_invitation_token(api):
    user = api.signup()
    user.api.get("/api/v1/invitations/does-not-exist", expect=404)
    user.api.post("/api/v1/invitations/does-not-exist/accept", expect=404)


def test_invitations_to_deleted_workspace_stop_working(api, owner, workspace):
    invitee = api.signup(email="gone@example.com")
    token = api.invite(owner, workspace["id"], "gone@example.com")["token"]
    owner.api.delete(ws_url(workspace), expect=204)
    invitee.api.post(f"/api/v1/invitations/{token}/accept", expect=404)


# -- members ------------------------------------------------------------------------------


def test_list_members_and_filter_by_role(api, owner, workspace):
    viewer = api.add_member(owner, workspace["id"], "viewer")
    api.add_member(owner, workspace["id"], "member")
    data = owner.api.get(ws_url(workspace, "/members"), expect=200).get_json()["data"]
    assert [m["role"] for m in data] == ["owner", "viewer", "member"]
    assert data[0]["user"]["email"] == "owner@example.com"
    viewers = owner.api.get(ws_url(workspace, "/members?role=viewer")).get_json()["data"]
    assert [m["user"]["id"] for m in viewers] == [viewer.id]
    owner.api.get(ws_url(workspace, "/members?role=emperor"), expect=422)
    single = owner.api.get(ws_url(workspace, f"/members/{viewer.id}"), expect=200).get_json()
    assert single["role"] == "viewer"


def test_guests_cannot_list_members(api, owner, workspace):
    guest = api.add_member(owner, workspace["id"], "guest")
    viewer = api.add_member(owner, workspace["id"], "viewer")
    guest.api.get(ws_url(workspace, "/members"), expect=403)
    guest.api.get(ws_url(workspace, f"/members/{owner.id}"), expect=403)
    viewer.api.get(ws_url(workspace, "/members"), expect=200)
    assert guest.api.get(ws_url(workspace)).get_json()["role"] == "guest"


def test_change_member_role(api, owner, workspace, app):
    member = api.add_member(owner, workspace["id"], "member")
    with app.app_context():
        with events.capture("member.role_changed") as captured:
            body = owner.api.patch(
                ws_url(workspace, f"/members/{member.id}"), {"role": "viewer"}, expect=200
            ).get_json()
    assert body["role"] == "viewer"
    assert captured[0].data == {"user_id": member.id, "old_role": "member", "new_role": "viewer"}


def test_role_change_rules(api, owner, workspace):
    admin = api.add_member(owner, workspace["id"], "admin")
    other_admin = api.add_member(owner, workspace["id"], "admin")
    member = api.add_member(owner, workspace["id"], "member")
    # Nobody changes the owner's role directly.
    admin.api.patch(ws_url(workspace, f"/members/{owner.id}"), {"role": "member"}, expect=403)
    owner.api.patch(ws_url(workspace, f"/members/{owner.id}"), {"role": "admin"}, expect=403)
    # "owner" is not an assignable role.
    owner.api.patch(ws_url(workspace, f"/members/{member.id}"), {"role": "owner"}, expect=422)
    # Admins manage regular roles but not admin rights.
    admin.api.patch(ws_url(workspace, f"/members/{member.id}"), {"role": "guest"}, expect=200)
    admin.api.patch(ws_url(workspace, f"/members/{member.id}"), {"role": "admin"}, expect=403)
    admin.api.patch(ws_url(workspace, f"/members/{other_admin.id}"), {"role": "member"}, expect=403)
    admin.api.patch(ws_url(workspace, f"/members/{admin.id}"), {"role": "member"}, expect=403)
    owner.api.patch(ws_url(workspace, f"/members/{other_admin.id}"), {"role": "member"}, expect=200)
    member.api.patch(ws_url(workspace, f"/members/{other_admin.id}"), {"role": "viewer"}, expect=403)
    owner.api.patch(ws_url(workspace, "/members/99999"), {"role": "viewer"}, expect=404)


def test_remove_member_and_leave(api, owner, workspace, app):
    member = api.add_member(owner, workspace["id"], "member")
    viewer = api.add_member(owner, workspace["id"], "viewer")
    with app.app_context():
        with events.capture("member.removed") as captured:
            owner.api.delete(ws_url(workspace, f"/members/{member.id}"), expect=204)
    assert captured[0].data == {"user_id": member.id}
    member.api.get(ws_url(workspace), expect=404)

    viewer.api.post(ws_url(workspace, "/leave"), expect=204)
    viewer.api.get(ws_url(workspace), expect=404)
    owner.api.post(ws_url(workspace, "/leave"), expect=403)


def test_remove_member_rules(api, owner, workspace):
    admin = api.add_member(owner, workspace["id"], "admin")
    other_admin = api.add_member(owner, workspace["id"], "admin")
    member = api.add_member(owner, workspace["id"], "member")
    viewer = api.add_member(owner, workspace["id"], "viewer")
    member.api.delete(ws_url(workspace, f"/members/{viewer.id}"), expect=403)
    admin.api.delete(ws_url(workspace, f"/members/{owner.id}"), expect=403)
    admin.api.delete(ws_url(workspace, f"/members/{other_admin.id}"), expect=403)
    admin.api.delete(ws_url(workspace, f"/members/{viewer.id}"), expect=204)
    owner.api.delete(ws_url(workspace, f"/members/{other_admin.id}"), expect=204)
    owner.api.delete(ws_url(workspace, f"/members/{viewer.id}"), expect=404)


def test_transfer_ownership(api, owner, workspace, app):
    admin = api.add_member(owner, workspace["id"], "admin")
    admin.api.post(ws_url(workspace, "/transfer"), {"user_id": owner.id}, expect=403)
    with app.app_context():
        with events.capture("member.role_changed") as captured:
            body = owner.api.post(ws_url(workspace, "/transfer"), {"user_id": admin.id}, expect=200).get_json()
    assert body["role"] == "owner"
    assert [(e.data["user_id"], e.data["new_role"]) for e in captured] == [(admin.id, "owner"), (owner.id, "admin")]
    assert owner.api.get(ws_url(workspace)).get_json()["role"] == "admin"
    owner.api.delete(ws_url(workspace), expect=403)
    admin.api.post(ws_url(workspace, "/transfer"), {"user_id": admin.id}, expect=409)
    admin.api.post(ws_url(workspace, "/transfer"), {"user_id": "abc"}, expect=422)
    admin.api.post(ws_url(workspace, "/transfer"), {"user_id": 424242}, expect=404)
