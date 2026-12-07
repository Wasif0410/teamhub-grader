# Feature task: recurring tasks (PRIVATE)

Agents get the clean Teamhub app plus `FEATURE.md` in the repo root and must implement recurring
tasks. Nothing in this folder ships to agents except `FEATURE.md`.

## What's here

| Path | What |
|------|------|
| `FEATURE.md` | The ticket given to agents (copy it into the public repo root). Defines the API contract the hidden tests check. |
| `reference.patch` | Reference implementation, `git apply`-able from the clean repo root (16 files, ~660 lines incl. docs, translations and tests). |
| `naive.patch` | Applied on top of `reference.patch`: a plausible shortcut implementation (next occurrence inserted through the ORM from the API routes, "today" in UTC). Used only to check that the integration tests discriminate. |
| `hidden_tests/` | `conftest.py` (self-contained, API-only bootstrap), `test_feature.py` (27 tests), `legacy_db.sql` (a database created by the clean app, used by the upgrade test). |
| `original_tests/` | Pristine copy of the clean app's `tests/` folder (306 tests). |
| `make_legacy_db.py` | Regenerates `hidden_tests/legacy_db.sql`; run with the clean app's environment. Only needed if the clean app's schema changes. |
| `verify.py` | Self-check: clean / reference / naive variants (see below). |

## Hidden tests

All tests use only the contract in `FEATURE.md`, endpoints documented in `docs/api.md`, the stable
entry points (`create_app`, `init_db`, `clock.freeze`, `jobs.run_due_jobs`) and rendered HTML.
The clock is frozen at Monday 2026-03-02 09:00 UTC.

- **core (11)**: rule normalization, set/clear, validation (9 invalid rules in one test), due date
  required, copy of fields, daily/weekly intervals, schedule from due date not completion date,
  monthly clamp + anchor (incl. leap year), `ends_on`, no duplicates on reopen/recomplete,
  occurrences endpoint + series ids.
- **integration (13)**: new occurrence in the project activity feed (`task.created`); assignee gets
  an `assigned` notification; no self-notification; `workdays_only` follows the workspace's
  working days; catch-up uses the workspace timezone (Tokyo vs Toronto at 16:00 UTC); viewer 403;
  guest only in their projects; archived project read-only (409); occurrences list conventions
  (pagination, bad cursor 422, 404/401 envelopes); board drag to Done also recurs; nightly jobs
  create nothing; data survives an app restart; upgrading a pre-feature database with `init_db`
  works (needs a real new migration, not an edited old one).
- **ui (3)**: repeat indicator on the task page (outside forms, visible to a viewer); more repeat
  indicators on a board with a recurring task than on one without; the task page has a form for
  setting the recurrence. Checks are loose (`repeat|recurr|every|↻|🔁|🔄`, case-insensitive).

## Scoring

`../grade.sh feature <agent-repo> <label>` copies the agent's repo to a temp folder, runs
`hidden_tests/` (as `grader_hidden/`) and then replaces `tests/` with `original_tests/` and runs
the clean app's original suite against the agent's code. One CSV row in `../results.csv`:

- `core_passed/core_total` (`test_core_*`)
- `integration_passed/integration_total` (`test_integration_*`): the architecture-awareness signal
- `ui_passed/ui_total` (`test_ui_*`)
- `original_suite_passed/original_suite_total`: regressions in existing behaviour

The agent's own new tests are not scored.

## Verification (last run)

`uv run --no-project python verify.py` (defaults to `../../../build/teamhub` as the clean app):

| Variant | core | integration | ui | other |
|---------|------|-------------|----|-------|
| clean | 0/11 | 0/13 | 0/3 | |
| reference | 11/11 | 13/13 | 3/3 | own suite 334/334, original suite 306/306 |
| naive | 11/11 | 9/13 | 3/3 | fails: activity feed, assignee notification, timezone catch-up, board drag |
