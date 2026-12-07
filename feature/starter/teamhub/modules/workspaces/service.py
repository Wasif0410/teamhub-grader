"""Workspace business logic: tenants, memberships, roles, invitations and settings.

Permission rules live in ``policies.py``; every mutating function here checks
them with ``permissions.require`` before touching anything. Workspaces a user
does not belong to are reported as missing (``NotFound``) rather than
forbidden, so their existence is not revealed.
"""

from collections.abc import Iterable, Mapping
from typing import Any

from flask import current_app, url_for
from sqlalchemy import Select, func, select

from teamhub.core import clock, events, i18n, modules, permissions, security, timeutil
from teamhub.core.db import session
from teamhub.core.errors import Conflict, Forbidden, NotFound, ValidationError
from teamhub.core.validation import Validator
from teamhub.modules.accounts import service as accounts
from teamhub.modules.accounts.models import User

from .models import (
    ADMIN,
    ASSIGNABLE_ROLES,
    GUEST,
    OWNER,
    ROLES,
    SEAT_ROLES,
    Invitation,
    Membership,
    Workspace,
)

NAME_MIN_LENGTH = 2
NAME_MAX_LENGTH = 80
SETTINGS_FIELDS = ("timezone", "locale", "working_days", "week_start")


# --------------------------------------------------------------------------
# Lookups
# --------------------------------------------------------------------------


def get_workspace(workspace_id: int) -> Workspace | None:
    """The workspace with this id, or ``None`` if it does not exist or was deleted."""
    workspace = session.get(Workspace, workspace_id)
    if workspace is None or workspace.deleted_at is not None:
        return None
    return workspace


def get_membership(user_id: int, workspace_id: int) -> Membership | None:
    return session.scalar(
        select(Membership).where(Membership.workspace_id == workspace_id, Membership.user_id == user_id)
    )


def role_of(user: User | None, workspace: Workspace) -> str | None:
    """The user's role in ``workspace``, or ``None`` for non-members."""
    if user is None:
        return None
    membership = get_membership(user.id, workspace.id)
    return membership.role if membership is not None else None


def is_member(user: User | None, workspace: Workspace) -> bool:
    return role_of(user, workspace) is not None


def get_workspace_for_user(user: User, workspace_id: int) -> Workspace:
    """Load a workspace the user belongs to; anything else is ``NotFound``."""
    workspace = get_workspace(workspace_id)
    if workspace is None or not is_member(user, workspace):
        raise NotFound("Workspace not found.")
    return workspace


def user_workspaces_query(user: User) -> Select:
    return (
        select(Workspace)
        .join(Membership, Membership.workspace_id == Workspace.id)
        .where(Membership.user_id == user.id, Workspace.deleted_at.is_(None))
    )


def list_user_workspaces(user: User) -> list[Workspace]:
    query = user_workspaces_query(user).order_by(func.lower(Workspace.name), Workspace.id)
    return list(session.scalars(query))


def active_workspace_timezones() -> list[tuple[int, str]]:
    """``(workspace_id, timezone)`` for every live workspace (used by periodic jobs)."""
    rows = session.execute(
        select(Workspace.id, Workspace.timezone).where(Workspace.deleted_at.is_(None)).order_by(Workspace.id)
    )
    return [(row.id, row.timezone) for row in rows]


def members_query(workspace: Workspace, *, roles: Iterable[str] | None = None) -> Select:
    query = select(Membership).where(Membership.workspace_id == workspace.id)
    if roles is not None:
        query = query.where(Membership.role.in_(tuple(roles)))
    return query


def visible_members_query(actor: User, workspace: Workspace, *, role: str | None = None) -> Select:
    """Members of ``workspace`` that ``actor`` may list, optionally filtered by role."""
    permissions.require(actor, "workspace.view_members", workspace)
    if role is not None and role not in ROLES:
        raise ValidationError.for_field("role", "must be one of: " + ", ".join(ROLES))
    return members_query(workspace, roles=[role] if role else None)


