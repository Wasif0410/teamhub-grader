"""Task business logic: tasks, statuses, assignment, labels, watchers and board order.

Every change goes through ``_apply_changes``, which records the old and new
value of each field and publishes the events other modules rely on:

* ``task.updated`` with ``changes: {field: [old, new]}`` for any change;
* ``task.assigned`` when the assignee changes (also on creation);
* ``task.completed`` / ``task.reopened`` when a task enters or leaves ``done``.

Tasks in projects the user cannot see are reported as missing (``NotFound``).
"""

from collections.abc import Iterable, Mapping
from datetime import date
from typing import Any

from flask import current_app
from sqlalchemy import Select, func, select
from sqlalchemy.orm import selectinload

from teamhub.core import clock, events, permissions, timeutil
from teamhub.core.db import session
from teamhub.core.errors import Conflict, NotFound, ValidationError
from teamhub.core.pagination import SortKey
from teamhub.core.validation import Validator
from teamhub.modules.accounts import service as accounts
from teamhub.modules.accounts.models import User
from teamhub.modules.projects import service as projects
from teamhub.modules.projects.models import Project
from teamhub.modules.workspaces import service as workspaces
from teamhub.modules.workspaces.models import Workspace

from . import filters, labels, ordering
from .models import DONE, OPEN_STATUSES, PRIORITIES, STATUSES, TODO, Label, Task, TaskWatcher

FIELDS = (
    "title",
    "description",
    "status",
    "priority",
    "assignee_id",
    "due_date",
    "start_date",
    "estimate",
    "label_ids",
)
TITLE_MAX_LENGTH = 200
DESCRIPTION_MAX_LENGTH = 20000
ESTIMATE_MAX = 1000
DEFAULT_DUE_SOON_DAYS = 2


# --------------------------------------------------------------------------
# Lookups
# --------------------------------------------------------------------------


def get_task(task_id: int) -> Task | None:
    """The task with this id (no permission check), unless its workspace was deleted."""
    task = session.get(Task, task_id)
    if task is None or workspaces.get_workspace(task.workspace_id) is None:
        return None
    return task


def get_visible_task(user: User, task_id: int) -> Task:
    task = get_task(task_id)
    if task is None or not projects.can_view_project(user, task.project):
        raise NotFound("Task not found.")
    return task


def get_task_by_key(user: User, workspace_id: int, key: str) -> Task:
    """Look a task up by its key (``WEB-42``, case-insensitive) within a workspace."""
    parsed = filters.parse_task_key(key)
    task = None
    if parsed is not None:
        task = session.scalar(
            select(Task)
            .join(Project, Project.id == Task.project_id)
            .where(Project.workspace_id == workspace_id, Project.key == parsed[0], Task.number == parsed[1])
        )
    if task is None:
        raise NotFound("Task not found.")
    return get_visible_task(user, task.id)


def tasks_by_ids(task_ids: Iterable[int]) -> dict[int, Task]:
    ids = set(task_ids)
    if not ids:
        return {}
    return {task.id: task for task in session.scalars(select(Task).where(Task.id.in_(ids)))}


def visible_tasks_query(user: User, workspace_id: int, *, include_archived: bool = True) -> Select:
    """``SELECT`` of every task ``user`` may read in the workspace."""
    project_ids = projects.visible_projects_query(user, workspace_id, include_archived=include_archived)
    return select(Task).where(Task.project_id.in_(project_ids.with_only_columns(Project.id)))


def open_task_counts(project_ids: Iterable[int]) -> dict[int, int]:
    ids = list(project_ids)
    if not ids:
        return {}
    rows = session.execute(
        select(Task.project_id, func.count(Task.id))
        .where(Task.project_id.in_(ids), Task.status.in_(OPEN_STATUSES))
        .group_by(Task.project_id)
    )
    return {project_id: count for project_id, count in rows}


def due_soon_cutoff(workspace: Workspace, days: int | None = None) -> date:
    """Last due date that counts as "due soon": N working days after today (workspace tz)."""
    if days is None:
        days = int(current_app.config.get("DUE_SOON_WORKING_DAYS", DEFAULT_DUE_SOON_DAYS))
    return timeutil.add_working_days(workspace.today(), days, workspace.working_day_numbers)


