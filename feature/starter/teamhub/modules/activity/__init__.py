"""Activity: the per-project history of what happened, built from domain events."""

from flask import Flask

from teamhub.core import events
from teamhub.core.modules import ModuleSpec

from . import service
from .api import bp as api_bp
from .migrations import MIGRATIONS
from .views import bp as views_bp


def register(app: Flask) -> None:
    for namespace in service.TRACKED_NAMESPACES:
        events.subscribe(f"{namespace}.*", service.record)


MODULE = ModuleSpec(
    name="activity",
    api_blueprint=api_bp,
    view_blueprint=views_bp,
    migrations=MIGRATIONS,
    register=register,
)