def list_members(actor: User, workspace: Workspace) -> list[Membership]:
    permissions.require(actor, "workspace.view_members", workspace)
    query = members_query(workspace).join(User, User.id == Membership.user_id).order_by(func.lower(User.name))
    return list(session.scalars(query))


def get_member(actor: User, workspace: Workspace, user_id: int) -> Membership:
    permissions.require(actor, "workspace.view_members", workspace)
    membership = get_membership(user_id, workspace.id)
    if membership is None:
        raise NotFound("Member not found.")
    return membership


def member_user_ids(workspace_id: int, roles: Iterable[str] | None = None) -> list[int]:
    query = select(Membership.user_id).where(Membership.workspace_id == workspace_id)
    if roles is not None:
        query = query.where(Membership.role.in_(tuple(roles)))
    return list(session.scalars(query.order_by(Membership.user_id)))


def count_members(workspace_id: int, roles: Iterable[str] | None = None) -> int:
    query = select(func.count()).select_from(Membership).where(Membership.workspace_id == workspace_id)
    if roles is not None:
        query = query.where(Membership.role.in_(tuple(roles)))
    return session.scalar(query) or 0


def find_member_by_handle(workspace_id: int, handle: str) -> User | None:
    """The workspace member with this handle (case-insensitive), if any."""
    normalized = accounts.normalize_handle(handle)
    return session.scalar(
        select(User)
        .join(Membership, Membership.user_id == User.id)
        .where(Membership.workspace_id == workspace_id, User.handle == normalized)
    )


# --------------------------------------------------------------------------
# Workspace lifecycle
# --------------------------------------------------------------------------


def _publish(
    event_name: str,
    workspace: Workspace,
    actor_id: int | None,
    entity_type: str,
    entity_id: int,
    /,
    **data: Any,
) -> events.Event:
    return events.publish(
        event_name,
        workspace_id=workspace.id,
        actor_id=actor_id,
        entity_type=entity_type,
        entity_id=entity_id,
        data=data,
    )


def create_workspace(user: User, *, name: Any, timezone: Any = None, locale: Any = None) -> Workspace:
    """Create a workspace owned by ``user``.

    Publishes ``workspace.created`` and ``member.joined`` (the plans module
    reacts to the former by starting the trial).
    """
    v = Validator({"name": name, "timezone": timezone, "locale": locale})
    name = v.string("name", required=True, min_length=NAME_MIN_LENGTH, max_length=NAME_MAX_LENGTH)
    timezone = v.timezone("timezone") or user.timezone or current_app.config["DEFAULT_TIMEZONE"]
    locale = v.choice("locale", i18n.SUPPORTED_LOCALES) or user.locale or i18n.default_locale()
    v.check()

    workspace = Workspace(
        name=name,
        timezone=timezone,
        locale=locale,
        working_days=timeutil.format_working_days(timeutil.DEFAULT_WORKING_DAYS),
        week_start=0,
        created_by_id=user.id,
    )
    session.add(workspace)
    session.flush()
    membership = Membership(workspace_id=workspace.id, user_id=user.id, role=OWNER)
    session.add(membership)
    session.flush()

    _publish("workspace.created", workspace, user.id, "workspace", workspace.id, name=workspace.name)
    _publish("member.joined", workspace, user.id, "membership", membership.id, user_id=user.id, role=OWNER)
    return workspace


def update_workspace(actor: User, workspace: Workspace, data: Mapping[str, Any]) -> Workspace:
    """Rename the workspace. Settings have their own function and event."""
    permissions.require(actor, "workspace.update", workspace)
    v = Validator(data)
    v.reject_unknown(("name",))
    name = v.string("name", required=True, min_length=NAME_MIN_LENGTH, max_length=NAME_MAX_LENGTH)
    v.check()

    changes: dict[str, list[Any]] = {}
    if name != workspace.name:
        changes["name"] = [workspace.name, name]
        workspace.name = name
    if changes:
        session.flush()
        _publish("workspace.updated", workspace, actor.id, "workspace", workspace.id, changes=changes)
    return workspace


