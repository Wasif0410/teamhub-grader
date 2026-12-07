"""Plan & usage settings page."""

from flask import Blueprint, flash, redirect, render_template, request, url_for

from teamhub.core import i18n, permissions
from teamhub.core.errors import APIError
from teamhub.core.security import current_user
from teamhub.modules.workspaces.context import current_workspace, workspace_view

from . import service
from .catalog import format_bytes

bp = Blueprint("plans", __name__, template_folder="templates")


@bp.get("/w/<int:ws_id>/settings/plan")
@workspace_view
def plan(ws_id: int):
    workspace = current_workspace()
    user = current_user()
    if not permissions.can(user, "plan.view", workspace):
        flash(i18n.t("errors.forbidden"), "error")
        return redirect(url_for("workspaces.overview", ws_id=ws_id))
    return render_template(
        "plans/plan.html",
        workspace=workspace,
        overview=service.plan_overview(user, workspace),
        plans=service.available_plans(),
        can_change=permissions.can(user, "plan.change", workspace),
        format_bytes=format_bytes,
    )


@bp.post("/w/<int:ws_id>/settings/plan")
@workspace_view
def change(ws_id: int):
    try:
        row = service.change_plan(current_user(), current_workspace(), request.form.get("plan"))
    except APIError as exc:
        flash(exc.message, "error")
    else:
        flash(i18n.t("plans.changed", plan=service.get_plan(row.plan).name), "success")
    return redirect(url_for("plans.plan", ws_id=ws_id))
