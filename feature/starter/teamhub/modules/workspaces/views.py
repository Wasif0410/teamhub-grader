"""HTML pages: workspace list, overview, settings, members and invitations."""

from flask import Blueprint, flash, redirect, render_template, request, session, url_for

from teamhub.core import i18n, modules, permissions, timeutil
from teamhub.core.errors import APIError
from teamhub.core.security import current_user, login_required
from teamhub.core.validation import field_errors, form_data

from . import service
from .context import LAST_WORKSPACE_KEY, current_workspace, workspace_view
from .models import ASSIGNABLE_ROLES, Invitation

bp = Blueprint("workspaces", __name__, template_folder="templates")


def _describe_error(exc: APIError) -> str:
    fields = field_errors(exc)
    if not fields:
        return exc.message
    return "; ".join(f"{name}: {message}" for name, message in fields.items())


@bp.get("/")
def home():
    user = current_user()
    if user is None:
        return redirect(url_for("accounts.login"))
    last_id = session.get(LAST_WORKSPACE_KEY)
    if last_id is not None:
        workspace = service.get_workspace(last_id)
        if workspace is not None and service.is_member(user, workspace):
            return redirect(url_for("workspaces.overview", ws_id=workspace.id))
    workspaces = service.list_user_workspaces(user)
    if len(workspaces) == 1:
        return redirect(url_for("workspaces.overview", ws_id=workspaces[0].id))
    return redirect(url_for("workspaces.index"))


@bp.route("/workspaces", methods=["GET", "POST"])
@login_required
def index():
    user = current_user()
    errors: dict[str, str] = {}
    values = {"name": "", "timezone": user.timezone or ""}
    if request.method == "POST":
        values = form_data()
        try:
            workspace = service.create_workspace(user, name=values.get("name"), timezone=values.get("timezone") or None)
        except APIError as exc:
            errors = field_errors(exc) or {"form": exc.message}
        else:
            flash(i18n.t("workspaces.created", name=workspace.name), "success")
            return redirect(url_for("workspaces.overview", ws_id=workspace.id))
    workspaces = [(ws, service.role_of(user, ws)) for ws in service.list_user_workspaces(user)]
    return (
        render_template(
            "workspaces/index.html",
            workspaces=workspaces,
            values=values,
            errors=errors,
            timezones=timeutil.timezone_choices(),
        ),
        422 if errors else 200,
    )


@bp.get("/w/<int:ws_id>/")
@workspace_view
def overview(ws_id: int):
    workspace = current_workspace()
    user = current_user()
    members = []
    if permissions.can(user, "workspace.view_members", workspace):
        members = service.list_members(user, workspace)
    dashboard = None
    if modules.is_installed("tasks"):
        # Imported lazily: the tasks module is installed after workspaces.
        from teamhub.modules.tasks import dashboard as task_dashboard

        dashboard = task_dashboard.build(user, workspace)
    return render_template(
        "workspaces/overview.html",
        workspace=workspace,
        members=members,
        member_count=service.count_members(workspace.id),
        today=workspace.today(),
        dashboard=dashboard,
    )


# -- settings -------------------------------------------------------------------


@bp.route("/w/<int:ws_id>/settings", methods=["GET", "POST"])
@workspace_view
def settings(ws_id: int):
    workspace = current_workspace()
    user = current_user()
    if not permissions.can(user, "workspace.update", workspace):
        flash(i18n.t("errors.forbidden"), "error")
        return redirect(url_for("workspaces.overview", ws_id=ws_id))
    errors: dict[str, str] = {}
    if request.method == "POST":
        data = form_data()
        try:
            service.update_workspace(user, workspace, {"name": data.get("name")})
            service.update_settings(
                user,
                workspace,
                {
                    "timezone": data.get("timezone"),
                    "locale": data.get("locale"),
                    "working_days": request.form.getlist("working_days"),
                    "week_start": data.get("week_start"),
                },
            )
        except APIError as exc:
            errors = field_errors(exc) or {"form": exc.message}
        else:
            flash(i18n.t("settings.saved"), "success")
            return redirect(url_for("workspaces.settings", ws_id=ws_id))
    return (
        render_template(
            "workspaces/settings.html",
            workspace=workspace,
            settings=service.settings_of(workspace),
            errors=errors,
            timezones=timeutil.timezone_choices(),
            weekdays=timeutil.WEEKDAYS,
            locales=i18n.SUPPORTED_LOCALES,
        ),
        422 if errors else 200,
    )


@bp.post("/w/<int:ws_id>/settings/transfer")
@workspace_view
def transfer(ws_id: int):
    try:
        service.transfer_ownership(current_user(), current_workspace(), request.form.get("user_id"))
    except APIError as exc:
        flash(exc.message, "error")
    else:
        flash(i18n.t("members.ownership_transferred"), "success")
    return redirect(url_for("workspaces.members", ws_id=ws_id))


