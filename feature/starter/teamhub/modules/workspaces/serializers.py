"""JSON representations of workspace resources."""

from typing import Any

from teamhub.core import timeutil
from teamhub.modules.accounts.serializers import user_summary

from . import service
from .models import Invitation, Membership, Workspace


def workspace(ws: Workspace, *, role: str | None = None) -> dict[str, Any]:
    return {
        "id": ws.id,
        "name": ws.name,
        **service.settings_of(ws),
        "role": role,
        "created_at": timeutil.isoformat(ws.created_at),
        "updated_at": timeutil.isoformat(ws.updated_at),
    }


def settings(ws: Workspace) -> dict[str, Any]:
    return service.settings_of(ws)


def member(membership: Membership) -> dict[str, Any]:
    return {
        "user": user_summary(membership.user),
        "role": membership.role,
        "joined_at": timeutil.isoformat(membership.created_at),
    }


def invitation(inv: Invitation) -> dict[str, Any]:
    inviter = inv.invited_by
    return {
        "id": inv.id,
        "workspace_id": inv.workspace_id,
        "email": inv.email,
        "role": inv.role,
        "status": inv.status,
        "invited_by": {"id": inviter.id, "name": inviter.name} if inviter is not None else None,
        "created_at": timeutil.isoformat(inv.created_at),
        "expires_at": timeutil.isoformat(inv.expires_at),
        "accepted_at": timeutil.isoformat(inv.accepted_at),
    }


def invitation_preview(inv: Invitation) -> dict[str, Any]:
    """What an invitee may see before accepting."""
    inviter = inv.invited_by
    return {
        "workspace": {"id": inv.workspace.id, "name": inv.workspace.name},
        "email": inv.email,
        "role": inv.role,
        "status": inv.status,
        "invited_by": {"name": inviter.name} if inviter is not None else None,
        "expires_at": timeutil.isoformat(inv.expires_at),
    }
