"""Projects: projects inside a workspace, privacy, project membership and archiving."""

from flask import Flask

from teamhub.core.modules import ModuleSpec, NavItem
from teamhub.modules.plans import service as plans

from . import service
from .api import bp as api_bp
from .handlers import subscribe_handlers
from .migrations import MIGRATIONS
from .policies import register_policies
from .views import bp as views_bp


def register(app: Flask) -> None:
    register_policies()
    subscribe_handlers()
    plans.register_usage_counter("projects", service.count_active_projects)


MODULE = ModuleSpec(
    name="projects",
    api_blueprint=api_bp,
    view_blueprint=views_bp,
    migrations=MIGRATIONS,
    register=register,
    nav=[NavItem(label="nav.projects", endpoint="projects.index", order=20, icon="folder")],
)
