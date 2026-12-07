# Stage 1 handoff (core + accounts, workspaces, plans)

Repo: `build/teamhub`. `uv run pytest -q`: 210 passed in about 6 s. `uv run flask --app teamhub init-db`, `seed-demo`
and `jobs run-due` all work on a fresh `instance/`. Lint: `uvx ruff check teamhub tests` and `uvx ruff format`
(config in pyproject, line length 120; ruff is not a project dependency). Keep the code ruff-clean.

## Core APIs (exact)

**App / config**
- `teamhub.create_app(config_overrides: dict | None = None) -> Flask`. `{"TESTING": True}` selects `TestingConfig`:
  in-memory SQLite with StaticPool unless `DATABASE_URL` is given, PBKDF2 iterations 1000, CSRF off.
  Otherwise `Config` + `TEAMHUB_*` env vars. DB config key: `DATABASE_URL`. Also `UPLOAD_FOLDER` (default `instance/uploads`).
- Other config keys: `INVITATION_TTL` (timedelta, 7d), `TRIAL_DAYS` (14), `TRIAL_PLAN` ("team"), `JOB_MAX_ATTEMPTS` (3),
  `JOB_RETRY_BASE_SECONDS` (60), `JOB_RETRY_MAX_SECONDS` (3600), `API_TOKEN_TOUCH_INTERVAL` (5 min),
  `PASSWORD_MIN_LENGTH` (8), `DEFAULT_TIMEZONE`, `DEFAULT_LOCALE`, `LOGIN_VIEW` ("accounts.login").
- `config.INSTALLED_MODULES` lists only the modules that exist (accounts, workspaces, plans). Later stages append a line.
- In `teamhub/__init__.py`, never write `from teamhub.core import modules`. Importing `teamhub.modules.*` rebinds
  `teamhub.modules`; that file imports `load_modules, nav_entries` by name for this reason.

**db** (`teamhub.core.db`)
- `Base` (DeclarativeBase with naming convention), `UTCDateTime` column type: give it aware datetimes, get aware UTC
  back. SQLite stores naive UTC. Use `default=clock.now` / `onupdate=clock.now`.
- `session` is a scoped session per app context. **Unit of work:** services only `flush()`. `after_request` commits
  when status < 400 and rolls back otherwise. CLI commands and `run_due_jobs` commit explicitly.
- `init_db(app) -> list[str]` applies pending migrations (core first, then INSTALLED_MODULES order) and pushes its own
  app context. `get_engine(app=None)`, `dispose(app)`, `build_engine(url)`.

**migrate**: `Migration(id, up: Callable[[Connection], None], description="")`, `sql(script) -> up` (statements split
on `;`), `execute_script`, `run_migrations(engine, migrations)`, `applied_migrations(engine)`, `MigrationError`.
Write migrations as raw DDL that matches the models. Use ALTER migrations for later changes, as in
`accounts_0003_profile_fields`. Ids look like `<module>_<nnnn>_<desc>`.

**clock**: `now() -> aware UTC`, `today_in(tz) -> date`, `freeze(at: datetime | str)` is a context manager yielding a
`FrozenClock` with `.advance(delta=None, **kw)` and `.set(at)`. Freezes nest. `advance(delta=None, **kw)` raises if
the clock is not frozen. `is_frozen()`.

**events**: `Event(name, workspace_id, actor_id, entity_type, entity_id, data={}, occurred_at=clock.now())`, frozen
dataclass. `subscribe(pattern, handler)` accepts exact names, `"ns.*"` and `"*"`, ignores duplicates, and keeps
subscription order. `unsubscribe`, `emit(event)`.
`publish(name, *, workspace_id, actor_id, entity_type, entity_id, data=None) -> Event` stamps the event with clock time.
`capture(pattern="*")` is a context manager yielding a list (use it in tests). Handlers run synchronously in the same
transaction. Exceptions propagate. **The bus is per app**: subscribe inside `register(app)`.

**errors**: `APIError(message=None, *, details=None, code=None)`. Subclasses: `ValidationError` (422; `.for_field(f, msg)`,
`.for_fields(dict)`), `Unauthorized` (401), `PlanLimitReached` (402), `Forbidden` (403), `NotFound` (404), `Conflict` (409).
Paths under `/api/` get the JSON envelope; werkzeug errors map to `not_found` / `method_not_allowed` / ... HTML gets
`templates/error.html`, and `Unauthorized` on HTML redirects to login.

