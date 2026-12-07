"""Comments JSON API."""

from flask import Blueprint

from teamhub.core.pagination import SortKey, paginate_request
from teamhub.core.security import api_auth_required, current_user
from teamhub.core.validation import json_body
from teamhub.modules.tasks import service as tasks

from . import serializers, service
from .models import Comment

bp = Blueprint("comments_api", __name__, url_prefix="/api/v1")


@bp.get("/tasks/<int:task_id>/comments")
@api_auth_required
def list_comments(task_id: int):
    task = tasks.get_visible_task(current_user(), task_id)
    query = service.visible_comments_query(current_user(), task)
    page = paginate_request(query, keys=[SortKey(Comment.created_at, "created_at"), SortKey(Comment.id, "id")])
    return page.to_response(serializers.comment)


@bp.post("/tasks/<int:task_id>/comments")
@api_auth_required
def create_comment(task_id: int):
    task = tasks.get_visible_task(current_user(), task_id)
    comment = service.add_comment(current_user(), task, json_body())
    return serializers.comment(comment), 201


@bp.get("/comments/<int:comment_id>")
@api_auth_required
def get_comment(comment_id: int):
    return serializers.comment(service.get_visible_comment(current_user(), comment_id))


@bp.patch("/comments/<int:comment_id>")
@api_auth_required
def edit_comment(comment_id: int):
    comment = service.get_visible_comment(current_user(), comment_id)
    return serializers.comment(service.edit_comment(current_user(), comment, json_body()))


@bp.delete("/comments/<int:comment_id>")
@api_auth_required
def delete_comment(comment_id: int):
    service.delete_comment(current_user(), service.get_visible_comment(current_user(), comment_id))
    return "", 204
