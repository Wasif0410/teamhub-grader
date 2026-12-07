from sqlalchemy import select

from teamhub.core import db
from teamhub.core.jobs import Job
from teamhub.modules.accounts.models import User


def test_init_db_command_is_idempotent(app):
    runner = app.test_cli_runner()
    result = runner.invoke(args=["init-db"])
    assert result.exit_code == 0
    assert "Database is up to date." in result.output


def test_init_db_on_empty_database(tmp_path):
    from teamhub import create_app

    app = create_app({"TESTING": True, "DATABASE_URL": f"sqlite:///{(tmp_path / 'fresh.db').as_posix()}"})
    result = app.test_cli_runner().invoke(args=["init-db"])
    assert result.exit_code == 0
    assert "applied accounts_0001_users" in result.output
    db.dispose(app)


def test_seed_demo_creates_workspace_once(app):
    runner = app.test_cli_runner()
    result = runner.invoke(args=["seed-demo"])
    assert result.exit_code == 0, result.output
    assert "Acme Studio" in result.output
    assert "farid@example.com" in result.output
    again = runner.invoke(args=["seed-demo"])
    assert again.exit_code != 0
    assert "already loaded" in again.output


def test_create_user_command(app):
    runner = app.test_cli_runner()
    result = runner.invoke(
        args=["create-user", "--email", "cli@example.com", "--name", "Cli User", "--password", "long-enough"]
    )
    assert result.exit_code == 0, result.output
    with app.app_context():
        user = db.session.scalar(select(User).where(User.email == "cli@example.com"))
        assert user.handle == "cli"
    bad = runner.invoke(args=["create-user", "--email", "nope", "--name", "X", "--password", "short"])
    assert bad.exit_code != 0
    assert "email" in bad.output


def test_jobs_run_due_command(app):
    runner = app.test_cli_runner()
    result = runner.invoke(args=["jobs", "run-due"])
    assert result.exit_code == 0
    assert "plans.expire_trials: done" in result.output
    assert "No jobs due." in runner.invoke(args=["jobs", "run-due"]).output
    listing = runner.invoke(args=["jobs", "list"])
    assert "plans.expire_trials" in listing.output
    with app.app_context():
        assert db.session.scalar(select(Job).where(Job.name == "plans.expire_trials")).status == "done"
