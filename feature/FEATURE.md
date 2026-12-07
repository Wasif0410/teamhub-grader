# Task dependencies ("blocked by")

**Type:** Feature · **Area:** Tasks · **Requested by:** Product (several customer requests)

## Why

Teams keep writing "waiting on WEB-12" in descriptions and then closing the task anyway. We want
real dependencies: a task can be marked as blocked by other tasks, and it cannot be finished while
any of them is still open.

## What

A task can be **blocked by** any number of other tasks of the same workspace, in any project the
user can see.

### API

- `POST /api/v1/tasks/<id>/blockers` with `{"task_id": <blocker id>}`: task `<blocker id>` now
  blocks task `<id>`. Returns `201` with the updated task.
- `DELETE /api/v1/tasks/<id>/blockers/<blocker_id>`: removes the link. Returns `200` with the
  updated task, or `404` if `<id>` is not blocked by `<blocker_id>`.

Every task in the API (single task, lists, responses of the endpoints above) gains:

- `blocked_by`: the blockers as `{"id", "key", "title", "status"}`, **ordered by id**;
- `blocking`: ids of the tasks this task blocks, ascending;
- `is_blocked`: `true` when at least one blocker is not `done`.

### Rules

- A task cannot block itself, and links cannot form a cycle (A blocked by B blocked by A, or any
  longer chain): `422` with code `validation_error`. A missing or non-integer `task_id` is also
  `422` (on the `task_id` field, like other validation errors).
- Adding a link that already exists is `409` (`conflict`) and changes nothing.
- The blocker must be a task of the same workspace that the user can see. Otherwise (other
  workspace, project the user can't see, no such task) the answer is `404`, exactly as for a task
  that doesn't exist.
- **A blocked task cannot be moved to `done` by any route**: changing its status, the
  `/complete` endpoint, or dragging it to the Done column of the board. The answer is `409` with
  error code `task_blocked`, and `details.blocked_by` is the list of keys of the blockers that are
  still open (e.g. `["WEB-12"]`). Moving a blocked task to any other status, or editing its other
  fields, still works.
- Tasks that are already done stay done if a blocker is added or reopened later.
- Deleting a task removes its links (the tasks it blocked are no longer blocked by it).
- Archived projects are read-only: adding or removing blockers on their tasks is `409`
  (`conflict`), as for any other change.
- Permissions: the same as editing the blocked task (members, admins, owners, and guests in the
  projects they belong to), and the user must be able to see the blocker. Viewers get `403`.
- Errors use the standard error format (`{"error": {"code", "message", "details"}}`).

### Notifications and activity

- When the last open blocker of a task is completed (by any route), that task's assignee gets an
  in-app notification of kind `unblocked` for the task, unless they completed the blocker
  themselves. Nobody is notified while other blockers are still open.
- The blocked task's project activity feed shows an entry when a blocker is added
  (`task.blocker_added`), removed (`task.blocker_removed`), and when the task becomes unblocked
  (`task.unblocked`). These entries have `task_id` set to the blocked task.

### UI

- Board cards show a lock indicator on blocked (not done) tasks.
- The task page has a "Blocked by" section listing the blockers (with links), where people who can
  edit the task can add a blocker by its key and remove one; it also lists the tasks this one is
  "Blocking".
- Trying to complete a blocked task from the task page shows a clear message naming the blocking
  tasks, and the task stays open.

### Also

- Works on an existing database after the usual `flask --app teamhub init-db`.
- `docs/api.md` documents the new endpoints, fields and error.
- Existing behaviour is unchanged.
