import pytest

from teamhub.core import security
from teamhub.core.db import session
from teamhub.modules.accounts import service


def login(client, email, password="correct-horse-battery", **extra):
    return client.post("/login", data={"email": email, "password": password, **extra})


def test_login_page_renders(client):
    response = client.get("/login")
    assert response.status_code == 200
    assert b"Sign in to Teamhub" in response.data


def test_signup_flow_logs_in_and_redirects_to_workspaces(client):
    response = client.post(
        "/signup",
        data={"email": "new@example.com", "name": "New Person", "password": "long-enough", "timezone": "Europe/Berlin"},
    )
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/workspaces")
    page = client.get("/workspaces")
    assert page.status_code == 200
    assert b"New Person" in page.data


def test_signup_shows_field_errors(client):
    response = client.post("/signup", data={"email": "bad", "name": "", "password": "x"})
    assert response.status_code == 422
    assert b"must be a valid email address" in response.data
    assert b"must be at least 8 characters" in response.data


def test_login_with_bad_password(client, api):
    api.signup(email="who@example.com")
    response = login(client, "who@example.com", "wrong-password")
    assert response.status_code == 401
    assert b"Invalid email or password." in response.data


def test_login_redirects_to_safe_next_only(client, api):
    api.signup(email="next@example.com")
    response = login(client, "next@example.com", next="/account")
    assert response.headers["Location"].endswith("/account")
    client.post("/logout")
    response = login(client, "next@example.com", next="https://evil.example.com/")
    assert response.headers["Location"] == "/"


def test_protected_pages_redirect_to_login(client):
    response = client.get("/account")
    assert response.status_code == 302
    assert "/login?next=/account" in response.headers["Location"]


def test_logout_clears_session(client, api):
    api.signup(email="bye@example.com")
    login(client, "bye@example.com")
    assert client.get("/account").status_code == 200
    client.post("/logout")
    assert client.get("/account").status_code == 302


def test_account_page_updates_profile(client, api):
    user = api.signup(email="me@example.com", name="Me Myself")
    login(client, "me@example.com")
    response = client.post(
        "/account", data={"name": "Me Again", "handle": "me_again", "locale": "fr", "timezone": "Europe/Paris"}
    )
    assert response.status_code == 302
    profile = user.api.get("/api/v1/me").get_json()
    assert (profile["name"], profile["handle"], profile["locale"]) == ("Me Again", "me_again", "fr")
    page = client.get("/account")
    assert b"Votre compte" in page.data


def test_account_page_creates_and_shows_token_once(client, api):
    api.signup(email="tokens@example.com")
    login(client, "tokens@example.com")
    response = client.post("/account/tokens", data={"name": "Deploy bot"})
    assert response.status_code == 302
    first = client.get("/account").get_data(as_text=True)
    assert "Deploy bot" in first
    assert "Copy your new token now" in first
    second = client.get("/account").get_data(as_text=True)
    assert "Copy your new token now" not in second


@pytest.mark.parametrize("app_config", [{"CSRF_ENABLED": True}])
def test_forms_require_csrf_token_when_enabled(client, api, app_config):
    api.signup(email="csrf@example.com")
    response = client.post("/login", data={"email": "csrf@example.com", "password": "correct-horse-battery"})
    assert response.status_code == 400
    page = client.get("/login").get_data(as_text=True)
    token = page.split('name="csrf_token" value="')[1].split('"')[0]
    response = client.post(
        "/login", data={"email": "csrf@example.com", "password": "correct-horse-battery", "csrf_token": token}
    )
    assert response.status_code == 302


def test_password_is_rehashed_with_stronger_settings(ctx, app):
    user = service.signup(email="old@example.com", name="Old Hash", password="long-enough")
    user.password_hash = security.hash_password("long-enough", iterations=10)
    session.flush()
    service.authenticate("old@example.com", "long-enough")
    assert user.password_hash.startswith(f"pbkdf2_sha256${app.config['PASSWORD_HASH_ITERATIONS']}$")
    assert security.verify_password("long-enough", user.password_hash)