def is_due_soon(task: Task, workspace: Workspace) -> bool:
    """Open, not overdue, and due within the workspace's due-soon window."""
    if task.due_date is None or task.is_done:
        return False
    return workspace.today() <= task.due_date <= due_soon_cutoff(workspace)


# --------------------------------------------------------------------------
# Lists
# --------------------------------------------------------------------------


def project_tasks_query(actor: User, project: Project, args: Mapping[str, Any]) -> tuple[Select, list[SortKey], bool]:
    """Filtered query, sort keys and direction for a project's task list."""
    permissions.require(actor, "project.view", project)
    task_filters = filters.parse_filters(args)
    keys, descending = filters.sort_keys(args.get("sort"))
    query = select(Task).where(Task.project_id == project.id).options(selectinload(Task.labels))
    return filters.apply_filters(query, task_filters, actor), keys, descending


def workspace_tasks_query(
    actor: User, workspace: Workspace, args: Mapping[str, Any]
) -> tuple[Select, list[SortKey], bool]:
    """Like ``project_tasks_query`` across every visible project of the workspace.

    Tasks of archived projects are left out unless ``include_archived=true``.
    """
    task_filters = filters.parse_filters(args)
    keys, descending = filters.sort_keys(args.get("sort"))
    include_archived = str(args.get("include_archived", "")).lower() in ("1", "true", "yes")
    query = visible_tasks_query(actor, workspace.id, include_archived=include_archived)
    query = query.options(selectinload(Task.labels))
    return filters.apply_filters(query, task_filters, actor), keys, descending


def board_columns(actor: User, project: Project, args: Mapping[str, Any] | None = None) -> dict[str, list[Task]]:
    """Tasks of a project grouped by status, each column in board order."""
    query, _keys, _descending = project_tasks_query(actor, project, args or {})
    columns: dict[str, list[Task]] = {status: [] for status in STATUSES}
    for task in session.scalars(query.order_by(Task.position, Task.id)):
        columns[task.status].append(task)
    return columns


# --------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------


def _read_fields(v: Validator, *, creating: bool) -> dict[str, Any]:
    new: dict[str, Any] = {}
    if creating or v.has("title"):
        new["title"] = v.string("title", required=True, max_length=TITLE_MAX_LENGTH)
    if v.has("description"):
        description = v.string("description", default="", max_length=DESCRIPTION_MAX_LENGTH, strip=False)
        new["description"] = (description or "").strip()
    if v.has("status"):
        new["status"] = v.choice("status", STATUSES, required=True)
    if v.has("priority"):
        new["priority"] = v.choice("priority", PRIORITIES, required=True)
    if v.has("assignee_id"):
        new["assignee_id"] = None if v.data["assignee_id"] in (None, "") else v.integer("assignee_id", min_value=1)
    if v.has("estimate"):
        raw = v.data["estimate"]
        new["estimate"] = None if raw in (None, "") else v.integer("estimate", min_value=0, max_value=ESTIMATE_MAX)
    for name in ("due_date", "start_date"):
        if v.has(name):
            new[name] = v.date(name)
    if v.has("label_ids"):
        new["label_ids"] = [] if v.data["label_ids"] is None else v.integer_list("label_ids", required=True)
    return new


def can_be_assigned(user: User | None, project: Project) -> bool:
    """Assignees must be active workspace members who can see the project."""
    return user is not None and user.is_active and projects.can_view_project(user, project)


def _check_references(project: Project, task: Task | None, new: dict[str, Any]) -> list[Label] | None:
    """Validate ids and cross-field rules; returns the labels to set, if any."""
    if new.get("assignee_id") is not None and not can_be_assigned(accounts.get_user(new["assignee_id"]), project):
        raise ValidationError.for_field("assignee_id", "must be a workspace member who can see this project")
    start = new["start_date"] if "start_date" in new else (task.start_date if task else None)
    due = new["due_date"] if "due_date" in new else (task.due_date if task else None)
    if start is not None and due is not None and start > due:
        raise ValidationError.for_field("start_date", "must not be after the due date")
    if "label_ids" in new:
        return sorted(labels.resolve_labels(project.workspace_id, new.pop("label_ids")), key=lambda lbl: lbl.name)
    return None