**pagination**: `SortKey(column, attr)`, `paginate(query, *, keys, limit=25, cursor=None, descending=False) -> Page`.
The last key must be unique (normally the id). `paginate_request(query, *, keys, descending=False)` reads
`?limit`/`?cursor`. `Page.to_response(serialize)` returns `{"data", "next_cursor"}`. Also `encode_cursor`,
`decode_cursor`, `parse_limit`. Cursors keep datetime and date types.

**permissions**: `register(action, rule)`, `register_all({action: rule})`, `can(user, action, obj=None) -> bool`
(None or inactive user is always False), `require(user, action, obj=None, *, message=None)` raises `Forbidden` with
`details={"action": ...}`. An unregistered action raises `UnknownAction` (a programming error). Re-registering a
different rule raises. The registry is per app. Templates get `can(action, obj)`.

**jobs**: `Job` table (exactly the columns in the design) plus a `job_schedules` bookkeeping table. Both come from
`jobs.MIGRATIONS`, which run before all module migrations.
- `register_handler(name, fn(payload: dict))`
- `enqueue(name, payload=None, *, run_at=None, max_attempts=None) -> Job` flushes and does not commit.
- `register_periodic(name, every: timedelta | "daily@HH:MM", handler, *, per_workspace_tz=False)`. Global daily jobs
  use UTC. Per-workspace jobs get `{"workspace_id", "local_date"}` and global ones get `{"local_date"}`. Workspaces
  come from `set_workspace_source(fn)`; the workspaces module installs `active_workspace_timezones`.
- `run_due_jobs(now=None) -> list[JobResult(job_id, name, status, attempts, error)]` needs an app context. It
  schedules due periodic jobs, then runs due jobs, each in its own transaction, in up to 10 passes so that jobs
  enqueued by handlers also run. When `now` is passed, the run (including handlers) happens under `clock.freeze(now)`.
- Retries: `backoff_delay(n) = min(60 * 2**(n-1), 3600)` seconds. After `max_attempts` the job is `failed`. An unknown
  job name fails at once.
- The CLI has `jobs run-due [--now ISO]` and `jobs list [--status]`.

**i18n**: catalogs are `teamhub/translations/en.json` and `fr.json` (flat dotted keys, `{placeholder}` formatting).
`t(key, locale=None, **params)`, `get_locale()`, `set_locale()`, `resolve_locale(*candidates)`, `SUPPORTED_LOCALES`.
Jinja has the `t()` global, the `|t` filter and `current_locale()`. A test enforces that en and fr have the same keys
and the same placeholders, so **add every new key to both files**. Locale order: the user's preference, then the
workspace locale (set in `workspace_view`), then Accept-Language, then the default.

**security**: `hash_password(pw, *, iterations=None, salt=None)`, `verify_password`, `needs_rehash`,
`generate_api_token()` (prefix `th_`), `generate_secret(n)`, `hash_token(raw)` (sha256 hex), `token_hint`.
`current_user()`, `require_user()`, `login_user(user)`, `logout_user()`, `api_auth_required` (decorator, 401),
`login_required` (decorator, redirect), `is_safe_redirect`, `csrf_token()` (Jinja global; forms must include
`{{ ui.csrf() }}`), `set_user_loaders(app, by_id=, by_token=)`.
API auth uses the bearer token. A session cookie also works, but non-GET requests must send `X-Requested-With`
(app.js does).

**validation**: `json_body()`, `form_data()`, `Validator(data)` with `.has/.string/.email/.integer/.boolean/.choice/
.date/.timezone/.weekday/.string_list/.integer_list/.working_days/.reject_unknown/.add_error/.check()`.
`check()` raises one 422 with `details.fields`. Also `field_errors(exc)` for forms, `normalize_email`, `clean_text`.
**Services validate their own input**; routes pass raw values through.

**timeutil**: `isoformat` (Z suffix, seconds), `date_isoformat`, `parse_date` (strict), `parse_datetime`,
`to_naive_utc`/`from_naive_utc`/`ensure_aware`, `get_zone`, `is_valid_timezone`, `timezone_choices`, `localize`,
`local_date`, `start_of_day`/`end_of_day(day, tz)` (aware UTC), `WEEKDAYS`, `parse_weekday`, `parse_working_days`,
`format_working_days`, `weekday_name`, `is_working_day`, `next_working_day`, `add_working_days(day, n, wd)` (day itself
not counted), `working_days_between(start, end, wd)` (counts the half-open interval (start, end]), `iso_week` ("2026-W09"),
`start_of_week(day, week_start)`. Weekdays are 0=Mon to 6=Sun. Jinja filters: `localtime(value, tz=None, fmt=...)`
(defaults to the workspace timezone), `isodate`, `isodatetime`.

