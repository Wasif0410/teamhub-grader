"""Permission rules for comments.

``comment.create`` receives the ``Task``; the other rules the ``Comment``.
Viewers read but never comment. Authors edit their own comments during the
edit window and delete them at any time; admins delete any comment.
"""

from teamhub.core import permissions
from teamhub.modules.projects import service as projects
from teamhub.modules.workspaces.models import ADMIN_ROLES, GUEST, MEMBER

from . import service

COMMENTER_ROLES = ADMIN_ROLES | {MEMBER, GUEST}


def can_comment(user, task) -> bool:
    if task is None or task.project.is_archived:
        return False
    role = projects.workspace_role(user, task.workspace_id)
    return role in COMMENTER_ROLES and projects.can_view_project(user, task.project)


def can_edit_comment(user, comment) -> bool:
    if comment is None or comment.author_id != user.id:
        return False
    return service.within_edit_window(comment) and can_comment(user, comment.task)


def can_delete_comment(user, comment) -> bool:
    if comment is None or comment.task.project.is_archived:
        return False
    if projects.workspace_role(user, comment.workspace_id) in ADMIN_ROLES:
        return True
    return comment.author_id == user.id and projects.can_view_project(user, comment.task.project)


POLICIES = {
    "comment.create": can_comment,
    "comment.edit": can_edit_comment,
    "comment.delete": can_delete_comment,
}


def register_policies() -> None:
    permissions.register_all(POLICIES)
