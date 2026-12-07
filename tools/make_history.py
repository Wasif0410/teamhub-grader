"""Rebuild a Teamhub tree as a realistic, incremental, PR-based git history.

usage: python make_history.py <source_tree> <dest_repo_dir>

Every file is added once in its final form (so no commit ever "changes" code in a revealing way),
except teamhub/config.py whose INSTALLED_MODULES list grows as modules land. The final tree is
verified to be byte-identical to the source.
"""
import fnmatch
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

SRC = Path(sys.argv[1]).resolve()
DEST = Path(sys.argv[2]).resolve()

DEVS = {
    "maya": ("Maya Chen", "maya@teamhub.dev"),
    "tom": ("Tom Okafor", "tom@teamhub.dev"),
    "lena": ("Lena Fischer", "lena@teamhub.dev"),
    "raj": ("Raj Patel", "raj@teamhub.dev"),
}
MODULE_ORDER = ["accounts", "workspaces", "plans", "projects", "tasks", "comments", "activity", "notifications"]

# (branch, PR title, author, [(commit message, [globs], modules_enabled_after or None)])
PLAN = [
    ("core/db-and-migrations", "Database layer, migration runner and module registry", "maya", [
        ("Add SQLAlchemy session handling and Base model", ["teamhub/core/db.py"], None),
        ("Add versioned migration runner", ["teamhub/core/migrate.py"], None),
        ("Add module registry and app factory wiring", ["teamhub/core/modules.py"], None),
        ("Set up pytest with a fresh database per test", ["tests/__init__.py", "tests/conftest.py", "tests/factories.py", "tests/test_core_app.py"], None),
    ]),
    ("core/clock-and-time-helpers", "Injectable clock and timezone / working-day helpers", "tom", [
        ("Add clock module with freeze() for tests", ["teamhub/core/clock.py", "tests/test_core_clock.py"], None),
        ("Add timezone and working-day helpers", ["teamhub/core/timeutil.py"], None),
        ("Test DST and working-day edge cases", ["tests/test_core_timeutil.py"], None),
    ]),
    ("core/api-foundations", "JSON errors, cursor pagination and request validation", "maya", [
        ("Add APIError hierarchy and JSON error handlers", ["teamhub/core/errors.py"], None),
        ("Add opaque cursor pagination helper", ["teamhub/core/pagination.py", "tests/test_core_pagination.py"], None),
        ("Add request validation helpers", ["teamhub/core/validation.py", "tests/test_core_validation.py"], None),
    ]),
    ("core/events-and-permissions", "In-process event bus and permission policies", "lena", [
        ("Add synchronous event bus", ["teamhub/core/events.py", "tests/test_core_events.py"], None),
        ("Add permission policy registry with can()/require()", ["teamhub/core/permissions.py", "tests/test_core_permissions.py"], None),
    ]),
    ("feature/accounts", "Accounts: sign-up, login, API tokens and profile", "raj", [
        ("Add password hashing, API tokens and session login", ["teamhub/core/security.py", "tests/test_core_security.py"], None),
        ("Add i18n catalogs (en, fr) and t() helper", ["teamhub/core/i18n.py", "teamhub/translations/*"], None),
        ("Add base layout, macros and styles", ["teamhub/templates/*", "teamhub/static/*"], None),
        ("Add accounts module with sign-up, login and tokens", ["teamhub/modules/__init__.py", "teamhub/modules/accounts/*"], ["accounts"]),
        ("Add accounts API and view tests", ["tests/test_accounts_*"], None),
    ]),
    ("feature/workspaces", "Workspaces, roles, invitations and settings", "lena", [
        ("Add workspace and membership models", ["teamhub/modules/workspaces/models.py", "teamhub/modules/workspaces/migrations.py", "teamhub/modules/workspaces/__init__.py"], ["accounts", "workspaces"]),
        ("Add workspace service: roles, invitations, ownership transfer", ["teamhub/modules/workspaces/service.py", "teamhub/modules/workspaces/policies.py"], None),
        ("Add workspace API and settings pages", ["teamhub/modules/workspaces/*"], None),
        ("Add workspace tests", ["tests/test_workspaces_*"], None),
    ]),
    ("feature/background-jobs", "DB-backed job queue, periodic scheduler and CLI", "tom", [
        ("Add job queue with retries and backoff", ["teamhub/core/jobs.py"], None),
        ("Add CLI commands: init-db, jobs, create-user", ["teamhub/core/cli.py"], None),
        ("Add job and CLI tests", ["tests/test_core_jobs.py"], None),
    ]),
    ("feature/plans", "Plans, limits and the 14-day Team trial", "maya", [
        ("Add plans module with limits and seat counting", ["teamhub/modules/plans/*"], ["accounts", "workspaces", "plans"]),
        ("Add plan tests", ["tests/test_plans.py"], None),
    ]),
    ("feature/projects", "Projects with keys, privacy and archiving", "raj", [
        ("Add projects module", ["teamhub/modules/projects/*"], ["accounts", "workspaces", "plans", "projects"]),
        ("Add project tests", ["tests/test_projects_*"], None),
    ]),
    ("feature/tasks", "Tasks, labels, watchers and the board", "lena", [
        ("Add task and label models with per-project numbering", ["teamhub/modules/tasks/models.py", "teamhub/modules/tasks/migrations.py", "teamhub/modules/tasks/__init__.py"], MODULE_ORDER[:5]),
        ("Add task service: statuses, priorities, watchers, board ordering", ["teamhub/modules/tasks/service.py", "teamhub/modules/tasks/policies.py"], None),
        ("Add task API, board and task pages", ["teamhub/modules/tasks/*"], None),
        ("Add task tests", ["tests/test_tasks_*"], None),
    ]),
    ("feature/comments", "Comments with @mentions and an edit window", "tom", [
        ("Add comments module with mention parsing", ["teamhub/modules/comments/*"], MODULE_ORDER[:6]),
        ("Add comment tests", ["tests/test_comments.py"], None),
    ]),
    ("feature/activity-feed", "Per-project activity feed", "raj", [
        ("Add activity feed subscriber and API", ["teamhub/modules/activity/*"], MODULE_ORDER[:7]),
    ]),
    ("feature/notifications", "In-app notifications", "maya", [
        ("Add notifications for assignments, mentions and completions", ["teamhub/modules/notifications/*"], MODULE_ORDER),
        ("Add activity and notification tests", ["tests/test_activity_notifications.py"], None),
    ]),
    ("chore/demo-data", "seed-demo command with a sample workspace", "tom", [
        ("Add seed-demo with a sample workspace", ["teamhub/demo.py", "tests/test_cli.py"], None),
    ]),
    ("docs/api-and-readme", "API reference and README", "lena", [
        ("Document the REST API", ["docs/api.md"], None),
        ("Write README with screenshots", ["README.md", "docs/assets/*"], None),
    ]),
]
SCAFFOLD = [".gitattributes", ".gitignore", ".python-version", "pyproject.toml", "uv.lock",
            "teamhub/__init__.py", "teamhub/core/__init__.py", "teamhub/config.py"]


