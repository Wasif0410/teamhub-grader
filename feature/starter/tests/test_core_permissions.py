import pytest

from teamhub.core import permissions
from teamhub.core.errors import Forbidden
from teamhub.core.permissions import UnknownAction


class FakeUser:
    def __init__(self, active: bool = True, admin: bool = False) -> None:
        self.is_active = active
        self.admin = admin


def only_admins(user, obj) -> bool:
    return user.admin


def test_can_and_require(ctx):
    permissions.register("demo.manage", only_admins)
    assert permissions.can(FakeUser(admin=True), "demo.manage")
    assert not permissions.can(FakeUser(), "demo.manage")
    with pytest.raises(Forbidden) as excinfo:
        permissions.require(FakeUser(), "demo.manage")
    assert excinfo.value.details == {"action": "demo.manage"}


def test_anonymous_and_inactive_users_are_denied(ctx):
    permissions.register("demo.anything", lambda user, obj: True)
    assert not permissions.can(None, "demo.anything")
    assert not permissions.can(FakeUser(active=False), "demo.anything")


def test_unknown_action_is_a_programming_error(ctx):
    with pytest.raises(UnknownAction):
        permissions.can(FakeUser(), "demo.unregistered")


def test_conflicting_registration_is_rejected(ctx):
    permissions.register("demo.once", only_admins)
    permissions.register("demo.once", only_admins)
    with pytest.raises(ValueError):
        permissions.register("demo.once", lambda user, obj: True)


def test_modules_register_their_policies(ctx):
    actions = permissions.get_registry().actions()
    for action in ("workspace.view", "workspace.manage_members", "workspace.delete", "plan.change", "plan.view"):
        assert action in actions
