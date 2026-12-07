"""Database-backed job queue and periodic scheduler.

Jobs are rows in the ``jobs`` table. Anything that should happen later (or
outside the request) is enqueued with a name and a JSON payload; a handler
registered under that name runs it::

    jobs.register_handler("notifications.send_digest", send_digest)
    jobs.enqueue("notifications.send_digest", {"workspace_id": 3})

Periodic jobs are declared once at startup and turned into queued jobs by the
scheduler whenever they are due::

    jobs.register_periodic("plans.expire_trials", timedelta(hours=1), expire_trials)
    jobs.register_periodic("notifications.daily_digest", "daily@08:00", send_digests,
                           per_workspace_tz=True)

``per_workspace_tz`` jobs are scheduled once per workspace, using that
workspace's local time, with ``{"workspace_id": ..., "local_date": ...}`` as
payload. The list of workspaces comes from a provider installed with
``set_workspace_source`` (the workspaces module does this).

There is no long-running worker: ``run_due_jobs()`` (``flask jobs run-due``,
typically from cron) schedules due periodic jobs and runs everything that is
due. Each job runs in its own transaction. Failures are retried with
exponential backoff until ``max_attempts`` is reached.
"""

import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Any

from flask import Flask, current_app
from sqlalchemy import JSON, Integer, String, Text, UniqueConstraint, select
from sqlalchemy.orm import Mapped, mapped_column

from teamhub.core import clock, timeutil
from teamhub.core.db import Base, UTCDateTime, session
from teamhub.core.migrate import Migration, sql

log = logging.getLogger(__name__)

EXTENSION_KEY = "teamhub.jobs"

QUEUED = "queued"
RUNNING = "running"
DONE = "done"
FAILED = "failed"
STATUSES = (QUEUED, RUNNING, DONE, FAILED)

DEFAULT_MAX_ATTEMPTS = 3
MAX_PASSES = 10

