"""In-app notifications created from task and comment events.

* ``assigned``  - the new assignee of a task;
* ``mentioned`` - people @mentioned in a comment;
* ``completed`` - watchers of a task that was marked done.

Nobody is notified about their own actions, and only people who can still
see the task's project are notified. Lists only include workspaces the user
still belongs to.
"""

from sqlalchemy import Select, func, select, update
from sqlalchemy.orm import selectinload

from teamhub.core import clock
from teamhub.core.db import session
from teamhub.core.errors import NotFound
from teamhub.core.events import Event
from teamhub.modules.accounts import service as accounts
from teamhub.modules.accounts.models import User
from teamhub.modules.projects import service as projects
from teamhub.modules.tasks import service as tasks
from teamhub.modules.workspaces.models import Membership, Workspace

from .models import ASSIGNED, COMPLETED, MENTIONED, Notification


def notify(
    user_ids: list[int], event: Event, kind: str, task_id: int, *, comment_id: int | None = None
) -> list[Notification]:
    task = tasks.get_task(task_id)
    if task is None:
        return []
    created = []
    for user_id in dict.fromkeys(user_ids):
        if user_id is None or user_id == event.actor_id:
            continue
        user = accounts.get_active_user(user_id)
        if user is None or not projects.can_view_project(user, task.project):
            continue
        notification = Notification(
            workspace_id=event.workspace_id,
            user_id=user_id,
            actor_id=event.actor_id,
            kind=kind,
            task_id=task.id,
            comment_id=comment_id,
            created_at=event.occurred_at,
        )
        session.add(notification)
        created.append(notification)
    session.flush()
    return created


# -- event subscribers ---------------------------------------------------------------


def on_task_assigned(event: Event) -> None:
    notify([event.data["assignee_id"]], event, ASSIGNED, event.entity_id)


def on_comment_created(event: Event) -> None:
    notify(event.data["mentions"], event, MENTIONED, event.data["task_id"], comment_id=event.entity_id)


def on_task_completed(event: Event) -> None:
    notify(tasks.watcher_ids(event.entity_id), event, COMPLETED, event.entity_id)


# -- reading ---------------------------------------------------------------------------


def notifications_query(user: User, *, unread_only: bool = False) -> Select:
    query = (
        select(Notification)
        .join(Workspace, Workspace.id == Notification.workspace_id)
        .join(
            Membership,
            (Membership.workspace_id == Notification.workspace_id) & (Membership.user_id == user.id),
        )
        .where(Notification.user_id == user.id, Workspace.deleted_at.is_(None))
        .options(selectinload(Notification.actor), selectinload(Notification.task))
    )
    if unread_only:
        query = query.where(Notification.read_at.is_(None))
    return query


def list_notifications(user: User, *, limit: int = 50) -> list[Notification]:
    query = notifications_query(user).order_by(Notification.created_at.desc(), Notification.id.desc())
    return list(session.scalars(query.limit(limit)))


def unread_count(user: User) -> int:
    query = notifications_query(user, unread_only=True).with_only_columns(func.count(Notification.id))
    return session.scalar(query) or 0


def get_notification(user: User, notification_id: int) -> Notification:
    notification = session.scalar(notifications_query(user).where(Notification.id == notification_id))
    if notification is None:
        raise NotFound("Notification not found.")
    return notification


def mark_read(user: User, notification: Notification) -> Notification:
    if notification.user_id != user.id:
        raise NotFound("Notification not found.")
    if notification.read_at is None:
        notification.read_at = clock.now()
        session.flush()
    return notification


def mark_all_read(user: User) -> int:
    result = session.execute(
        update(Notification)
        .where(Notification.user_id == user.id, Notification.read_at.is_(None))
        .values(read_at=clock.now())
        .execution_options(synchronize_session="fetch")
    )
    return result.rowcount
