"""Self-contained fixtures for the recurring-tasks acceptance tests.

Everything is bootstrapped through the public HTTP API with the Flask test
client. Only the stable entry points are imported from the app:
``create_app``, ``teamhub.core.db.init_db``, ``teamhub.core.clock.freeze``
and ``teamhub.core.jobs.run_due_jobs``. The app's own tests/ folder is not used.
"""

import shutil
from collections.abc import Iterator
from dataclasses import dataclass, field
from itertools import count
from pathlib import Path
from typing import Any

import pytest

from teamhub import create_app
from teamhub.core import clock
from teamhub.core.db import init_db

FROZEN_AT = "2026-03-02T09:00:00Z"  # a Monday
PASSWORD = "correct-horse-battery"
HERE = Path(__file__).resolve().parent


def make_config(path: Path) -> dict[str, Any]:
    return {"TESTING": True, "DATABASE_URL": f"sqlite:///{path.as_posix()}"}


def dispose(app) -> None:
    try:
        from teamhub.core import db

        db.dispose(app)
    except Exception:  # pragma: no cover - best effort cleanup only
        pass


@pytest.fixture(scope="session")
def template_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("hidden_schema") / "template.db"
    app = create_app(make_config(path))
    with clock.freeze(FROZEN_AT):
        init_db(app)
    dispose(app)
    return path


@pytest.fixture(autouse=True)
def frozen_clock() -> Iterator[Any]:
    with clock.freeze(FROZEN_AT) as frozen:
        yield frozen


@pytest.fixture
def db_path(template_db: Path, tmp_path: Path) -> Path:
    path = tmp_path / "teamhub.db"
    shutil.copyfile(template_db, path)
    return path


@pytest.fixture
def app(db_path: Path):
    application = create_app(make_config(db_path))
    yield application
    dispose(application)


@pytest.fixture
def client(app):
    return app.test_client()


class Client:
    def __init__(self, flask_client, token: str | None = None) -> None:
        self.flask_client = flask_client
        self.token = token

    def request(self, method: str, path: str, json: Any = None, *, expect: int | None = None):
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        response = self.flask_client.open(path, method=method, json=json, headers=headers)
        if expect is not None:
            assert response.status_code == expect, (
                f"{method} {path} -> {response.status_code}, expected {expect}: {response.get_data(as_text=True)[:800]}"
            )
        return response

    def get(self, path, **kw):
        return self.request("GET", path, **kw)

    def post(self, path, json=None, **kw):
        return self.request("POST", path, json, **kw)

    def patch(self, path, json=None, **kw):
        return self.request("PATCH", path, json, **kw)

    def delete(self, path, **kw):
        return self.request("DELETE", path, **kw)


@dataclass
class User:
    id: int
    email: str
    token: str
    api: Client = field(repr=False)


class Api:
    _seq = count(1)

    def __init__(self, flask_client) -> None:
        self.flask_client = flask_client
        self.anonymous = Client(flask_client)

    def signup(self, email: str | None = None, name: str | None = None) -> User:
        n = next(self._seq)
        email = email or f"hidden{n}@example.com"
        body = self.anonymous.post(
            "/api/v1/auth/signup", {"email": email, "name": name or f"Hidden User {n}", "password": PASSWORD}, expect=201
        ).get_json()
        return User(body["user"]["id"], email, body["token"], Client(self.flask_client, body["token"]))

    def workspace(self, owner: User, name: str = "Acme", **extra) -> dict:
        return owner.api.post("/api/v1/workspaces", {"name": name, **extra}, expect=201).get_json()

    def add_member(self, owner: User, ws_id: int, role: str = "member") -> User:
        user = self.signup()
        inv = owner.api.post(
            f"/api/v1/workspaces/{ws_id}/invitations", {"email": user.email, "role": role}, expect=201
        ).get_json()
        user.api.post(f"/api/v1/invitations/{inv['token']}/accept", expect=200)
        return user

    def project(self, user: User, ws_id: int, name: str = "Website", key: str = "WEB", **extra) -> dict:
        return user.api.post(
            f"/api/v1/workspaces/{ws_id}/projects", {"name": name, "key": key, **extra}, expect=201
        ).get_json()

    def task(self, user: User, project_id: int, title: str = "Weekly report", **extra) -> dict:
        return user.api.post(f"/api/v1/projects/{project_id}/tasks", {"title": title, **extra}, expect=201).get_json()

    def project_tasks(self, user: User, project_id: int) -> list[dict]:
        return user.api.get(f"/api/v1/projects/{project_id}/tasks?limit=100", expect=200).get_json()["data"]


@pytest.fixture
def api(client) -> Api:
    return Api(client)


@pytest.fixture
def owner(api: Api) -> User:
    return api.signup(email="owner@example.com", name="Olivia Owner")


@pytest.fixture
def workspace(api: Api, owner: User) -> dict:
    return api.workspace(owner, timezone="Europe/Paris")


@pytest.fixture
def project(api: Api, owner: User, workspace: dict) -> dict:
    return api.project(owner, workspace["id"])


def login(flask_client, email: str) -> None:
    response = flask_client.post("/login", data={"email": email, "password": PASSWORD})
    assert response.status_code in (302, 303), response.status_code


@pytest.fixture
def helpers():
    """Module-level helpers as a fixture (works with any pytest import mode)."""
    from types import SimpleNamespace

    return SimpleNamespace(login=login, make_config=make_config, dispose=dispose, here=HERE, create_app=create_app)
