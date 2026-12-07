"""Plans JSON API: the catalog, a workspace's plan and usage, and plan changes."""

from flask import Blueprint

from teamhub.core.security import api_auth_required, current_user
from teamhub.core.validation import json_body
from teamhub.modules.workspaces import service as workspaces

from . import service

bp = Blueprint("plans_api", __name__, url_prefix="/api/v1")


@bp.get("/plans")
@api_auth_required
def list_plans():
    return {"data": [plan.to_dict() for plan in service.available_plans()], "next_cursor": None}


@bp.get("/workspaces/<int:workspace_id>/plan")
@api_auth_required
def get_workspace_plan(workspace_id: int):
    workspace = workspaces.get_workspace_for_user(current_user(), workspace_id)
    return service.plan_overview(current_user(), workspace)


@bp.put("/workspaces/<int:workspace_id>/plan")
@api_auth_required
def change_workspace_plan(workspace_id: int):
    user = current_user()
    workspace = workspaces.get_workspace_for_user(user, workspace_id)
    service.change_plan(user, workspace, json_body().get("plan"))
    return service.plan_overview(user, workspace)
