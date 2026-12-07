"""Correct existing behaviour. These pass on both the clean and the buggy app."""

from datetime import UTC, date, datetime

from conftest import PASSWORD

from teamhub.core import i18n, jobs, security, timeutil
from teamhub.core.db import session as db_session

T0 = datetime(2026, 3, 2, 9, 0, tzinfo=UTC)


def test_signup_returns_profile_and_token(api):
    body = api.post("/auth/signup", json={"email": "Ana@Example.com", "name": "Ana Lima", "password": PASSWORD},
                    expect=201).get_json()
    assert body["user"]["email"] == "ana@example.com"
    assert body["user"]["handle"] == "ana"
    assert body["token"].startswith("th_")
    me = api.get("/me", headers={"Authorization": f"Bearer {body['token']}"}, expect=200).get_json()
    assert me["name"] == "Ana Lima"


def test_duplicate_email_conflicts_case_insensitively(api, owner):
    response = api.post("/auth/signup", json={"email": "OWNER@example.com", "name": "Copy", "password": PASSWORD})
    assert response.status_code == 409
    assert response.get_json()["error"]["code"] == "conflict"


def test_wrong_password_is_unauthorized(api, owner):
    response = api.post("/auth/tokens", json={"email": owner.email, "password": "not-the-password"})
    assert response.status_code == 401
    assert response.get_json()["error"]["code"] == "invalid_credentials"


def test_anonymous_api_request_gets_401_envelope(api):
    response = api.get("/me")
    assert response.status_code == 401
    assert response.get_json()["error"]["code"] == "unauthorized"


def test_short_password_rejected(api):
    response = api.post("/auth/signup", json={"email": "s@example.com", "name": "Short", "password": "abc"})
    assert response.status_code == 422
    assert "password" in response.get_json()["error"]["details"]["fields"]


def test_create_workspace_defaults(api, owner, workspace):
    assert workspace["role"] == "owner"
    assert workspace["timezone"] == "Europe/Paris"
    assert workspace["working_days"] == ["mon", "tue", "wed", "thu", "fri"]
    assert workspace["week_start"] == "mon"


def test_non_member_gets_404(api, owner, workspace):
    stranger = api.signup()
    response = api.get(f"/workspaces/{workspace['id']}", stranger)
    assert response.status_code == 404
    assert response.get_json()["error"]["code"] == "not_found"


def test_member_and_viewer_list_members(api, owner, workspace):
    ws_id = workspace["id"]
    member = api.add_member(owner, ws_id, "member")
    viewer = api.add_member(owner, ws_id, "viewer")
    for user in (member, viewer):
        body = api.get(f"/workspaces/{ws_id}/members", user, expect=200).get_json()
        assert {m["user"]["id"] for m in body["data"]} == {owner.id, member.id, viewer.id}
        assert body["next_cursor"] is None


def test_viewer_cannot_invite(api, owner, workspace):
    viewer = api.add_member(owner, workspace["id"], "viewer")
    assert api.invite(viewer, workspace["id"], "x@example.com", "member", expect=None).status_code == 403


def test_member_cannot_change_settings_or_roles(api, owner, workspace):
    ws_id = workspace["id"]
    member = api.add_member(owner, ws_id, "member")
    other = api.add_member(owner, ws_id, "viewer")
    assert api.patch(f"/workspaces/{ws_id}/settings", member, json={"locale": "fr"}).status_code == 403
    assert api.patch(f"/workspaces/{ws_id}/members/{other.id}", member, json={"role": "member"}).status_code == 403


def test_admin_cannot_promote_to_admin(api, owner, workspace):
    ws_id = workspace["id"]
    admin = api.add_member(owner, ws_id, "admin")
    member = api.add_member(owner, ws_id, "member")
    assert api.patch(f"/workspaces/{ws_id}/members/{member.id}", admin, json={"role": "admin"}).status_code == 403
    body = api.patch(f"/workspaces/{ws_id}/members/{member.id}", admin, json={"role": "viewer"}, expect=200)
    assert body.get_json()["role"] == "viewer"


