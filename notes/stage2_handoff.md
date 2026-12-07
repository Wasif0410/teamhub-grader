# Stage 2 handoff (projects, tasks, comments, activity, notifications)

Repo: `build/teamhub`. `uv run pytest -q`: 306 passed in about 14 s. Fresh `init-db` (18 migrations) + `seed-demo` +
`jobs run-due` work. `uvx ruff check teamhub tests` is clean. INSTALLED_MODULES order: accounts, workspaces, plans,
projects, tasks, comments, activity, notifications. Mid-stage scope cuts (from the coordinator): no attachments, no bulk
update, no move-between-projects, no subtasks, no project delete, no project settings page or label UI. No audit,
search, reports or reminders: this was the last build stage.

## Public service functions

- `projects.service`: `visible_project_ids(user, workspace_id, *, include_archived=True) -> list[int]` (ascending),
  `visible_projects_query(...)` (a Select), `can_view_project(user, project)`, `workspace_role(user, ws_id)`,
  `get_project(id)` (None if missing or workspace deleted, no permission check), `get_visible_project(user, id)` (404),
  `users_who_can_view(project)`, `member_user_ids(project_id)`, `ensure_active(project)` (409
  `details.reason="archived"`), `count_active_projects(ws_id)` (registered as the `"projects"` plan counter; archived
  projects do not count, and unarchiving re-checks the limit).
  Visibility: owner/admin see all; member/viewer see public + private they belong to; guest only projects they belong
  to. The creator is added as a project member.
- `tasks.service`: `get_task(id)`, `get_visible_task(user, id)`, `get_task_by_key(user, ws_id, "WEB-42")`,
  `tasks_by_ids(ids)`, `visible_tasks_query(user, ws_id, *, include_archived=True)`, `watcher_ids(task_id)`,
  `add_watcher(task, user_id)`, `due_soon_cutoff(workspace, days=None)` (N working days after today in the workspace tz,
  config `DUE_SOON_WORKING_DAYS=2`), `is_due_soon(task, ws)`, `Task.is_overdue(today)`, `open_task_counts(ids)`,
  `can_be_assigned(user, project)`. Models: `STATUSES`, `OPEN_STATUSES`, `PRIORITIES`, `PRIORITY_RANK`; `Task.key`.
  `tasks.dashboard.build(user, ws)` feeds the overview page (`workspaces.overview` imports it lazily).
- `comments.service`: `list_comments`, `get_visible_comment`, `edit_window()` (config `COMMENT_EDIT_WINDOW`, 15 min).
  `comments.mentions.extract_handles(text)` / `resolve_mentions(text, project, author_id=)`.
- `activity.service.record(event)` subscribes to `project.*`, `task.*`, `comment.*`; `recent(user, project)`.
- `notifications.service`: kinds `assigned` (new assignee), `mentioned`, `completed` (task watchers); never the actor;
  only users who can see the project; lists are limited to workspaces the user still belongs to.

## Events as emitted

All task events: `entity_type="task"`, `entity_id=task.id`, data always starts with `project_id`, `key`.
- `project.created [name, key, private]`, `project.updated [changes]`, `project.archived []`, `project.unarchived []`,
  `project.member_added [user_id]`, `project.member_removed [user_id]`. `entity_type="project"`,
  `entity_id=project.id`. Creating a project also emits `project.member_added` for the creator.
- `task.created [project_id, key, title, description, assignee_id, due_date, priority, status, label_ids, parent_id]`
  (`parent_id` is always None, no subtasks; `due_date` is an ISO string; `label_ids` sorted).
- `task.updated [project_id, key, changes{field: [old, new]}]`. Includes status and assignee changes too. Dates are ISO
  strings and `label_ids` are sorted lists. Position-only moves on the board emit nothing.
- `task.assigned [project_id, key, title, old_assignee_id, assignee_id]`. Emitted after `task.updated`, and also at
  creation when an assignee is given (`old_assignee_id=None`). Unassigning gives `assignee_id=None`.
- `task.completed [project_id, key, title, assignee_id]` / `task.reopened [project_id, key, title]` after
  `task.updated`, on entering or leaving `done` (reopen goes to `todo`).
- `task.deleted [project_id, key, title]`.
- `comment.created [task_id, project_id, body, mentions]`. `mentions` holds user ids, deduplicated, without the author.
  `comment.edited [task_id, project_id, body]`, `comment.deleted [task_id, project_id]`. `entity_type="comment"`.
- `label.created [name, color]`, `label.deleted [name]`. `entity_type="label"`.

## Test helpers added

- conftest: `api.create_project(user, ws_id, name="Website", key="WEB", **extra)`,
  `api.create_task(user, project_id, title=..., **extra)`, and a `project` fixture (WEB in the `workspace` fixture).
- factories: `make_project(workspace, actor=None, name=None, key=None, **data)`,
  `make_task(project, actor=None, title=None, **data)`, `make_label(workspace, name=None, actor=None, **data)`.
- `events.capture` only supports exact names, `"ns.*"` and `"*"` (so `"project.member_*"` matches nothing).

## Deviations and decisions

- Archived project writes return 409 (`reason: archived`), checked before permissions. Policies also deny writes on
  archived projects so that `can()` hides buttons.
- Project keys: input is stripped and uppercased, then it must match `^[A-Z]{2,6}$`. Changing a key renames all task
  keys.
- Who manages a project (update/archive/members): owner, admins, or the member who created it.
  Who deletes a task: admins, or the task's creator. Labels: members can create; only admins delete. There is no label
  update endpoint.
- Leaving a workspace (`member.removed`) drops that user's project memberships and task watches, without emitting
  events.
- Sorting: `priority` defaults to urgent first and `created_at` to newest first. `due_date` puts undated tasks last.
  A `-` prefix reverses the order. `due_before` and `due_after` are inclusive.
- Translation placeholders cannot be named `key`, because it clashes with `t(key, ...)`. Use `{task}`.
- Size: new modules come to 3,735 lines (Python + templates): projects 836, tasks 1,739, comments 569, activity 249,
  notifications 342. The whole app is now about 11.5k lines (Python 8,705, templates 1,183, CSS 1,328, JS 263). That is
  above the 8-9k goal. New tests: 1,175 lines (whole suite 3,505).
