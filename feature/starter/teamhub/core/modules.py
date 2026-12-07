"""Feature module discovery and registration.

Every feature lives in a package under ``teamhub/modules`` that exports a
``MODULE = ModuleSpec(...)``. ``create_app`` loads the packages listed in
``config.INSTALLED_MODULES`` in order: blueprints are registered, then each
module's ``register(app)`` hook runs inside an application context so it can
subscribe event handlers, register permission rules and declare jobs.

Adding a feature is therefore: a new package plus one line in
``INSTALLED_MODULES``. Migrations run in the same order, so a module must be
listed after the modules whose tables it references.
"""

import importlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from flask import Blueprint, Flask, current_app, url_for

from teamhub.core.migrate import Migration

EXTENSION_KEY = "teamhub.modules"


@dataclass(frozen=True)
class NavItem:
    """An entry in the sidebar navigation.

    ``label`` is a translation key. Workspace-scoped items are built with
    ``url_for(endpoint, ws_id=<current workspace>)`` and only shown inside a
    workspace; ``permission`` (checked against the workspace) hides the item
    from members who may not use it.
    """

    label: str
    endpoint: str
    order: int = 100
    icon: str | None = None
    permission: str | None = None
    workspace_scoped: bool = True


@dataclass
class ModuleSpec:
    name: str
    api_blueprint: Blueprint | None = None
    view_blueprint: Blueprint | None = None
    migrations: list[Migration] = field(default_factory=list)
    register: Callable[[Flask], None] | None = None
    nav: list[NavItem] = field(default_factory=list)


class ModuleError(RuntimeError):
    pass


def import_module_spec(path: str) -> ModuleSpec:
    module = importlib.import_module(path)
    spec = getattr(module, "MODULE", None)
    if not isinstance(spec, ModuleSpec):
        raise ModuleError(f"{path} does not export a ModuleSpec named MODULE")
    return spec


def load_modules(app: Flask, paths: Iterable[str]) -> list[ModuleSpec]:
    specs: list[ModuleSpec] = []
    seen: set[str] = set()
    for path in paths:
        spec = import_module_spec(path)
        if spec.name in seen:
            raise ModuleError(f"module {spec.name!r} is installed twice")
        seen.add(spec.name)
        specs.append(spec)

    app.extensions[EXTENSION_KEY] = specs
    for spec in specs:
        if spec.api_blueprint is not None:
            app.register_blueprint(spec.api_blueprint)
        if spec.view_blueprint is not None:
            app.register_blueprint(spec.view_blueprint)
    with app.app_context():
        for spec in specs:
            if spec.register is not None:
                spec.register(app)
    return specs


def get_modules(app: Flask | None = None) -> list[ModuleSpec]:
    app = app or current_app._get_current_object()
    return list(app.extensions.get(EXTENSION_KEY, []))


def is_installed(name: str, app: Flask | None = None) -> bool:
    return any(spec.name == name for spec in get_modules(app))


def all_migrations(app: Flask | None = None) -> list[Migration]:
    """Core migrations followed by each installed module's, in install order."""
    from teamhub.core import jobs

    migrations: list[Migration] = list(jobs.MIGRATIONS)
    for spec in get_modules(app):
        migrations.extend(spec.migrations)
    return migrations


def nav_entries(user: Any, workspace: Any | None) -> list[dict[str, str]]:
    """Resolved sidebar entries visible to ``user`` in ``workspace``."""
    from teamhub.core import permissions

    items = sorted(
        (item for spec in get_modules() for item in spec.nav),
        key=lambda item: (item.order, item.label),
    )
    entries: list[dict[str, str]] = []
    for item in items:
        if item.workspace_scoped:
            if workspace is None:
                continue
            if item.permission and not permissions.can(user, item.permission, workspace):
                continue
            href = url_for(item.endpoint, ws_id=workspace.id)
        else:
            href = url_for(item.endpoint)
        entries.append({"label": item.label, "href": href, "endpoint": item.endpoint, "icon": item.icon or ""})
    return entries
