"""Teamhub: work management for small teams."""

from pathlib import Path
from typing import Any

from flask import Flask, g, request

from teamhub.config import Config, TestingConfig
from teamhub.core import cli, db, errors, events, i18n, jobs, permissions, security, timeutil

# Imported by name: ``teamhub.modules`` (the feature package) shadows a module alias here.
from teamhub.core.modules import load_modules, nav_entries

__all__ = ["create_app"]


def create_app(config_overrides: dict[str, Any] | None = None) -> Flask:
    """Application factory.

    ``config_overrides`` is applied last. Passing ``{"TESTING": True}`` selects
    the testing configuration (in-memory SQLite unless ``DATABASE_URL`` is
    given). The schema is not created here; run ``init_db(app)`` or
    ``flask --app teamhub init-db``.
    """
    overrides = dict(config_overrides or {})
    app = Flask(__name__, instance_relative_config=True)

    if overrides.get("TESTING"):
        app.config.from_object(TestingConfig)
    else:
        app.config.from_object(Config)
        app.config.from_prefixed_env("TEAMHUB")
    app.config.update(overrides)

    instance = Path(app.instance_path)
    instance.mkdir(parents=True, exist_ok=True)
    if not app.config.get("DATABASE_URL"):
        app.config["DATABASE_URL"] = f"sqlite:///{(instance / 'teamhub.db').as_posix()}"
    if not app.config.get("UPLOAD_FOLDER"):
        app.config["UPLOAD_FOLDER"] = str(instance / "uploads")

    db.init_app(app)
    events.init_app(app)
    permissions.init_app(app)
    jobs.init_app(app)
    i18n.init_app(app)
    security.init_app(app)
    app.before_request(_select_locale)
    errors.register_error_handlers(app)
    _register_template_helpers(app)

    load_modules(app, app.config["INSTALLED_MODULES"])
    cli.register_commands(app)
    return app


def _select_locale() -> None:
    """User preference first, then the browser's Accept-Language header."""
    user = security.current_user()
    preferred = user.locale if user is not None else None
    i18n.set_locale(preferred or request.accept_languages.best_match(i18n.SUPPORTED_LOCALES))


def _can(action: str, obj: Any = None) -> bool:
    return permissions.can(security.current_user(), action, obj)


def _register_template_helpers(app: Flask) -> None:
    app.jinja_env.filters["isodate"] = timeutil.date_isoformat
    app.jinja_env.filters["isodatetime"] = timeutil.isoformat
    app.jinja_env.globals["can"] = _can

    @app.template_filter("localtime")
    def localtime(value, tz_name: str | None = None, fmt: str = "%Y-%m-%d %H:%M"):
        if value is None:
            return ""
        workspace = g.get("workspace")
        tz = tz_name or (workspace.timezone if workspace is not None else timeutil.DEFAULT_TIMEZONE)
        return timeutil.localize(value, tz).strftime(fmt)

    @app.context_processor
    def inject_navigation() -> dict[str, Any]:
        user = security.current_user()
        workspace = g.get("workspace")
        return {
            "nav_entries": nav_entries(user, workspace) if user is not None else [],
            "current_workspace": workspace,
            "current_membership": g.get("membership"),
        }