@bp.post("/w/<int:ws_id>/delete")
@workspace_view
def delete(ws_id: int):
    workspace = current_workspace()
    if request.form.get("confirm_name", "").strip() != workspace.name:
        flash(i18n.t("settings.delete_confirm_mismatch"), "error")
        return redirect(url_for("workspaces.settings", ws_id=ws_id))
    try:
        service.delete_workspace(current_user(), workspace)
    except APIError as exc:
        flash(exc.message, "error")
        return redirect(url_for("workspaces.settings", ws_id=ws_id))
    session.pop(LAST_WORKSPACE_KEY, None)
    flash(i18n.t("settings.deleted", name=workspace.name), "info")
    return redirect(url_for("workspaces.index"))


@bp.post("/w/<int:ws_id>/leave")
@workspace_view
def leave(ws_id: int):
    try:
        service.leave_workspace(current_user(), current_workspace())
    except APIError as exc:
        flash(exc.message, "error")
        return redirect(url_for("workspaces.overview", ws_id=ws_id))
    session.pop(LAST_WORKSPACE_KEY, None)
    flash(i18n.t("members.left", name=current_workspace().name), "info")
    return redirect(url_for("workspaces.index"))


# -- members & invitations ----------------------------------------------------------


@bp.get("/w/<int:ws_id>/settings/members")
@workspace_view
def members(ws_id: int):
    workspace = current_workspace()
    user = current_user()
    if not permissions.can(user, "workspace.view_members", workspace):
        flash(i18n.t("errors.forbidden"), "error")
        return redirect(url_for("workspaces.overview", ws_id=ws_id))
    can_manage = permissions.can(user, "workspace.manage_members", workspace)
    invitations = service.list_invitations(user, workspace) if can_manage else []
    new_invite = session.pop("new_invitation", None)
    return render_template(
        "workspaces/members.html",
        workspace=workspace,
        members=service.list_members(user, workspace),
        invitations=invitations,
        can_manage=can_manage,
        is_owner=service.role_of(user, workspace) == "owner",
        roles=ASSIGNABLE_ROLES,
        new_invite=new_invite,
    )


@bp.post("/w/<int:ws_id>/settings/invitations")
@workspace_view
def invite(ws_id: int):
    try:
        invitation, raw = service.invite_member(
            current_user(), current_workspace(), email=request.form.get("email"), role=request.form.get("role")
        )
    except APIError as exc:
        flash(_describe_error(exc), "error")
    else:
        session["new_invitation"] = {"email": invitation.email, "url": service.accept_url(raw)}
        flash(i18n.t("members.invited", email=invitation.email), "success")
    return redirect(url_for("workspaces.members", ws_id=ws_id))


@bp.post("/w/<int:ws_id>/settings/invitations/<int:invitation_id>/revoke")
@workspace_view
def revoke_invitation(ws_id: int, invitation_id: int):
    try:
        invitation = service.revoke_invitation(current_user(), current_workspace(), invitation_id)
    except APIError as exc:
        flash(exc.message, "error")
    else:
        flash(i18n.t("members.invitation_revoked", email=invitation.email), "info")
    return redirect(url_for("workspaces.members", ws_id=ws_id))


@bp.post("/w/<int:ws_id>/settings/members/<int:user_id>/role")
@workspace_view
def change_role(ws_id: int, user_id: int):
    try:
        membership = service.change_member_role(current_user(), current_workspace(), user_id, request.form.get("role"))
    except APIError as exc:
        flash(exc.message, "error")
    else:
        role_label = i18n.t(f"roles.{membership.role}")
        flash(i18n.t("members.role_changed", name=membership.user.name, role=role_label), "success")
    return redirect(url_for("workspaces.members", ws_id=ws_id))


@bp.post("/w/<int:ws_id>/settings/members/<int:user_id>/remove")
@workspace_view
def remove_member(ws_id: int, user_id: int):
    try:
        service.remove_member(current_user(), current_workspace(), user_id)
    except APIError as exc:
        flash(exc.message, "error")
    else:
        flash(i18n.t("members.removed"), "info")
    return redirect(url_for("workspaces.members", ws_id=ws_id))


# -- accepting invitations ------------------------------------------------------------


@bp.get("/invitations/<token>")
def invitation(token: str):
    try:
        invite = service.get_invitation_by_token(token)
    except APIError:
        return render_template("workspaces/invitation.html", invitation=None, token=token), 404
    user = current_user()
    return render_template(
        "workspaces/invitation.html",
        invitation=invite,
        token=token,
        status=invite.status,
        email_matches=user is not None and user.email.lower() == invite.email,
        already_member=user is not None and service.is_member(user, invite.workspace),
        pending=invite.status == Invitation.PENDING,
    )


@bp.post("/invitations/<token>/accept")
@login_required
def accept_invitation(token: str):
    try:
        membership = service.accept_invitation(current_user(), token)
    except APIError as exc:
        flash(exc.message, "error")
        return redirect(url_for("workspaces.invitation", token=token))
    flash(i18n.t("members.joined", name=membership.workspace.name), "success")
    return redirect(url_for("workspaces.overview", ws_id=membership.workspace_id))