JobHandler = Callable[[dict[str, Any]], None]
WorkspaceSource = Callable[[], Iterable[tuple[int, str]]]


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    run_at: Mapped[datetime] = mapped_column(UTCDateTime)
    status: Mapped[str] = mapped_column(String(20), default=QUEUED)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=DEFAULT_MAX_ATTEMPTS)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=clock.now)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class JobSchedule(Base):
    """Bookkeeping for periodic jobs: when each one was last scheduled."""

    __tablename__ = "job_schedules"
    __table_args__ = (UniqueConstraint("name", "scope"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    scope: Mapped[str] = mapped_column(String(50), default="")
    last_scheduled_at: Mapped[datetime] = mapped_column(UTCDateTime)
    last_local_date: Mapped[str | None] = mapped_column(String(10))


MIGRATIONS = [
    Migration(
        id="core_0001_jobs",
        description="Job queue and periodic job bookkeeping",
        up=sql(
            """
            CREATE TABLE jobs (
                id INTEGER NOT NULL PRIMARY KEY,
                name VARCHAR(100) NOT NULL,
                payload JSON NOT NULL,
                run_at DATETIME NOT NULL,
                status VARCHAR(20) NOT NULL DEFAULT 'queued',
                attempts INTEGER NOT NULL DEFAULT 0,
                max_attempts INTEGER NOT NULL DEFAULT 3,
                last_error TEXT,
                created_at DATETIME NOT NULL,
                finished_at DATETIME
            );
            CREATE INDEX ix_jobs_status_run_at ON jobs (status, run_at);
            CREATE TABLE job_schedules (
                id INTEGER NOT NULL PRIMARY KEY,
                name VARCHAR(100) NOT NULL,
                scope VARCHAR(50) NOT NULL DEFAULT '',
                last_scheduled_at DATETIME NOT NULL,
                last_local_date VARCHAR(10),
                CONSTRAINT uq_job_schedules_name UNIQUE (name, scope)
            )
            """
        ),
    ),
]


@dataclass(frozen=True)
class PeriodicJob:
    name: str
    handler: JobHandler
    interval: timedelta | None = None
    daily_at: time | None = None
    per_workspace_tz: bool = False

    @staticmethod
    def parse_every(every: timedelta | str) -> tuple[timedelta | None, time | None]:
        if isinstance(every, timedelta):
            if every <= timedelta(0):
                raise ValueError("periodic interval must be positive")
            return every, None
        if isinstance(every, str) and every.startswith("daily@"):
            hours, _, minutes = every.removeprefix("daily@").partition(":")
            return None, time(int(hours), int(minutes or 0))
        raise ValueError(f"unsupported schedule: {every!r}")


@dataclass(frozen=True)
class JobResult:
    job_id: int
    name: str
    status: str
    attempts: int
    error: str | None = None


class JobRegistry:
    def __init__(self) -> None:
        self.handlers: dict[str, JobHandler] = {}
        self.periodic: dict[str, PeriodicJob] = {}
        self.workspace_source: WorkspaceSource | None = None


def init_app(app: Flask) -> None:
    app.extensions.setdefault(EXTENSION_KEY, JobRegistry())


def get_registry(app: Flask | None = None) -> JobRegistry:
    app = app or current_app._get_current_object()
    return app.extensions[EXTENSION_KEY]


# --------------------------------------------------------------------------
# Registration
# --------------------------------------------------------------------------


def register_handler(name: str, handler: JobHandler) -> None:
    registry = get_registry()
    existing = registry.handlers.get(name)
    if existing is not None and existing is not handler:
        raise ValueError(f"a different handler is already registered for job {name!r}")
    registry.handlers[name] = handler


def register_periodic(
    name: str,
    every: timedelta | str,
    handler: JobHandler,
    *,
    per_workspace_tz: bool = False,
) -> PeriodicJob:
    """Declare a periodic job. ``every`` is a ``timedelta`` or ``"daily@HH:MM"``."""
    interval, daily_at = PeriodicJob.parse_every(every)
    job = PeriodicJob(
        name=name,
        handler=handler,
        interval=interval,
        daily_at=daily_at,
        per_workspace_tz=per_workspace_tz,
    )
    get_registry().periodic[name] = job
    register_handler(name, handler)
    return job


def set_workspace_source(source: WorkspaceSource) -> None:
    """Install the callable listing ``(workspace_id, timezone)`` pairs."""
    get_registry().workspace_source = source


# --------------------------------------------------------------------------
# Queue
# --------------------------------------------------------------------------


def enqueue(
    name: str,
    payload: dict[str, Any] | None = None,
    *,
    run_at: datetime | None = None,
    max_attempts: int | None = None,
) -> Job:
    """Queue a job. The row is flushed but not committed (caller's transaction)."""
    job = Job(
        name=name,
        payload=dict(payload or {}),
        run_at=run_at or clock.now(),
        status=QUEUED,
        attempts=0,
        max_attempts=max_attempts or current_app.config.get("JOB_MAX_ATTEMPTS", DEFAULT_MAX_ATTEMPTS),
    )
    session.add(job)
    session.flush()
    return job


def due_jobs(now: datetime) -> list[Job]:
    query = select(Job).where(Job.status == QUEUED, Job.run_at <= now).order_by(Job.run_at, Job.id)
    return list(session.scalars(query))


def backoff_delay(attempts: int) -> timedelta:
    """Delay before retry number ``attempts`` (1-based), doubling each time."""
    config = current_app.config
    base = config.get("JOB_RETRY_BASE_SECONDS", 60)
    ceiling = config.get("JOB_RETRY_MAX_SECONDS", 3600)
    return timedelta(seconds=min(base * 2 ** max(attempts - 1, 0), ceiling))


# --------------------------------------------------------------------------
# Periodic scheduling
# --------------------------------------------------------------------------


def _schedule_row(name: str, scope: str) -> JobSchedule | None:
    return session.scalar(select(JobSchedule).where(JobSchedule.name == name, JobSchedule.scope == scope))


def _mark_scheduled(row: JobSchedule | None, name: str, scope: str, now: datetime, local_date: str | None) -> None:
    if row is None:
        row = JobSchedule(name=name, scope=scope)
        session.add(row)
    row.last_scheduled_at = now
    row.last_local_date = local_date


def _interval_due(row: JobSchedule | None, interval: timedelta, now: datetime) -> bool:
    return row is None or now >= row.last_scheduled_at + interval


def _daily_due(row: JobSchedule | None, daily_at: time, local_now: datetime) -> bool:
    if local_now.time() < daily_at:
        return False
    return row is None or row.last_local_date != local_now.date().isoformat()


def _schedule_one(periodic: PeriodicJob, scope: str, tz_name: str, now: datetime, payload: dict) -> Job | None:
    row = _schedule_row(periodic.name, scope)
    local_now = timeutil.localize(now, tz_name)
    if periodic.interval is not None:
        due = _interval_due(row, periodic.interval, now)
    else:
        assert periodic.daily_at is not None
        due = _daily_due(row, periodic.daily_at, local_now)
    if not due:
        return None
    local_date = local_now.date().isoformat()
    _mark_scheduled(row, periodic.name, scope, now, local_date)
    return enqueue(periodic.name, {**payload, "local_date": local_date}, run_at=now)


def schedule_periodic_jobs(now: datetime | None = None) -> list[Job]:
    """Enqueue every periodic job that is due at ``now``."""
    now = now or clock.now()
    registry = get_registry()
    queued: list[Job] = []
    for periodic in registry.periodic.values():
        if periodic.per_workspace_tz:
            if registry.workspace_source is None:
                log.warning("periodic job %s needs a workspace source", periodic.name)
                continue
            for workspace_id, tz_name in registry.workspace_source():
                job = _schedule_one(
                    periodic,
                    f"workspace:{workspace_id}",
                    tz_name or timeutil.DEFAULT_TIMEZONE,
                    now,
                    {"workspace_id": workspace_id},
                )
                if job is not None:
                    queued.append(job)
        else:
            job = _schedule_one(periodic, "", timeutil.DEFAULT_TIMEZONE, now, {})
            if job is not None:
                queued.append(job)
    session.commit()
    return queued


# --------------------------------------------------------------------------
# Execution
# --------------------------------------------------------------------------


def _describe(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"


def run_job(job_id: int) -> JobResult:
    """Run a single queued job in its own transaction."""
    job = session.get(Job, job_id)
    if job is None or job.status != QUEUED:
        raise ValueError(f"job {job_id} is not queued")
    handler = get_registry().handlers.get(job.name)
    if handler is None:
        job.status = FAILED
        job.last_error = f"no handler registered for {job.name!r}"
        job.finished_at = clock.now()
        session.commit()
        return JobResult(job.id, job.name, job.status, job.attempts, job.last_error)

    job.status = RUNNING
    job.attempts += 1
    session.commit()
    payload = dict(job.payload or {})
    try:
        handler(payload)
        session.flush()
    except Exception as exc:
        session.rollback()
        log.exception("job %s (%s) failed on attempt %s", job_id, job.name, job.attempts)
        job = session.get(Job, job_id)
        job.last_error = _describe(exc)
        if job.attempts >= job.max_attempts:
            job.status = FAILED
            job.finished_at = clock.now()
        else:
            job.status = QUEUED
            job.run_at = clock.now() + backoff_delay(job.attempts)
        session.commit()
        return JobResult(job.id, job.name, job.status, job.attempts, job.last_error)

    job.status = DONE
    job.last_error = None
    job.finished_at = clock.now()
    session.commit()
    return JobResult(job.id, job.name, job.status, job.attempts, None)


def _run_due(now: datetime) -> list[JobResult]:
    schedule_periodic_jobs(now)
    results: list[JobResult] = []
    attempted: set[int] = set()
    for _ in range(MAX_PASSES):
        batch = [job.id for job in due_jobs(now) if job.id not in attempted]
        if not batch:
            break
        for job_id in batch:
            attempted.add(job_id)
            results.append(run_job(job_id))
    return results


def run_due_jobs(now: datetime | None = None) -> list[JobResult]:
    """Schedule due periodic jobs, then run every queued job whose time has come.

    When ``now`` is given the whole run (including handlers) sees that time via
    the clock. Requires an application context. Commits the session.
    """
    if now is None:
        return _run_due(clock.now())
    with clock.freeze(now) as frozen:
        return _run_due(frozen.at)
