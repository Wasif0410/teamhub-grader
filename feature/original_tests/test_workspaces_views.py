import pytest


@pytest.fixture
def browser(client, api, owner):
    """A test client signed in as the workspace owner."""
    client.post("/login", data={"email": owner.email, "password": "correct-horse-battery"})
    return client


def test_home_redirects_to_only_workspace(browser, workspace):
    response = browser.get("/")
    assert response.status_code == 302
    assert response.headers["Location"].endswith(f"/w/{workspace['id']}/")


def test_home_without_workspaces_goes_to_list(client, api):
    api.signup(email="lonely@example.com")
    client.post("/login", data={"email": "lonely@example.com", "password": "correct-horse-battery"})
    assert client.get("/").headers["Location"].endswith("/workspaces")
    page = client.get("/workspaces").get_data(as_text=True)
    assert "No workspaces yet" in page


def test_anonymous_home_goes_to_login(client):
    assert client.get("/").headers["Location"].endswith("/login")


def test_create_workspace_from_ui(browser):
    response = browser.post("/workspaces", data={"name": "From the UI", "timezone": "Europe/Rome"})
    assert response.status_code == 302
    page = browser.get(response.headers["Location"]).get_data(as_text=True)
    assert "From the UI" in page
    assert "Your Team trial ends in 14 day(s)." in page


def test_create_workspace_form_errors(browser):
    response = browser.post("/workspaces", data={"name": "x"})
    assert response.status_code == 422
    assert b"must be at least 2 characters" in response.data


def test_overview_shows_navigation_by_role(browser, api, owner, workspace, client):
    page = browser.get(f"/w/{workspace['id']}/").get_data(as_text=True)
    for label in ("Overview", "Members", "Plan &amp; usage", "Settings"):
        assert label in page

    guest = api.add_member(owner, workspace["id"], "guest")
    other = client.application.test_client()
    other.post("/login", data={"email": guest.email, "password": "correct-horse-battery"})
    guest_page = other.get(f"/w/{workspace['id']}/").get_data(as_text=True)
    assert "Overview" in guest_page
    assert "Plan &amp; usage" not in guest_page
    assert f'href="/w/{workspace["id"]}/settings/members"' not in guest_page


def test_workspace_pages_hide_other_tenants(browser, api):
    stranger = api.signup()
    foreign = api.create_workspace(stranger, name="Foreign")
    assert browser.get(f"/w/{foreign['id']}/").status_code == 404
    assert browser.get(f"/w/{foreign['id']}/settings").status_code == 404


def test_settings_page_updates_workspace(browser, owner, workspace):
    url = f"/w/{workspace['id']}/settings"
    assert browser.get(url).status_code == 200
    response = browser.post(
        url,
        data={
            "name": "Acme Labs",
            "timezone": "Asia/Tokyo",
            "locale": "fr",
            "working_days": ["mon", "tue", "wed"],
            "week_start": "sun",
        },
    )
    assert response.status_code == 302
    settings = owner.api.get(f"/api/v1/workspaces/{workspace['id']}").get_json()
    assert settings["name"] == "Acme Labs"
    assert settings["working_days"] == ["mon", "tue", "wed"]
    assert settings["week_start"] == "sun"
    page = browser.get(url).get_data(as_text=True)
    assert "Paramètres de l&#39;espace" in page


def test_settings_page_rejects_empty_working_days(browser, owner, workspace):
    response = browser.post(
        f"/w/{workspace['id']}/settings",
        data={"name": "Acme", "timezone": "UTC", "locale": "en", "week_start": "mon"},
    )
    assert response.status_code == 422
    assert owner.api.get(f"/api/v1/workspaces/{workspace['id']}").get_json()["timezone"] == "Europe/Paris"


def test_members_can_not_open_settings(api, owner, workspace, client):
    member = api.add_member(owner, workspace["id"], "member")
    client.post("/login", data={"email": member.email, "password": "correct-horse-battery"})
    response = client.get(f"/w/{workspace['id']}/settings")
    assert response.status_code == 302
    assert response.headers["Location"].endswith(f"/w/{workspace['id']}/")


def test_invite_from_members_page_shows_link(browser, workspace):
    url = f"/w/{workspace['id']}/settings/members"
    response = browser.post(
        f"/w/{workspace['id']}/settings/invitations", data={"email": "ui@example.com", "role": "viewer"}
    )
    assert response.status_code == 302
    page = browser.get(url).get_data(as_text=True)
    assert "Share this link with ui@example.com" in page
    assert "http://localhost/invitations/" in page
    # Shown once only.
    assert "Share this link" not in browser.get(url).get_data(as_text=True)


def test_accept_invitation_in_browser(api, owner, workspace, client):
    invitee = api.signup(email="joiner@example.com")
    token = api.invite(owner, workspace["id"], "joiner@example.com", "member")["token"]
    landing = client.get(f"/invitations/{token}").get_data(as_text=True)
    assert "Sign in or create an account with joiner@example.com" in landing

    client.post("/login", data={"email": invitee.email, "password": "correct-horse-battery"})
    page = client.get(f"/invitations/{token}").get_data(as_text=True)
    assert "Join Acme" in page
    response = client.post(f"/invitations/{token}/accept")
    assert response.headers["Location"].endswith(f"/w/{workspace['id']}/")
    assert invitee.api.get(f"/api/v1/workspaces/{workspace['id']}").status_code == 200


def test_unknown_invitation_page(client):
    response = client.get("/invitations/nope")
    assert response.status_code == 404
    assert b"Invitation not found" in response.data


def test_change_role_and_remove_from_members_page(browser, api, owner, workspace):
    member = api.add_member(owner, workspace["id"], "member")
    base = f"/w/{workspace['id']}/settings/members/{member.id}"
    browser.post(f"{base}/role", data={"role": "viewer"})
    assert owner.api.get(f"/api/v1/workspaces/{workspace['id']}/members/{member.id}").get_json()["role"] == "viewer"
    browser.post(f"{base}/remove")
    owner.api.get(f"/api/v1/workspaces/{workspace['id']}/members/{member.id}", expect=404)


def test_plan_page(browser, workspace):
    page = browser.get(f"/w/{workspace['id']}/settings/plan").get_data(as_text=True)
    assert "Team trial: 14 day(s) left." in page
    response = browser.post(f"/w/{workspace['id']}/settings/plan", data={"plan": "business"})
    assert response.status_code == 302
    page = browser.get(f"/w/{workspace['id']}/settings/plan").get_data(as_text=True)
    assert "The workspace is now on the Business plan." in page


def test_delete_workspace_requires_typed_name(browser, owner, workspace):
    url = f"/w/{workspace['id']}/delete"
    browser.post(url, data={"confirm_name": "acme"})
    owner.api.get(f"/api/v1/workspaces/{workspace['id']}", expect=200)
    response = browser.post(url, data={"confirm_name": "Acme"})
    assert response.headers["Location"].endswith("/workspaces")
    owner.api.get(f"/api/v1/workspaces/{workspace['id']}", expect=404)
