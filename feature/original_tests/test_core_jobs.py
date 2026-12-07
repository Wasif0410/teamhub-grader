from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from teamhub.core import clock, jobs
from teamhub.core.db import session
from teamhub.core.jobs import Job, JobSchedule
from tests.factories import make_workspace


@pytest.fixture
def calls(ctx):
    return []


def test_enqueue_and_run(ctx, calls):
    jobs.register_handler("demo.record", lambda payload: calls.append(payload))
    job = jobs.enqueue("demo.record", {"n": 1})
    assert job.status == jobs.QUEUED and job.run_at == clock.now()

    results = jobs.run_due_jobs()
    assert [(r.name, r.status, r.attempts) for r in results if r.name == "demo.record"] == [("demo.record", "done", 1)]
    assert calls == [{"n": 1}]
    session.refresh(job)
    assert job.status == jobs.DONE
    assert job.finished_at == clock.now()


def test_future_jobs_wait_until_due(ctx, calls, frozen_clock):
    jobs.register_handler("demo.later", lambda payload: calls.append("ran"))
    jobs.enqueue("demo.later", run_at=clock.now() + timedelta(minutes=30))
    jobs.run_due_jobs()
    assert calls == []
    frozen_clock.advance(minutes=30)
    jobs.run_due_jobs()
    assert calls == ["ran"]


def test_run_due_jobs_with_explicit_now_freezes_handlers(ctx):
    seen = []
    jobs.register_handler("demo.time", lambda payload: seen.append(clock.now()))
    jobs.enqueue("demo.time", run_at=datetime(2026, 3, 5, tzinfo=UTC))
    at = datetime(2026, 3, 6, 7, 0, tzinfo=UTC)
    jobs.run_due_jobs(now=at)
    assert seen == [at]
    assert clock.now() == datetime(2026, 3, 2, 9, 0, tzinfo=UTC)


def test_failures_are_retried_with_backoff(ctx, frozen_clock):
    attempts = []

    def flaky(payload):
        attempts.append(clock.now())
        if len(attempts) < 3:
            raise RuntimeError("temporary outage")

    jobs.register_handler("demo.flaky", flaky)
    job = jobs.enqueue("demo.flaky")
    start = clock.now()

    (first,) = [r for r in jobs.run_due_jobs() if r.job_id == job.id]
    assert first.status == jobs.QUEUED
    assert first.error == "RuntimeError: temporary outage"
    session.refresh(job)
    assert job.run_at == start + timedelta(seconds=60)

    frozen_clock.advance(seconds=59)
    assert not [r for r in jobs.run_due_jobs() if r.job_id == job.id]

    frozen_clock.advance(seconds=1)
    (second,) = [r for r in jobs.run_due_jobs() if r.job_id == job.id]
    assert second.status == jobs.QUEUED and second.attempts == 2
    session.refresh(job)
    assert job.run_at == clock.now() + timedelta(seconds=120)

    frozen_clock.advance(seconds=120)
    (third,) = [r for r in jobs.run_due_jobs() if r.job_id == job.id]
    assert third.status == jobs.DONE and third.attempts == 3
    session.refresh(job)
    assert job.last_error is None


def test_job_fails_after_max_attempts(ctx, frozen_clock):
    def always_broken(payload):
        raise ValueError("nope")

    jobs.register_handler("demo.broken", always_broken)
    job = jobs.enqueue("demo.broken", max_attempts=2)
    jobs.run_due_jobs()
    frozen_clock.advance(hours=1)
    jobs.run_due_jobs()
    session.refresh(job)
    assert job.status == jobs.FAILED
    assert job.attempts == 2
    assert job.last_error == "ValueError: nope"
    frozen_clock.advance(days=1)
    assert not [r for r in jobs.run_due_jobs() if r.job_id == job.id]


def test_failed_handler_changes_are_rolled_back(ctx):
    from teamhub.modules.accounts.models import User

    def half_done(payload):
        session.add(User(email="ghost@example.com", name="Ghost", handle="ghost", password_hash="x"))
        session.flush()
        raise RuntimeError("after write")

    jobs.register_handler("demo.half", half_done)
    jobs.enqueue("demo.half", max_attempts=1)
    jobs.run_due_jobs()
    assert session.scalar(select(User).where(User.email == "ghost@example.com")) is None


