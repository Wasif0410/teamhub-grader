"""Permission rules for projects.

``project.create`` receives the ``Workspace``; every other rule receives the
``Project``. Viewers and guests never create projects. Besides workspace
admins, the member who created a project may manage it while they can still
see it.
"""

from teamhub.core import permissions
from teamhub.modules.workspaces.models import ADMIN_ROLES, MEMBER

from . import service

CREATOR_ROLES = ADMIN_ROLES | {MEMBER}


def can_create_project(user, workspace) -> bool:
    if workspace is None:
        return False
    return service.workspace_role(user, workspace.id) in CREATOR_ROLES


def can_view_project(user, project) -> bool:
    return project is not None and service.can_view_project(user, project)


def can_manage_project(user, project) -> bool:
    if project is None:
        return False
    role = service.workspace_role(user, project.workspace_id)
    if role in ADMIN_ROLES:
        return True
    return role == MEMBER and project.created_by_id == user.id and service.can_view_project(user, project)


POLICIES = {
    "project.create": can_create_project,
    "project.view": can_view_project,
    "project.update": can_manage_project,
    "project.archive": can_manage_project,
    "project.manage_members": can_manage_project,
}


def register_policies() -> None:
    permissions.register_all(POLICIES)
