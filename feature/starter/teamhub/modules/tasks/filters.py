"""Filtering and sorting for task lists.

Filters come from query-string arguments (all optional)::

    status=todo,in_progress   priority=high,urgent   assignee=me|none|<user id>
    label=<id>[,<id>]         due_before=YYYY-MM-DD  due_after=YYYY-MM-DD
    project=<id>[,<id>]       q=<text or task key>

Date bounds are inclusive. ``sort`` is one of ``position``, ``due_date``,
``priority`` or ``created_at``; a leading ``-`` reverses the default
direction (``priority`` and ``created_at`` default to descending).
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import Select, case, func, or_, select

from teamhub.core import timeutil
from teamhub.core.errors import ValidationError
from teamhub.core.pagination import SortKey
from teamhub.modules.accounts.models import User
from teamhub.modules.projects.models import Project

from .models import PRIORITIES, PRIORITY_RANK, STATUSES, Task, task_labels

TASK_KEY_RE = re.compile(r"^([A-Za-z]{2,6})-(\d+)$")
Q_MAX_LENGTH = 200

PRIORITY_RANK_EXPR = case(PRIORITY_RANK, value=Task.priority, else_=0)

# sort name -> (sort keys, descending by default)
SORTS: dict[str, tuple[list[SortKey], bool]] = {
    "position": ([SortKey(Task.position, "position"), SortKey(Task.id, "id")], False),
    "due_date": ([SortKey(func.coalesce(Task.due_date, date.max), "due_sort_date"), SortKey(Task.id, "id")], False),
    "priority": ([SortKey(PRIORITY_RANK_EXPR, "priority_rank"), SortKey(Task.id, "id")], True),
    "created_at": ([SortKey(Task.created_at, "created_at"), SortKey(Task.id, "id")], True),
}
DEFAULT_SORT = "position"


@dataclass
class TaskFilters:
    statuses: list[str] = field(default_factory=list)
    priorities: list[str] = field(default_factory=list)
    assignee: str | int | None = None
    label_ids: list[int] = field(default_factory=list)
    due_before: date | None = None
    due_after: date | None = None
    project_ids: list[int] = field(default_factory=list)
    q: str | None = None


def parse_task_key(value: str) -> tuple[str, int] | None:
    """``"web-42"`` -> ``("WEB", 42)``; ``None`` if ``value`` is not a task key."""
    match = TASK_KEY_RE.match(value.strip())
    if match is None:
        return None
    return match.group(1).upper(), int(match.group(2))


def _split(value: str) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


def _choices(args: Mapping[str, Any], name: str, allowed: tuple[str, ...], errors: dict[str, str]) -> list[str]:
    values = _split(args.get(name) or "")
    if any(value not in allowed for value in values):
        errors[name] = "must be a comma-separated list of: " + ", ".join(allowed)
    return values


def _ids(args: Mapping[str, Any], name: str, errors: dict[str, str]) -> list[int]:
    values = _split(args.get(name) or "")
    if not all(value.isdigit() for value in values):
        errors[name] = "must be a comma-separated list of ids"
        return []
    return [int(value) for value in values]


def _special_or_id(args: Mapping[str, Any], name: str, specials: tuple[str, ...], errors: dict[str, str]):
    value = (args.get(name) or "").strip()
    if not value:
        return None
    if value in specials:
        return value
    if value.isdigit():
        return int(value)
    errors[name] = "must be " + ", ".join(specials) + " or an id"
    return None


def _date(args: Mapping[str, Any], name: str, errors: dict[str, str]) -> date | None:
    value = (args.get(name) or "").strip()
    if not value:
        return None
    try:
        return timeutil.parse_date(value)
    except ValueError:
        errors[name] = "must be a date in YYYY-MM-DD format"
        return None


def parse_filters(args: Mapping[str, Any]) -> TaskFilters:
    """Read filters from query-string arguments; raises ``ValidationError``."""
    errors: dict[str, str] = {}
    filters = TaskFilters(
        statuses=_choices(args, "status", STATUSES, errors),
        priorities=_choices(args, "priority", PRIORITIES, errors),
        assignee=_special_or_id(args, "assignee", ("me", "none"), errors),
        label_ids=_ids(args, "label", errors),
        due_before=_date(args, "due_before", errors),
        due_after=_date(args, "due_after", errors),
        project_ids=_ids(args, "project", errors),
        q=(args.get("q") or "").strip() or None,
    )
    if filters.q is not None and len(filters.q) > Q_MAX_LENGTH:
        errors["q"] = f"must be at most {Q_MAX_LENGTH} characters"
    if filters.due_before and filters.due_after and filters.due_after > filters.due_before:
        errors["due_after"] = "must not be later than due_before"
    if errors:
        raise ValidationError.for_fields(errors)
    return filters


def _like_pattern(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def apply_filters(query: Select, filters: TaskFilters, user: User) -> Select:
    if filters.statuses:
        query = query.where(Task.status.in_(filters.statuses))
    if filters.priorities:
        query = query.where(Task.priority.in_(filters.priorities))
    if filters.assignee == "me":
        query = query.where(Task.assignee_id == user.id)
    elif filters.assignee == "none":
        query = query.where(Task.assignee_id.is_(None))
    elif filters.assignee is not None:
        query = query.where(Task.assignee_id == filters.assignee)
    if filters.label_ids:
        tagged = select(task_labels.c.task_id).where(task_labels.c.label_id.in_(filters.label_ids))
        query = query.where(Task.id.in_(tagged))
    if filters.due_before is not None:
        query = query.where(Task.due_date <= filters.due_before)
    if filters.due_after is not None:
        query = query.where(Task.due_date >= filters.due_after)
    if filters.project_ids:
        query = query.where(Task.project_id.in_(filters.project_ids))
    if filters.q:
        pattern = _like_pattern(filters.q)
        text_match = or_(Task.title.ilike(pattern, escape="\\"), Task.description.ilike(pattern, escape="\\"))
        key = parse_task_key(filters.q)
        if key is not None:
            by_key = select(Project.id).where(Project.key == key[0])
            text_match = or_(text_match, Task.project_id.in_(by_key) & (Task.number == key[1]))
        query = query.where(text_match)
    return query


def sort_keys(sort: str | None) -> tuple[list[SortKey], bool]:
    """Sort keys and direction for a ``sort`` argument."""
    sort = (sort or DEFAULT_SORT).strip()
    reverse = sort.startswith("-")
    name = sort.removeprefix("-")
    if name not in SORTS:
        raise ValidationError.for_field("sort", "must be one of: " + ", ".join(SORTS) + " (prefix - to reverse)")
    keys, descending = SORTS[name]
    return list(keys), descending != reverse
