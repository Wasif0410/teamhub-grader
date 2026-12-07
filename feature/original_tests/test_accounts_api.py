from datetime import timedelta

import pytest

from teamhub.core import clock


def test_signup_returns_user_and_token(api):
    response = api.anonymous.post(
        "/api/v1/auth/signup",
        {
            "email": "  Ana.Silva@Example.com ",
            "name": "Ana Silva",
            "password": "long-enough",
            "timezone": "Europe/Lisbon",
        },
        expect=201,
    )
    body = response.get_json()
    assert body["user"]["email"] == "ana.silva@example.com"
    assert body["user"]["handle"] == "ana"
    assert body["user"]["timezone"] == "Europe/Lisbon"
    assert body["user"]["created_at"] == "2026-03-02T09:00:00Z"
    assert body["token"].startswith("th_")
    me = api.as_user(body["token"]).get("/api/v1/me", expect=200).get_json()
    assert me["id"] == body["user"]["id"]


def test_signup_validation_errors(api):
    response = api.anonymous.post(
        "/api/v1/auth/signup", {"email": "not-an-email", "name": "", "password": "short"}, expect=422
    )
    error = response.get_json()["error"]
    assert error["code"] == "validation_error"
    assert error["details"]["fields"] == {
        "email": "must be a valid email address",
        "name": "is required",
        "password": "must be at least 8 characters",
    }


def test_signup_rejects_duplicate_email_case_insensitively(api):
    api.signup(email="dup@example.com")
    response = api.anonymous.post(
        "/api/v1/auth/signup", {"email": "DUP@example.com", "name": "Again", "password": "long-enough"}, expect=409
    )
    assert response.get_json()["error"]["code"] == "conflict"


def test_handles_are_unique_and_unicode_aware(api):
    first = api.signup(name="Élodie Martin")
    second = api.signup(name="Élodie Durand")
    third = api.signup(name="X", email="zoë.k@example.com")
    assert first.handle == "élodie"
    assert second.handle == "élodie2"
    assert third.handle == "zoëk"


def test_issue_token_with_credentials(api):
    user = api.signup(email="tok@example.com")
    response = api.anonymous.post(
        "/api/v1/auth/tokens",
        {"email": "TOK@example.com", "password": "correct-horse-battery", "name": "CI"},
        expect=201,
    )
    body = response.get_json()
    assert body["token"] != user.token
    assert body["api_token"]["name"] == "CI"
    assert body["api_token"]["prefix"] == body["token"][:9]
    api.as_user(body["token"]).get("/api/v1/me", expect=200)


@pytest.mark.parametrize(
    "payload",
    [
        {"email": "tok@example.com", "password": "wrong-password"},
        {"email": "nobody@example.com", "password": "correct-horse-battery"},
        {"email": "tok@example.com"},
        {},
    ],
)
def test_issue_token_rejects_bad_credentials(api, payload):
    api.signup(email="tok@example.com")
    response = api.anonymous.post("/api/v1/auth/tokens", payload, expect=401)
    assert response.get_json()["error"]["code"] == "invalid_credentials"


def test_requests_without_valid_token_are_unauthorized(api):
    assert api.anonymous.get("/api/v1/me", expect=401).get_json()["error"]["code"] == "unauthorized"
    api.as_user("th_bogus").get("/api/v1/me", expect=401)
    api.anonymous.get("/api/v1/me", headers={"Authorization": "Basic abc"}, expect=401)


def test_list_and_revoke_tokens(api):
    user = api.signup()
    second = api.anonymous.post(
        "/api/v1/auth/tokens", {"email": user.email, "password": "correct-horse-battery", "name": "Laptop"}, expect=201
    ).get_json()
    listing = user.api.get("/api/v1/auth/tokens", expect=200).get_json()
    assert [t["name"] for t in listing["data"]] == ["Laptop", "API token"]
    assert listing["next_cursor"] is None

    user.api.delete(f"/api/v1/auth/tokens/{second['api_token']['id']}", expect=204)
    api.as_user(second["token"]).get("/api/v1/me", expect=401)
    remaining = user.api.get("/api/v1/auth/tokens", expect=200).get_json()["data"]
    assert [t["name"] for t in remaining] == ["API token"]


def test_cannot_revoke_someone_elses_token(api):
    alice = api.signup()
    bob = api.signup()
    token_id = alice.api.get("/api/v1/auth/tokens").get_json()["data"][0]["id"]
    bob.api.delete(f"/api/v1/auth/tokens/{token_id}", expect=404)
    alice.api.get("/api/v1/me", expect=200)


