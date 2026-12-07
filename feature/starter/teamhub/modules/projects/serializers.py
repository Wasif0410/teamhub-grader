"""JSON representations of project resources."""

from typing import Any

from teamhub.core import timeutil
from teamhub.modules.accounts.serializers import user_summary

from .models import Project, ProjectMember


def project(p: Project) -> dict[str, Any]:
    return {
        "id": p.id,
        "workspace_id": p.workspace_id,
        "name": p.name,
        "key": p.key,
        "description": p.description,
        "private": p.private,
        "archived": p.is_archived,
        "archived_at": timeutil.isoformat(p.archived_at),
        "created_by": user_summary(p.created_by) if p.created_by is not None else None,
        "created_at": timeutil.isoformat(p.created_at),
        "updated_at": timeutil.isoformat(p.updated_at),
    }


def member(m: ProjectMember) -> dict[str, Any]:
    return {
        "project_id": m.project_id,
        "user": user_summary(m.user),
        "added_at": timeutil.isoformat(m.created_at),
    }
