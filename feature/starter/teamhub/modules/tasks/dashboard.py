"""Data for the workspace overview page: my work, what is due soon, recent changes."""

from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from teamhub.core.db import session
from teamhub.modules.accounts.models import User
from teamhub.modules.workspaces.models import Workspace

from . import filters, service
from .models import OPEN_STATUSES, Task

MY_TASKS_LIMIT = 10
DUE_SOON_LIMIT = 10
RECENT_LIMIT = 8


@dataclass
class Dashboard:
    today: date
    due_soon_until: date
    my_tasks: list[Task] = field(default_factory=list)
    due_soon: list[Task] = field(default_factory=list)
    recently_updated: list[Task] = field(default_factory=list)
    open_count: int = 0
    overdue_count: int = 0
    my_open_count: int = 0


def build(user: User, workspace: Workspace) -> Dashboard:
    """Everything the overview shows, limited to active projects ``user`` can see."""
    today = workspace.today()
    cutoff = service.due_soon_cutoff(workspace)
    visible = service.visible_tasks_query(user, workspace.id, include_archived=False).options(
        selectinload(Task.labels), selectinload(Task.project)
    )
    open_tasks = visible.where(Task.status.in_(OPEN_STATUSES))
    due_order = (func.coalesce(Task.due_date, date.max), filters.PRIORITY_RANK_EXPR.desc())

    def count(query) -> int:
        return session.scalar(select(func.count()).select_from(query.subquery())) or 0

    mine = open_tasks.where(Task.assignee_id == user.id)
    return Dashboard(
        today=today,
        due_soon_until=cutoff,
        my_tasks=list(session.scalars(mine.order_by(*due_order, Task.id).limit(MY_TASKS_LIMIT))),
        due_soon=list(
            session.scalars(
                open_tasks.where(Task.due_date.is_not(None), Task.due_date <= cutoff)
                .order_by(*due_order, Task.id)
                .limit(DUE_SOON_LIMIT)
            )
        ),
        recently_updated=list(
            session.scalars(visible.order_by(Task.updated_at.desc(), Task.id.desc()).limit(RECENT_LIMIT))
        ),
        open_count=count(open_tasks),
        overdue_count=count(open_tasks.where(Task.due_date < today)),
        my_open_count=count(mine),
    )
