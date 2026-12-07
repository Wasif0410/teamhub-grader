"""Permission rules for plans. Guests do not see plan details; only the owner changes plans."""

from teamhub.core import permissions
from teamhub.modules.workspaces import service as workspaces
from teamhub.modules.workspaces.models import GUEST, OWNER


def can_view_plan(user, workspace) -> bool:
    role = workspaces.role_of(user, workspace)
    return role is not None and role != GUEST


def can_change_plan(user, workspace) -> bool:
    return workspaces.role_of(user, workspace) == OWNER


POLICIES = {
    "plan.view": can_view_plan,
    "plan.change": can_change_plan,
}


def register_policies() -> None:
    permissions.register_all(POLICIES)