def test_unknown_job_name_fails_without_retry(ctx):
    job = jobs.enqueue("demo.nobody_handles_this")
    (result,) = [r for r in jobs.run_due_jobs() if r.job_id == job.id]
    assert result.status == jobs.FAILED
    assert "no handler" in result.error


def test_backoff_is_capped(ctx):
    assert jobs.backoff_delay(1) == timedelta(minutes=1)
    assert jobs.backoff_delay(3) == timedelta(minutes=4)
    assert jobs.backoff_delay(20) == timedelta(hours=1)


def test_interval_periodic_job(ctx, frozen_clock):
    ticks = []
    jobs.register_periodic("demo.every_hour", timedelta(hours=1), lambda payload: ticks.append(payload))
    jobs.run_due_jobs()
    jobs.run_due_jobs()
    assert len(ticks) == 1
    frozen_clock.advance(minutes=59)
    jobs.run_due_jobs()
    assert len(ticks) == 1
    frozen_clock.advance(minutes=1)
    jobs.run_due_jobs()
    assert len(ticks) == 2
    assert ticks[0]["local_date"] == "2026-03-02"


def test_daily_periodic_job_runs_once_per_day_after_its_time(ctx, frozen_clock):
    ticks = []
    jobs.register_periodic("demo.daily", "daily@10:30", lambda payload: ticks.append(payload["local_date"]))
    jobs.run_due_jobs()  # 09:00 UTC
    assert ticks == []
    frozen_clock.advance(hours=1, minutes=30)
    jobs.run_due_jobs()
    jobs.run_due_jobs()
    assert ticks == ["2026-03-02"]
    frozen_clock.advance(hours=23)  # 09:30 the next day: not yet
    jobs.run_due_jobs()
    assert ticks == ["2026-03-02"]
    frozen_clock.advance(hours=1)
    jobs.run_due_jobs()
    assert ticks == ["2026-03-02", "2026-03-03"]


def test_per_workspace_daily_job_uses_workspace_timezone(ctx, frozen_clock):
    tokyo = make_workspace(name="Tokyo team", timezone="Asia/Tokyo")
    paris = make_workspace(name="Paris team", timezone="Europe/Paris")
    session.commit()
    ran = []
    jobs.register_periodic(
        "demo.digest",
        "daily@08:00",
        lambda payload: ran.append((payload["workspace_id"], payload["local_date"])),
        per_workspace_tz=True,
    )
    with clock.freeze("2026-03-02T23:30:00Z"):  # 08:30 in Tokyo on the 3rd, 00:30 in Paris
        jobs.run_due_jobs()
    assert ran == [(tokyo.id, "2026-03-03")]
    with clock.freeze("2026-03-03T07:05:00Z"):  # 08:05 in Paris
        jobs.run_due_jobs()
    assert ran == [(tokyo.id, "2026-03-03"), (paris.id, "2026-03-03")]
    scopes = set(session.scalars(select(JobSchedule.scope).where(JobSchedule.name == "demo.digest")))
    assert scopes == {f"workspace:{tokyo.id}", f"workspace:{paris.id}"}


def test_parse_every():
    assert jobs.PeriodicJob.parse_every(timedelta(minutes=5)) == (timedelta(minutes=5), None)
    interval, at = jobs.PeriodicJob.parse_every("daily@08:15")
    assert interval is None and (at.hour, at.minute) == (8, 15)
    with pytest.raises(ValueError):
        jobs.PeriodicJob.parse_every("weekly")
    with pytest.raises(ValueError):
        jobs.PeriodicJob.parse_every(timedelta(0))


def test_jobs_are_persisted_rows(ctx):
    job = jobs.enqueue("demo.persisted", {"workspace_id": 4})
    session.commit()
    stored = session.get(Job, job.id)
    assert stored.payload == {"workspace_id": 4}
    assert stored.max_attempts == 3
