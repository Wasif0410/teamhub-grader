"""Database engine and session handling.

One engine is created per Flask app and stored in ``app.extensions``. The
module-level ``session`` is a scoped session bound to the current application
context, so every request (and every CLI command) works with its own unit of
work.

Requests follow a simple convention: services only ``flush()``; the session is
committed after a successful response (status < 400) and rolled back
otherwise. CLI commands and the job runner commit explicitly.

The schema is owned by migrations (``teamhub.core.migrate``). Nothing calls
``metadata.create_all()`` at runtime.
"""

import threading
from datetime import datetime
from typing import Any

from flask import Flask, Response, current_app
from flask.globals import app_ctx
from sqlalchemy import DateTime, Engine, MetaData, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, scoped_session
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import TypeDecorator

from teamhub.core import timeutil

EXTENSION_KEY = "teamhub.db"

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)

    def __repr__(self) -> str:
        ident = getattr(self, "id", None)
        return f"<{type(self).__name__} id={ident}>"


class UTCDateTime(TypeDecorator):
    """Stores aware datetimes as naive UTC and returns aware UTC values."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: Any, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if not isinstance(value, datetime):
            raise TypeError(f"UTCDateTime expects a datetime, got {type(value).__name__}")
        return timeutil.to_naive_utc(value)

    def process_result_value(self, value: Any, dialect: Any) -> datetime | None:
        return timeutil.from_naive_utc(value)


def _session_scope() -> int:
    try:
        return id(app_ctx._get_current_object())
    except RuntimeError:
        return threading.get_ident()


def _create_session() -> Session:
    return Session(bind=get_engine(), expire_on_commit=False, autoflush=True)


session: scoped_session[Session] = scoped_session(_create_session, scopefunc=_session_scope)


def _is_memory_sqlite(url: str) -> bool:
    return url in ("sqlite://", "sqlite:///:memory:") or "mode=memory" in url


def _set_sqlite_pragmas(dbapi_connection: Any, connection_record: Any) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def build_engine(url: str) -> Engine:
    kwargs: dict[str, Any] = {}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        if _is_memory_sqlite(url):
            kwargs["poolclass"] = StaticPool
    engine = create_engine(url, **kwargs)
    if url.startswith("sqlite"):
        event.listen(engine, "connect", _set_sqlite_pragmas)
    return engine


def init_app(app: Flask) -> None:
    """Create the engine for ``app`` and install session lifecycle hooks."""
    engine = build_engine(app.config["DATABASE_URL"])
    app.extensions[EXTENSION_KEY] = engine

    @app.after_request
    def _finish_unit_of_work(response: Response) -> Response:
        if session.registry.has():
            if response.status_code < 400:
                session.commit()
            else:
                session.rollback()
        return response

    @app.teardown_appcontext
    def _remove_session(exc: BaseException | None) -> None:
        session.remove()


def get_engine(app: Flask | None = None) -> Engine:
    app = app or current_app._get_current_object()
    try:
        return app.extensions[EXTENSION_KEY]
    except KeyError:
        raise RuntimeError("database is not configured for this app") from None


def init_db(app: Flask) -> list[str]:
    """Apply all pending migrations for the installed modules.

    Safe to call repeatedly; returns the ids of the migrations applied by this
    call (an empty list when the schema is already current).
    """
    from teamhub.core import migrate, modules

    with app.app_context():
        return migrate.run_migrations(get_engine(app), modules.all_migrations(app))


def dispose(app: Flask) -> None:
    """Close all pooled connections (used by tests and short-lived scripts)."""
    engine = app.extensions.get(EXTENSION_KEY)
    if engine is not None:
        engine.dispose()
