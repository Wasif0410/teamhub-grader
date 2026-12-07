"""Workspaces: tenants, memberships, roles, invitations and workspace settings."""

from typing import Any

from flask import Flask

from teamhub.core import jobs
from teamhub.core.modules import ModuleSpec, NavItem
from teamhub.core.security import current_user

from . import service
from .api import bp as api_bp
from .migrations import MIGRATIONS
from .policies import register_policies
from .views import bp as views_bp


def _switcher_context() -> dict[str, Any]:
    user = current_user()
    return {"user_workspaces": service.list_user_workspaces(user) if user is not None else []}


def register(app: Flask) -> None:
    register_policies()
    jobs.set_workspace_source(service.active_workspace_timezones)
    app.context_processor(_switcher_context)


MODULE = ModuleSpec(
    name="workspaces",
    api_blueprint=api_bp,
    view_blueprint=views_bp,
    migrations=MIGRATIONS,
    register=register,
    nav=[
        NavItem(label="nav.overview", endpoint="workspaces.overview", order=10, icon="home"),
        NavItem(
            label="nav.members",
            endpoint="workspaces.members",
            order=80,
            icon="users",
            permission="workspace.view_members",
        ),
        NavItem(
            label="nav.settings",
            endpoint="workspaces.settings",
            order=90,
            icon="settings",
            permission="workspace.update",
        ),
    ],
)
