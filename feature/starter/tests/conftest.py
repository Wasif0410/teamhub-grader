"""Shared fixtures.

The schema is built once per session with ``init_db`` into a template SQLite
file; each test gets its own copy, so tests are isolated and fast. The clock is
frozen for every test at ``FROZEN_AT`` (a Monday morning, UTC).

Two styles of tests are supported:

* API tests use the ``api`` fixture, which drives the Flask test client the
  way an external client would (signup, tokens, workspaces, invitations).
* Service tests use the ``ctx`` fixture (an active request context) together
  with ``tests.factories``.
"""

import shutil
from collections.abc import Iterator
from dataclasses import dataclass, field
from itertools import count
from pathlib import Path
from typing import Any

import pytest
from flask import Flask
from flask.testing import FlaskClient

from teamhub import create_app
from teamhub.core import clock, db
from teamhub.core.db import init_db

FROZEN_AT = "2026-03-02T09:00:00Z"
DEFAULT_PASSWORD = "correct-horse-battery"


def _config(path: Path, **overrides: Any) -> dict[str, Any]:
    return {"TESTING": True, "DATABASE_URL": f"sqlite:///{path.as_posix()}", **overrides}


@pytest.fixture(scope="session")
def template_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("schema") / "template.db"
    app = create_app(_config(path))
    with clock.freeze(FROZEN_AT):
        init_db(app)
    db.dispose(app)
    return path


@pytest.fixture(autouse=True)
def frozen_clock() -> Iterator[clock.FrozenClock]:
    with clock.freeze(FROZEN_AT) as frozen:
        yield frozen


@pytest.fixture
def app_config() -> dict[str, Any]:
    """Override in a test module to tweak configuration."""
    return {}


@pytest.fixture
def app(template_db: Path, tmp_path: Path, app_config: dict[str, Any]) -> Iterator[Flask]:
    path = tmp_path / "teamhub.db"
    shutil.copyfile(template_db, path)
    application = create_app(_config(path, **app_config))
    yield application
    db.dispose(application)


@pytest.fixture
def client(app: Flask) -> FlaskClient:
    return app.test_client()


@pytest.fixture
def ctx(app: Flask) -> Iterator[None]:
    """An active request context for calling services directly."""
    with app.test_request_context():
        yield
        db.session.rollback()


# ----------------------------------------------------------------------------
# API client helpers
# ----------------------------------------------------------------------------


class ApiClient:
    """Thin wrapper around the test client that adds the bearer token."""

    def __init__(self, client: FlaskClient, token: str | None = None) -> None:
        self.client = client
        self.token = token

    def request(self, method: str, path: str, json: Any = None, *, expect: int | None = None, **kwargs: Any):
        headers = dict(kwargs.pop("headers", {}) or {})
        if self.token is not None:
            headers.setdefault("Authorization", f"Bearer {self.token}")
        response = self.client.open(path, method=method, json=json, headers=headers, **kwargs)
        if expect is not None:
            assert response.status_code == expect, (
                f"{method} {path} returned {response.status_code}, expected {expect}: {response.get_data(as_text=True)}"
            )
        return response

    def get(self, path: str, **kwargs: Any):
        return self.request("GET", path, **kwargs)

    def post(self, path: str, json: Any = None, **kwargs: Any):
        return self.request("POST", path, json, **kwargs)

    def patch(self, path: str, json: Any = None, **kwargs: Any):
        return self.request("PATCH", path, json, **kwargs)

    def put(self, path: str, json: Any = None, **kwargs: Any):
        return self.request("PUT", path, json, **kwargs)

    def delete(self, path: str, **kwargs: Any):
        return self.request("DELETE", path, **kwargs)


@dataclass
class ApiUser:
    id: int
    email: str
    name: str
    handle: str
    token: str
    api: ApiClient = field(repr=False)


class Api:
    """Bootstraps users, workspaces and memberships through the public API."""

    _seq = count(1)

    def __init__(self, client: FlaskClient) -> None:
        self.client = client
        self.anonymous = ApiClient(client)

    def as_user(self, token: str) -> ApiClient:
        return ApiClient(self.client, token)

    def signup(self, email: str | None = None, name: str | None = None, password: str = DEFAULT_PASSWORD) -> ApiUser:
        n = next(self._seq)
        email = email or f"user{n}@example.com"
        name = name or f"User {n}"
        body = self.anonymous.post(
            "/api/v1/auth/signup", {"email": email, "name": name, "password": password}, expect=201
        ).get_json()
        user = body["user"]
        return ApiUser(
            user["id"], user["email"], user["name"], user["handle"], body["token"], self.as_user(body["token"])
        )

    def create_workspace(self, owner: ApiUser, name: str = "Acme", **extra: Any) -> dict:
        return owner.api.post("/api/v1/workspaces", {"name": name, **extra}, expect=201).get_json()

    def invite(self, inviter: ApiUser, workspace_id: int, email: str, role: str = "member") -> dict:
        return inviter.api.post(
            f"/api/v1/workspaces/{workspace_id}/invitations", {"email": email, "role": role}, expect=201
        ).get_json()

    def add_member(self, inviter: ApiUser, workspace_id: int, role: str = "member", **signup: Any) -> ApiUser:
        """Sign up a new user, invite them with ``role`` and accept the invitation."""
        member = self.signup(**signup)
        invitation = self.invite(inviter, workspace_id, member.email, role)
        member.api.post(f"/api/v1/invitations/{invitation['token']}/accept", expect=200)
        return member

    def create_project(
        self, user: ApiUser, workspace_id: int, name: str = "Website", key: str = "WEB", **extra: Any
    ) -> dict:
        return user.api.post(
            f"/api/v1/workspaces/{workspace_id}/projects", {"name": name, "key": key, **extra}, expect=201
        ).get_json()

    def create_task(self, user: ApiUser, project_id: int, title: str = "Write the brief", **extra: Any) -> dict:
        return user.api.post(f"/api/v1/projects/{project_id}/tasks", {"title": title, **extra}, expect=201).get_json()


@pytest.fixture
def api(client: FlaskClient) -> Api:
    return Api(client)


@pytest.fixture
def owner(api: Api) -> ApiUser:
    return api.signup(email="owner@example.com", name="Olivia Owner")


@pytest.fixture
def workspace(api: Api, owner: ApiUser) -> dict:
    return api.create_workspace(owner, name="Acme", timezone="Europe/Paris")


@pytest.fixture
def project(api: Api, owner: ApiUser, workspace: dict) -> dict:
    """A public project "Website" (key WEB) in the ``workspace`` fixture."""
    return api.create_project(owner, workspace["id"])
