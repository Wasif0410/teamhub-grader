"""Project business logic: projects, privacy, project membership and archiving.

Visibility rules (also used by every module that lists project content):

* owners and admins see every project in the workspace;
* members and viewers see public projects plus private projects they belong to;
* guests only see projects they were explicitly added to.

Projects a user cannot see are reported as missing (``NotFound``). Archived
projects stay visible but are read-only until they are unarchived.
"""

import re
from collections.abc import Mapping
from typing import Any

from sqlalchemy import Select, false, func, or_, select

from teamhub.core import clock, events, permissions
from teamhub.core.db import session
from teamhub.core.errors import Conflict, NotFound, ValidationError
from teamhub.core.validation import Validator
from teamhub.modules.accounts.models import User
from teamhub.modules.plans import service as plans
from teamhub.modules.workspaces import service as workspaces
from teamhub.modules.workspaces.models import ADMIN_ROLES, GUEST, Membership, Workspace

from .models import Project, ProjectMember

NAME_MIN_LENGTH = 2
NAME_MAX_LENGTH = 80
DESCRIPTION_MAX_LENGTH = 5000
KEY_RE = re.compile(r"^[A-Z]{2,6}$")
UPDATABLE_FIELDS = ("name", "key", "description", "private")


# --------------------------------------------------------------------------
# Visibility
# --------------------------------------------------------------------------


def workspace_role(user: User | None, workspace_id: int) -> str | None:
    if user is None:
        return None
    membership = workspaces.get_membership(user.id, workspace_id)
    return membership.role if membership is not None else None


def is_project_member(user_id: int, project_id: int) -> bool:
    return (
        session.scalar(
            select(ProjectMember.id).where(ProjectMember.project_id == project_id, ProjectMember.user_id == user_id)
        )
        is not None
    )


def _can_view_with_role(role: str | None, user_id: int, project: Project) -> bool:
    if role is None:
        return False
    if role in ADMIN_ROLES:
        return True
    if role == GUEST or project.private:
        return is_project_member(user_id, project.id)
    return True


def can_view_project(user: User | None, project: Project) -> bool:
    """Whether ``user`` may see ``project`` (archived projects included)."""
    if user is None:
        return False
    return _can_view_with_role(workspace_role(user, project.workspace_id), user.id, project)


def visible_projects_query(user: User, workspace_id: int, *, include_archived: bool = True) -> Select:
    """``SELECT`` of the projects in ``workspace_id`` that ``user`` may see."""
    query = select(Project).where(Project.workspace_id == workspace_id)
    role = workspace_role(user, workspace_id)
    if role is None or workspaces.get_workspace(workspace_id) is None:
        return query.where(false())
    if role not in ADMIN_ROLES:
        own = select(ProjectMember.project_id).where(ProjectMember.user_id == user.id)
        if role == GUEST:
            query = query.where(Project.id.in_(own))
        else:
            query = query.where(or_(Project.private.is_(False), Project.id.in_(own)))
    if not include_archived:
        query = query.where(Project.archived_at.is_(None))
    return query


def visible_project_ids(user: User, workspace_id: int, *, include_archived: bool = True) -> list[int]:
    """Ids of the projects ``user`` may read in ``workspace_id``, ascending.

    This is the read filter for anything that aggregates project content
    (search, reports, activity, notifications). Pass
    ``include_archived=False`` to leave out archived projects.
    """
    query = visible_projects_query(user, workspace_id, include_archived=include_archived)
    return list(session.scalars(query.with_only_columns(Project.id).order_by(Project.id)))


def users_who_can_view(project: Project) -> list[User]:
    """Workspace members who can see ``project``, ordered by name."""
    member_ids = select(ProjectMember.user_id).where(ProjectMember.project_id == project.id)
    query = (
        select(User)
        .join(Membership, Membership.user_id == User.id)
        .where(Membership.workspace_id == project.workspace_id, User.is_active.is_(True))
    )
    if project.private:
        query = query.where(or_(Membership.role.in_(tuple(ADMIN_ROLES)), User.id.in_(member_ids)))
    else:
        query = query.where(or_(Membership.role != GUEST, User.id.in_(member_ids)))
    return list(session.scalars(query.order_by(func.lower(User.name), User.id)))


def get_project(project_id: int) -> Project | None:
    """The project with this id (no permission check), unless its workspace was deleted."""
    project = session.get(Project, project_id)
    if project is None or workspaces.get_workspace(project.workspace_id) is None:
        return None
    return project


