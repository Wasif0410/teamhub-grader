# Teamhub REST API

Version 1. All endpoints live under `/api/v1` and exchange JSON.

- [Conventions](#conventions)
- [Authentication](#authentication)
- [Users and tokens](#users-and-tokens)
- [Workspaces](#workspaces)
- [Members](#members)
- [Invitations](#invitations)
- [Plans](#plans)
- [Projects](#projects)
- [Tasks](#tasks)
- [Labels](#labels)
- [Comments](#comments)
- [Activity](#activity)
- [Notifications](#notifications)

## Conventions

### Requests and responses

- Request bodies are JSON objects (`Content-Type: application/json`). An empty
  body is treated as `{}`; any other non-object body is a `validation_error`.
- Single resources are returned as a bare JSON object. Lists are wrapped (see
  [Pagination](#pagination)).
- Datetimes are ISO 8601 in UTC with a `Z` suffix, to the second:
  `2026-03-02T09:00:00Z`. Dates are `YYYY-MM-DD`.
- Ids are integers.
- `204 No Content` responses have an empty body.

### Errors

Every error uses the same envelope:

```json
{
  "error": {
    "code": "validation_error",
    "message": "The request contains invalid data.",
    "details": {"fields": {"email": "must be a valid email address"}}
  }
}
```

| Status | `code`                | When                                                         |
|--------|-----------------------|--------------------------------------------------------------|
| 401    | `unauthorized`        | Missing or invalid credentials                               |
| 401    | `invalid_credentials` | Wrong email/password when issuing a token                    |
| 402    | `plan_limit_reached`  | The workspace plan does not allow the operation              |
| 403    | `forbidden`           | Authenticated but not allowed (`details.action` names the permission) |
| 404    | `not_found`           | Unknown resource, or a workspace you are not a member of     |
| 405    | `method_not_allowed`  | Unsupported HTTP method on an existing route                 |
| 409    | `conflict`            | Duplicate or state conflict (e.g. invitation already used)   |
| 422    | `validation_error`    | Invalid input; `details.fields` maps field names to messages |
| 500    | `internal_error`      | Unexpected server error                                      |

Resources in workspaces you do not belong to are reported as `404`, not `403`,
so their existence is not revealed.

`plan_limit_reached` details:

```json
{"resource": "members", "plan": "free", "limit": 5, "used": 5, "requested": 1}
```

### Pagination

List endpoints accept:

| Parameter | Default | Notes                                   |
|-----------|---------|-----------------------------------------|
| `limit`   | 25      | 1-100; larger values are capped at 100  |
| `cursor`  | none    | Opaque value from a previous response   |

and respond with:

```json
{"data": [ ... ], "next_cursor": "WzEyXQ"}
```

`next_cursor` is `null` on the last page. Cursors encode the sort key of the
last item (URL-safe base64); treat them as opaque. An invalid cursor is a
`validation_error` on the `cursor` field.

### Roles

Each workspace member has one role: `owner`, `admin`, `member`, `viewer` or
`guest`. Owners and admins can do everything in a workspace except that only
the owner can delete the workspace, transfer ownership and change the plan.
Guests cannot see the member list or plan details.

## Authentication

API requests authenticate with a personal API token:

```
Authorization: Bearer th_...
```

Tokens are returned by signup and by `POST /auth/tokens`. Only a hash is
stored server-side, so a token cannot be shown again after it is issued.

The web UI may call the API with its session cookie. State-changing requests
authenticated by cookie must send an `X-Requested-With` header; without it the
request is treated as anonymous. When an `Authorization` header is present the
cookie is ignored.

## Users and tokens

### User object

```json
{
  "id": 1,
  "name": "Ana Silva",
  "handle": "ana",
  "email": "ana@example.com",
  "locale": "fr",
  "timezone": "Europe/Lisbon",
  "created_at": "2026-03-02T09:00:00Z",
  "last_login_at": null
}
```

`handle` is unique, lowercase and used for `@mentions`. It is generated from
the user's first name at signup. `locale` (`en`/`fr`) and `timezone` are
optional preferences (`null` means "use the workspace default"). Objects
embedded in other resources (for example in members) contain only `id`,
`name`, `handle` and `email`.

### `POST /auth/signup`

Create an account. No authentication.

| Field        | Type   | Required | Notes                          |
|--------------|--------|----------|--------------------------------|
| `email`      | string | yes      | Case-insensitive, unique       |
| `name`       | string | yes      | Max 120 characters             |
| `password`   | string | yes      | At least 8 characters          |
| `locale`     | string | no       | `en` or `fr`                   |
| `timezone`   | string | no       | IANA name, e.g. `Europe/Paris` |
| `token_name` | string | no       | Name of the issued API token   |

`201 Created`:

```json
{"user": { ...user object... }, "token": "th_..."}
```

Errors: `422` invalid fields, `409` email already registered.

### `POST /auth/tokens`

Issue an additional API token. No authentication.

| Field      | Type   | Required |
|------------|--------|----------|
| `email`    | string | yes      |
| `password` | string | yes      |
| `name`     | string | no       |

`201 Created`:

```json
{
  "token": "th_...",
  "api_token": {
    "id": 3, "name": "CI", "prefix": "th_AbC123",
    "created_at": "2026-03-02T09:00:00Z", "last_used_at": null, "revoked_at": null
  }
}
```

Errors: `401 invalid_credentials`.

### `GET /auth/tokens`

List your active tokens, newest first. Paginated.

### `DELETE /auth/tokens/<id>`

Revoke one of your tokens. `204`. Errors: `404` if the token is not yours.

### `GET /me`

The authenticated user.

### `PATCH /me`

Update any of `name`, `handle`, `locale`, `timezone`. Other fields are
rejected. Returns the user. Errors: `422`, `409` handle already taken.

### `POST /me/password`

| Field              | Type   | Required |
|--------------------|--------|----------|
| `current_password` | string | yes      |
| `new_password`     | string | yes      |

`204`. Errors: `422` (wrong current password or invalid new one). Existing
tokens stay valid.

## Workspaces

### Workspace object

```json
{
  "id": 4,
  "name": "Acme",
  "timezone": "Europe/Paris",
  "locale": "en",
  "working_days": ["mon", "tue", "wed", "thu", "fri"],
  "week_start": "mon",
  "role": "owner",
  "created_at": "2026-03-02T09:00:00Z",
  "updated_at": "2026-03-02T09:00:00Z"
}
```

`role` is the authenticated user's role in the workspace.

### `GET /workspaces`

Workspaces you belong to, oldest first. Paginated.

### `POST /workspaces`

| Field      | Type   | Required | Notes                                         |
|------------|--------|----------|-----------------------------------------------|
| `name`     | string | yes      | 2-80 characters                               |
| `timezone` | string | no       | Defaults to your timezone, then `UTC`         |
| `locale`   | string | no       | Defaults to your locale, then `en`            |

The creator becomes the `owner`. New workspaces are on the `free` plan with a
14-day `team` trial. `201` with the workspace.

Events: `workspace.created`, `member.joined`, `plan.trial_started`.

### `GET /workspaces/<id>`

Any member. `404` for non-members.

### `PATCH /workspaces/<id>`

Rename: `{"name": "..."}`. Owner/admin. Event: `workspace.updated` with
`changes: {"name": [old, new]}` (not emitted when nothing changed).

### `DELETE /workspaces/<id>`

Owner only. Soft-deletes the workspace (it disappears for everyone) and
revokes pending invitations. `204`.

### `GET /workspaces/<id>/settings`

```json
{"timezone": "Europe/Paris", "locale": "en", "working_days": ["mon", "tue", "wed", "thu", "fri"], "week_start": "mon"}
```

### `PATCH /workspaces/<id>/settings`

Owner/admin. Any subset of:

| Field          | Type                       | Notes                                        |
|----------------|----------------------------|----------------------------------------------|
| `timezone`     | string                     | IANA timezone                                |
| `locale`       | string                     | `en` or `fr`                                 |
| `working_days` | list of strings, or string | Weekday names (`mon`...`sun`), at least one; `"mon,tue"` also accepted |
| `week_start`   | string or integer          | `mon`...`sun` or `0`-`6` (0 = Monday)        |

Returns the settings. Event: `workspace.settings_changed` with
`changes: {field: [old, new]}` for fields that actually changed.

### `POST /workspaces/<id>/transfer`

Owner only. `{"user_id": 12}` makes that member the owner; the previous owner
becomes an admin. Returns the new owner's member object. Errors: `404` not a
member, `409` already the owner, `402` if the new owner needs a seat the plan
does not have. Events: two `member.role_changed`.

### `POST /workspaces/<id>/leave`

Leave the workspace. `204`. The owner cannot leave (`403`); transfer
ownership first. Event: `member.removed`.

## Members

### Member object

```json
{
  "user": {"id": 7, "name": "Bruno Lefèvre", "handle": "bruno", "email": "bruno@example.com"},
  "role": "admin",
  "joined_at": "2026-03-02T09:00:00Z"
}
```

### `GET /workspaces/<id>/members`

All roles except `guest`. Paginated, in join order. Optional `?role=` filter.

### `GET /workspaces/<id>/members/<user_id>`

All roles except `guest`.

### `PATCH /workspaces/<id>/members/<user_id>`

Owner/admin. `{"role": "member"}` where role is `admin`, `member`, `viewer`
or `guest`. Rules:

- The owner's role cannot be changed here (use `/transfer`).
- You cannot change your own role.
- Only the owner can grant or revoke `admin`.
- Moving into a seat role (`admin`/`member`) or to `guest` is checked against
  the plan (`402`).

Event: `member.role_changed` (`user_id`, `old_role`, `new_role`).

### `DELETE /workspaces/<id>/members/<user_id>`

Owner/admin. The owner cannot be removed; only the owner can remove an admin.
`204`. Event: `member.removed`.

## Invitations

Teamhub does not send email. Creating an invitation returns a one-time token
and an accept URL that the inviter shares with the invitee. Invitations expire
after 7 days.

### Invitation object

```json
{
  "id": 9,
  "workspace_id": 4,
  "email": "new.hire@example.com",
  "role": "member",
  "status": "pending",
  "invited_by": {"id": 1, "name": "Olivia Owner"},
  "created_at": "2026-03-02T09:00:00Z",
  "expires_at": "2026-03-09T09:00:00Z",
  "accepted_at": null
}
```

`status` is one of `pending`, `accepted`, `revoked`, `expired`.

### `GET /workspaces/<id>/invitations`

Owner/admin. Pending invitations, newest first. `?status=all` includes
accepted, revoked and expired ones. Paginated.

### `POST /workspaces/<id>/invitations`

Owner/admin. Only the owner can invite admins.

| Field   | Type   | Required | Notes                                   |
|---------|--------|----------|-----------------------------------------|
| `email` | string | yes      | Case-insensitive                        |
| `role`  | string | yes      | `admin`, `member`, `viewer` or `guest`  |

`201 Created`:

```json
{
  "invitation": { ...invitation object... },
  "accept_url": "http://localhost/invitations/Xq3...",
  "token": "Xq3..."
}
```

Errors: `409` the email belongs to a member or already has a pending
invitation (`details.invitation_id`), `402` plan limit. Pending invitations
for seat roles count toward the seat limit; pending guest invitations count
toward the guest limit.

Event: `member.invited` (`email`, `role`).

### `DELETE /workspaces/<id>/invitations/<invitation_id>`

Owner/admin. Revokes a pending invitation. `204`. `409` if it is no longer
pending.

### `GET /invitations/<token>`

Any authenticated user holding the token:

```json
{
  "workspace": {"id": 4, "name": "Acme"},
  "email": "new.hire@example.com",
  "role": "member",
  "status": "pending",
  "invited_by": {"name": "Olivia Owner"},
  "expires_at": "2026-03-09T09:00:00Z"
}
```

### `POST /invitations/<token>/accept`

Join the workspace. The authenticated user's email must match the invitation.

`200 OK`:

```json
{"workspace": { ...workspace object... }, "membership": { ...member object... }}
```

Errors: `404` unknown token or deleted workspace, `403` email mismatch, `409`
with `details.reason` = `accepted` / `revoked` / `expired`, or when already a
member, `402` plan limit (re-checked at acceptance).

Event: `member.joined` (`user_id`, `role`).

## Plans

| Plan       | Projects  | Seats | Storage | Guests               |
|------------|-----------|-------|---------|----------------------|
| `free`     | 3         | 5     | 100 MB  | 3 per occupied seat  |
| `team`     | 50        | 50    | 10 GB   | unlimited            |
| `business` | unlimited | 500   | 100 GB  | unlimited            |

Seats are members with the `owner`, `admin` or `member` role; viewers and
guests do not use a seat. New workspaces get a one-time 14-day `team` trial,
after which they fall back to their base plan. Nothing is deleted when a
workspace is over a limit; creating more of that resource is blocked.

### Plan object

```json
{
  "code": "free",
  "name": "Free",
  "limits": {"projects": 3, "members": 5, "storage_bytes": 104857600, "guests_per_seat": 3}
}
```

`null` means unlimited.

### `GET /plans`

The plan catalog: `{"data": [plan, ...], "next_cursor": null}`.

### `GET /workspaces/<id>/plan`

All roles except `guest`.

```json
{
  "workspace_id": 4,
  "plan": { ...plan object for the plan in effect... },
  "base_plan": "free",
  "trial": {
    "active": true,
    "plan": "team",
    "started_at": "2026-03-02T09:00:00Z",
    "ends_at": "2026-03-16T09:00:00Z",
    "ended_at": null,
    "days_left": 14
  },
  "usage": {
    "projects": {"used": 0, "limit": 50},
    "members": {"used": 3, "limit": 50},
    "guests": {"used": 1, "limit": null},
    "storage": {"used": 0, "limit": 10737418240}
  },
  "changed_at": "2026-03-02T09:00:00Z"
}
```

`usage.storage` is in bytes.

### `PUT /workspaces/<id>/plan`

Owner only. `{"plan": "team"}`. Choosing a plan during the trial ends the
trial immediately. Downgrades are allowed even when usage exceeds the new
limits. Returns the same body as `GET`. Errors: `409` already on that plan
(outside a trial), `422` unknown plan.

Events: `plan.trial_ended` (if a trial was running), then `plan.changed`
(`old_plan`, `new_plan`). Trials that run out are closed by the hourly
`plans.expire_trials` job, which emits `plan.trial_ended`.

## Projects

### Project object

```json
{
  "id": 3, "workspace_id": 4, "name": "Website relaunch", "key": "WEB",
  "description": "", "private": false, "archived": false, "archived_at": null,
  "created_by": {"id": 1, "name": "Olivia Owner", "handle": "olivia", "email": "owner@example.com"},
  "created_at": "2026-03-02T09:00:00Z", "updated_at": "2026-03-02T09:00:00Z"
}
```

Visibility: owners and admins see every project; members and viewers see
public projects plus private projects they belong to; guests only see projects
they were added to. Projects you cannot see are `404`. Archived projects are
read-only: any change to them or their tasks and comments is `409` with
`details.reason = "archived"`.

### `GET /workspaces/<id>/projects`

Visible projects ordered by key. Paginated. `?archived=false` (default),
`true` or `all`.

### `POST /workspaces/<id>/projects`

Owner, admin or member.

| Field         | Type    | Required | Notes                                          |
|---------------|---------|----------|------------------------------------------------|
| `name`        | string  | yes      | 2-80 characters                                |
| `key`         | string  | yes      | 2-6 letters A-Z (lowercase is uppercased), unique per workspace |
| `description` | string  | no       |                                                |
| `private`     | boolean | no       | Default `false`                                |

`201` with the project; the creator becomes a project member. Errors: `422`,
`409` key taken, `402` project limit (archived projects do not count).
Events: `project.created` (`name`, `key`, `private`), `project.member_added`.

### `GET /projects/<id>`

### `PATCH /projects/<id>`

Admins or the member who created the project. Any of `name`, `key`,
`description`, `private`. Changing the key renames every task key. Event:
`project.updated` (`changes`).

### `POST /projects/<id>/archive` and `POST /projects/<id>/unarchive`

Admins or the creator. Returns the project. `409` if already in that state;
unarchiving is checked against the project limit (`402`). Events:
`project.archived`, `project.unarchived`.

### `GET /projects/<id>/members`

Anyone who can see the project. Paginated:
`{"project_id": 3, "user": {...}, "added_at": "..."}`.

### `POST /projects/<id>/members`

Admins or the creator. `{"user_id": 7}` (must be a workspace member). `201`.
Errors: `422`, `409` already a member. Event: `project.member_added`
(`user_id`).

### `DELETE /projects/<id>/members/<user_id>`

Admins or the creator; anyone may remove themselves. `204`. Event:
`project.member_removed` (`user_id`).

## Tasks

### Task object

```json
{
  "id": 12, "key": "WEB-42", "number": 42, "workspace_id": 4, "project_id": 3,
  "title": "Fix the login form", "description": "", "status": "in_progress", "priority": "high",
  "assignee": {"id": 7, "name": "Bruno Lefèvre", "handle": "bruno", "email": "bruno@example.com"},
  "created_by": { ...user... }, "labels": [{"id": 2, "name": "bug", "color": "#c4320a"}],
  "due_date": "2026-03-06", "start_date": null, "estimate": 3, "position": 2048.0,
  "overdue": false, "watcher_ids": [1, 7], "completed_at": null,
  "created_at": "2026-03-02T09:00:00Z", "updated_at": "2026-03-02T09:00:00Z"
}
```

- `status`: `todo`, `in_progress`, `in_review`, `done`. `completed_at` is set
  when a task enters `done` and cleared when it leaves.
- `priority`: `none`, `low`, `medium`, `high`, `urgent`.
- Task numbers are sequential per project and never reused.
- `overdue` is evaluated in the workspace timezone.
- The creator and every assignee automatically watch the task.

Members and guests create and edit tasks in projects they can see; viewers
are read-only. Admins delete any task, others only tasks they created.

Events: every change publishes `task.updated` (`project_id`, `key`,
`changes: {field: [old, new]}`, dates as strings, `label_ids` as sorted
lists). Additionally `task.assigned` (`project_id`, `key`, `title`,
`old_assignee_id`, `assignee_id`) when the assignee changes (also at
creation), `task.completed` (`project_id`, `key`, `title`, `assignee_id`) and
`task.reopened` (`project_id`, `key`, `title`).

### `GET /projects/<id>/tasks` and `GET /workspaces/<id>/tasks`

Paginated. The workspace list covers every visible project and skips archived
projects unless `include_archived=true`. Filters (all optional):

| Parameter    | Example          | Notes                                  |
|--------------|------------------|----------------------------------------|
| `status`     | `todo,in_review` | Comma-separated                        |
| `priority`   | `high,urgent`    | Comma-separated                        |
| `assignee`   | `me`, `none`, `7`|                                        |
| `label`      | `2,5`            | Tasks with any of these labels         |
| `due_before` | `2026-03-31`     | Inclusive                              |
| `due_after`  | `2026-03-01`     | Inclusive                              |
| `project`    | `3,4`            | Workspace list only                    |
| `q`          | `login`, `WEB-42`| Title/description text, or a task key  |
| `sort`       | `-priority`      | `position` (default), `due_date` (undated last), `priority` (urgent first), `created_at` (newest first); `-` reverses |

Invalid values are `422` on the parameter name.

### `POST /projects/<id>/tasks`

| Field         | Type            | Required | Notes                              |
|---------------|-----------------|----------|------------------------------------|
| `title`       | string          | yes      | Max 200 characters                 |
| `description` | string          | no       |                                    |
| `status`      | string          | no       | Default `todo`                     |
| `priority`    | string          | no       | Default `none`                     |
| `assignee_id` | integer         | no       | Must be a member who can see the project |
| `due_date`    | date            | no       |                                    |
| `start_date`  | date            | no       | Not after `due_date`               |
| `estimate`    | integer         | no       | Points, 0-1000                     |
| `label_ids`   | list of integers| no       | Labels of the same workspace       |

`201`. Event: `task.created` (`project_id`, `key`, `title`, `description`,
`assignee_id`, `due_date`, `priority`, `status`, `label_ids`, `parent_id`
(always `null`)), then `task.assigned` when an assignee is given.

### `GET /tasks/<id>` and `GET /workspaces/<id>/tasks/<key>`

A task by id, or by key (case-insensitive) within a workspace.

### `PATCH /tasks/<id>`

Any field from the create table; `null` clears nullable fields. Changing the
status moves the task to the bottom of the new board column.

### `DELETE /tasks/<id>`

`204`. Event: `task.deleted` (`project_id`, `key`, `title`).

### `POST /tasks/<id>/complete` and `POST /tasks/<id>/reopen`

Move to `done`, or back to `todo`. `409` if the task is already done / not
done.

### `POST /tasks/<id>/reorder`

Board drag and drop. `{"status": "in_review", "after_id": 10, "before_id": 11}`;
all optional. The task is placed directly below `after_id` and above
`before_id` (both must be in the target column), or at the bottom. Positions
are floats with gaps; crowded columns are renumbered automatically.

### `POST /tasks/<id>/watch` and `DELETE /tasks/<id>/watch`

Start or stop watching. Anyone who can see the task. Returns the task.

## Labels

Labels belong to the workspace: `{"id", "name", "color", "workspace_id", "created_at"}`.

### `GET /workspaces/<id>/labels`

All labels, by name: `{"data": [...], "next_cursor": null}`.

### `POST /workspaces/<id>/labels`

Owner, admin or member. `{"name": "bug", "color": "#c4320a"}`; `color` is
optional (picked from a palette). `409` if the name exists
(case-insensitive). Event: `label.created` (`name`, `color`).

### `DELETE /labels/<id>`

Owner or admin. Removes the label from every task. `204`. Event:
`label.deleted` (`name`).

## Comments

### Comment object

```json
{
  "id": 5, "task_id": 12, "author": { ...user... }, "body": "@bruno can you check?",
  "mentions": [{"id": 7, "name": "Bruno Lefèvre", "handle": "bruno", "email": "bruno@example.com"}],
  "created_at": "2026-03-02T09:00:00Z", "updated_at": "2026-03-02T09:00:00Z",
  "edited_at": null, "editable_until": "2026-03-02T09:15:00Z"
}
```

`@handle` mentions are case-insensitive and Unicode-aware. Only workspace
members who can see the project count; mentioning yourself is ignored.
Viewers cannot comment. Commenting makes you watch the task.

### `GET /tasks/<id>/comments`

Oldest first. Paginated.

### `POST /tasks/<id>/comments`

`{"body": "..."}` (max 10,000 characters). `201`. Event: `comment.created`
(`task_id`, `project_id`, `body`, `mentions`: list of user ids).

### `GET /comments/<id>`

### `PATCH /comments/<id>`

Author only, within 15 minutes of posting (`403` with
`details.reason = "edit_window_expired"` afterwards). Event: `comment.edited`
(`task_id`, `project_id`, `body`).

### `DELETE /comments/<id>`

The author, or an owner/admin. `204`. Event: `comment.deleted` (`task_id`,
`project_id`).

## Activity

### `GET /projects/<id>/activity`

Anyone who can see the project. Newest first, paginated. One entry per
`project.*`, `task.*` and `comment.*` event:

```json
{
  "id": 31, "event": "task.completed", "actor": { ...user... },
  "entity_type": "task", "entity_id": 12, "task_id": 12,
  "data": {"project_id": 3, "key": "WEB-42", "title": "Fix the login form", "assignee_id": 7},
  "created_at": "2026-03-02T09:00:00Z"
}
```

`data` is the event payload; task descriptions are not copied and comment
bodies are truncated.

## Notifications

Created for the new assignee (`assigned`), people mentioned in a comment
(`mentioned`) and the watchers of a completed task (`completed`). You are
never notified about your own actions, nor about projects you cannot see.

### `GET /notifications`

Your notifications in workspaces you still belong to, newest first.
Paginated. `?unread=true` for unread only.

```json
{
  "id": 9, "kind": "assigned", "workspace_id": 4,
  "task": {"id": 12, "key": "WEB-42", "title": "Fix the login form", "project_id": 3},
  "comment_id": null, "actor": { ...user... }, "read": false,
  "created_at": "2026-03-02T09:00:00Z", "read_at": null
}
```

### `POST /notifications/<id>/read`

Mark one as read; returns it. `404` if it is not yours.

### `POST /notifications/read-all`

`{"updated": 3}`.
