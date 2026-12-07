"""Workspaces JSON API: workspaces, settings, members and invitations."""

from flask import Blueprint, request

from teamhub.core.pagination import SortKey, paginate_request
from teamhub.core.security import api_auth_required, current_user
from teamhub.core.validation import json_body

from . import serializers, service
from .models import Invitation, Membership, Workspace

bp = Blueprint("workspaces_api", __name__, url_prefix="/api/v1")


def _load(workspace_id: int) -> Workspace:
    return service.get_workspace_for_user(current_user(), workspace_id)


def _serialize_for_current_user(workspace: Workspace) -> dict:
    return serializers.workspace(workspace, role=service.role_of(current_user(), workspace))


# -- workspaces ---------------------------------------------------------------


@bp.get("/workspaces")
@api_auth_required
def list_workspaces():
    page = paginate_request(service.user_workspaces_query(current_user()), keys=[SortKey(Workspace.id, "id")])
    return page.to_response(_serialize_for_current_user)


@bp.post("/workspaces")
@api_auth_required
def create_workspace():
    data = json_body()
    workspace = service.create_workspace(
        current_user(), name=data.get("name"), timezone=data.get("timezone"), locale=data.get("locale")
    )
    return _serialize_for_current_user(workspace), 201


@bp.get("/workspaces/<int:workspace_id>")
@api_auth_required
def get_workspace(workspace_id: int):
    return _serialize_for_current_user(_load(workspace_id))


@bp.patch("/workspaces/<int:workspace_id>")
@api_auth_required
def update_workspace(workspace_id: int):
    workspace = service.update_workspace(current_user(), _load(workspace_id), json_body())
    return _serialize_for_current_user(workspace)


@bp.delete("/workspaces/<int:workspace_id>")
@api_auth_required
def delete_workspace(workspace_id: int):
    service.delete_workspace(current_user(), _load(workspace_id))
    return "", 204


@bp.get("/workspaces/<int:workspace_id>/settings")
@api_auth_required
def get_settings(workspace_id: int):
    return serializers.settings(_load(workspace_id))


@bp.patch("/workspaces/<int:workspace_id>/settings")
@api_auth_required
def update_settings(workspace_id: int):
    workspace = service.update_settings(current_user(), _load(workspace_id), json_body())
    return serializers.settings(workspace)


@bp.post("/workspaces/<int:workspace_id>/transfer")
@api_auth_required
def transfer_ownership(workspace_id: int):
    membership = service.transfer_ownership(current_user(), _load(workspace_id), json_body().get("user_id"))
    return serializers.member(membership)


@bp.post("/workspaces/<int:workspace_id>/leave")
@api_auth_required
def leave_workspace(workspace_id: int):
    service.leave_workspace(current_user(), _load(workspace_id))
    return "", 204


# -- members ------------------------------------------------------------------


@bp.get("/workspaces/<int:workspace_id>/members")
@api_auth_required
def list_members(workspace_id: int):
    query = service.visible_members_query(current_user(), _load(workspace_id), role=request.args.get("role") or None)
    page = paginate_request(query, keys=[SortKey(Membership.id, "id")])
    return page.to_response(serializers.member)


@bp.get("/workspaces/<int:workspace_id>/members/<int:user_id>")
@api_auth_required
def get_member(workspace_id: int, user_id: int):
    return serializers.member(service.get_member(current_user(), _load(workspace_id), user_id))


@bp.patch("/workspaces/<int:workspace_id>/members/<int:user_id>")
@api_auth_required
def update_member(workspace_id: int, user_id: int):
    membership = service.change_member_role(current_user(), _load(workspace_id), user_id, json_body().get("role"))
    return serializers.member(membership)


@bp.delete("/workspaces/<int:workspace_id>/members/<int:user_id>")
@api_auth_required
def remove_member(workspace_id: int, user_id: int):
    service.remove_member(current_user(), _load(workspace_id), user_id)
    return "", 204


# -- invitations ----------------------------------------------------------------


@bp.get("/workspaces/<int:workspace_id>/invitations")
@api_auth_required
def list_invitations(workspace_id: int):
    query = service.visible_invitations_query(
        current_user(), _load(workspace_id), include_inactive=request.args.get("status") == "all"
    )
    page = paginate_request(
        query,
        keys=[SortKey(Invitation.id, "id")],
        descending=True,
    )
    return page.to_response(serializers.invitation)


@bp.post("/workspaces/<int:workspace_id>/invitations")
@api_auth_required
def create_invitation(workspace_id: int):
    data = json_body()
    invitation, raw = service.invite_member(
        current_user(), _load(workspace_id), email=data.get("email"), role=data.get("role")
    )
    return {
        "invitation": serializers.invitation(invitation),
        "accept_url": service.accept_url(raw),
        "token": raw,
    }, 201


@bp.delete("/workspaces/<int:workspace_id>/invitations/<int:invitation_id>")
@api_auth_required
def revoke_invitation(workspace_id: int, invitation_id: int):
    service.revoke_invitation(current_user(), _load(workspace_id), invitation_id)
    return "", 204


@bp.get("/invitations/<token>")
@api_auth_required
def preview_invitation(token: str):
    return serializers.invitation_preview(service.get_invitation_by_token(token))


@bp.post("/invitations/<token>/accept")
@api_auth_required
def accept_invitation(token: str):
    membership = service.accept_invitation(current_user(), token)
    return {
        "workspace": serializers.workspace(membership.workspace, role=membership.role),
        "membership": serializers.member(membership),
    }