def get_visible_project(user: User, project_id: int) -> Project:
    project = get_project(project_id)
    if project is None or not can_view_project(user, project):
        raise NotFound("Project not found.")
    return project


def list_projects(user: User, workspace: Workspace, *, archived: bool | None = False) -> list[Project]:
    """Visible projects ordered by key. ``archived=None`` returns both kinds."""
    return list(session.scalars(projects_query(user, workspace, archived=archived).order_by(Project.key)))


def projects_query(user: User, workspace: Workspace, *, archived: bool | None = False) -> Select:
    query = visible_projects_query(user, workspace.id)
    if archived is True:
        query = query.where(Project.archived_at.is_not(None))
    elif archived is False:
        query = query.where(Project.archived_at.is_(None))
    return query


def count_active_projects(workspace_id: int) -> int:
    """Usage counter for the ``projects`` plan resource (archived projects are free)."""
    query = select(func.count(Project.id)).where(Project.workspace_id == workspace_id, Project.archived_at.is_(None))
    return session.scalar(query) or 0


def ensure_active(project: Project) -> None:
    """Raise ``Conflict`` if ``project`` is archived (archived projects are read-only)."""
    if project.is_archived:
        raise Conflict(
            "This project is archived. Unarchive it to make changes.",
            details={"reason": "archived", "project_id": project.id},
        )


# --------------------------------------------------------------------------
# Projects
# --------------------------------------------------------------------------


def _publish(event_name: str, project: Project, actor_id: int | None, /, **data: Any) -> events.Event:
    return events.publish(
        event_name,
        workspace_id=project.workspace_id,
        actor_id=actor_id,
        entity_type="project",
        entity_id=project.id,
        data=data,
    )


def normalize_key(value: str) -> str:
    return value.strip().upper()


def _read_key(v: Validator, *, required: bool) -> str | None:
    key = v.string("key", required=required, max_length=6)
    if key is None:
        return None
    key = normalize_key(key)
    if not KEY_RE.match(key):
        v.add_error("key", "must be 2-6 letters A-Z")
    return key


def _key_taken(workspace_id: int, key: str, *, exclude_id: int | None = None) -> bool:
    query = select(Project.id).where(Project.workspace_id == workspace_id, Project.key == key)
    if exclude_id is not None:
        query = query.where(Project.id != exclude_id)
    return session.scalar(query) is not None


def _key_conflict(key: str) -> Conflict:
    return Conflict(
        f"Another project in this workspace already uses the key {key}.",
        details={"fields": {"key": "is already used by another project"}},
    )


def suggest_key(name: str) -> str:
    """A key derived from a project name ("Website relaunch" -> "WR")."""
    words = [w for w in re.split(r"[^A-Za-z]+", name) if w]
    if len(words) >= 2:
        key = "".join(w[0] for w in words[:6])
    else:
        key = words[0][:4] if words else ""
    return key.upper() if len(key) >= 2 else "PRJ"


def _add_member_row(project: Project, user_id: int, added_by_id: int | None) -> ProjectMember:
    member = ProjectMember(project_id=project.id, user_id=user_id, added_by_id=added_by_id)
    session.add(member)
    session.flush()
    return member


def create_project(actor: User, workspace: Workspace, data: Mapping[str, Any]) -> Project:
    """Create a project; the creator becomes its first member.

    Checks the plan's project limit. Publishes ``project.created`` and
    ``project.member_added`` for the creator.
    """
    permissions.require(actor, "project.create", workspace)
    v = Validator(data)
    v.reject_unknown(UPDATABLE_FIELDS)
    name = v.string("name", required=True, min_length=NAME_MIN_LENGTH, max_length=NAME_MAX_LENGTH)
    key = _read_key(v, required=True)
    description = v.string("description", default="", max_length=DESCRIPTION_MAX_LENGTH, strip=False) or ""
    private = v.boolean("private", default=False)
    v.check()

    if _key_taken(workspace.id, key):
        raise _key_conflict(key)
    plans.check_limit(workspace, "projects")

    project = Project(
        workspace_id=workspace.id,
        name=name,
        key=key,
        description=description.strip(),
        private=private,
        created_by_id=actor.id,
    )
    session.add(project)
    session.flush()
    _add_member_row(project, actor.id, actor.id)

    _publish("project.created", project, actor.id, name=project.name, key=project.key, private=project.private)
    _publish("project.member_added", project, actor.id, user_id=actor.id)
    return project