def test_update_settings(api, owner, workspace):
    ws_id = workspace["id"]
    body = api.patch(f"/workspaces/{ws_id}/settings", owner,
                     json={"working_days": ["mon", "tue", "thu"], "week_start": "sun", "timezone": "Asia/Tokyo"},
                     expect=200).get_json()
    assert body["working_days"] == ["mon", "tue", "thu"]
    assert body["week_start"] == "sun"
    assert body["timezone"] == "Asia/Tokyo"
    bad = api.patch(f"/workspaces/{ws_id}/settings", owner, json={"timezone": "Mars/Olympus"})
    assert bad.status_code == 422


def test_invitation_preview_and_wrong_email(api, owner, workspace):
    invitee = api.signup()
    intruder = api.signup()
    token = api.invite_token(owner, workspace["id"], invitee.email, "member")
    preview = api.get(f"/invitations/{token}", invitee, expect=200).get_json()
    assert preview["workspace"]["name"] == "Acme"
    assert preview["status"] == "pending"
    assert api.accept(intruder, token, expect=None).status_code == 403
    api.accept(invitee, token, expect=200)


def test_revoked_invitation_cannot_be_accepted(api, owner, workspace):
    ws_id = workspace["id"]
    invitee = api.signup()
    body = api.invite(owner, ws_id, invitee.email, "member").get_json()
    api.delete(f"/workspaces/{ws_id}/invitations/{body['invitation']['id']}", owner, expect=204)
    response = api.accept(invitee, body["token"], expect=None)
    assert response.status_code == 409
    assert response.get_json()["error"]["details"]["reason"] == "revoked"


def test_duplicate_pending_invitation_conflicts(api, owner, workspace):
    api.invite(owner, workspace["id"], "twice@example.com", "member")
    assert api.invite(owner, workspace["id"], "twice@example.com", "viewer", expect=None).status_code == 409


def test_invitation_valid_before_expiry(api, owner, workspace, frozen):
    invitee = api.signup()
    token = api.invite_token(owner, workspace["id"], invitee.email, "member")
    frozen.advance(days=6, hours=23)
    api.accept(invitee, token, expect=200)


def test_transfer_ownership(api, owner, workspace):
    ws_id = workspace["id"]
    admin = api.add_member(owner, ws_id, "admin")
    body = api.post(f"/workspaces/{ws_id}/transfer", owner, json={"user_id": admin.id}, expect=200).get_json()
    assert body["role"] == "owner"
    me = api.get(f"/workspaces/{ws_id}/members/{owner.id}", admin, expect=200).get_json()
    assert me["role"] == "admin"


def test_leave_rules(api, owner, workspace):
    ws_id = workspace["id"]
    member = api.add_member(owner, ws_id, "member")
    assert api.post(f"/workspaces/{ws_id}/leave", owner).status_code == 403
    api.post(f"/workspaces/{ws_id}/leave", member, expect=204)
    assert api.get(f"/workspaces/{ws_id}", member).status_code == 404


def test_delete_workspace(api, owner, workspace):
    ws_id = workspace["id"]
    admin = api.add_member(owner, ws_id, "admin")
    assert api.delete(f"/workspaces/{ws_id}", admin).status_code == 403
    api.delete(f"/workspaces/{ws_id}", owner, expect=204)
    assert api.get(f"/workspaces/{ws_id}", owner).status_code == 404





def test_bad_pagination_parameters(api, owner, workspace):
    assert api.get("/workspaces?cursor=garbage", owner).status_code == 422
    assert api.get("/workspaces?limit=abc", owner).status_code == 422
    body = api.get("/workspaces?limit=5", owner, expect=200).get_json()
    assert [w["id"] for w in body["data"]] == [workspace["id"]]



