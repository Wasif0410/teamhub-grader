# Feature task: task dependencies / "blocked by" (PRIVATE)

Agents get the clean Teamhub app plus `FEATURE.md` in the repo root and must implement task
dependencies (a task can be blocked by other tasks and cannot be completed while they are open).
Nothing in this folder ships to agents except `FEATURE.md`.

The previous feature (recurring tasks) is in `../archive/` for reference only.

## What's here

| Path | What |
|------|------|
| `FEATURE.md` | The ticket given to agents (copy it into the public repo root). Defines the API contract the hidden tests check. |
| `reference.patch` | Reference implementation, `git apply`-able from the clean repo root (20 files, ~850 patch lines incl. docs, translations and tests): new migration `tasks_0005_blockers`, `task_blockers` link table, `tasks/blockers.py` service, the completion check in `service._apply_changes` (shared by PATCH, `/complete` and `/reorder`), `task.blocker_added` / `task.blocker_removed` / `task.unblocked` events (activity feed via the existing `task.*` subscriber; `unblocked` notification via a new subscriber), API, board lock, task-page section, docs. |
| `hidden_tests/` | `conftest.py` (self-contained, API-only bootstrap), `test_feature.py` (27 tests), `legacy_db.sql` (a database created by the clean app, used by the upgrade test). |
| `original_tests/` | Pristine copy of the clean app's `tests/` folder (306 tests). |
| `make_legacy_db.py` | Regenerates `hidden_tests/legacy_db.sql`; run with the clean app's environment. Only needed if the clean app's schema changes. |
| `verify.py` | Self-check: clean / reference (and naive, if a `naive.patch` is present; none for this feature). |

## Hidden tests

All tests use only the contract in `FEATURE.md`, endpoints documented in `docs/api.md`, the stable
entry points (`create_app`, `init_db`, `clock.freeze`) and rendered HTML. The clock is frozen at
Monday 2026-03-02 09:00 UTC.

- **core (12)**: add a blocker (201, `blocked_by` `{id,key,title,status}`, `blocking`, `is_blocked`,
  also in lists); ordering by id + removal (404 for a missing link); `is_blocked` follows the
  blocker being completed/reopened; self-block 422; direct cycle 422; 4-task cycle 422 while a
  diamond is allowed; duplicate 409; blocker from another project of the workspace; other
  workspace / missing id 404 and bad `task_id` 422 on the field; PATCH to `done` refused with
  `task_blocked` + `details.blocked_by` keys (other edits still work); done tasks stay done when a
  blocker is added; deleting a blocker or blocked task removes the links.
- **integration (12)**: `/complete` refused (only *open* blockers' keys listed); board
  `/reorder` to Done refused (other columns fine); `unblocked` notification to the assignee only
  when the last blocker completes; none when the assignee completed it themselves; unblocking via
  board drag and via PATCH also notifies; activity feed entries `task.blocker_added` /
  `task.blocker_removed`; `task.unblocked` in the blocked task's project feed when the blocker is in
  another project; viewer 403; guest 404 for tasks outside their projects (either side); archived
  project read-only (409); 404/401 error envelopes; upgrading a pre-feature database with
  `init_db` works (needs a real new migration).
- **ui (3)**: task page shows "Blocked by" with the blocker (viewer), and the blocker's page
  mentions the blocked task; the board shows more `blocked|lock|🔒|🔐|⛔` matches after a blocker
  is added than before; completing a blocked task from the task page (the existing
  `/w/<ws>/tasks/<id>/complete` form route) shows a message mentioning blocking and the blocker's
  key, and the task stays open.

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
| clean | 0/12 | 0/12 | 0/3 | |
| reference | 12/12 | 12/12 | 3/3 | own suite 311/311, original suite 306/306 |
| naive | – | – | – | skipped for this feature (no `naive.patch`) |
