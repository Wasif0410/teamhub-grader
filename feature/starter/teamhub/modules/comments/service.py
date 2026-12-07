"""Comment business logic: posting, editing within the edit window, deleting.

Authors may edit their comments for ``COMMENT_EDIT_WINDOW`` (15 minutes by
default) after posting and delete them at any time; workspace admins may
delete any comment. Comments are read-only in archived projects.
"""

from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from flask import current_app
from sqlalchemy import Select, select
from sqlalchemy.orm import selectinload

from teamhub.core import clock, events, permissions
from teamhub.core.db import session
from teamhub.core.errors import Forbidden, NotFound
from teamhub.core.validation import Validator
from teamhub.modules.accounts.models import User
from teamhub.modules.projects import service as projects
from teamhub.modules.tasks import service as tasks
from teamhub.modules.tasks.models import Task

from .mentions import resolve_mentions
from .models import Comment, CommentMention

BODY_MAX_LENGTH = 10000
DEFAULT_EDIT_WINDOW = timedelta(minutes=15)


def edit_window() -> timedelta:
    return current_app.config.get("COMMENT_EDIT_WINDOW", DEFAULT_EDIT_WINDOW)


def editable_until(comment: Comment) -> datetime:
    return comment.created_at + edit_window()


def within_edit_window(comment: Comment, now: datetime | None = None) -> bool:
    return (now or clock.now()) < editable_until(comment)


# --------------------------------------------------------------------------
# Lookups
# --------------------------------------------------------------------------


def comments_query(task: Task) -> Select:
    return (
        select(Comment)
        .where(Comment.task_id == task.id)
        .options(selectinload(Comment.author), selectinload(Comment.mentions))
    )


def visible_comments_query(actor: User, task: Task) -> Select:
    permissions.require(actor, "task.view", task)
    return comments_query(task)


def list_comments(actor: User, task: Task) -> list[Comment]:
    """A task's comments, oldest first."""
    return list(session.scalars(visible_comments_query(actor, task).order_by(Comment.created_at, Comment.id)))


def get_comment(comment_id: int) -> Comment | None:
    comment = session.get(Comment, comment_id)
    if comment is None or tasks.get_task(comment.task_id) is None:
        return None
    return comment


def get_visible_comment(actor: User, comment_id: int) -> Comment:
    comment = get_comment(comment_id)
    if comment is None or not projects.can_view_project(actor, comment.task.project):
        raise NotFound("Comment not found.")
    return comment


# --------------------------------------------------------------------------
# Changes
# --------------------------------------------------------------------------


def _read_body(data: Mapping[str, Any]) -> str:
    v = Validator(data)
    v.reject_unknown(("body",))
    body = v.string("body", required=True, max_length=BODY_MAX_LENGTH)
    v.check()
    return body


def _publish(event_name: str, comment: Comment, actor_id: int, /, **data: Any) -> events.Event:
    task = comment.task
    return events.publish(
        event_name,
        workspace_id=comment.workspace_id,
        actor_id=actor_id,
        entity_type="comment",
        entity_id=comment.id,
        data={"task_id": task.id, "project_id": task.project_id, **data},
    )


def _set_mentions(comment: Comment, users: list[User]) -> None:
    comment.mentions = [CommentMention(user_id=user.id) for user in users]


def add_comment(actor: User, task: Task, data: Mapping[str, Any]) -> Comment:
    """Post a comment. The author starts watching the task.

    Publishes ``comment.created`` with the ids of the mentioned users.
    """
    projects.ensure_active(task.project)
    permissions.require(actor, "comment.create", task)
    body = _read_body(data)
    mentioned = resolve_mentions(body, task.project, author_id=actor.id)

    comment = Comment(workspace_id=task.workspace_id, task=task, author_id=actor.id, body=body)
    _set_mentions(comment, mentioned)
    session.add(comment)
    tasks.add_watcher(task, actor.id)
    session.flush()
    _publish("comment.created", comment, actor.id, body=body, mentions=[user.id for user in mentioned])
    return comment


def edit_comment(actor: User, comment: Comment, data: Mapping[str, Any]) -> Comment:
    """Change a comment's text (author only, within the edit window)."""
    projects.ensure_active(comment.task.project)
    if comment.author_id == actor.id and not within_edit_window(comment):
        minutes = int(edit_window().total_seconds() // 60)
        raise Forbidden(
            f"Comments can only be edited in the first {minutes} minutes after posting.",
            details={"action": "comment.edit", "reason": "edit_window_expired"},
        )
    permissions.require(actor, "comment.edit", comment)
    body = _read_body(data)
    if body == comment.body:
        return comment
    comment.body = body
    comment.edited_at = clock.now()
    _set_mentions(comment, resolve_mentions(body, comment.task.project, author_id=actor.id))
    session.flush()
    _publish("comment.edited", comment, actor.id, body=body)
    return comment


def delete_comment(actor: User, comment: Comment) -> None:
    projects.ensure_active(comment.task.project)
    permissions.require(actor, "comment.delete", comment)
    task = comment.task
    payload = {"task_id": task.id, "project_id": task.project_id}
    workspace_id, comment_id = comment.workspace_id, comment.id
    session.delete(comment)
    session.flush()
    events.publish(
        "comment.deleted",
        workspace_id=workspace_id,
        actor_id=actor.id,
        entity_type="comment",
        entity_id=comment_id,
        data=payload,
    )