def settings_of(workspace: Workspace) -> dict[str, Any]:
    return {
        "timezone": workspace.timezone,
        "locale": workspace.locale,
        "working_days": [timeutil.weekday_name(d) for d in workspace.working_day_numbers],
        "week_start": timeutil.weekday_name(workspace.week_start),
    }


def update_settings(actor: User, workspace: Workspace, data: Mapping[str, Any]) -> Workspace:
    """Change timezone, locale, working days and/or week start."""
    permissions.require(actor, "workspace.update", workspace)
    v = Validator(data)
    v.reject_unknown(SETTINGS_FIELDS)
    new: dict[str, Any] = {}
    if v.has("timezone"):
        new["timezone"] = v.timezone("timezone", required=True)
    if v.has("locale"):
        new["locale"] = v.choice("locale", i18n.SUPPORTED_LOCALES, required=True)
    if v.has("working_days"):
        days = v.working_days("working_days", required=True)
        new["working_days"] = timeutil.format_working_days(days) if days else None
    if v.has("week_start"):
        new["week_start"] = v.weekday("week_start", required=True)
    v.check()

    before = settings_of(workspace)
    for field, value in new.items():
        setattr(workspace, field, value)
    after = settings_of(workspace)
    changes = {key: [before[key], after[key]] for key in SETTINGS_FIELDS if before[key] != after[key]}
    if changes:
        session.flush()
        _publish("workspace.settings_changed", workspace, actor.id, "workspace", workspace.id, changes=changes)
    return workspace


def delete_workspace(actor: User, workspace: Workspace) -> None:
    """Soft-delete the workspace; pending invitations stop working immediately."""
    permissions.require(actor, "workspace.delete", workspace)
    now = clock.now()
    workspace.deleted_at = now
    for invitation in session.scalars(_pending_invitations_query(workspace.id)):
        invitation.revoked_at = now
    session.flush()


def transfer_ownership(actor: User, workspace: Workspace, new_owner_id: Any) -> Membership:
    """Make another member the owner; the previous owner becomes an admin."""
    permissions.require(actor, "workspace.transfer", workspace)
    v = Validator({"user_id": new_owner_id})
    new_owner_id = v.integer("user_id", required=True)
    v.check()

    current = get_membership(actor.id, workspace.id)
    target = get_membership(new_owner_id, workspace.id)
    if target is None:
        raise NotFound("Member not found.")
    if target.user_id == actor.id:
        raise Conflict("You already own this workspace.")
    if target.role not in SEAT_ROLES:
        _check_capacity(workspace, OWNER, include_pending=False)

    previous_target_role = target.role
    target.role = OWNER
    current.role = ADMIN
    session.flush()
    _publish(
        "member.role_changed",
        workspace,
        actor.id,
        "membership",
        target.id,
        user_id=target.user_id,
        old_role=previous_target_role,
        new_role=OWNER,
    )
    _publish(
        "member.role_changed",
        workspace,
        actor.id,
        "membership",
        current.id,
        user_id=actor.id,
        old_role=OWNER,
        new_role=ADMIN,
    )
    return target


# --------------------------------------------------------------------------
# Members
# --------------------------------------------------------------------------


def _check_capacity(workspace: Workspace, role: str, *, include_pending: bool) -> None:
    """Raise ``PlanLimitReached`` if adding someone with ``role`` exceeds the plan."""
    if not modules.is_installed("plans"):
        return
    # Imported here: the plans module itself depends on workspace models.
    from teamhub.modules.plans import service as plans

    if role in SEAT_ROLES:
        resource, bucket = "members", SEAT_ROLES
    elif role == GUEST:
        resource, bucket = "guests", (GUEST,)
    else:
        return
    pending = _pending_invitation_count(workspace.id, bucket) if include_pending else 0
    plans.check_limit(workspace, resource, increment=1 + pending)


