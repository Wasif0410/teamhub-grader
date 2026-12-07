"""``@handle`` mentions in comment bodies.

Handles are lowercase and may contain any Unicode letter or digit, ``_`` and
``-`` (``@zoé``, ``@marie-claire``). A mention must start the text or follow
a character that cannot be part of a handle, so email addresses such as
``ana@example.com`` are not mentions.
"""

import re
from collections.abc import Callable

from teamhub.modules.accounts import service as accounts
from teamhub.modules.accounts.models import User
from teamhub.modules.projects import service as projects
from teamhub.modules.projects.models import Project
from teamhub.modules.workspaces import service as workspaces

MENTION_RE = re.compile(r"(?<![\w@.-])@([\w][\w-]*)")
MAX_MENTIONS = 50


def extract_handles(text: str) -> list[str]:
    """Normalized handles mentioned in ``text``, deduplicated, in order of appearance."""
    handles: list[str] = []
    for match in MENTION_RE.finditer(text):
        handle = accounts.normalize_handle(match.group(1).rstrip("-"))
        if handle and handle not in handles:
            handles.append(handle)
    return handles[:MAX_MENTIONS]


def resolve_mentions(
    text: str,
    project: Project,
    *,
    author_id: int | None,
    lookup: Callable[[int, str], User | None] = workspaces.find_member_by_handle,
) -> list[User]:
    """Users mentioned in ``text`` who should hear about it.

    Only workspace members who can see ``project`` count; the author never
    mentions themselves.
    """
    users: list[User] = []
    for handle in extract_handles(text):
        user = lookup(project.workspace_id, handle)
        if user is None or user.id == author_id or user in users:
            continue
        if user.is_active and projects.can_view_project(user, project):
            users.append(user)
    return users
