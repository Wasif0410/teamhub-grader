"""Projects JSON API: projects, archiving and project members."""

from flask import Blueprint, request

from teamhub.core.errors import ValidationError
from teamhub.core.pagination import SortKey, paginate_request
from teamhub.core.security import api_auth_required, current_user
from teamhub.core.validation import json_body
from teamhub.modules.workspaces import service as workspaces

from . import serializers, service
from .models import Project, ProjectMember

bp = Blueprint("projects_api", __name__, url_prefix="/api/v1")

_ARCHIVED_FILTERS = {"false": False, "true": True, "all": None}


def _load(project_id: int) -> Project:
    return service.get_visible_project(current_user(), project_id)


@bp.get("/workspaces/<int:workspace_id>/projects")
@api_auth_required
def list_projects(workspace_id: int):
    workspace = workspaces.get_workspace_for_user(current_user(), workspace_id)
    archived = request.args.get("archived", "false").lower()
    if archived not in _ARCHIVED_FILTERS:
        raise ValidationError.for_field("archived", "must be one of: false, true, all")
    query = service.projects_query(current_user(), workspace, archived=_ARCHIVED_FILTERS[archived])
    page = paginate_request(query, keys=[SortKey(Project.key, "key"), SortKey(Project.id, "id")])
    return page.to_response(serializers.project)


@bp.post("/workspaces/<int:workspace_id>/projects")
@api_auth_required
def create_project(workspace_id: int):
    workspace = workspaces.get_workspace_for_user(current_user(), workspace_id)
    project = service.create_project(current_user(), workspace, json_body())
    return serializers.project(project), 201


@bp.get("/projects/<int:project_id>")
@api_auth_required
def get_project(project_id: int):
    return serializers.project(_load(project_id))


@bp.patch("/projects/<int:project_id>")
@api_auth_required
def update_project(project_id: int):
    project = service.update_project(current_user(), _load(project_id), json_body())
    return serializers.project(project)


@bp.post("/projects/<int:project_id>/archive")
@api_auth_required
def archive_project(project_id: int):
    return serializers.project(service.archive_project(current_user(), _load(project_id)))


@bp.post("/projects/<int:project_id>/unarchive")
@api_auth_required
def unarchive_project(project_id: int):
    return serializers.project(service.unarchive_project(current_user(), _load(project_id)))


# -- members ------------------------------------------------------------------


@bp.get("/projects/<int:project_id>/members")
@api_auth_required
def list_members(project_id: int):
    query = service.visible_members_query(current_user(), _load(project_id))
    page = paginate_request(query, keys=[SortKey(ProjectMember.id, "id")])
    return page.to_response(serializers.member)


@bp.post("/projects/<int:project_id>/members")
@api_auth_required
def add_member(project_id: int):
    member = service.add_member(current_user(), _load(project_id), json_body().get("user_id"))
    return serializers.member(member), 201


@bp.delete("/projects/<int:project_id>/members/<int:user_id>")
@api_auth_required
def remove_member(project_id: int, user_id: int):
    service.remove_member(current_user(), _load(project_id), user_id)
    return "", 204
