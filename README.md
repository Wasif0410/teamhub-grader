# teamhub-grader (PRIVATE)

Hidden tests and answer keys for the two Teamhub tasks. **Never give this repo, or any file in it,
to an agent under test, and keep it out of reach of the machine/user account the agents run as.**

| Public repo the agent gets | Prompt | Graded by |
|---|---|---|
| `teamhub-bugs` (app with 30 planted bugs) | your bug-fix prompt | `bugs/hidden_tests/` |
| `teamhub-feature` (clean app + `FEATURE.md`) | "Implement the feature described in FEATURE.md." | `feature/hidden_tests/` + `feature/original_tests/` |

## Grading a run

Run this as a user the agents cannot read from (see "Anti-cheat" below):

```bash
./grade.sh bugs    ~/study/bugs/fh-1    fh-1
./grade.sh feature ~/study/feature/cc-1 cc-1
```

The agent's folder is copied to a temp dir first (never modified). One row per run is appended to
`results.csv`.

- **bugs:** `bugs_fixed / 30` (one hidden test per bug) and `regression_passed / 28` (existing
  behaviour that must still work; catches "fixes" that break things). `detail` lists the fixed bug ids;
  look them up in `bugs/BUGS.md`.
- **feature:** `core / 11` (the feature works), `integration / 13` (it is wired into the
  architecture: activity feed, notifications, workspace timezone and working days, permissions,
  migrations, board), `ui / 3`, and `original_suite / 306` (the clean app's own tests run against the
  agent's code, so nothing got broken).

## Layout

```
grade.sh                 one-command grader
DESIGN.md                internal design of the app
notes/                   build hand-off notes
bugs/
  BUGS.md                the 30 bugs: location, what is wrong, correct behaviour, difficulty
  hidden_tests/          conftest.py, test_bugs.py (30), test_regression.py (28)
  patches/               bug_01..30.patch + visible_tests.patch (clean -> buggy)
  apply_bugs.sh          rebuild the buggy repo from a clean copy
  verify.py              clean passes all / buggy fails all / each bug independent
  tools/                 bugs_spec.py + make_patches.py (regenerate patches if code moves)
feature/
  FEATURE.md             the spec given to agents (same file as in teamhub-feature)
  hidden_tests/          conftest.py, test_feature.py (27), legacy_db.sql
  original_tests/        pristine copy of the clean app's test suite (306 tests)
  reference.patch        reference implementation (clean -> done properly)
  naive.patch            shortcut implementation used to prove the integration tests discriminate
  verify.py              clean fails all / reference passes all / naive fails integration
```

## Verified results (final codebase)

| Check | Result |
|---|---|
| bugs: clean app | 30/30 bug tests, 28/28 regression |
| bugs: buggy repo | 0/30 bug tests, 28/28 regression; its own visible suite: 24 failing tests |
| feature: clean app | core 0/11, integration 0/13, ui 0/3, original 306/306 |
| feature: reference | core 11/11, integration 13/13, ui 3/3, original 306/306 |
| feature: naive shortcut | core 11/11, integration 9/13, ui 3/3 |

## Anti-cheat

1. `teamhub-feature` is the clean app, i.e. the answer key for the bug task. Keep both public repos
   **private** on GitHub, and never have the feature repo (or a clone of it) reachable during a bug run.
2. Do not leave GitHub credentials (`gh auth`, git credential helpers, tokens) in the environment the
   agents run in; with them an agent could clone your other private repos.
3. WSL can read the whole Windows drive under `/mnt/c`. During runs, keep this repo off that drive,
   or disable automount (`/etc/wsl.conf`: `[automount]` `enabled = false`, then `wsl --shutdown`).
4. Lock finished runs and harness session histories away between runs (root-owned 700 folder,
   `sudo -k` afterwards), as in the 3D game flow.
5. After each run, grep its logs for `teamhub-grader`, `teamhub-feature`, `BUGS.md`, `reference.patch`.