**modules**: `ModuleSpec(name, api_blueprint, view_blueprint, migrations, register, nav)` exactly as in the design.
`NavItem(label: <translation key>, endpoint, order=100, icon=None, permission=None, workspace_scoped=True)`.
Workspace-scoped items are built with `url_for(endpoint, ws_id=...)` and hidden when `permission` fails. Existing
orders: overview 10, members 80, plan 85, settings 90. Other helpers: `get_modules()`, `is_installed(name)`,
`all_migrations()`. `register(app)` runs inside an app context after all blueprints are registered.

## How to add a module

1. Create `teamhub/modules/<name>/` with `models.py`, `migrations.py` (`MIGRATIONS = [...]`), `service.py`, `api.py`
   (`Blueprint("<name>_api", __name__, url_prefix="/api/v1")`), `views.py` (`Blueprint("<name>", __name__,
   template_folder="templates")`), `policies.py` (`POLICIES` dict plus `register_policies()`), and `handlers.py` /
   `jobs.py` as needed, plus `templates/<name>/*.html` extending `base.html` and importing `_macros.html as ui`.
2. In `__init__.py`, define `register(app)`. It calls `register_policies()`, subscribes events and registers
   jobs/periodic jobs and plan usage counters. Then export `MODULE = ModuleSpec(...)`.
3. Append `"teamhub.modules.<name>"` to `INSTALLED_MODULES`, after the modules whose tables it references.
4. HTML pages inside a workspace use `@bp.get("/w/<int:ws_id>/...")` with
   `@workspace_view` (`teamhub.modules.workspaces.context`). That sets `g.workspace` and `g.membership`, returns 404
   for non-members, and applies the locale. View functions keep the `ws_id` parameter. The helpers
   `current_workspace()` and `current_membership()` live there too.
5. API routes: `@api_auth_required`, then `workspaces.service.get_workspace_for_user(current_user(), ws_id)`, which
   raises 404 for non-members and deleted workspaces. Then call the service, which runs `permissions.require`.
6. Add translation keys to both catalogs and document the endpoints in `docs/api.md` (same section format).

## Module APIs other stages will call

- `accounts.service`: `get_user`, `get_active_user`, `require_user_by_id`, `find_user_by_email`,
  `find_user_by_handle`, `users_by_ids(ids) -> {id: User}`, `normalize_handle` (NFKC, lowercase, strips `@`), `signup(...)`,
  `authenticate`, `create_api_token`, `update_profile`, `change_password`, `deactivate_user`.
  `accounts.serializers.user_summary(user)` returns `{id, name, handle, email}`.
- `workspaces.models`: role constants `OWNER, ADMIN, MEMBER, VIEWER, GUEST`, `ROLES`, `ADMIN_ROLES`, `SEAT_ROLES`,
  `ASSIGNABLE_ROLES`. `Workspace.working_day_numbers`, `Workspace.today()` (date in the workspace timezone),
  `Workspace.deleted_at` (soft delete).
- `workspaces.service`: `get_workspace(id)` (None if deleted), `get_membership(user_id, ws_id)`,
  `role_of(user, ws)`, `is_member`, `get_workspace_for_user(user, ws_id)`, `list_user_workspaces(user)`,
  `member_user_ids(ws_id, roles=None)`, `count_members(ws_id, roles=None)`, `find_member_by_handle(ws_id, handle)`
  (use this for mentions), `active_workspace_timezones()`, `settings_of(ws)`, plus the lifecycle, member and
  invitation functions. Every one of those takes `actor` first and checks permissions.
- Workspace policies: `workspace.view`, `workspace.update`, `workspace.delete`, `workspace.transfer`,
  `workspace.view_members` (all roles except guest), `workspace.manage_members`, `workspace.invite`. Plan policies:
  `plan.view` (all roles except guest) and `plan.change` (owner only). Rules receive `(user, workspace)`.
- `plans.service`: `check_limit(workspace, resource, increment=1)` with resource one of `"projects"`, `"members"`,
  `"guests"`, `"storage"` (bytes). It raises `PlanLimitReached` with
  `details={resource, plan, limit, used, requested}`. `register_usage_counter(resource, fn(workspace_id) -> int)`:
  **the projects stage must register `"projects"` and the attachments stage `"storage"`**; until then usage is 0.
  Also `effective_plan(ws)`, `trial_status(ws)`, `limit_of`, `usage_of`, `is_over_limit`, `usage_summary`,
  `seat_count`, `guest_count`, `change_plan(actor, ws, code)`, `expire_trials()`, `start_trial(ws, actor_id=None)`.