def source_files():
    out = subprocess.run(["git", "ls-files"], cwd=SRC, capture_output=True, text=True, check=True).stdout.split()
    if not out:  # not a git checkout: walk the tree
        out = [p.relative_to(SRC).as_posix() for p in SRC.rglob("*") if p.is_file()
               and not any(x in p.parts for x in (".git", ".venv", "instance", "__pycache__", ".pytest_cache"))]
    return sorted(out)


def config_with(modules):
    text = (SRC / "teamhub/config.py").read_text(encoding="utf-8")
    lines = []
    for line in text.splitlines(keepends=True):
        name = line.strip().strip('",')
        if name.startswith("teamhub.modules.") and name.split(".")[-1] not in modules:
            continue
        lines.append(line)
    return "".join(lines)


def git(*args, env=None):
    subprocess.run(["git", *args], cwd=DEST, check=True, env=env, capture_output=True)


def env_for(dev, when):
    name, email = DEVS[dev]
    stamp = when.strftime("%Y-%m-%dT%H:%M:%S-0500")
    e = dict(os.environ)
    e.update(GIT_AUTHOR_NAME=name, GIT_AUTHOR_EMAIL=email, GIT_COMMITTER_NAME=name,
             GIT_COMMITTER_EMAIL=email, GIT_AUTHOR_DATE=stamp, GIT_COMMITTER_DATE=stamp)
    return e


def copy(rel):
    dst = DEST / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(SRC / rel, dst)


def main():
    files = source_files()
    remaining = set(files)
    if DEST.exists():
        def _force(func, path, _exc):
            os.chmod(path, 0o700)
            func(path)
        shutil.rmtree(DEST, onexc=_force)
    DEST.mkdir(parents=True)
    git("init", "-q", "-b", "main")
    git("config", "core.autocrlf", "false")

    when = datetime(2026, 3, 2, 10, 14)
    for rel in SCAFFOLD:
        if rel == "teamhub/config.py":
            (DEST / rel).parent.mkdir(parents=True, exist_ok=True)
            (DEST / rel).write_text(config_with([]), encoding="utf-8", newline="\n")
        else:
            copy(rel)
        remaining.discard(rel)
    git("add", "-A")
    git("commit", "-q", "-m", "Initial project scaffold", env=env_for("maya", when))

    pr = 1
    for branch, title, dev, commits in PLAN:
        when += timedelta(days=9 + (pr * 5) % 8, hours=(pr * 3) % 6)
        while when.weekday() >= 5:
            when += timedelta(days=1)
        git("checkout", "-q", "-b", branch)
        t = when
        for message, globs, modules in commits:
            picked = sorted(f for f in remaining if any(fnmatch.fnmatch(f, g) for g in globs))
            for rel in picked:
                copy(rel)
                remaining.discard(rel)
            if modules is not None:
                (DEST / "teamhub/config.py").write_text(config_with(modules), encoding="utf-8", newline="\n")
            git("add", "-A")
            git("commit", "-q", "--allow-empty", "-m", message, env=env_for(dev, t))
            t += timedelta(hours=2, minutes=17 * len(picked) % 50)
        git("checkout", "-q", "main")
        merge_at = t + timedelta(hours=20)
        reviewer = "maya" if dev != "maya" else "lena"
        msg = f"Merge pull request #{pr} from teamhub/{branch}\n\n{title}"
        git("merge", "-q", "--no-ff", branch, "-m", msg, env=env_for(reviewer, merge_at))
        git("branch", "-q", "-d", branch)
        when = merge_at
        pr += 1

    if remaining:
        sys.exit(f"Files not assigned to any commit: {sorted(remaining)}")
    # final tree must equal the source exactly
    for rel in files:
        if (DEST / rel).read_bytes() != (SRC / rel).read_bytes():
            sys.exit(f"Mismatch: {rel}")
    print(f"OK: {pr - 1} pull requests, final tree identical to source ({len(files)} files)")


if __name__ == "__main__":
    main()
