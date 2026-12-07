"""Comments: discussion on tasks, @mentions and the edit window."""

from flask import Flask

from teamhub.core.modules import ModuleSpec

from .api import bp as api_bp
from .migrations import MIGRATIONS
from .policies import register_policies
from .views import bp as views_bp


def register(app: Flask) -> None:
    register_policies()


MODULE = ModuleSpec(
    name="comments",
    api_blueprint=api_bp,
    view_blueprint=views_bp,
    migrations=MIGRATIONS,
    register=register,
)
