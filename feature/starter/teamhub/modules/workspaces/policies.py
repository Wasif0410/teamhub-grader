"""Permission rules for workspaces.

Every rule receives the acting user and the ``Workspace``. Roles:

* owner  - everything, including deleting the workspace and transferring it
* admin  - everything except delete/transfer/plan changes
* member - regular collaborator
* viewer - read-only
* guest  - only sees projects they were added to; no member list
"""

from teamhub.core import permissions

from . import service
from .models import ADMIN_ROLES, GUEST, OWNER


def _role(user, workspace) -> str | None:
    if workspace is None:
        return None
    return service.role_of(user, workspace)


def can_view_workspace(user, workspace) -> bool:
    return _role(user, workspace) is not None


def can_administer(user, workspace) -> bool:
    return _role(user, workspace) in ADMIN_ROLES


def is_owner(user, workspace) -> bool:
    return _role(user, workspace) == OWNER


def can_view_members(user, workspace) -> bool:
    role = _role(user, workspace)
    return role is not None and role != GUEST


POLICIES = {
    "workspace.view": can_view_workspace,
    "workspace.update": can_administer,
    "workspace.delete": is_owner,
    "workspace.transfer": is_owner,
    "workspace.view_members": can_view_members,
    "workspace.manage_members": can_administer,
    "workspace.invite": can_administer,
}


def register_policies() -> None:
    permissions.register_all(POLICIES)
