"""Activity JSON API."""

from flask import Blueprint

from teamhub.core import timeutil
from teamhub.core.pagination import SortKey, paginate_request
from teamhub.core.security import api_auth_required, current_user
from teamhub.modules.accounts.serializers import user_summary
from teamhub.modules.projects import service as projects

from . import service
from .models import ActivityEntry

bp = Blueprint("activity_api", __name__, url_prefix="/api/v1")


def serialize(entry: ActivityEntry) -> dict:
    return {
        "id": entry.id,
        "event": entry.event,
        "actor": user_summary(entry.actor) if entry.actor is not None else None,
        "entity_type": entry.entity_type,
        "entity_id": entry.entity_id,
        "task_id": entry.task_id,
        "data": entry.data,
        "created_at": timeutil.isoformat(entry.created_at),
    }


@bp.get("/projects/<int:project_id>/activity")
@api_auth_required
def project_activity(project_id: int):
    project = projects.get_visible_project(current_user(), project_id)
    page = paginate_request(
        service.feed_query(current_user(), project),
        keys=[SortKey(ActivityEntry.created_at, "created_at"), SortKey(ActivityEntry.id, "id")],
        descending=True,
    )
    return page.to_response(serialize)
