"""One hidden test per planted bug. Each passes on the clean app and fails when its bug is present."""

from datetime import UTC, date, datetime, timedelta

from conftest import PASSWORD, Api

from teamhub import create_app
from teamhub.core import clock, i18n, jobs, security, timeutil
from teamhub.core.db import init_db
from teamhub.core.db import session as db_session

# ---------------------------------------------------------------------------
# core: pagination, security, validation, errors
# ---------------------------------------------------------------------------


def test_bug_01_limit_zero_rejected(api, owner, workspace):
    response = api.get("/workspaces?limit=0", owner)
    assert response.status_code == 422
    assert "limit" in response.get_json()["error"]["details"]["fields"]


def test_bug_02_cursor_pagination_returns_every_row_once(api, owner):
    created = [api.create_workspace(owner, name=f"Team {i}")["id"] for i in range(5)]
    seen = []
    cursor = None
    for _ in range(10):
        path = "/workspaces?limit=2" + (f"&cursor={cursor}" if cursor else "")
        body = api.get(path, owner, expect=200).get_json()
        seen.extend(item["id"] for item in body["data"])
        cursor = body["next_cursor"]
        if not cursor:
            break
    assert seen == sorted(created)


def test_bug_03_bearer_scheme_is_case_insensitive(api, owner):
    for scheme in ("bearer", "BEARER"):
        response = api.get("/me", headers={"Authorization": f"{scheme} {owner.token}"})
        assert response.status_code == 200, scheme
        assert response.get_json()["id"] == owner.id


def test_bug_04_session_api_delete_needs_header(app, api, owner, workspace):
    web = app.test_client()
    with web.session_transaction() as sess:
        sess["user_id"] = owner.id
    assert web.get("/api/v1/me").status_code == 200
    ws_id = workspace["id"]
    assert web.patch(f"/api/v1/workspaces/{ws_id}", json={"name": "Hijacked"}).status_code == 401
    assert web.delete(f"/api/v1/workspaces/{ws_id}").status_code == 401
    body = api.get(f"/workspaces/{ws_id}", owner, expect=200).get_json()
    assert body["name"] == "Acme"


def test_bug_05_protocol_relative_redirects_are_unsafe():
    assert security.is_safe_redirect("/w/1/")
    assert not security.is_safe_redirect("//evil.example/steal")
    assert not security.is_safe_redirect("///evil.example/steal")


def test_bug_06_email_without_domain_dot_rejected(api):
    response = api.post("/auth/signup", json={"email": "bob@localhost", "name": "Bob", "password": PASSWORD})
    assert response.status_code == 422
    assert "email" in response.get_json()["error"]["details"]["fields"]


def test_bug_07_login_email_is_trimmed_and_case_insensitive(api, owner):
    response = api.post("/auth/tokens", json={"email": "  Owner@Example.COM ", "password": PASSWORD})
    assert response.status_code == 201
    assert response.get_json()["token"]


def test_bug_08_strings_at_max_length_are_accepted(api, owner):
    name = "W" * 80
    body = api.create_workspace(owner, name=name)
    assert body["name"] == name
    response = api.patch("/me", owner, json={"name": "N" * 120})
    assert response.status_code == 200
    assert response.get_json()["name"] == "N" * 120


def test_bug_09_text_is_nfc_normalized(api):
    decomposed = api.signup(name="Zoé Martin")
    assert decomposed.name == "Zoé Martin"
    composed = api.signup(name="Renée Dubois")
    assert composed.name == "Renée Dubois"


def test_bug_10_method_not_allowed_error_code(api):
    response = api.put("/auth/signup", json={})
    assert response.status_code == 405
    assert response.get_json()["error"]["code"] == "method_not_allowed"


# ---------------------------------------------------------------------------
# core: clock, timeutil
# ---------------------------------------------------------------------------


def test_bug_11_today_in_uses_the_timezone():
    with clock.freeze("2026-03-02T23:30:00Z"):
        assert clock.today_in("Asia/Tokyo") == date(2026, 3, 3)
        assert clock.today_in("UTC") == date(2026, 3, 2)
    with clock.freeze("2026-03-03T03:00:00Z"):
        assert clock.today_in("America/Los_Angeles") == date(2026, 3, 2)


def test_bug_12_end_of_day_across_dst_changes():
    assert timeutil.end_of_day(date(2026, 3, 29), "Europe/Paris") == datetime(2026, 3, 29, 22, 0, tzinfo=UTC)
    assert timeutil.end_of_day(date(2026, 10, 25), "Europe/Paris") == datetime(2026, 10, 25, 23, 0, tzinfo=UTC)
    assert timeutil.end_of_day(date(2026, 3, 30), "Europe/Paris") == datetime(2026, 3, 30, 22, 0, tzinfo=UTC)