# --------------------------------------------------------------------------
# Changes and events
# --------------------------------------------------------------------------


def _plain(value: Any) -> Any:
    return value.isoformat() if isinstance(value, date) else value


def _publish(event_name: str, task: Task, actor_id: int | None, /, **data: Any) -> events.Event:
    return events.publish(
        event_name,
        workspace_id=task.workspace_id,
        actor_id=actor_id,
        entity_type="task",
        entity_id=task.id,
        data={"project_id": task.project_id, "key": task.key, **data},
    )


def add_watcher(task: Task, user_id: int) -> bool:
    """Make ``user_id`` watch ``task``; returns ``False`` if they already did."""
    if any(w.user_id == user_id for w in task.watchers):
        return False
    task.watchers.append(TaskWatcher(user_id=user_id))
    return True


def _apply_changes(
    actor: User,
    task: Task,
    new: Mapping[str, Any],
    *,
    labels_to_set: list[Label] | None = None,
    position: float | None = None,
) -> dict[str, list[Any]]:
    """Apply validated values to ``task`` and publish the matching events."""
    old_status, old_assignee_id = task.status, task.assignee_id
    changes: dict[str, list[Any]] = {}
    for name, value in new.items():
        old = getattr(task, name)
        if old != value:
            changes[name] = [_plain(old), _plain(value)]
            setattr(task, name, value)
    if labels_to_set is not None and task.label_ids != sorted(lbl.id for lbl in labels_to_set):
        changes["label_ids"] = [task.label_ids, sorted(lbl.id for lbl in labels_to_set)]
        task.labels = labels_to_set

    if "status" in changes:
        if task.status == DONE:
            task.completed_at = clock.now()
        elif old_status == DONE:
            task.completed_at = None
        if position is None:
            position = ordering.end_position(task.project_id, task.status, exclude_id=task.id)
    if position is not None:
        task.position = position
    if "assignee_id" in changes and task.assignee_id is not None:
        add_watcher(task, task.assignee_id)
    session.flush()
    if not changes:
        return changes

    _publish("task.updated", task, actor.id, changes=changes)
    if "assignee_id" in changes:
        _publish(
            "task.assigned",
            task,
            actor.id,
            title=task.title,
            old_assignee_id=old_assignee_id,
            assignee_id=task.assignee_id,
        )
    if "status" in changes and task.status == DONE:
        _publish("task.completed", task, actor.id, title=task.title, assignee_id=task.assignee_id)
    elif "status" in changes and old_status == DONE:
        _publish("task.reopened", task, actor.id, title=task.title)
    return changes


# --------------------------------------------------------------------------
# Tasks
# --------------------------------------------------------------------------


def create_task(actor: User, project: Project, data: Mapping[str, Any]) -> Task:
    """Create a task at the bottom of its status column.

    The task gets the project's next number, which is never handed out
    again. The creator and the assignee start watching it. Publishes
    ``task.created`` and, when an assignee is given, ``task.assigned``.
    """
    projects.ensure_active(project)
    permissions.require(actor, "task.create", project)
    v = Validator(data)
    v.reject_unknown(FIELDS)
    new = _read_fields(v, creating=True)
    v.check()
    labels_to_set = _check_references(project, None, new) or []

    status = new.get("status", TODO)
    project.last_task_number += 1
    task = Task(
        workspace_id=project.workspace_id,
        project=project,
        number=project.last_task_number,
        title=new["title"],
        description=new.get("description", ""),
        status=status,
        priority=new.get("priority", "none"),
        assignee_id=new.get("assignee_id"),
        due_date=new.get("due_date"),
        start_date=new.get("start_date"),
        estimate=new.get("estimate"),
        created_by_id=actor.id,
        position=ordering.end_position(project.id, status),
        completed_at=clock.now() if status == DONE else None,
    )
    task.labels = labels_to_set
    session.add(task)
    add_watcher(task, actor.id)
    if task.assignee_id is not None:
        add_watcher(task, task.assignee_id)
    session.flush()

    _publish(
        "task.created",
        task,
        actor.id,
        title=task.title,
        description=task.description,
        assignee_id=task.assignee_id,
        due_date=_plain(task.due_date),
        priority=task.priority,
        status=task.status,
        label_ids=task.label_ids,
        parent_id=None,
    )
    if task.assignee_id is not None:
        _publish("task.assigned", task, actor.id, title=task.title, old_assignee_id=None, assignee_id=task.assignee_id)
    return task


