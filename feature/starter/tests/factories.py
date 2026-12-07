"""Factories for service-level tests (require the ``ctx`` fixture)."""

from itertools import count
from typing import Any

from sqlalchemy import select

from teamhub.core.db import session
from teamhub.modules.accounts import service as accounts
from teamhub.modules.accounts.models import User
from teamhub.modules.projects import service as projects
from teamhub.modules.projects.models import Project
from teamhub.modules.tasks import labels
from teamhub.modules.tasks import service as tasks
from teamhub.modules.tasks.models import Label, Task
from teamhub.modules.workspaces import service as workspaces
from teamhub.modules.workspaces.models import OWNER, Membership, Workspace

DEFAULT_PASSWORD = "correct-horse-battery"

_seq = count(1)


def make_user(
    email: str | None = None, name: str | None = None, password: str = DEFAULT_PASSWORD, **kwargs: Any
) -> User:
    n = next(_seq)
    return accounts.signup(
        email=email or f"person{n}@example.com",
        name=name or f"Person {n}",
        password=password,
        **kwargs,
    )


def make_workspace(owner: User | None = None, name: str | None = None, **kwargs: Any) -> Workspace:
    owner = owner or make_user()
    return workspaces.create_workspace(owner, name=name or f"Workspace {next(_seq)}", **kwargs)


def owner_of(workspace: Workspace) -> User:
    membership = session.scalars(
        select(Membership).where(Membership.workspace_id == workspace.id, Membership.role == OWNER)
    ).one()
    return membership.user


def add_member(
    workspace: Workspace, role: str = "member", user: User | None = None, inviter: User | None = None
) -> User:
    """Invite ``user`` (a new one by default) with ``role`` and accept the invitation."""
    user = user or make_user()
    inviter = inviter or owner_of(workspace)
    _invitation, token = workspaces.invite_member(inviter, workspace, email=user.email, role=role)
    workspaces.accept_invitation(user, token)
    return user


def _letters(n: int) -> str:
    return "P" + chr(65 + (n // 26) % 26) + chr(65 + n % 26)


def make_project(
    workspace: Workspace, actor: User | None = None, name: str | None = None, key: str | None = None, **data: Any
) -> Project:
    """Create a project as ``actor`` (the workspace owner by default)."""
    n = next(_seq)
    return projects.create_project(
        actor or owner_of(workspace),
        workspace,
        {"name": name or f"Project {n}", "key": key or _letters(n), **data},
    )


def make_task(project: Project, actor: User | None = None, title: str | None = None, **data: Any) -> Task:
    """Create a task as ``actor`` (the workspace owner by default)."""
    actor = actor or owner_of(project.workspace)
    return tasks.create_task(actor, project, {"title": title or f"Task {next(_seq)}", **data})


def make_label(workspace: Workspace, name: str | None = None, actor: User | None = None, **data: Any) -> Label:
    return labels.create_label(actor or owner_of(workspace), workspace, {"name": name or f"label-{next(_seq)}", **data})
