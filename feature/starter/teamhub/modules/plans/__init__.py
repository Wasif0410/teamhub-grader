"""Plans: limits, the 14-day trial, seat counting and plan changes (no payments)."""

from typing import Any

from flask import Flask, g

from teamhub.core.modules import ModuleSpec, NavItem

from . import service
from .api import bp as api_bp
from .handlers import subscribe_handlers
from .jobs import register_jobs
from .migrations import MIGRATIONS
from .policies import register_policies
from .views import bp as views_bp


def _trial_context() -> dict[str, Any]:
    workspace = g.get("workspace")
    if workspace is None:
        return {"workspace_trial": None}
    return {"workspace_trial": service.trial_status(workspace)}


def register(app: Flask) -> None:
    register_policies()
    subscribe_handlers()
    register_jobs()
    service.register_usage_counter("members", service.seat_count)
    service.register_usage_counter("guests", service.guest_count)
    app.context_processor(_trial_context)


MODULE = ModuleSpec(
    name="plans",
    api_blueprint=api_bp,
    view_blueprint=views_bp,
    migrations=MIGRATIONS,
    register=register,
    nav=[
        NavItem(
            label="nav.plan",
            endpoint="plans.plan",
            order=85,
            icon="credit-card",
            permission="plan.view",
        ),
    ],
)
