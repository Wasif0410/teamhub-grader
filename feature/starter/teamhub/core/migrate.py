"""A small versioned migration runner.

Each module ships an ordered list of ``Migration`` objects. Migration ids are
globally unique and conventionally look like ``<module>_<nnnn>_<summary>``
(``workspaces_0002_invitations``). Applied ids are recorded in the
``schema_migrations`` table and never run twice.

Migrations receive a SQLAlchemy ``Connection`` inside a transaction and should
use plain DDL (see ``execute_script``) so that the schema history stays
readable and independent of the current ORM models.
"""

import logging
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

from sqlalchemy import Connection, Engine, text

from teamhub.core import clock, timeutil

log = logging.getLogger(__name__)

SCHEMA_TABLE = "schema_migrations"


@dataclass(frozen=True)
class Migration:
    id: str
    up: Callable[[Connection], None]
    description: str = ""


class MigrationError(RuntimeError):
    pass


def execute_script(conn: Connection, script: str) -> None:
    """Execute a ``;``-separated DDL script one statement at a time."""
    for statement in script.split(";"):
        if statement.strip():
            conn.exec_driver_sql(statement)


def sql(script: str) -> Callable[[Connection], None]:
    """Build a migration ``up`` callable from a DDL script."""

    def up(conn: Connection) -> None:
        execute_script(conn, script)

    return up


def ensure_schema_table(conn: Connection) -> None:
    conn.exec_driver_sql(
        f"CREATE TABLE IF NOT EXISTS {SCHEMA_TABLE} ("
        " id VARCHAR(120) NOT NULL PRIMARY KEY,"
        " applied_at DATETIME NOT NULL"
        ")"
    )


def applied_migrations(engine: Engine) -> list[str]:
    """Ids of applied migrations in the order they were applied."""
    with engine.begin() as conn:
        ensure_schema_table(conn)
        rows = conn.execute(text(f"SELECT id FROM {SCHEMA_TABLE} ORDER BY applied_at, rowid"))
        return [row[0] for row in rows]


def check_unique(migrations: Sequence[Migration]) -> None:
    seen: set[str] = set()
    for migration in migrations:
        if migration.id in seen:
            raise MigrationError(f"duplicate migration id: {migration.id}")
        seen.add(migration.id)


def pending_migrations(engine: Engine, migrations: Iterable[Migration]) -> list[Migration]:
    migrations = list(migrations)
    check_unique(migrations)
    applied = set(applied_migrations(engine))
    return [m for m in migrations if m.id not in applied]


def run_migrations(engine: Engine, migrations: Iterable[Migration]) -> list[str]:
    """Apply pending migrations in order, each in its own transaction."""
    done: list[str] = []
    for migration in pending_migrations(engine, migrations):
        log.info("applying migration %s", migration.id)
        try:
            with engine.begin() as conn:
                migration.up(conn)
                conn.execute(
                    text(f"INSERT INTO {SCHEMA_TABLE} (id, applied_at) VALUES (:id, :at)"),
                    {"id": migration.id, "at": timeutil.to_naive_utc(clock.now()).isoformat(sep=" ")},
                )
        except Exception as exc:
            raise MigrationError(f"migration {migration.id} failed: {exc}") from exc
        done.append(migration.id)
    return done