def update_task(actor: User, task: Task, data: Mapping[str, Any]) -> Task:
    """Partial update of any task field; only fields present in ``data`` change.

    ``null`` clears nullable fields (assignee, dates, estimate). Changing the
    status moves the task to the bottom of the new column.
    """
    projects.ensure_active(task.project)
    permissions.require(actor, "task.edit", task)
    v = Validator(data)
    v.reject_unknown(FIELDS)
    new = _read_fields(v, creating=False)
    v.check()
    labels_to_set = _check_references(task.project, task, new)
    _apply_changes(actor, task, new, labels_to_set=labels_to_set)
    return task


def complete_task(actor: User, task: Task) -> Task:
    if task.is_done:
        raise Conflict("This task is already done.")
    return update_task(actor, task, {"status": DONE})


def reopen_task(actor: User, task: Task) -> Task:
    """Move a done task back to ``todo``."""
    if not task.is_done:
        raise Conflict("This task is not done.")
    return update_task(actor, task, {"status": TODO})


def delete_task(actor: User, task: Task) -> None:
    projects.ensure_active(task.project)
    permissions.require(actor, "task.delete", task)
    payload = {"project_id": task.project_id, "key": task.key, "title": task.title}
    workspace_id, task_id = task.workspace_id, task.id
    session.delete(task)
    session.flush()
    events.publish(
        "task.deleted",
        workspace_id=workspace_id,
        actor_id=actor.id,
        entity_type="task",
        entity_id=task_id,
        data=payload,
    )


def reorder_task(actor: User, task: Task, data: Mapping[str, Any]) -> Task:
    """Drop a task on the board: optionally into another status column, between two cards.

    ``after_id`` is the card that should end up directly above, ``before_id``
    the one directly below. With neither, the task goes to the bottom.
    """
    projects.ensure_active(task.project)
    permissions.require(actor, "task.edit", task)
    v = Validator(data)
    v.reject_unknown(("status", "after_id", "before_id"))
    status = v.choice("status", STATUSES) or task.status
    after_id = v.integer("after_id", min_value=1)
    before_id = v.integer("before_id", min_value=1)
    v.check()

    def neighbour(task_id: int | None, name: str) -> Task | None:
        if task_id is None:
            return None
        other = session.get(Task, task_id)
        if other is None or other.project_id != task.project_id:
            raise ValidationError.for_field(name, "must be a task in the same project")
        return other

    after, before = neighbour(after_id, "after_id"), neighbour(before_id, "before_id")
    position = ordering.position_between(task, status, after=after, before=before)
    _apply_changes(actor, task, {"status": status}, position=position)
    return task


# --------------------------------------------------------------------------
# Watchers
# --------------------------------------------------------------------------


def watch_task(actor: User, task: Task) -> Task:
    permissions.require(actor, "task.view", task)
    add_watcher(task, actor.id)
    session.flush()
    return task


def unwatch_task(actor: User, task: Task) -> Task:
    permissions.require(actor, "task.view", task)
    task.watchers = [w for w in task.watchers if w.user_id != actor.id]
    session.flush()
    return task


def watcher_ids(task_id: int) -> list[int]:
    query = select(TaskWatcher.user_id).where(TaskWatcher.task_id == task_id).order_by(TaskWatcher.user_id)
    return list(session.scalars(query))


def drop_watchers(workspace_id: int, user_id: int) -> None:
    """Stop ``user_id`` watching any task of the workspace (after they left it)."""
    rows = session.scalars(
        select(TaskWatcher)
        .join(Task, Task.id == TaskWatcher.task_id)
        .where(Task.workspace_id == workspace_id, TaskWatcher.user_id == user_id)
    )
    for row in rows.all():
        session.delete(row)
    session.flush()
