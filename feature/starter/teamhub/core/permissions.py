"""Permission policy registry.

Modules register one rule per action from their ``policies.py``::

    permissions.register("workspace.update", can_update_workspace)

A rule is ``rule(user, obj) -> bool``. Services enforce permissions with
``permissions.require(user, "workspace.update", workspace)``, which raises
``Forbidden`` when the rule denies the action. Routes and templates may use
``can()`` to decide what to show, but the service check is authoritative.
"""

from collections.abc import Callable
from typing import Any

from flask import Flask, current_app

from teamhub.core.errors import Forbidden

EXTENSION_KEY = "teamhub.permissions"

Rule = Callable[[Any, Any], bool]


class UnknownAction(LookupError):
    pass


class PolicyRegistry:
    def __init__(self) -> None:
        self._rules: dict[str, Rule] = {}

    def register(self, action: str, rule: Rule) -> None:
        existing = self._rules.get(action)
        if existing is not None and existing is not rule:
            raise ValueError(f"a different rule is already registered for {action!r}")
        self._rules[action] = rule

    def rule_for(self, action: str) -> Rule:
        try:
            return self._rules[action]
        except KeyError:
            raise UnknownAction(f"no permission rule registered for {action!r}") from None

    def actions(self) -> list[str]:
        return sorted(self._rules)


def init_app(app: Flask) -> None:
    app.extensions.setdefault(EXTENSION_KEY, PolicyRegistry())


def get_registry(app: Flask | None = None) -> PolicyRegistry:
    app = app or current_app._get_current_object()
    return app.extensions[EXTENSION_KEY]


def register(action: str, rule: Rule) -> None:
    get_registry().register(action, rule)


def register_all(rules: dict[str, Rule]) -> None:
    registry = get_registry()
    for action, rule in rules.items():
        registry.register(action, rule)


def can(user: Any, action: str, obj: Any = None) -> bool:
    """Whether ``user`` may perform ``action`` on ``obj``.

    Anonymous and deactivated users are always denied.
    """
    rule = get_registry().rule_for(action)
    if user is None or not getattr(user, "is_active", True):
        return False
    return bool(rule(user, obj))


def require(user: Any, action: str, obj: Any = None, *, message: str | None = None) -> None:
    if not can(user, action, obj):
        raise Forbidden(message, details={"action": action})
