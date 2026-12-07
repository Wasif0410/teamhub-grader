"""Activity feed: a per-project history built from domain events.

Entries are written by the ``record`` subscriber for every ``project.*``,
``task.*`` and ``comment.*`` event and read newest first. Reading a feed
requires being able to see the project.
"""

from sqlalchemy import Select, select
from sqlalchemy.orm import selectinload

from teamhub.core import permissions
from teamhub.core.db import session
from teamhub.core.events import Event
from teamhub.modules.accounts.models import User
from teamhub.modules.projects.models import Project

from .models import ActivityEntry

TRACKED_NAMESPACES = ("project", "task", "comment")
# Payload keys too large or too sensitive to copy into the feed.
DROPPED_KEYS = ("description",)
BODY_PREVIEW_LENGTH = 280


def _project_id(event: Event) -> int | None:
    if event.entity_type == "project":
        return event.entity_id
    return event.data.get("project_id")


def _task_id(event: Event) -> int | None:
    if event.entity_type == "task":
        return event.entity_id
    return event.data.get("task_id")


def _feed_data(event: Event) -> dict:
    data = {key: value for key, value in event.data.items() if key not in DROPPED_KEYS}
    if isinstance(data.get("body"), str) and len(data["body"]) > BODY_PREVIEW_LENGTH:
        data["body"] = data["body"][: BODY_PREVIEW_LENGTH - 1] + "…"
    if "description" in event.data.get("changes", {}):
        data["changes"] = {**data["changes"], "description": None}
    return data


def record(event: Event) -> ActivityEntry | None:
    """Store ``event`` in its project's feed (event subscriber)."""
    project_id = _project_id(event)
    if project_id is None or session.get(Project, project_id) is None:
        return None
    entry = ActivityEntry(
        workspace_id=event.workspace_id,
        project_id=project_id,
        actor_id=event.actor_id,
        event=event.name,
        entity_type=event.entity_type,
        entity_id=event.entity_id,
        task_id=_task_id(event),
        data=_feed_data(event),
        created_at=event.occurred_at,
    )
    session.add(entry)
    session.flush()
    return entry


def feed_query(actor: User, project: Project) -> Select:
    """The project's entries; order newest first (``created_at``, then ``id``)."""
    permissions.require(actor, "project.view", project)
    return (
        select(ActivityEntry).where(ActivityEntry.project_id == project.id).options(selectinload(ActivityEntry.actor))
    )


def recent(actor: User, project: Project, limit: int = 50) -> list[ActivityEntry]:
    query = feed_query(actor, project).order_by(ActivityEntry.created_at.desc(), ActivityEntry.id.desc())
    return list(session.scalars(query.limit(limit)))
