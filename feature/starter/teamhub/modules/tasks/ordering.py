"""Board ordering: gap-based float positions within a (project, status) column.

New cards go to the bottom of their column, ``GAP`` below the last one.
Moving a card between two neighbours gives it the midpoint of their
positions, so a move only writes one row. When repeated moves squeeze two
neighbours closer than ``MIN_GAP`` the whole column is renumbered.
"""

from sqlalchemy import Select, func, select

from teamhub.core.db import session
from teamhub.core.errors import ValidationError

from .models import Task

GAP = 1024.0
MIN_GAP = 1e-6


def column_query(project_id: int, status: str, *, exclude_id: int | None = None) -> Select:
    query = select(Task).where(Task.project_id == project_id, Task.status == status)
    if exclude_id is not None:
        query = query.where(Task.id != exclude_id)
    return query


def end_position(project_id: int, status: str, *, exclude_id: int | None = None) -> float:
    """Position for a card appended to the bottom of the column."""
    query = column_query(project_id, status, exclude_id=exclude_id).with_only_columns(func.max(Task.position))
    last = session.scalar(query)
    return GAP if last is None else last + GAP


def rebalance(project_id: int, status: str, *, exclude_id: int | None = None) -> None:
    """Renumber a column to ``GAP, 2 * GAP, ...`` keeping its current order."""
    tasks = session.scalars(
        column_query(project_id, status, exclude_id=exclude_id).order_by(Task.position, Task.id)
    ).all()
    for index, task in enumerate(tasks, start=1):
        task.position = index * GAP
    session.flush()


def _neighbour(project_id: int, status: str, position: float, *, below: bool, exclude_id: int) -> Task | None:
    query = column_query(project_id, status, exclude_id=exclude_id)
    if below:
        query = query.where(Task.position > position).order_by(Task.position, Task.id)
    else:
        query = query.where(Task.position < position).order_by(Task.position.desc(), Task.id.desc())
    return session.scalars(query.limit(1)).first()


def _check_neighbour(task: Task | None, field: str, moving: Task, project_id: int, status: str) -> None:
    if task is None:
        return
    if task.id == moving.id:
        raise ValidationError.for_field(field, "cannot be the task being moved")
    if task.project_id != project_id or task.status != status:
        raise ValidationError.for_field(field, "must be a task in the target column")


def position_between(moving: Task, status: str, *, after: Task | None, before: Task | None) -> float:
    """Position placing ``moving`` right below ``after`` and right above ``before``.

    Either neighbour may be ``None``; with neither the card goes to the end
    of the column. Neighbours must already be in the target column.
    """
    project_id = moving.project_id
    _check_neighbour(after, "after_id", moving, project_id, status)
    _check_neighbour(before, "before_id", moving, project_id, status)
    if after is not None and before is not None and after.position >= before.position:
        raise ValidationError.for_field("before_id", "must come after after_id in the column")

    for attempt in range(2):
        if after is None and before is None:
            return end_position(project_id, status, exclude_id=moving.id)
        if after is not None and before is not None:
            low, high = after.position, before.position
        elif after is not None:
            low = after.position
            below = _neighbour(project_id, status, low, below=True, exclude_id=moving.id)
            if below is None:
                return low + GAP
            high = below.position
        else:
            high = before.position
            above = _neighbour(project_id, status, high, below=False, exclude_id=moving.id)
            low = above.position if above is not None else 0.0
        if high - low >= MIN_GAP:
            return (low + high) / 2
        if attempt == 0:
            rebalance(project_id, status, exclude_id=moving.id)
    raise RuntimeError("could not find a free position after rebalancing")