def test_bug_13_working_days_between_counts_start_exclusive_end_inclusive():
    friday, saturday, monday = date(2026, 3, 6), date(2026, 3, 7), date(2026, 3, 9)
    assert timeutil.working_days_between(saturday, monday) == 1
    assert timeutil.working_days_between(friday, saturday) == 0
    assert timeutil.working_days_between(friday, monday) == 1


def test_bug_14_add_working_days_from_a_weekend():
    saturday, sunday = date(2026, 3, 7), date(2026, 3, 8)
    assert timeutil.add_working_days(saturday, 1) == date(2026, 3, 9)
    assert timeutil.add_working_days(sunday, 2) == date(2026, 3, 10)
    assert timeutil.add_working_days(saturday, 0) == saturday


# ---------------------------------------------------------------------------
# core: jobs
# ---------------------------------------------------------------------------

T0 = datetime(2026, 3, 2, 9, 0, tzinfo=UTC)


def _failing(payload):
    raise RuntimeError("boom")


def _job_results(results, name):
    return [r for r in results if r.name == name]


def test_bug_15_first_retry_after_base_delay(app):
    with app.app_context():
        jobs.register_handler("grader.fail", _failing)
        job_id = jobs.enqueue("grader.fail").id
        db_session.commit()
        first = _job_results(jobs.run_due_jobs(T0), "grader.fail")
        assert [r.status for r in first] == ["queued"]
        job = db_session.get(jobs.Job, job_id)
        assert job.run_at == T0 + timedelta(seconds=60)
        assert _job_results(jobs.run_due_jobs(T0 + timedelta(seconds=59)), "grader.fail") == []
        again = _job_results(jobs.run_due_jobs(T0 + timedelta(seconds=60)), "grader.fail")
        assert [r.attempts for r in again] == [2]


def test_bug_16_job_fails_after_max_attempts(app):
    with app.app_context():
        jobs.register_handler("grader.fail", _failing)
        job_id = jobs.enqueue("grader.fail", max_attempts=2).id
        db_session.commit()
        jobs.run_due_jobs(T0)
        second = _job_results(jobs.run_due_jobs(T0 + timedelta(hours=2)), "grader.fail")
        assert [(r.status, r.attempts) for r in second] == [("failed", 2)]
        assert _job_results(jobs.run_due_jobs(T0 + timedelta(hours=5)), "grader.fail") == []
        job = db_session.get(jobs.Job, job_id)
        assert job.status == "failed"
        assert job.attempts == 2


def test_bug_17_daily_job_runs_at_workspace_local_time(app, api, owner):
    ws = api.create_workspace(owner, name="Tokyo team", timezone="Asia/Tokyo")
    seen = []

    def handler(payload):
        if payload.get("workspace_id") == ws["id"]:
            seen.append(payload["local_date"])

    with app.app_context():
        jobs.register_periodic("grader.daily", "daily@08:00", handler, per_workspace_tz=True)
        jobs.run_due_jobs(datetime(2026, 3, 3, 0, 30, tzinfo=UTC))  # 09:30 in Tokyo
        assert seen == ["2026-03-03"]
        jobs.run_due_jobs(datetime(2026, 3, 3, 22, 0, tzinfo=UTC))  # 07:00 on the 4th in Tokyo
        assert seen == ["2026-03-03"]
        jobs.run_due_jobs(datetime(2026, 3, 3, 23, 30, tzinfo=UTC))  # 08:30 on the 4th in Tokyo
        assert seen == ["2026-03-03", "2026-03-04"]


def test_bug_18_default_locale_setting_is_honoured(frozen):
    app = create_app({"TESTING": True, "DEFAULT_LOCALE": "fr"})
    init_db(app)
    api = Api(app.test_client())
    user = api.signup(email="fr@example.com", name="Fabienne Roux")
    ws = api.create_workspace(user, name="Atelier")
    assert ws["locale"] == "fr"
    with app.app_context():
        assert i18n.default_locale() == "fr"


# ---------------------------------------------------------------------------
# accounts
# ---------------------------------------------------------------------------


def test_bug_19_handle_is_nfkc_normalized(api, owner):
    response = api.patch("/me", owner, json={"handle": "Ｊｏｈｎ_Doe"})
    assert response.status_code == 200
    assert response.get_json()["handle"] == "john_doe"


def test_bug_20_revoked_token_stops_working(api, owner):
    body = api.post("/auth/tokens", json={"email": owner.email, "password": PASSWORD}, expect=201).get_json()
    second, second_id = body["token"], body["api_token"]["id"]
    api.get("/me", headers={"Authorization": f"Bearer {second}"}, expect=200)
    api.delete(f"/auth/tokens/{second_id}", owner, expect=204)
    assert api.get("/me", headers={"Authorization": f"Bearer {second}"}).status_code == 401
    api.get("/me", owner, expect=200)


def test_bug_21_password_of_exactly_minimum_length_accepted(api):
    response = api.post("/auth/signup", json={"email": "min@example.com", "name": "Min Len", "password": "abcdefgh"})
    assert response.status_code == 201


