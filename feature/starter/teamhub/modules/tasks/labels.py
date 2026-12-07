"""Workspace labels. Labels are shared by every project of a workspace."""

import re
from collections.abc import Iterable, Mapping
from typing import Any

from sqlalchemy import Select, func, select

from teamhub.core import events, permissions
from teamhub.core.db import session
from teamhub.core.errors import Conflict, NotFound, ValidationError
from teamhub.core.validation import Validator
from teamhub.modules.accounts.models import User
from teamhub.modules.workspaces import service as workspaces
from teamhub.modules.workspaces.models import Workspace

from .models import Label, Task, task_labels

NAME_MAX_LENGTH = 40
COLOR_RE = re.compile(r"^#[0-9a-f]{6}$")
# Default colors, used in turn for labels created without one.
PALETTE = ("#4f46e5", "#12805c", "#c4320a", "#b54708", "#0e7490", "#9333ea", "#be185d", "#4d7c0f")


def labels_query(workspace_id: int) -> Select:
    return select(Label).where(Label.workspace_id == workspace_id)


def list_labels(actor: User, workspace: Workspace) -> list[Label]:
    permissions.require(actor, "workspace.view", workspace)
    return list(session.scalars(labels_query(workspace.id).order_by(func.lower(Label.name), Label.id)))


def get_label(actor: User, label_id: int) -> Label:
    label = session.get(Label, label_id)
    if label is None:
        raise NotFound("Label not found.")
    workspace = workspaces.get_workspace(label.workspace_id)
    if workspace is None or not workspaces.is_member(actor, workspace):
        raise NotFound("Label not found.")
    return label


def resolve_labels(workspace_id: int, label_ids: Iterable[int], *, field: str = "label_ids") -> list[Label]:
    """Load labels by id, all of which must belong to ``workspace_id``."""
    ids = list(dict.fromkeys(label_ids))
    if not ids:
        return []
    found = {label.id: label for label in session.scalars(labels_query(workspace_id).where(Label.id.in_(ids)))}
    missing = [label_id for label_id in ids if label_id not in found]
    if missing:
        raise ValidationError.for_field(field, f"unknown label id(s): {', '.join(map(str, missing))}")
    return [found[label_id] for label_id in ids]


def _read_color(v: Validator, *, required: bool) -> str | None:
    color = v.string("color", required=required, max_length=7)
    if color is None:
        return None
    color = color.lower()
    if not COLOR_RE.match(color):
        v.add_error("color", "must be a hex color such as #4f46e5")
    return color


def _name_taken(workspace_id: int, name: str, *, exclude_id: int | None = None) -> bool:
    query = labels_query(workspace_id).where(func.lower(Label.name) == name.lower())
    if exclude_id is not None:
        query = query.where(Label.id != exclude_id)
    return session.scalar(query.with_only_columns(Label.id)) is not None


def _name_conflict() -> Conflict:
    return Conflict(
        "A label with this name already exists.", details={"fields": {"name": "is already used by another label"}}
    )


def _next_color(workspace_id: int) -> str:
    count = session.scalar(labels_query(workspace_id).with_only_columns(func.count(Label.id))) or 0
    return PALETTE[count % len(PALETTE)]


def create_label(actor: User, workspace: Workspace, data: Mapping[str, Any]) -> Label:
    permissions.require(actor, "label.create", workspace)
    v = Validator(data)
    v.reject_unknown(("name", "color"))
    name = v.string("name", required=True, max_length=NAME_MAX_LENGTH)
    color = _read_color(v, required=False)
    v.check()
    if _name_taken(workspace.id, name):
        raise _name_conflict()

    label = Label(
        workspace_id=workspace.id, name=name, color=color or _next_color(workspace.id), created_by_id=actor.id
    )
    session.add(label)
    session.flush()
    events.publish(
        "label.created",
        workspace_id=workspace.id,
        actor_id=actor.id,
        entity_type="label",
        entity_id=label.id,
        data={"name": label.name, "color": label.color},
    )
    return label


def delete_label(actor: User, label: Label) -> None:
    """Delete a label; it disappears from every task that had it."""
    workspace = workspaces.get_workspace(label.workspace_id)
    permissions.require(actor, "label.manage", workspace)
    label_id, name = label.id, label.name
    tagged = session.scalars(select(Task).join(task_labels).where(task_labels.c.label_id == label.id)).all()
    for task in tagged:
        task.labels.remove(label)
    session.delete(label)
    session.flush()
    events.publish(
        "label.deleted",
        workspace_id=workspace.id,
        actor_id=actor.id,
        entity_type="label",
        entity_id=label_id,
        data={"name": name},
    )