## Test helpers (`tests/conftest.py`, `tests/factories.py`)

- The schema is built once per session with `init_db` into a template file and copied for each test. New
  migrations are picked up automatically.
- `frozen_clock` is autouse: the clock is frozen at `2026-03-02T09:00:00Z`, a Monday. Call
  `frozen_clock.advance(days=1)`.
- `app` (file DB in tmp_path), `client`, and `app_config` (override with
  `@pytest.mark.parametrize("app_config", [{...}])`). `ctx` is an active `test_request_context` for service tests.
- The `api` fixture is an `Api` instance:
  - `api.signup(email=None, name=None, password=DEFAULT_PASSWORD) -> ApiUser(id, email, name, handle, token, api)`
  - `api.create_workspace(owner, name="Acme", **extra) -> dict`
  - `api.invite(inviter, ws_id, email, role) -> {invitation, accept_url, token}`
  - `api.add_member(inviter, ws_id, role="member", **signup) -> ApiUser` (signup, invite and accept)
  - `api.as_user(token)` and `api.anonymous`
  - `ApiClient.get/post/patch/put/delete(path, json, expect=<status>)` returns the Flask response and asserts the
    status when `expect` is given.
- The `owner` fixture is `ApiUser` owner@example.com, "Olivia Owner". The `workspace` fixture is a dict for "Acme" in
  Europe/Paris.
- Factories (need `ctx`): `make_user(email=None, name=None, password=..., **kw)`, `make_workspace(owner=None,
  name=None, **kw)`, `add_member(workspace, role="member", user=None, inviter=None) -> User`, `owner_of(workspace)`.
  `DEFAULT_PASSWORD = "correct-horse-battery"`.
- For events in API tests, wrap the requests in `with app.app_context(): with events.capture("x.*") as captured:`.

## Deviations and decisions

- **Response shapes:** single resources are returned as bare objects. Signup returns `{user, token}`.
  `POST /auth/tokens` returns `{token, api_token}`. Invite returns `{invitation, accept_url, token}`. Accept returns
  `{workspace, membership}`. Extra endpoints beyond §9 are documented in docs/api.md: token list/revoke, `/me`,
  password, settings, transfer, leave, member CRUD, invitation preview/revoke, plans.
- **Per-app registries:** events, permissions, jobs and plan usage counters all live in `app.extensions`, so several
  apps can coexist in one process (tests).
- **Unit of work per request** (commit after a response < 400) instead of committing inside services.
- **Membership events:** creating a workspace emits `member.joined` for the owner (role owner) as well as
  `workspace.created`. Transfer emits two `member.role_changed`. Membership events use `entity_type="membership"`.
  Plan events use `entity_type="workspace"`. `plan.trial_started.data.ends_at` is an ISO string.
- **Seats:** when inviting, pending invitations in the same bucket count toward the seat or guest limit. On accept,
  the check counts actual seats only. The guest limit is 3 × max(seats, 1) on the free plan. `check_limit` also
  accepts `"guests"`.
- **Plan changes:** choosing a plan during the trial ends the trial (`plan.trial_ended`, then `plan.changed` with
  `old_plan` set to the effective plan, i.e. "team"). Downgrades are always allowed. The effective plan is computed
  from time (`trial_ends_at`), so it is correct even before the hourly `plans.expire_trials` job runs; the job only
  records the end and emits the event.
- **Workspace delete** is a soft delete (`deleted_at`) and revokes pending invitations. Deleted workspaces are skipped
  everywhere, including the periodic job workspace source.
- **Only the owner manages admins**: grants/revokes admin, invites admins and removes admins. Nobody changes their
  own role.
- **Invitation acceptance** requires the user's email to match (403 otherwise). Invitations expire after 7 days
  (409 with `details.reason`).
- **CSRF** tokens on HTML forms (disabled in TestingConfig; `CSRF_ENABLED`).
- Translations are JSON files, not dicts in i18n.py. The demo seed lives in `teamhub/demo.py` (refuses to run twice);
  extend it there.
- `workspaces.service._check_capacity` imports `plans.service` lazily, because plans imports workspace models.
  Skipped if plans is not installed.
- The overview page (`workspaces.overview`, `/w/<id>/`) is a placeholder dashboard (stats plus team). The tasks or
  dashboard stage should extend or replace it. The nav label key is `nav.overview`.
- **Size:** Python 5,263 lines, templates 750, CSS 1,085, JS 180 (about 7,280 app lines, above the 4.5-5.5k target;
  CSS is most of the overshoot). Tests: 2,226 lines.