def change_member_role(actor: User, workspace: Workspace, user_id: int, role: Any) -> Membership:
    """Change a member's role. Ownership moves only through ``transfer_ownership``."""
    permissions.require(actor, "workspace.manage_members", workspace)
    v = Validator({"role": role})
    role = v.choice("role", ASSIGNABLE_ROLES, required=True)
    v.check()

    membership = get_membership(user_id, workspace.id)
    if membership is None:
        raise NotFound("Member not found.")
    if membership.role == OWNER:
        raise Forbidden("The owner's role can only change through an ownership transfer.")
    if membership.user_id == actor.id:
        raise Forbidden("You cannot change your own role.")
    actor_role = role_of(actor, workspace)
    if (role == ADMIN or membership.role == ADMIN) and actor_role != OWNER:
        raise Forbidden("Only the workspace owner can grant or revoke admin rights.")
    if role == membership.role:
        return membership

    if role in SEAT_ROLES and membership.role not in SEAT_ROLES:
        _check_capacity(workspace, role, include_pending=False)
    elif role == GUEST:
        _check_capacity(workspace, role, include_pending=False)

    old_role = membership.role
    membership.role = role
    session.flush()
    _publish(
        "member.role_changed",
        workspace,
        actor.id,
        "membership",
        membership.id,
        user_id=membership.user_id,
        old_role=old_role,
        new_role=role,
    )
    return membership


def remove_member(actor: User, workspace: Workspace, user_id: int) -> None:
    """Remove a member (or let a member leave when ``user_id`` is the actor)."""
    membership = get_membership(user_id, workspace.id)
    if membership is None:
        raise NotFound("Member not found.")
    if membership.role == OWNER:
        raise Forbidden("The workspace owner cannot be removed. Transfer ownership first.")
    if membership.user_id != actor.id:
        permissions.require(actor, "workspace.manage_members", workspace)
        if membership.role == ADMIN and role_of(actor, workspace) != OWNER:
            raise Forbidden("Only the workspace owner can remove an admin.")

    membership_id = membership.id
    session.delete(membership)
    session.flush()
    _publish("member.removed", workspace, actor.id, "membership", membership_id, user_id=user_id)


def leave_workspace(user: User, workspace: Workspace) -> None:
    remove_member(user, workspace, user.id)


# --------------------------------------------------------------------------
# Invitations
# --------------------------------------------------------------------------


def _pending_invitations_query(workspace_id: int) -> Select:
    return select(Invitation).where(
        Invitation.workspace_id == workspace_id,
        Invitation.accepted_at.is_(None),
        Invitation.revoked_at.is_(None),
        Invitation.expires_at > clock.now(),
    )


def _pending_invitation_count(workspace_id: int, roles: Iterable[str]) -> int:
    query = _pending_invitations_query(workspace_id).where(Invitation.role.in_(tuple(roles)))
    return session.scalar(select(func.count()).select_from(query.subquery())) or 0


def accept_url(raw_token: str) -> str:
    return url_for("workspaces.invitation", token=raw_token, _external=True)