def test_bug_22_two_letter_first_name_is_a_valid_handle(api):
    user = api.signup(email="shoes@example.com", name="Al Bundy")
    assert user.handle == "al"


# ---------------------------------------------------------------------------
# workspaces and more jobs
# ---------------------------------------------------------------------------


def test_bug_23_guest_cannot_list_members(api, owner, workspace):
    guest = api.add_member(owner, workspace["id"], "guest")
    assert api.get(f"/workspaces/{workspace['id']}/members", guest).status_code == 403
    assert api.get(f"/workspaces/{workspace['id']}/members/{owner.id}", guest).status_code == 403


def test_bug_24_cannot_revoke_invitation_of_another_workspace(api, owner, workspace):
    body = api.invite(owner, workspace["id"], "target@example.com", "member").get_json()
    invitation_id = body["invitation"]["id"]
    other_owner = api.signup()
    other_ws = api.create_workspace(other_owner, name="Other")
    response = api.delete(f"/workspaces/{other_ws['id']}/invitations/{invitation_id}", other_owner)
    assert response.status_code == 404
    listed = api.get(f"/workspaces/{workspace['id']}/invitations", owner, expect=200).get_json()["data"]
    assert [(i["id"], i["status"]) for i in listed] == [(invitation_id, "pending")]


def test_bug_25_daily_job_runs_once_per_local_day(app, api, owner):
    ws = api.create_workspace(owner, name="Tokyo team", timezone="Asia/Tokyo")
    seen = []

    def handler(payload):
        if payload.get("workspace_id") == ws["id"]:
            seen.append(payload["local_date"])

    with app.app_context():
        jobs.register_periodic("grader.digest", "daily@08:00", handler, per_workspace_tz=True)
        jobs.run_due_jobs(datetime(2026, 3, 2, 23, 30, tzinfo=UTC))  # 08:30 on the 3rd in Tokyo
        assert seen == ["2026-03-03"]
        jobs.run_due_jobs(datetime(2026, 3, 3, 10, 0, tzinfo=UTC))  # 19:00 on the 3rd in Tokyo
        assert seen == ["2026-03-03"]
        jobs.run_due_jobs(datetime(2026, 3, 4, 10, 0, tzinfo=UTC))  # 19:00 on the 4th in Tokyo
        assert seen == ["2026-03-03", "2026-03-04"]


def test_bug_26_revoked_invitation_does_not_block_a_new_one(api, owner, workspace):
    ws_id = workspace["id"]
    body = api.invite(owner, ws_id, "again@example.com", "member").get_json()
    api.delete(f"/workspaces/{ws_id}/invitations/{body['invitation']['id']}", owner, expect=204)
    fresh = api.invite(owner, ws_id, "again@example.com", "viewer", expect=None)
    assert fresh.status_code == 201
    pending = api.get(f"/workspaces/{ws_id}/invitations", owner, expect=200).get_json()["data"]
    assert [i["role"] for i in pending] == ["viewer"]


def test_bug_27_creator_loses_access_after_leaving(api, owner, workspace):
    ws_id = workspace["id"]
    admin = api.add_member(owner, ws_id, "admin")
    api.post(f"/workspaces/{ws_id}/transfer", owner, json={"user_id": admin.id}, expect=200)
    api.post(f"/workspaces/{ws_id}/leave", owner, expect=204)
    assert api.get(f"/workspaces/{ws_id}", owner).status_code == 404
    assert api.get(f"/workspaces/{ws_id}/settings", owner).status_code == 404
    assert api.get(f"/workspaces/{ws_id}", admin).status_code == 200


def test_bug_28_working_days_with_spaces(api, owner, workspace):
    ws_id = workspace["id"]
    body = api.patch(f"/workspaces/{ws_id}/settings", owner, json={"working_days": "mon, wed, fri"})
    assert body.status_code == 200
    assert body.get_json()["working_days"] == ["mon", "wed", "fri"]
    body = api.patch(f"/workspaces/{ws_id}/settings", owner, json={"working_days": [" tue", "Thu "]})
    assert body.status_code == 200
    assert body.get_json()["working_days"] == ["tue", "thu"]


def test_bug_29_parse_datetime_returns_utc():
    parsed = timeutil.parse_datetime("2026-03-02T10:00:00+01:00")
    assert parsed.tzinfo == UTC
    assert (parsed.hour, parsed.minute) == (9, 0)
    with clock.freeze("2026-03-02T18:00:00+09:00"):
        assert clock.now().tzinfo == UTC
        assert clock.now().hour == 9


def test_bug_30_saving_own_handle_is_allowed(api, owner):
    response = api.patch("/me", owner, json={"handle": owner.handle, "name": "Olivia O."})
    assert response.status_code == 200
    assert response.get_json()["handle"] == owner.handle