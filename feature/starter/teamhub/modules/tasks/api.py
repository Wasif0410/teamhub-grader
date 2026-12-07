"""Tasks JSON API: tasks, board ordering, bulk updates, watchers and labels."""

from flask import Blueprint, request

from teamhub.core.pagination import paginate_request
from teamhub.core.security import api_auth_required, current_user
from teamhub.core.validation import json_body
from teamhub.modules.projects import service as projects
from teamhub.modules.workspaces import service as workspaces

from . import labels, serializers, service
from .models import Task

bp = Blueprint("tasks_api", __name__, url_prefix="/api/v1")


def _load(task_id: int) -> Task:
    return service.get_visible_task(current_user(), task_id)


def _list_response(query, keys, descending):
    page = paginate_request(query, keys=keys, descending=descending)
    return page.to_response(serializers.task)


# -- task lists -----------------------------------------------------------------


@bp.get("/projects/<int:project_id>/tasks")
@api_auth_required
def list_project_tasks(project_id: int):
    project = projects.get_visible_project(current_user(), project_id)
    return _list_response(*service.project_tasks_query(current_user(), project, request.args))


@bp.post("/projects/<int:project_id>/tasks")
@api_auth_required
def create_task(project_id: int):
    project = projects.get_visible_project(current_user(), project_id)
    task = service.create_task(current_user(), project, json_body())
    return serializers.task(task), 201


@bp.get("/workspaces/<int:workspace_id>/tasks")
@api_auth_required
def list_workspace_tasks(workspace_id: int):
    workspace = workspaces.get_workspace_for_user(current_user(), workspace_id)
    return _list_response(*service.workspace_tasks_query(current_user(), workspace, request.args))


@bp.get("/workspaces/<int:workspace_id>/tasks/<key>")
@api_auth_required
def get_task_by_key(workspace_id: int, key: str):
    workspaces.get_workspace_for_user(current_user(), workspace_id)
    return serializers.task(service.get_task_by_key(current_user(), workspace_id, key))


# -- single tasks -----------------------------------------------------------------


@bp.get("/tasks/<int:task_id>")
@api_auth_required
def get_task(task_id: int):
    return serializers.task(_load(task_id))


@bp.patch("/tasks/<int:task_id>")
@api_auth_required
def update_task(task_id: int):
    return serializers.task(service.update_task(current_user(), _load(task_id), json_body()))


@bp.delete("/tasks/<int:task_id>")
@api_auth_required
def delete_task(task_id: int):
    service.delete_task(current_user(), _load(task_id))
    return "", 204


@bp.post("/tasks/<int:task_id>/complete")
@api_auth_required
def complete_task(task_id: int):
    return serializers.task(service.complete_task(current_user(), _load(task_id)))


@bp.post("/tasks/<int:task_id>/reopen")
@api_auth_required
def reopen_task(task_id: int):
    return serializers.task(service.reopen_task(current_user(), _load(task_id)))


@bp.post("/tasks/<int:task_id>/reorder")
@api_auth_required
def reorder_task(task_id: int):
    return serializers.task(service.reorder_task(current_user(), _load(task_id), json_body()))


@bp.post("/tasks/<int:task_id>/watch")
@api_auth_required
def watch_task(task_id: int):
    return serializers.task(service.watch_task(current_user(), _load(task_id)))


@bp.delete("/tasks/<int:task_id>/watch")
@api_auth_required
def unwatch_task(task_id: int):
    return serializers.task(service.unwatch_task(current_user(), _load(task_id)))


# -- labels -------------------------------------------------------------------------


@bp.get("/workspaces/<int:workspace_id>/labels")
@api_auth_required
def list_labels(workspace_id: int):
    workspace = workspaces.get_workspace_for_user(current_user(), workspace_id)
    items = labels.list_labels(current_user(), workspace)
    return {"data": [serializers.label_detail(lbl) for lbl in items], "next_cursor": None}


@bp.post("/workspaces/<int:workspace_id>/labels")
@api_auth_required
def create_label(workspace_id: int):
    workspace = workspaces.get_workspace_for_user(current_user(), workspace_id)
    label = labels.create_label(current_user(), workspace, json_body())
    return serializers.label_detail(label), 201


@bp.delete("/labels/<int:label_id>")
@api_auth_required
def delete_label(label_id: int):
    labels.delete_label(current_user(), labels.get_label(current_user(), label_id))
    return "", 204
