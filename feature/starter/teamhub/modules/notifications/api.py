"""Notifications JSON API (always the authenticated user's own notifications)."""

from flask import Blueprint, request

from teamhub.core import timeutil
from teamhub.core.pagination import SortKey, paginate_request
from teamhub.core.security import api_auth_required, current_user
from teamhub.modules.accounts.serializers import user_summary

from . import service
from .models import Notification

bp = Blueprint("notifications_api", __name__, url_prefix="/api/v1")


def serialize(n: Notification) -> dict:
    return {
        "id": n.id,
        "kind": n.kind,
        "workspace_id": n.workspace_id,
        "task": {"id": n.task.id, "key": n.task.key, "title": n.task.title, "project_id": n.task.project_id},
        "comment_id": n.comment_id,
        "actor": user_summary(n.actor) if n.actor is not None else None,
        "read": n.is_read,
        "created_at": timeutil.isoformat(n.created_at),
        "read_at": timeutil.isoformat(n.read_at),
    }


@bp.get("/notifications")
@api_auth_required
def list_notifications():
    unread_only = request.args.get("unread", "").lower() in ("1", "true")
    page = paginate_request(
        service.notifications_query(current_user(), unread_only=unread_only),
        keys=[SortKey(Notification.created_at, "created_at"), SortKey(Notification.id, "id")],
        descending=True,
    )
    return page.to_response(serialize)


@bp.post("/notifications/<int:notification_id>/read")
@api_auth_required
def mark_read(notification_id: int):
    notification = service.get_notification(current_user(), notification_id)
    return serialize(service.mark_read(current_user(), notification))


@bp.post("/notifications/read-all")
@api_auth_required
def mark_all_read():
    return {"updated": service.mark_all_read(current_user())}