def update_project(actor: User, project: Project, data: Mapping[str, Any]) -> Project:
    """Change name, key, description and/or privacy.

    Changing the key renames every task key in the project (``WEB-4`` becomes
    ``SITE-4``); task numbers stay the same.
    """
    ensure_active(project)
    permissions.require(actor, "project.update", project)
    v = Validator(data)
    v.reject_unknown(UPDATABLE_FIELDS)
    new: dict[str, Any] = {}
    if v.has("name"):
        new["name"] = v.string("name", required=True, min_length=NAME_MIN_LENGTH, max_length=NAME_MAX_LENGTH)
    if v.has("key"):
        new["key"] = _read_key(v, required=True)
    if v.has("description"):
        description = v.string("description", default="", max_length=DESCRIPTION_MAX_LENGTH, strip=False)
        new["description"] = (description or "").strip()
    if v.has("private"):
        new["private"] = v.boolean("private", required=True)
    v.check()

    if (
        "key" in new
        and new["key"] != project.key
        and _key_taken(project.workspace_id, new["key"], exclude_id=project.id)
    ):
        raise _key_conflict(new["key"])

    changes: dict[str, list[Any]] = {}
    for field, value in new.items():
        old = getattr(project, field)
        if old != value:
            changes[field] = [old, value]
            setattr(project, field, value)
    if changes:
        session.flush()
        _publish("project.updated", project, actor.id, changes=changes)
    return project


def archive_project(actor: User, project: Project) -> Project:
    permissions.require(actor, "project.archive", project)
    if project.is_archived:
        raise Conflict("This project is already archived.")
    project.archived_at = clock.now()
    session.flush()
    _publish("project.archived", project, actor.id)
    return project


def unarchive_project(actor: User, project: Project) -> Project:
    """Make an archived project active again; it counts against the plan again."""
    permissions.require(actor, "project.archive", project)
    if not project.is_archived:
        raise Conflict("This project is not archived.")
    plans.check_limit(project.workspace, "projects")
    project.archived_at = None
    session.flush()
    _publish("project.unarchived", project, actor.id)
    return project


# --------------------------------------------------------------------------
# Project members
# --------------------------------------------------------------------------


def members_query(project: Project) -> Select:
    return select(ProjectMember).where(ProjectMember.project_id == project.id)


def visible_members_query(actor: User, project: Project) -> Select:
    permissions.require(actor, "project.view", project)
    return members_query(project)


def list_members(actor: User, project: Project) -> list[ProjectMember]:
    query = (
        visible_members_query(actor, project)
        .join(User, User.id == ProjectMember.user_id)
        .order_by(func.lower(User.name))
    )
    return list(session.scalars(query))


def member_user_ids(project_id: int) -> list[int]:
    query = select(ProjectMember.user_id).where(ProjectMember.project_id == project_id)
    return list(session.scalars(query.order_by(ProjectMember.user_id)))


def add_member(actor: User, project: Project, user_id: Any) -> ProjectMember:
    """Add a workspace member to the project (required for guests and private projects)."""
    ensure_active(project)
    permissions.require(actor, "project.manage_members", project)
    v = Validator({"user_id": user_id})
    user_id = v.integer("user_id", required=True)
    v.check()

    if workspaces.get_membership(user_id, project.workspace_id) is None:
        raise ValidationError.for_field("user_id", "is not a member of this workspace")
    if is_project_member(user_id, project.id):
        raise Conflict("This person is already a member of the project.")
    member = _add_member_row(project, user_id, actor.id)
    _publish("project.member_added", project, actor.id, user_id=user_id)
    return member


def remove_member(actor: User, project: Project, user_id: int) -> None:
    """Remove someone from the project. Anyone may leave a project they belong to."""
    ensure_active(project)
    member = session.scalar(members_query(project).where(ProjectMember.user_id == user_id))
    if member is None:
        raise NotFound("Project member not found.")
    if user_id != actor.id:
        permissions.require(actor, "project.manage_members", project)
    session.delete(member)
    session.flush()
    _publish("project.member_removed", project, actor.id, user_id=user_id)


def drop_memberships(workspace_id: int, user_id: int) -> int:
    """Remove ``user_id`` from every project of the workspace (after they left it)."""
    rows = session.scalars(
        select(ProjectMember)
        .join(Project, Project.id == ProjectMember.project_id)
        .where(Project.workspace_id == workspace_id, ProjectMember.user_id == user_id)
    ).all()
    for row in rows:
        session.delete(row)
    session.flush()
    return len(rows)
