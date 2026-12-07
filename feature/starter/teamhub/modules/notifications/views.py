"""Notifications page."""

from flask import Blueprint, redirect, render_template, url_for

from teamhub.core.errors import APIError
from teamhub.core.security import current_user, login_required

from . import service

bp = Blueprint("notifications", __name__, template_folder="templates")


@bp.get("/notifications")
@login_required
def index():
    return render_template("notifications/index.html", notifications=service.list_notifications(current_user()))


@bp.post("/notifications/<int:notification_id>/open")
@login_required
def open_notification(notification_id: int):
    """Mark a notification read and go to its task."""
    try:
        notification = service.mark_read(current_user(), service.get_notification(current_user(), notification_id))
    except APIError:
        return redirect(url_for("notifications.index"))
    return redirect(url_for("tasks.detail", ws_id=notification.workspace_id, task_id=notification.task_id))


@bp.post("/notifications/read-all")
@login_required
def read_all():
    service.mark_all_read(current_user())
    return redirect(url_for("notifications.index"))
