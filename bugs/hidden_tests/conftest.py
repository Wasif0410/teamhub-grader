"""Self-contained fixtures for the hidden bug and regression tests.

Everything is bootstrapped through the documented HTTP API with the Flask test
client. The clock is frozen at T0 (Monday 2026-03-02 09:00 UTC) for every test.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from itertools import count
from typing import Any

import pytest
from flask import Flask
from flask.testing import FlaskClient

from teamhub import create_app
from teamhub.core import clock
from teamhub.core.db import init_db

T0 = "2026-03-02T09:00:00Z"
PASSWORD = "correct-horse-battery"

_seq = count(1)


@pytest.fixture(autouse=True)
def frozen() -> Iterator[clock.FrozenClock]:
    with clock.freeze(T0) as frozen_clock:
        yield frozen_clock


@pytest.fixture
def app(frozen) -> Iterator[Flask]:
    application = create_app({"TESTING": True})
    init_db(application)
    yield application


@pytest.fixture
def client(app: Flask) -> FlaskClient:
    return app.test_client()


@dataclass
class User:
    id: int
    email: str
    name: str
    handle: str
    token: str

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}


class Api:
    def __init__(self, client: FlaskClient) -> None:
        self.client = client

    def call(self, method: str, path: str, user: User | None = None, json: Any = None, headers: dict | None = None,
             expect: int | None = None):
        hdrs = dict(user.headers) if user is not None else {}
        hdrs.update(headers or {})
        kwargs: dict[str, Any] = {"headers": hdrs}
        if json is not None:
            kwargs["json"] = json
        response = self.client.open("/api/v1" + path, method=method, **kwargs)
        if expect is not None:
            assert response.status_code == expect, (method, path, response.status_code, response.get_json())
        return response

    def get(self, path, user=None, **kw):
        return self.call("GET", path, user, **kw)

    def post(self, path, user=None, json=None, **kw):
        return self.call("POST", path, user, json=json if json is not None else {}, **kw)

    def patch(self, path, user=None, json=None, **kw):
        return self.call("PATCH", path, user, json=json if json is not None else {}, **kw)

    def put(self, path, user=None, json=None, **kw):
        return self.call("PUT", path, user, json=json if json is not None else {}, **kw)

    def delete(self, path, user=None, **kw):
        return self.call("DELETE", path, user, **kw)

    # -- bootstrap helpers ---------------------------------------------------

    def signup(self, email: str | None = None, name: str | None = None, password: str = PASSWORD) -> User:
        n = next(_seq)
        email = email or f"user{n}@example.com"
        name = name or f"User Number{n}"
        body = self.post("/auth/signup", json={"email": email, "name": name, "password": password},
                         expect=201).get_json()
        u = body["user"]
        return User(id=u["id"], email=u["email"], name=u["name"], handle=u["handle"], token=body["token"])

    def create_workspace(self, owner: User, name: str = "Acme", **extra: Any) -> dict:
        return self.post("/workspaces", owner, json={"name": name, **extra}, expect=201).get_json()

    def invite(self, inviter: User, ws_id: int, email: str, role: str, expect: int | None = 201):
        return self.post(f"/workspaces/{ws_id}/invitations", inviter, json={"email": email, "role": role},
                         expect=expect)

    def invite_token(self, inviter: User, ws_id: int, email: str, role: str) -> str:
        return self.invite(inviter, ws_id, email, role).get_json()["token"]

    def accept(self, user: User, token: str, expect: int | None = 200):
        return self.post(f"/invitations/{token}/accept", user, expect=expect)

    def add_member(self, inviter: User, ws_id: int, role: str = "member", **signup: Any) -> User:
        user = self.signup(**signup)
        token = self.invite_token(inviter, ws_id, user.email, role)
        self.accept(user, token)
        return user


@pytest.fixture
def api(client: FlaskClient) -> Api:
    return Api(client)


@pytest.fixture
def owner(api: Api) -> User:
    return api.signup(email="owner@example.com", name="Olivia Owner")


@pytest.fixture
def workspace(api: Api, owner: User) -> dict:
    return api.create_workspace(owner, name="Acme", timezone="Europe/Paris")