def test_token_usage_is_recorded_but_throttled(api, frozen_clock):
    user = api.signup()
    user.api.get("/api/v1/me", expect=200)
    first_use = user.api.get("/api/v1/auth/tokens").get_json()["data"][0]["last_used_at"]
    assert first_use == "2026-03-02T09:00:00Z"
    frozen_clock.advance(minutes=2)
    user.api.get("/api/v1/me", expect=200)
    assert user.api.get("/api/v1/auth/tokens").get_json()["data"][0]["last_used_at"] == first_use
    frozen_clock.advance(minutes=5)
    user.api.get("/api/v1/me", expect=200)
    assert user.api.get("/api/v1/auth/tokens").get_json()["data"][0]["last_used_at"] == "2026-03-02T09:07:00Z"


def test_update_profile(api):
    user = api.signup(name="Sam Lee")
    body = user.api.patch(
        "/api/v1/me", {"name": "Samantha Lee", "handle": "@SamL", "locale": "fr", "timezone": "Asia/Seoul"}, expect=200
    ).get_json()
    assert body["name"] == "Samantha Lee"
    assert body["handle"] == "saml"
    assert body["locale"] == "fr"
    assert body["timezone"] == "Asia/Seoul"


def test_update_profile_validation(api):
    taken = api.signup(name="Taken")
    user = api.signup()
    response = user.api.patch("/api/v1/me", {"handle": taken.handle}, expect=409)
    assert response.get_json()["error"]["details"]["fields"] == {"handle": "is already taken"}
    errors = user.api.patch(
        "/api/v1/me", {"locale": "de", "timezone": "Nowhere/City", "email": "x@example.com"}, expect=422
    ).get_json()["error"]["details"]["fields"]
    assert set(errors) == {"locale", "timezone", "email"}
    user.api.patch("/api/v1/me", {"handle": "a b"}, expect=422)
    user.api.patch("/api/v1/me", {"handle": "x"}, expect=422)


def test_change_password(api):
    user = api.signup(email="pw@example.com")
    user.api.post(
        "/api/v1/me/password", {"current_password": "nope-nope", "new_password": "another-secret"}, expect=422
    )
    user.api.post(
        "/api/v1/me/password", {"current_password": "correct-horse-battery", "new_password": "short"}, expect=422
    )
    user.api.post(
        "/api/v1/me/password",
        {"current_password": "correct-horse-battery", "new_password": "another-secret"},
        expect=204,
    )
    api.anonymous.post(
        "/api/v1/auth/tokens", {"email": "pw@example.com", "password": "correct-horse-battery"}, expect=401
    )
    api.anonymous.post("/api/v1/auth/tokens", {"email": "pw@example.com", "password": "another-secret"}, expect=201)
    # Existing tokens keep working.
    user.api.get("/api/v1/me", expect=200)


def test_deactivated_users_lose_api_access(api, app):
    user = api.signup()
    with app.app_context():
        from teamhub.core.db import session
        from teamhub.modules.accounts import service

        service.deactivate_user(service.get_user(user.id))
        session.commit()
    user.api.get("/api/v1/me", expect=401)
    api.anonymous.post("/api/v1/auth/tokens", {"email": user.email, "password": "correct-horse-battery"}, expect=401)


def test_session_cookie_api_writes_require_header(client, api):
    user = api.signup(email="cookie@example.com")
    client.post("/login", data={"email": "cookie@example.com", "password": "correct-horse-battery"})
    assert client.get("/api/v1/me").status_code == 200
    assert client.patch("/api/v1/me", json={"name": "Via Cookie"}).status_code == 401
    response = client.patch("/api/v1/me", json={"name": "Via Cookie"}, headers={"X-Requested-With": "fetch"})
    assert response.status_code == 200
    assert response.get_json()["name"] == "Via Cookie"
    assert user.api.get("/api/v1/me").get_json()["name"] == "Via Cookie"


def test_last_login_is_tracked(api, frozen_clock):
    user = api.signup(email="login@example.com")
    assert user.api.get("/api/v1/me").get_json()["last_login_at"] is None
    frozen_clock.advance(timedelta(hours=1))
    api.anonymous.post("/api/v1/auth/tokens", {"email": user.email, "password": "correct-horse-battery"}, expect=201)
    assert user.api.get("/api/v1/me").get_json()["last_login_at"] == "2026-03-02T10:00:00Z"
    assert clock.now().hour == 10
