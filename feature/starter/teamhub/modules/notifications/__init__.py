"""Notifications: in-app alerts for assignments, mentions and completed tasks."""

from typing import Any

from flask import Flask

from teamhub.core import events
from teamhub.core.modules import ModuleSpec
from teamhub.core.security import current_user

from . import service
from .api import bp as api_bp
from .migrations import MIGRATIONS
from .views import bp as views_bp


def _unread_context() -> dict[str, Any]:
    user = current_user()
    return {"unread_notifications": service.unread_count(user) if user is not None else 0}


def register(app: Flask) -> None:
    events.subscribe("task.assigned", service.on_task_assigned)
    events.subscribe("task.completed", service.on_task_completed)
    events.subscribe("comment.created", service.on_comment_created)
    app.context_processor(_unread_context)


MODULE = ModuleSpec(
    name="notifications",
    api_blueprint=api_bp,
    view_blueprint=views_bp,
    migrations=MIGRATIONS,
    register=register,
)
