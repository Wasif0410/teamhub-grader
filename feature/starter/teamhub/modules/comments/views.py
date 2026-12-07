"""Comment forms posted from the task page."""

from flask import Blueprint, abort, flash, redirect, request, url_for

from teamhub.core import i18n
from teamhub.core.errors import APIError
from teamhub.core.security import current_user
from teamhub.modules.tasks import service as tasks
from teamhub.modules.workspaces.context import workspace_view

from . import service
from .models import Comment

bp = Blueprint("comments", __name__, template_folder="templates")


def _comment(ws_id: int, comment_id: int) -> Comment:
    try:
        comment = service.get_visible_comment(current_user(), comment_id)
    except APIError:
        abort(404)
    if comment.workspace_id != ws_id:
        abort(404)
    return comment


def _task_page(ws_id: int, task_id: int, anchor: str = "comments"):
    return redirect(url_for("tasks.detail", ws_id=ws_id, task_id=task_id, _anchor=anchor))


@bp.post("/w/<int:ws_id>/tasks/<int:task_id>/comments")
@workspace_view
def create(ws_id: int, task_id: int):
    try:
        task = tasks.get_visible_task(current_user(), task_id)
    except APIError:
        abort(404)
    if task.workspace_id != ws_id:
        abort(404)
    try:
        comment = service.add_comment(current_user(), task, {"body": request.form.get("body", "")})
    except APIError as exc:
        flash(exc.message, "error")
        return _task_page(ws_id, task_id)
    return _task_page(ws_id, task_id, f"comment-{comment.id}")


@bp.post("/w/<int:ws_id>/comments/<int:comment_id>/edit")
@workspace_view
def edit(ws_id: int, comment_id: int):
    comment = _comment(ws_id, comment_id)
    try:
        service.edit_comment(current_user(), comment, {"body": request.form.get("body", "")})
    except APIError as exc:
        flash(exc.message, "error")
    else:
        flash(i18n.t("comments.saved"), "success")
    return _task_page(ws_id, comment.task_id, f"comment-{comment.id}")


@bp.post("/w/<int:ws_id>/comments/<int:comment_id>/delete")
@workspace_view
def delete(ws_id: int, comment_id: int):
    comment = _comment(ws_id, comment_id)
    task_id = comment.task_id
    try:
        service.delete_comment(current_user(), comment)
    except APIError as exc:
        flash(exc.message, "error")
    else:
        flash(i18n.t("comments.deleted"), "info")
    return _task_page(ws_id, task_id)
