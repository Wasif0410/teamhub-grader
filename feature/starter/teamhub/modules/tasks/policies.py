"""Permission rules for tasks and labels.

Task rules receive the ``Task`` (``task.create`` receives the ``Project``).
Members and guests work on tasks in the projects they can see; viewers only
read. Archived projects are read-only for everyone. Label rules receive the
``Workspace``.
"""

from teamhub.core import permissions
from teamhub.modules.projects import service as projects
from teamhub.modules.workspaces.models import ADMIN_ROLES, GUEST, MEMBER

EDITOR_ROLES = ADMIN_ROLES | {MEMBER, GUEST}


def can_view_task(user, task) -> bool:
    return task is not None and projects.can_view_project(user, task.project)


def can_create_task(user, project) -> bool:
    if project is None or project.is_archived:
        return False
    role = projects.workspace_role(user, project.workspace_id)
    return role in EDITOR_ROLES and projects.can_view_project(user, project)


def can_edit_task(user, task) -> bool:
    return task is not None and can_create_task(user, task.project)


def can_delete_task(user, task) -> bool:
    if not can_edit_task(user, task):
        return False
    role = projects.workspace_role(user, task.workspace_id)
    return role in ADMIN_ROLES or task.created_by_id == user.id


def can_create_label(user, workspace) -> bool:
    return workspace is not None and projects.workspace_role(user, workspace.id) in ADMIN_ROLES | {MEMBER}


def can_manage_labels(user, workspace) -> bool:
    return workspace is not None and projects.workspace_role(user, workspace.id) in ADMIN_ROLES


POLICIES = {
    "task.view": can_view_task,
    "task.create": can_create_task,
    "task.edit": can_edit_task,
    "task.delete": can_delete_task,
    "label.create": can_create_label,
    "label.manage": can_manage_labels,
}


def register_policies() -> None:
    permissions.register_all(POLICIES)
