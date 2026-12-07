"""JSON representations of tasks and labels."""

from datetime import date
from typing import Any

from teamhub.core import timeutil
from teamhub.modules.accounts.serializers import user_summary

from .models import Label, Task


def label(lbl: Label) -> dict[str, Any]:
    return {"id": lbl.id, "name": lbl.name, "color": lbl.color}


def label_detail(lbl: Label) -> dict[str, Any]:
    return {**label(lbl), "workspace_id": lbl.workspace_id, "created_at": timeutil.isoformat(lbl.created_at)}


def task(t: Task, *, today: date | None = None) -> dict[str, Any]:
    """A task; ``overdue`` is evaluated in the workspace timezone unless ``today`` is given."""
    today = today or t.project.workspace.today()
    return {
        "id": t.id,
        "key": t.key,
        "number": t.number,
        "workspace_id": t.workspace_id,
        "project_id": t.project_id,
        "title": t.title,
        "description": t.description,
        "status": t.status,
        "priority": t.priority,
        "assignee": user_summary(t.assignee) if t.assignee is not None else None,
        "created_by": user_summary(t.created_by) if t.created_by is not None else None,
        "labels": [label(lbl) for lbl in t.labels],
        "due_date": timeutil.date_isoformat(t.due_date),
        "start_date": timeutil.date_isoformat(t.start_date),
        "estimate": t.estimate,
        "position": t.position,
        "overdue": t.is_overdue(today),
        "watcher_ids": t.watcher_ids,
        "completed_at": timeutil.isoformat(t.completed_at),
        "created_at": timeutil.isoformat(t.created_at),
        "updated_at": timeutil.isoformat(t.updated_at),
    }
