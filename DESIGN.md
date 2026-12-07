# Teamhub: internal design document (PRIVATE, never ship in the public repos)

This file is the single source of truth for everyone building Teamhub. The public repos
(`teamhub-bugs`, `teamhub-feature`) must NOT contain this file or any hint of the study.

## 1. What Teamhub is

A multi-tenant SaaS for team work management (projects, tasks, comments, notifications), the
kind of product a 10-person startup team would maintain. It must read like real production code
written by a small team over a year: consistent style, docstrings where useful, some TODOs that
are innocent, no comments that hint at bugs, no padding or generated filler.

Simulated environment rules: NO network calls of any kind. No email sending, no webhooks, no
payment providers, no external APIs, no CDNs. Everything is local: SQLite, local files, in-process
job queue. "Email" does not exist; invitations produce a link shown in the UI/API response.

## 2. Stack

- Python 3.12, managed with `uv` (`pyproject.toml` + `uv.lock`).
- Flask 3.x, SQLAlchemy 2.x ORM (declarative, typed `Mapped[...]`), Jinja2 templates, SQLite.
- `tzdata` dependency (zoneinfo must work on Windows too). Password hashing with
  `hashlib.pbkdf2_hmac` (no bcrypt dependency).
- Tests: pytest. Dev deps: pytest only (no freezegun; we have our own clock).
- Frontend: server-rendered Jinja pages + one small vanilla JS file + one CSS file. No build step.
- Must run on Linux (WSL Ubuntu) and Windows. Use `pathlib`, no shell-specific code.
- `.gitattributes` with `* text=auto eol=lf`.

Commands that must work from a fresh clone:
```
uv sync
uv run pytest
uv run flask --app teamhub init-db
uv run flask --app teamhub seed-demo
uv run flask --app teamhub run
uv run flask --app teamhub jobs run-due
```

## 3. Size and shape targets (whole repo, excluding uv.lock)

- Application Python: ~11,000 lines. Templates + JS + CSS: ~2,500 lines. Tests: ~5,000 lines.
- 120+ files. Realistic distribution: some big service files (500-900 lines), many small ones.

## 4. Package layout

```
teamhub/
  __init__.py          create_app(config_overrides: dict | None = None) -> Flask
  config.py            Config classes (dev, test); instance folder for sqlite + uploads
  core/
    db.py              engine/session handling (scoped session per request), Base, init_db(app)
    migrate.py         tiny versioned migration runner (see §7)
    clock.py           now(), today_in(tz), freeze(dt) context manager (see §6)
    events.py          in-process event bus (see §8)
    errors.py          APIError hierarchy + JSON error handlers
    pagination.py      cursor pagination helpers (see §9)
    permissions.py     policy registry + can()/require() (see §10)
    jobs.py            DB-backed job queue + periodic scheduler (see §11)
    i18n.py            translation catalogs (en, fr) + t() helper + Jinja filter
    security.py        password hashing, API tokens, session login helpers
    validation.py      small request-validation helpers (required fields, enums, dates)
    modules.py         module discovery/registration (see §5)
    cli.py             flask CLI commands (init-db, seed-demo, jobs run-due, create-user)
    timeutil.py        working-day helpers, date parsing/formatting, tz helpers
  modules/
    accounts/          users, signup/login, API tokens, profile
    workspaces/        workspaces (tenants), memberships, roles, invitations, settings
    plans/             plans & limits, trials, seat counting, plan changes (no payments)
    projects/          projects, project membership, privacy, archive
    tasks/             tasks, statuses, priorities, assignees, due dates, labels, subtasks,
                       board ordering, task keys (e.g. WEB-42), bulk actions
    comments/          comments, @mentions, edit window
    attachments/       file uploads to instance/uploads, quota accounting against plan
    activity/          per-project activity feed (event subscriber)
    audit/             workspace audit log (event subscriber, admin-only reads)
    notifications/     in-app notifications, preferences, daily digest job
    search/            inverted index over tasks/comments/projects (event subscriber)
    reports/           overdue, workload, weekly throughput, CSV export
    reminders/         due-soon reminder job (working-day aware)
  templates/           base layout, shared partials (module templates live in modules)
  static/              app.css, app.js
tests/
  conftest.py, factories.py, test_<module>_*.py ...
docs/
  api.md               public REST API reference (every endpoint, fields, errors)
README.md
pyproject.toml, uv.lock, .gitignore, .gitattributes
```

Each module package contains as needed: `__init__.py` (exports `MODULE`), `models.py`,
`service.py` (ALL business logic), `api.py` (JSON blueprint), `views.py` (HTML blueprint),
`handlers.py` (event subscriptions), `jobs.py` (job handlers / periodic jobs), `policies.py`
(permission rules), `migrations.py`, `templates/<module>/...`.

## 5. Module system

