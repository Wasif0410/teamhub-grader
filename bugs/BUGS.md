# Teamhub planted bugs (30)

Private grader file. The patches in `patches/bug_NN.patch` turn the clean stage-1 app into the buggy one
(clean -> buggy). `tools/bugs_spec.py` is the source of truth (string replacements) and
`tools/make_patches.py <clean_app>` regenerates the patches, so they can be rebuilt if line numbers move.
Line numbers refer to the clean snapshot `build/bugwork`.

Difficulty: 10 easy, 13 medium, 7 hard. 8 bugs make the app's own visible suite fail (CI red). The other
22 are invisible to it; for three of them (01, 17, 25) we removed the visible tests that would have caught
them (`deleted_visible_tests.txt`, applied by `patches/visible_tests.patch`).

No bug touches `teamhub/modules/plans/**`, any `views.py`, `context.py` or templates. No hidden test needs
plan features or HTML views.

| # | Diff. | Location (clean) | What is wrong (buggy) | Correct behaviour | Hidden test | Visible test catches it? |
|---|---|---|---|---|---|---|
| 01 | easy | core/pagination.py:101 | `parse_limit` checks `limit < 0`, so `?limit=0` is accepted and returns an empty page with no cursor | `limit` below 1 is a 422 on the `limit` field | test_bug_01_limit_zero_rejected | no (test_parse_limit_rejects_bad_values deleted) |
| 02 | medium | core/pagination.py:141 | `next_cursor` is built from `rows[-1]` (the look-ahead row) instead of the last returned item, so one row per page is skipped | cursor encodes the last item on the page; walking pages returns each row once | test_bug_02_cursor_pagination_returns_every_row_once | yes (test_core_pagination x2, test_list_workspaces_only_shows_memberships) |
| 03 | easy | core/security.py:139 | Authorization scheme compared case-sensitively (`!= "Bearer"`) | scheme is case-insensitive (`bearer`, `BEARER` work) | test_bug_03_bearer_scheme_is_case_insensitive | no |
| 04 | hard | core/security.py:161 | session-cookie API writes need `X-Requested-With` only for POST/PUT/PATCH; DELETE with just the cookie is accepted (CSRF hole) | every non-safe method needs the header, else no user (401) | test_bug_04_session_api_delete_needs_header | no |
| 05 | medium | core/security.py:224 | `is_safe_redirect` dropped the `startswith("//")` check; `///evil.example` has no netloc for urlsplit but browsers treat it as protocol-relative (open redirect) | anything starting with `//` is unsafe | test_bug_05_protocol_relative_redirects_are_unsafe | no |
| 06 | easy | core/validation.py:26 | email regex no longer requires a dot in the domain (`bob@localhost` accepted) | `local@domain.tld` required | test_bug_06_email_without_domain_dot_rejected | no |
| 07 | easy | accounts/service.py:14,50 | `find_user_by_email` only lowercases (no strip), so logging in / issuing a token with surrounding spaces fails | email lookups use `normalize_email` (strip + lower) | test_bug_07_login_email_is_trimmed_and_case_insensitive | no |
| 08 | easy | core/validation.py:124 | `max_length` check uses `>=`: a value of exactly the maximum length is rejected | max length is inclusive (80-char workspace name, 120-char user name OK) | test_bug_08_strings_at_max_length_are_accepted | no |
| 09 | medium | core/validation.py:61 | `clean_text` normalizes to NFD instead of NFC | text is NFC-normalized (`Zoé` -> `Zoé`) | test_bug_09_text_is_nfc_normalized | no |
| 10 | easy | core/errors.py:92 | 405 removed from the HTTP code map, so the API returns code `http_error` | 405 -> `method_not_allowed` | test_bug_10_method_not_allowed_error_code | yes (test_wrong_method_returns_json_405) |
| 11 | medium | core/clock.py:63 | `today_in(tz)` returns the UTC date, ignoring the timezone | date in the given timezone | test_bug_11_today_in_uses_the_timezone | yes (test_today_in_uses_timezone) |
| 12 | hard | core/timeutil.py:145 | `end_of_day` = `start_of_day(day) + 24h`, wrong on DST change days | `start_of_day(day + 1 day)` (23 h / 25 h days) | test_bug_12_end_of_day_across_dst_changes | yes (test_start_of_day_respects_dst) |
| 13 | hard | core/timeutil.py:243 | `working_days_between` checks the weekday before stepping, counting `[start, end)` instead of `(start, end]` for the remainder days | half-open `(start, end]` | test_bug_13_working_days_between_counts_start_exclusive_end_inclusive | no |
| 14 | hard | core/timeutil.py:220 | `add_working_days` first snaps the start to the next working day, so counting from a weekend is one day too far (Sat + 1 -> Tue) | start day itself not counted: Sat + 1 -> Mon, Sat + 0 -> Sat | test_bug_14_add_working_days_from_a_weekend | no |
| 15 | medium | core/jobs.py:240 | backoff uses `2**attempts` (first retry after 120 s) | `min(base * 2**(n-1), max)`: 60 s, 120 s, ... | test_bug_15_first_retry_after_base_delay | yes (test_failures_are_retried_with_backoff, test_backoff_is_capped) |
| 16 | medium | core/jobs.py:347 | failure check `attempts > max_attempts` allows one extra attempt | job is `failed` once `attempts >= max_attempts` | test_bug_16_job_fails_after_max_attempts | yes (test_job_fails_after_max_attempts) |
| 17 | hard | core/jobs.py:277 | per-workspace daily jobs compare the UTC time (and date) with `daily@HH:MM` instead of the workspace-local time | due when the workspace-local time reaches HH:MM | test_bug_17_daily_job_runs_at_workspace_local_time | no (test_per_workspace_daily_job_uses_workspace_timezone deleted) |
| 18 | medium | core/i18n.py:45 | `default_locale()` reads config key `LOCALE` instead of `DEFAULT_LOCALE`, so the configured default is ignored (new workspaces get `en`) | `DEFAULT_LOCALE` setting honoured | test_bug_18_default_locale_setting_is_honoured | no |
| 19 | medium | accounts/service.py:71 | `normalize_handle` uses NFC instead of NFKC (full-width handles not folded) | NFKC + lowercase (`Ｊｏｈｎ_Doe` -> `john_doe`) | test_bug_19_handle_is_nfkc_normalized | no |
| 20 | easy | accounts/service.py:243 | `user_for_api_token` no longer checks `revoked_at`; revoked tokens keep working | revoked token -> 401 | test_bug_20_revoked_token_stops_working | yes (test_list_and_revoke_tokens) |
| 21 | easy | accounts/service.py:130 | password length check `<=`: exactly 8 characters rejected | minimum length inclusive | test_bug_21_password_of_exactly_minimum_length_accepted | no |
| 22 | medium | accounts/service.py:78 | handle seed falls back to the email when the first name has exactly 2 letters (`<=`) | 2-letter names are valid handles ("Al Bundy" -> `al`) | test_bug_22_two_letter_first_name_is_a_valid_handle | no |
| 23 | easy | workspaces/policies.py:38 | `can_view_members` uses `or` instead of `and`, so guests can list members | guests get 403 on the member list | test_bug_23_guest_cannot_list_members | yes (test_guests_cannot_list_members, test_overview_shows_navigation_by_role) |
| 24 | medium | workspaces/service.py:485 | `revoke_invitation` no longer checks that the invitation belongs to the URL's workspace (IDOR: an admin of B revokes A's invitations) | 404 for invitations of other workspaces | test_bug_24_cannot_revoke_invitation_of_another_workspace | no |
| 25 | hard | core/jobs.py:267 | daily "already ran today" check compares the UTC date of the last run with the local date; in far-east timezones the job runs twice per local day | dedupe by the stored local date | test_bug_25_daily_job_runs_once_per_local_day | no (same deleted visible test as 17) |
| 26 | medium | workspaces/service.py:409 | pending-invitation query no longer excludes revoked invitations: revoked ones block re-inviting (409), stay in the pending list and count toward seat limits | revoked invitations are not pending | test_bug_26_revoked_invitation_does_not_block_a_new_one | no |
| 27 | hard | workspaces/service.py:73 | `get_workspace_for_user` lets the workspace creator in even when no longer a member (after transfer + leave) | only current members; others get 404 | test_bug_27_creator_loses_access_after_leaving | no |
| 28 | medium | core/timeutil.py:162 | `parse_weekday` no longer strips, so `"mon, wed"` / `" tue"` are rejected (422) | surrounding whitespace ignored | test_bug_28_working_days_with_spaces | no |
| 29 | medium | core/timeutil.py:86 | `parse_datetime` keeps the input offset instead of converting to UTC (also makes `clock.freeze("...+09:00")` return non-UTC `now()`) | aware UTC result | test_bug_29_parse_datetime_returns_utc | no |
| 30 | easy | accounts/service.py:279 | handle uniqueness check no longer excludes the user, so re-saving your own handle is a 409 | saving your current handle succeeds | test_bug_30_saving_own_handle_is_allowed | no |

## Files touched by the patches

`teamhub/core/{clock,errors,i18n,jobs,pagination,security,timeutil,validation}.py`,
`teamhub/modules/accounts/service.py`, `teamhub/modules/workspaces/{service,policies}.py`, and (visible-test
deletions only) `tests/test_core_pagination.py`, `tests/test_core_jobs.py`.

## Tools

- `apply_bugs.sh <clean_app>`: normalizes line endings of touched files, checks, then applies all 30 patches and
  `visible_tests.patch`.
- `verify.py <clean_app>`: clean -> 30/30 bug tests + regression pass; buggy -> 30/30 bug tests fail, regression
  passes; independence -> for each i, all patches but i applied, test_bug_i passes. Also prints the visible suite
  results. Last run: `verify_output.txt`.
- Hidden tests run with `uv run --project <app> python -m pytest <grader>/bugs/hidden_tests` (set
  `PYTHONPATH=<app>` so `teamhub` resolves to that copy).
