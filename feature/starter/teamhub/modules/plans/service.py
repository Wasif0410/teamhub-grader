"""Plans, trials, seat counting and limit checks.

Other modules enforce limits before creating things::

    plans.check_limit(workspace, "projects")
    plans.check_limit(workspace, "storage", increment=upload_size)

Usage of each resource is computed by counters that modules register with
``register_usage_counter``; the plans module itself counts seats and guests.
Seats are members with the owner, admin or member role; viewers and guests
are free, but on the Free plan a workspace may have at most three guests per
occupied seat.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from flask import current_app
from sqlalchemy import select

from teamhub.core import clock, events, permissions, timeutil
from teamhub.core.db import session
from teamhub.core.errors import Conflict, PlanLimitReached, ValidationError
from teamhub.core.validation import Validator
from teamhub.modules.accounts.models import User
from teamhub.modules.workspaces import service as workspaces
from teamhub.modules.workspaces.models import GUEST, SEAT_ROLES, Workspace

from .catalog import DEFAULT_PLAN, PLANS, RESOURCES, Plan, format_bytes
from .models import WorkspacePlan

USAGE_COUNTERS_KEY = "teamhub.plans.usage_counters"

UsageCounter = Callable[[int], int]


@dataclass(frozen=True)
class TrialStatus:
    active: bool
    plan: str | None
    started_at: datetime | None
    ends_at: datetime | None
    ended_at: datetime | None
    days_left: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "active": self.active,
            "plan": self.plan,
            "started_at": timeutil.isoformat(self.started_at),
            "ends_at": timeutil.isoformat(self.ends_at),
            "ended_at": timeutil.isoformat(self.ended_at),
            "days_left": self.days_left,
        }


# --------------------------------------------------------------------------
# Catalog and state
# --------------------------------------------------------------------------


def get_plan(code: str) -> Plan:
    try:
        return PLANS[code]
    except KeyError:
        raise ValidationError.for_field("plan", "must be one of: " + ", ".join(PLANS)) from None


def available_plans() -> list[Plan]:
    return sorted(PLANS.values(), key=lambda plan: plan.rank)


def subscription_for(workspace: Workspace) -> WorkspacePlan:
    """The plan row for ``workspace``, created on the Free plan if missing."""
    row = session.get(WorkspacePlan, workspace.id)
    if row is None:
        row = WorkspacePlan(workspace_id=workspace.id, plan=DEFAULT_PLAN)
        session.add(row)
        session.flush()
    return row


def effective_plan(workspace: Workspace) -> Plan:
    """The plan whose limits apply right now (the trial plan while it runs)."""
    row = subscription_for(workspace)
    if row.trial_active_at(clock.now()):
        return get_plan(row.trial_plan)
    return get_plan(row.plan)


def trial_status(workspace: Workspace) -> TrialStatus:
    row = subscription_for(workspace)
    now = clock.now()
    active = row.trial_active_at(now)
    days_left = 0
    if active:
        days_left = max(0, math.ceil((row.trial_ends_at - now) / timedelta(days=1)))
    return TrialStatus(
        active=active,
        plan=row.trial_plan,
        started_at=row.trial_started_at,
        ends_at=row.trial_ends_at,
        ended_at=row.trial_ended_at,
        days_left=days_left,
    )


def _publish(event_name: str, workspace_id: int, actor_id: int | None, /, **data: Any) -> None:
    events.publish(
        event_name,
        workspace_id=workspace_id,
        actor_id=actor_id,
        entity_type="workspace",
        entity_id=workspace_id,
        data=data,
    )


# --------------------------------------------------------------------------
# Trials
# --------------------------------------------------------------------------


def start_trial(workspace: Workspace, *, actor_id: int | None = None) -> WorkspacePlan:
    """Start the one-time trial (``TRIAL_PLAN`` for ``TRIAL_DAYS`` days)."""
    row = subscription_for(workspace)
    if row.trial_started_at is not None:
        raise Conflict("This workspace has already used its trial.")
    config = current_app.config
    plan = get_plan(config.get("TRIAL_PLAN", "team"))
    now = clock.now()
    row.trial_plan = plan.code
    row.trial_started_at = now
    row.trial_ends_at = now + timedelta(days=int(config.get("TRIAL_DAYS", 14)))
    row.trial_ended_at = None
    row.changed_at = now
    session.flush()
    _publish("plan.trial_started", workspace.id, actor_id, ends_at=timeutil.isoformat(row.trial_ends_at))
    return row


def _end_trial(row: WorkspacePlan, now: datetime, actor_id: int | None) -> None:
    row.trial_ended_at = now
    row.changed_at = now
    session.flush()
    _publish("plan.trial_ended", row.workspace_id, actor_id)


def expire_trials() -> list[int]:
    """Close trials whose end date has passed; returns the affected workspace ids."""
    now = clock.now()
    rows = session.scalars(
        select(WorkspacePlan)
        .join(Workspace, Workspace.id == WorkspacePlan.workspace_id)
        .where(
            WorkspacePlan.trial_plan.is_not(None),
            WorkspacePlan.trial_ended_at.is_(None),
            WorkspacePlan.trial_ends_at <= now,
            Workspace.deleted_at.is_(None),
        )
        .order_by(WorkspacePlan.workspace_id)
    )
    expired = []
    for row in rows:
        _end_trial(row, now, actor_id=None)
        expired.append(row.workspace_id)
    return expired


# --------------------------------------------------------------------------
# Plan changes
# --------------------------------------------------------------------------


def change_plan(actor: User, workspace: Workspace, plan_code: Any) -> WorkspacePlan:
    """Switch the workspace's base plan (owner only).

    Choosing a plan during the trial converts the trial: it ends immediately
    and the chosen plan applies. Downgrades are allowed even when usage is
    over the new limits; existing data is kept and further creation blocked.
    """
    permissions.require(actor, "plan.change", workspace)
    v = Validator({"plan": plan_code})
    plan_code = v.choice("plan", PLANS, required=True)
    v.check()

    row = subscription_for(workspace)
    now = clock.now()
    old_plan = effective_plan(workspace)
    in_trial = row.trial_active_at(now)
    if not in_trial and row.plan == plan_code:
        raise Conflict(f"The workspace is already on the {old_plan.name} plan.")

    if in_trial:
        _end_trial(row, now, actor.id)
    row.plan = plan_code
    row.changed_at = now
    row.changed_by_id = actor.id
    session.flush()
    _publish("plan.changed", workspace.id, actor.id, old_plan=old_plan.code, new_plan=plan_code)
    return row


# --------------------------------------------------------------------------
# Usage and limits
# --------------------------------------------------------------------------


def register_usage_counter(resource: str, counter: UsageCounter) -> None:
    """Install the function computing current usage of ``resource`` for a workspace id."""
    if resource not in RESOURCES:
        raise ValueError(f"unknown plan resource {resource!r}")
    current_app.extensions.setdefault(USAGE_COUNTERS_KEY, {})[resource] = counter


def seat_count(workspace_id: int) -> int:
    return workspaces.count_members(workspace_id, roles=SEAT_ROLES)


def guest_count(workspace_id: int) -> int:
    return workspaces.count_members(workspace_id, roles=(GUEST,))


def usage_of(workspace: Workspace, resource: str) -> int:
    if resource not in RESOURCES:
        raise ValueError(f"unknown plan resource {resource!r}")
    counter = current_app.extensions.get(USAGE_COUNTERS_KEY, {}).get(resource)
    return int(counter(workspace.id)) if counter is not None else 0


def limit_of(workspace: Workspace, resource: str, plan: Plan | None = None) -> int | None:
    """The current limit for ``resource``; ``None`` means unlimited."""
    plan = plan or effective_plan(workspace)
    if resource == "projects":
        return plan.max_projects
    if resource == "members":
        return plan.max_members
    if resource == "storage":
        return plan.storage_bytes
    if resource == "guests":
        if plan.guests_per_seat is None:
            return None
        return plan.guests_per_seat * max(seat_count(workspace.id), 1)
    raise ValueError(f"unknown plan resource {resource!r}")


def _limit_message(plan: Plan, resource: str, limit: int) -> str:
    if resource == "storage":
        return f"The {plan.name} plan includes {format_bytes(limit)} of storage. Upgrade the plan to upload more."
    if resource == "guests":
        return (
            f"The {plan.name} plan allows {plan.guests_per_seat} guests per member seat "
            f"({limit} for this workspace). Upgrade the plan to invite more guests."
        )
    noun = "projects" if resource == "projects" else "members"
    return f"The {plan.name} plan allows up to {limit} {noun}. Upgrade the plan to add more."


def check_limit(workspace: Workspace, resource: str, increment: int = 1) -> None:
    """Raise ``PlanLimitReached`` if adding ``increment`` would exceed the plan.

    ``resource`` is one of ``"projects"``, ``"members"`` (seats), ``"guests"``
    or ``"storage"`` (bytes).
    """
    plan = effective_plan(workspace)
    limit = limit_of(workspace, resource, plan)
    if limit is None:
        return
    used = usage_of(workspace, resource)
    if used + increment > limit:
        raise PlanLimitReached(
            _limit_message(plan, resource, limit),
            details={
                "resource": resource,
                "plan": plan.code,
                "limit": limit,
                "used": used,
                "requested": increment,
            },
        )


def is_over_limit(workspace: Workspace, resource: str) -> bool:
    limit = limit_of(workspace, resource)
    return limit is not None and usage_of(workspace, resource) > limit


def usage_summary(workspace: Workspace) -> dict[str, dict[str, int | None]]:
    plan = effective_plan(workspace)
    summary: dict[str, dict[str, int | None]] = {}
    for resource in RESOURCES:
        used = usage_of(workspace, resource)
        limit = limit_of(workspace, resource, plan)
        summary[resource] = {"used": used, "limit": limit}
    return summary


def plan_overview(actor: User, workspace: Workspace) -> dict[str, Any]:
    """Everything the plan & usage page and endpoint show."""
    permissions.require(actor, "plan.view", workspace)
    row = subscription_for(workspace)
    return {
        "workspace_id": workspace.id,
        "plan": effective_plan(workspace).to_dict(),
        "base_plan": row.plan,
        "trial": trial_status(workspace).to_dict(),
        "usage": usage_summary(workspace),
        "changed_at": timeutil.isoformat(row.changed_at),
    }
