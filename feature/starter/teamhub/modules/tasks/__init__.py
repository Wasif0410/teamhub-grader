"""Tasks: statuses, priorities, assignees, due dates, labels, subtasks, watchers and board ordering."""

from flask import Flask

from teamhub.core.modules import ModuleSpec

from .api import bp as api_bp
from .handlers import subscribe_handlers
from .migrations import MIGRATIONS
from .policies import register_policies
from .views import bp as views_bp


def register(app: Flask) -> None:
    register_policies()
    subscribe_handlers()


MODULE = ModuleSpec(
    name="tasks",
    api_blueprint=api_bp,
    view_blueprint=views_bp,
    migrations=MIGRATIONS,
    register=register,
)