`teamhub/core/modules.py` defines:
```python
@dataclass
class ModuleSpec:
    name: str
    api_blueprint: Blueprint | None = None
    view_blueprint: Blueprint | None = None
    migrations: list[Migration] = field(default_factory=list)
    register: Callable[[Flask], None] | None = None   # subscribe handlers, policies, jobs
    nav: list[NavItem] = field(default_factory=list)  # UI navigation entries
```
`create_app` imports an explicit ordered list `INSTALLED_MODULES` in `config.py`
(e.g. `"teamhub.modules.accounts"`), reads each `MODULE`, registers blueprints, runs `register`.
Adding a module = new package + one line in `INSTALLED_MODULES`.

## 6. Clock

All code gets time from `teamhub.core.clock`, never `datetime.now()`/`date.today()` directly.
```python
def now() -> datetime            # timezone-aware UTC
def today_in(tz_name: str) -> date
@contextmanager
def freeze(at: datetime | str)   # tests freeze time; nested freeze allowed; also clock.advance(timedelta)
```
DB stores datetimes as naive UTC (SQLite); conversion helpers in `timeutil`. Due dates are `date`
(no time), interpreted in the workspace timezone.

## 7. Migrations

No `create_all` at runtime. `init_db(app)` runs every module's migrations in
`INSTALLED_MODULES` order and records applied ids in `schema_migrations`. A migration is
`Migration(id="tasks_0003_add_estimate", up=callable(conn))` using SQLAlchemy Core / raw DDL.
Tests create a fresh SQLite DB per test session (file in tmp) via `init_db` and wrap each test in
a transaction/rollback OR recreate per test (pick whatever is fast and reliable). Changing a
model without a migration must break a fresh install (realistic convention).

## 8. Event bus

```python
@dataclass(frozen=True)
class Event:
    name: str
    workspace_id: int
    actor_id: int | None
    entity_type: str
    entity_id: int
    data: dict
    occurred_at: datetime
events.subscribe("task.completed", handler)   # or "task.*"
events.emit(Event(...))   # synchronous, after the service has flushed; handlers run in same transaction
```
Services emit events; subscribers (activity, audit, notifications, search, reports caches) react.
Routes never emit events and never touch models directly: routes -> service -> models + events.

Event catalog (data payload keys in brackets):
- workspace.created [name], workspace.updated [changes], workspace.settings_changed [changes]
- member.invited [email, role], member.joined [user_id, role], member.removed [user_id],
  member.role_changed [user_id, old_role, new_role]
- plan.changed [old_plan, new_plan], plan.trial_started [ends_at], plan.trial_ended []
- project.created [name, key, private], project.updated [changes], project.archived [],
  project.unarchived [], project.member_added [user_id], project.member_removed [user_id]
- task.created [project_id, key, title, description, assignee_id, due_date, priority, status,
  label_ids, parent_id], task.updated [project_id, key, changes{field:[old,new]}],
  task.assigned [project_id, key, title, old_assignee_id, assignee_id],
  task.completed [project_id, key, title, assignee_id], task.reopened [project_id, key, title],
  task.deleted [project_id, key, title], task.moved [project_id, key, from_project_id]
- comment.created [task_id, project_id, body, mentions], comment.edited [task_id, project_id, body],
  comment.deleted [task_id, project_id]
- attachment.added [task_id, project_id, filename, size], attachment.removed [...]
- label.created [name, color], label.deleted [name]

## 9. API conventions (documented in docs/api.md)

- Base path `/api/v1`. JSON in/out. Auth: `Authorization: Bearer <token>`.
- Errors: HTTP status + `{"error": {"code": "<snake_case>", "message": "...", "details": {...}}}`.
  Codes: `validation_error` (422), `not_found` (404), `forbidden` (403), `unauthorized` (401),
  `conflict` (409), `plan_limit_reached` (402), `rate_limited` not used.
- Lists: `?limit=` (default 25, max 100) and `?cursor=`; response
  `{"data": [...], "next_cursor": "<opaque>|null"}`. Cursor = urlsafe base64 of last sort key.
- Datetimes ISO 8601 UTC with `Z`. Dates `YYYY-MM-DD`. Ids are integers. Task keys like `WEB-42`.
- Resources nest under workspaces: `/api/v1/workspaces/<ws_id>/projects`, `/api/v1/projects/<id>`,
  `/api/v1/projects/<id>/tasks`, `/api/v1/tasks/<id>`, `/api/v1/tasks/<id>/comments`, etc.
- Bootstrapping must be possible through the API alone (graders rely on this):
  `POST /api/v1/auth/signup {email, name, password}` -> `{user, token}`;
  `POST /api/v1/auth/tokens {email, password}` -> `{token}`;
  `POST /api/v1/workspaces {name, timezone?}` -> creator is owner, plan `free` w/ 14-day team trial;
  `POST /api/v1/workspaces/<id>/invitations {email, role}` -> `{invitation, accept_url, token}`;
  `POST /api/v1/invitations/<token>/accept` (as the invited, signed-up user).