def test_timeutil_helpers():
    friday = date(2026, 3, 6)
    assert timeutil.add_working_days(friday, 1) == date(2026, 3, 9)
    assert timeutil.add_working_days(date(2026, 3, 9), -1) == friday
    assert timeutil.start_of_day(date(2026, 3, 2), "Europe/Paris") == datetime(2026, 3, 1, 23, 0, tzinfo=UTC)
    assert timeutil.end_of_day(date(2026, 3, 2), "Europe/Paris") == datetime(2026, 3, 2, 23, 0, tzinfo=UTC)
    assert timeutil.working_days_between(date(2026, 3, 2), date(2026, 3, 16)) == 10
    assert timeutil.parse_working_days("fri,mon") == (0, 4)
    try:
        timeutil.parse_date("2026-3-1")
    except ValueError:
        pass
    else:
        raise AssertionError("parse_date accepted a non-padded date")


def test_translations(app):
    with app.app_context():
        assert i18n.t("auth.invalid_credentials", locale="fr") == "E-mail ou mot de passe incorrect."
        assert i18n.t("auth.invalid_credentials", locale="en") == "Invalid email or password."
        assert i18n.t("no.such.key", locale="fr") == "no.such.key"


def test_jobs_success_and_unknown_handler(app):
    calls = []
    with app.app_context():
        jobs.register_handler("grader.ok", lambda payload: calls.append(payload))
        ok_id = jobs.enqueue("grader.ok", {"n": 1}).id
        unknown_id = jobs.enqueue("grader.nobody").id
        db_session.commit()
        results = {r.job_id: r for r in jobs.run_due_jobs(T0)}
        assert results[ok_id].status == "done"
        assert results[unknown_id].status == "failed"
        assert calls == [{"n": 1}]


def test_session_cookie_reads_and_header_writes(app, api, owner, workspace):
    web = app.test_client()
    with web.session_transaction() as sess:
        sess["user_id"] = owner.id
    assert web.get("/api/v1/me").get_json()["id"] == owner.id
    assert web.post("/api/v1/workspaces", json={"name": "Via cookie"}).status_code == 401
    created = web.post("/api/v1/workspaces", json={"name": "Via cookie"}, headers={"X-Requested-With": "fetch"})
    assert created.status_code == 201


def test_token_list_and_profile_update(api, owner):
    api.post("/auth/tokens", json={"email": owner.email, "password": PASSWORD, "name": "CI"}, expect=201)
    tokens = api.get("/auth/tokens", owner, expect=200).get_json()["data"]
    assert [t["name"] for t in tokens] == ["CI", "API token"]
    body = api.patch("/me", owner, json={"locale": "fr", "timezone": "Europe/Paris"}, expect=200).get_json()
    assert (body["locale"], body["timezone"]) == ("fr", "Europe/Paris")
    assert api.patch("/me", owner, json={"email": "new@example.com"}).status_code == 422


def test_handle_conflicts_with_another_user(api, owner):
    other = api.signup(name="Bruno Lefevre")
    response = api.patch("/me", other, json={"handle": owner.handle})
    assert response.status_code == 409


def test_rename_workspace_and_validation(api, owner, workspace):
    ws_id = workspace["id"]
    body = api.patch(f"/workspaces/{ws_id}", owner, json={"name": "Acme Labs"}, expect=200).get_json()
    assert body["name"] == "Acme Labs"
    assert api.patch(f"/workspaces/{ws_id}", owner, json={"name": "A"}).status_code == 422
    assert api.post("/workspaces", owner, json={"name": "Tz", "timezone": "Nowhere/City"}).status_code == 422


def test_safe_redirect_basics():
    assert security.is_safe_redirect("/account")
    assert not security.is_safe_redirect("https://evil.example.com/")
    assert not security.is_safe_redirect("relative/path")
    assert not security.is_safe_redirect(None)
