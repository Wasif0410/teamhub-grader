# Feature: Recurring tasks

**Status:** ready for development · **Area:** Tasks · **Requested by:** Product

## Why

Teams keep re-creating the same chores by hand: the weekly metrics review, the daily
stand-up notes, the monthly invoice run. We want a task to be able to repeat on a
schedule, so that finishing one occurrence lines up the next one automatically.

## What

### The recurrence rule

A task can carry a recurrence rule:

```json
{"frequency": "weekly", "interval": 2, "weekdays": [0, 3], "workdays_only": false, "ends_on": "2026-12-31"}
```

| Field           | Type           | Notes |
|-----------------|----------------|-------|
| `frequency`     | string         | Required. `daily`, `weekly` or `monthly`. |
| `interval`      | integer        | Optional, default `1`, at least 1. "Every N days / weeks / months". |
| `weekdays`      | list of ints   | Weekly only. `0` = Monday ... `6` = Sunday. If omitted for a weekly rule, it repeats on the weekday of the task's due date. Not allowed for daily/monthly. |
| `workdays_only` | boolean        | Daily only, default `false`. When true, only the workspace's working days count (Workspace settings → working days), so "every day" on a Friday means the next Monday in a Mon-Fri workspace. Not allowed for weekly/monthly. |
| `ends_on`       | date or `null` | Optional last date the series may land on. Must not be before the task's due date. |

API:

- Set it with a `recurrence` field when creating a task (`POST /api/v1/projects/<id>/tasks`) or
  updating one (`PATCH /api/v1/tasks/<id>`). `"recurrence": null` stops the task repeating.
- Every task in API responses has `recurrence`: `null`, or the rule with all five fields filled in
  (defaults applied, `weekdays` sorted; a weekly rule sent without weekdays comes back with the
  due date's weekday; `weekdays` is `[]` for daily/monthly rules; `ends_on` is `null` when not set).
- A recurring task must have a due date. Setting a rule without one is rejected.
- Invalid rules get our standard `422 validation_error` response; the field errors are keyed by
  `recurrence` or `recurrence.<field>` (for example `recurrence.interval`).
- Each task also exposes `recurrence_series_id` and `next_occurrence_id`. The series id is set as
  soon as a task gets a recurrence rule and is shared by every occurrence created from it; it is
  `null` for tasks that never had a rule. `next_occurrence_id` is the id of the task created when
  this one was completed, otherwise `null`.

### Completing a recurring task

When a recurring task is marked done (however that happens: status update, the complete
endpoint, or dragging the card into Done on the board), the next occurrence is created right away:

- same project, title, description, priority, assignee, labels and recurrence rule; status `todo`;
  it gets a normal new task key (e.g. `WEB-43`);
- its due date is computed **from the due date of the completed task, not from when it was
  completed**: finishing Friday's weekly task early on Monday still schedules the next one a week
  after Friday;
- daily: due date + interval days (or + interval working days with `workdays_only`);
- weekly: the next listed weekday after the due date in the same week, otherwise the first listed
  weekday `interval` weeks later (weeks run Monday to Sunday);
- monthly: same day of the month `interval` months later. Short months clamp to their last day but
  the series keeps its original day: Jan 31 → Feb 28 (29 in leap years) → Mar 31 → Apr 30;
- dates are evaluated in the workspace's timezone. If the series has fallen behind (the computed
  date is before *today* in the workspace's timezone), it skips forward along the schedule to the
  first date that is today or later. Missed occurrences are not back-filled;
- if the next date would fall after `ends_on`, the series is over and nothing is created.

Reopening a completed occurrence and completing it again must never create a second follow-up.
If the assignee can no longer be assigned to the project, the new occurrence is unassigned.

The new occurrence is a regular task in every way: it should show up in the project's activity
feed as a newly created task and the assignee should be notified just like for any task assigned to
them (and, as usual, people are not notified about things they did themselves).

### Listing a series

`GET /api/v1/tasks/<id>/occurrences` returns every task of that task's series, oldest first,
using our standard list format and pagination (`limit`, `cursor`, `{"data": [...], "next_cursor"}`).
For a task that has never repeated it returns just that task. Same visibility as `GET /api/v1/tasks/<id>`.

### Permissions

Exactly the same as editing a task: viewers cannot set or clear a recurrence, guests can only do it in
projects they belong to, and archived projects are read-only.

### Out of scope

No background generation: if a recurring task's due date passes while it is still open, nothing
is created automatically (no nightly job creates occurrences). The next occurrence only appears when
the current one is completed. No "edit all future occurrences", no yearly rules.

### UI

- Board cards and the task page show a small repeat indicator for recurring tasks, and the task page
  says how it repeats (e.g. "Repeats every 2 weeks on Mon, Thu").
- People who can edit the task can set, change or clear the recurrence from the task page.

### Done when

- API behaves as above, `docs/api.md` documents it, and existing behaviour is unchanged.
- Works on an existing database after upgrading (no manual steps beyond the usual `init-db`).
- Tests cover the new behaviour; the whole suite passes.
