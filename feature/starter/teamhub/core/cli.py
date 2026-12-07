"""``flask`` command line interface.

flask --app teamhub init-db
flask --app teamhub seed-demo
flask --app teamhub create-user --email ana@example.com --name "Ana"
flask --app teamhub jobs run-due
flask --app teamhub jobs list --status failed
"""

import click
from flask import Flask, current_app
from flask.cli import with_appcontext
from sqlalchemy import select

from teamhub.core import clock, jobs, timeutil
from teamhub.core.db import init_db, session
from teamhub.core.errors import APIError


@click.command("init-db")
@with_appcontext
def init_db_command() -> None:
    """Create or upgrade the database schema."""
    applied = init_db(current_app._get_current_object())
    if applied:
        for migration_id in applied:
            click.echo(f"  applied {migration_id}")
        click.echo(f"Database ready ({len(applied)} migration(s) applied).")
    else:
        click.echo("Database is up to date.")


@click.command("seed-demo")
@with_appcontext
def seed_demo_command() -> None:
    """Load a demo workspace with sample users."""
    from teamhub.demo import DEMO_PASSWORD, seed_demo

    init_db(current_app._get_current_object())
    try:
        summary = seed_demo()
    except APIError as exc:
        session.rollback()
        raise click.ClickException(exc.message) from exc
    session.commit()
    click.echo(f"Seeded workspace {summary['workspace']!r}.")
    click.echo(f"Sign in with any of these accounts (password: {DEMO_PASSWORD}):")
    for email, role in summary["users"]:
        click.echo(f"  {email:<28} {role}")


@click.command("create-user")
@click.option("--email", required=True)
@click.option("--name", required=True)
@click.option("--password", prompt=True, hide_input=True, confirmation_prompt=True)
@with_appcontext
def create_user_command(email: str, name: str, password: str) -> None:
    """Create a user account."""
    from teamhub.modules.accounts import service as accounts

    try:
        user = accounts.signup(email=email, name=name, password=password)
    except APIError as exc:
        session.rollback()
        details = exc.details.get("fields") or {}
        message = "; ".join(f"{k} {v}" for k, v in details.items()) or exc.message
        raise click.ClickException(message) from exc
    session.commit()
    click.echo(f"Created user #{user.id} <{user.email}> (@{user.handle}).")


@click.group("jobs")
def jobs_group() -> None:
    """Inspect and run background jobs."""


@jobs_group.command("run-due")
@click.option("--now", "now_text", default=None, help="Run as if it were this ISO 8601 time.")
@with_appcontext
def run_due_command(now_text: str | None) -> None:
    """Schedule periodic jobs and run every due job."""
    now = timeutil.parse_datetime(now_text) if now_text else None
    results = jobs.run_due_jobs(now=now)
    if not results:
        click.echo("No jobs due.")
        return
    for result in results:
        line = f"#{result.job_id} {result.name}: {result.status} (attempt {result.attempts})"
        if result.error:
            line += f" - {result.error}"
        click.echo(line)


@jobs_group.command("list")
@click.option("--status", type=click.Choice(jobs.STATUSES), default=None)
@click.option("--limit", default=20, show_default=True)
@with_appcontext
def list_jobs_command(status: str | None, limit: int) -> None:
    """Show recent jobs."""
    query = select(jobs.Job).order_by(jobs.Job.id.desc()).limit(limit)
    if status:
        query = query.where(jobs.Job.status == status)
    rows = list(session.scalars(query))
    if not rows:
        click.echo("No jobs.")
        return
    now = clock.now()
    for job in rows:
        when = timeutil.isoformat(job.run_at)
        overdue = " (due)" if job.status == jobs.QUEUED and job.run_at <= now else ""
        click.echo(f"#{job.id:<5} {job.status:<8} {job.name:<36} run_at={when}{overdue} attempts={job.attempts}")


def register_commands(app: Flask) -> None:
    app.cli.add_command(init_db_command)
    app.cli.add_command(seed_demo_command)
    app.cli.add_command(create_user_command)
    app.cli.add_command(jobs_group)