- Admin/ops endpoints: `GET /api/v1/workspaces/<id>/audit`, `.../activity` per project
  (`GET /api/v1/projects/<id>/activity`), `GET /api/v1/notifications`,
  `GET /api/v1/workspaces/<id>/search?q=`, `GET /api/v1/workspaces/<id>/reports/...`.

## 10. Permissions

Roles per workspace: `owner`, `admin`, `member`, `viewer`, `guest`.
- owner/admin: everything in the workspace (only owner can delete workspace / change plan / transfer).
- member: see all public projects + private projects they belong to; create projects; create/edit
  tasks and comments in projects they can see; edit/delete own comments.
- viewer: read-only on what members could see; can comment? NO.
- guest: only projects they were explicitly added to; can create/edit tasks there; cannot see
  workspace member list, audit log, reports, or search results outside their projects.
Policies are registered per module (`policies.py`) with `permissions.register("task.edit", fn)`;
services call `permissions.require(user, "task.edit", task)`. Read filtering helpers live in the
projects module: `projects.service.visible_project_ids(user, workspace_id)` used by search,
reports, activity, notifications.

## 11. Jobs

Table `jobs(id, name, payload json, run_at, status[queued|running|done|failed], attempts,
max_attempts, last_error, created_at, finished_at)`.
```python
jobs.register_handler("notifications.send_digest", fn)
jobs.enqueue(name, payload, run_at=None)
jobs.register_periodic(name, every=timedelta | "daily@HH:MM", handler, per_workspace_tz=bool)
jobs.run_due_jobs(now=None) -> list[JobResult]   # also schedules due periodic jobs; retries w/ backoff
```
CLI: `flask jobs run-due`. Periodic jobs used by: notifications daily digest (08:00 workspace tz),
reminders due-soon (hourly scan, working-day aware), plans trial expiry (hourly),
attachments orphan cleanup (daily).

## 12. Domain rules worth having (realistic complexity; these are also where bugs will hide)

- Plans: `free` (3 projects, 5 members, 100 MB), `team` (50 projects, 50 members, 10 GB),
  `business` (unlimited projects, 500 members, 100 GB). New workspaces get a 14-day `team` trial;
  after trial they fall back to `free` but existing data stays (no deletes; creation blocked over
  limit). Seats count members+admins+owner (viewers and guests free; max 3 guests per seat on free).
- Task keys: per-project sequential numbers, never reused after deletion; project key 2-6 uppercase
  letters, unique per workspace.
- Task statuses: `todo`, `in_progress`, `in_review`, `done`; `completed_at` set when entering done,
  cleared when leaving. Board ordering by `position` (float/gap based reordering).
- Priorities: `none`, `low`, `medium`, `high`, `urgent`. Sorting by priority uses that order.
- Due-soon = due within the next N working days (workspace working_days, default Mon-Fri,
  configurable), evaluated in the workspace timezone. Overdue = due date < today in workspace tz and
  not done.
- Comments: editable for 15 minutes by author; admins can delete any. Mentions `@name` resolve to
  workspace members by handle (lowercase, unicode-aware), deduplicated, never notify yourself.
- Notifications: assigned, mentioned, comment on a task you're assigned to or watching, due soon,
  task completed (to watchers). Per-user preferences per kind. Daily digest bundles unread.
- Search: tokenized (casefold, unicode normalization NFKC, strip punctuation), prefix match on last
  term, results filtered by visibility, ranked by term frequency then recency.
- Reports: overdue list, workload per assignee (open tasks, points), weekly throughput (tasks
  completed per ISO week in workspace tz), CSV export (RFC 4180 quoting, UTF-8 with BOM for Excel).
- Archive: archived projects are read-only; their tasks are excluded from reports/due reminders but
  still searchable for admins.

## 13. UI (server-rendered)

Login/signup, workspace switcher, dashboard (my tasks, due soon), project list, project board
(columns per status; drag to reorder/move via fetch to the API), task detail (comments,
attachments, activity), notifications page, search page, settings (workspace: name, timezone,
working days, locale, plan & usage; members & invitations), audit log (admin), reports page.
Session cookie auth for UI. Simple, clean CSS. Templates use `t()` for strings (en + fr).

## 14. Tests (the repo's own suite)

~5,000 lines, fast (whole suite < 60 s), deterministic (freeze the clock), using a shared
`tests/factories.py` and an API client helper. Cover services and API. All must pass on the clean
app.

## 15. Things that must stay stable for the hidden graders

`create_app(config_overrides)`, `teamhub.core.db.init_db(app)`, `teamhub.core.clock.freeze`,
`teamhub.core.jobs.run_due_jobs`, and the documented HTTP API in docs/api.md. Graders bootstrap
everything through the API using the Flask test client.