def invite_member(actor: User, workspace: Workspace, *, email: Any, role: Any) -> tuple[Invitation, str]:
    """Create an invitation and return it with its one-time raw token.

    There is no email delivery: the caller shows the accept link to the
    inviter, who shares it.
    """
    permissions.require(actor, "workspace.invite", workspace)
    v = Validator({"email": email, "role": role})
    email = v.email("email", required=True)
    role = v.choice("role", ASSIGNABLE_ROLES, required=True)
    v.check()

    if role == ADMIN and role_of(actor, workspace) != OWNER:
        raise Forbidden("Only the workspace owner can invite admins.")
    existing_user = accounts.find_user_by_email(email)
    if existing_user is not None and is_member(existing_user, workspace):
        raise Conflict(
            "This person is already a member of the workspace.",
            details={"fields": {"email": "is already a member"}},
        )
    pending = session.scalar(_pending_invitations_query(workspace.id).where(Invitation.email == email))
    if pending is not None:
        raise Conflict(
            "There is already a pending invitation for this email address.",
            details={"fields": {"email": "already has a pending invitation"}, "invitation_id": pending.id},
        )
    _check_capacity(workspace, role, include_pending=True)

    raw = security.generate_secret(24)
    invitation = Invitation(
        workspace_id=workspace.id,
        email=email,
        role=role,
        token_hash=security.hash_token(raw),
        invited_by_id=actor.id,
        expires_at=clock.now() + current_app.config["INVITATION_TTL"],
    )
    session.add(invitation)
    session.flush()
    _publish("member.invited", workspace, actor.id, "invitation", invitation.id, email=email, role=role)
    return invitation, raw


def invitations_query(workspace: Workspace, *, include_inactive: bool = False) -> Select:
    if include_inactive:
        return select(Invitation).where(Invitation.workspace_id == workspace.id)
    return _pending_invitations_query(workspace.id)


def visible_invitations_query(actor: User, workspace: Workspace, *, include_inactive: bool = False) -> Select:
    permissions.require(actor, "workspace.invite", workspace)
    return invitations_query(workspace, include_inactive=include_inactive)


def list_invitations(actor: User, workspace: Workspace, *, include_inactive: bool = False) -> list[Invitation]:
    query = visible_invitations_query(actor, workspace, include_inactive=include_inactive)
    return list(session.scalars(query.order_by(Invitation.id.desc())))


def revoke_invitation(actor: User, workspace: Workspace, invitation_id: int) -> Invitation:
    permissions.require(actor, "workspace.invite", workspace)
    invitation = session.get(Invitation, invitation_id)
    if invitation is None or invitation.workspace_id != workspace.id:
        raise NotFound("Invitation not found.")
    if invitation.status != Invitation.PENDING:
        raise Conflict(f"This invitation is already {invitation.status}.")
    invitation.revoked_at = clock.now()
    session.flush()
    return invitation


def get_invitation_by_token(raw_token: str) -> Invitation:
    invitation = session.scalar(select(Invitation).where(Invitation.token_hash == security.hash_token(raw_token)))
    if invitation is None or get_workspace(invitation.workspace_id) is None:
        raise NotFound("Invitation not found.")
    return invitation


def accept_invitation(user: User, raw_token: str) -> Membership:
    """Join the workspace with the invited role.

    The signed-in user's email must match the invitation (case-insensitive).
    """
    invitation = get_invitation_by_token(raw_token)
    status = invitation.status
    if status == Invitation.ACCEPTED:
        raise Conflict("This invitation has already been used.", details={"reason": status})
    if status == Invitation.REVOKED:
        raise Conflict("This invitation was revoked.", details={"reason": status})
    if status == Invitation.EXPIRED:
        raise Conflict("This invitation has expired. Ask for a new one.", details={"reason": status})
    if invitation.email != user.email.lower():
        raise Forbidden("This invitation was sent to a different email address.")

    workspace = invitation.workspace
    if is_member(user, workspace):
        raise Conflict("You are already a member of this workspace.")
    _check_capacity(workspace, invitation.role, include_pending=False)

    membership = Membership(
        workspace_id=workspace.id,
        user_id=user.id,
        role=invitation.role,
        invited_by_id=invitation.invited_by_id,
    )
    session.add(membership)
    invitation.accepted_at = clock.now()
    invitation.accepted_by_id = user.id
    session.flush()
    _publish("member.joined", workspace, user.id, "membership", membership.id, user_id=user.id, role=membership.role)
    return membership
