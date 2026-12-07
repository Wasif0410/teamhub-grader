"""Accounts: users, signup/login, API tokens and profiles."""

from flask import Flask

from teamhub.core import security
from teamhub.core.modules import ModuleSpec

from . import service
from .api import bp as api_bp
from .migrations import MIGRATIONS
from .views import bp as views_bp


def register(app: Flask) -> None:
    security.set_user_loaders(app, by_id=service.get_active_user, by_token=service.user_for_api_token)


MODULE = ModuleSpec(
    name="accounts",
    api_blueprint=api_bp,
    view_blueprint=views_bp,
    migrations=MIGRATIONS,
    register=register,
)
