"""HTML pages: the project list with its creation form."""

from flask import Blueprint, flash, redirect, render_template, request, url_for

from teamhub.core import i18n, modules, permissions
from teamhub.core.errors import APIError
from teamhub.core.security import current_user
from teamhub.core.validation import field_errors, form_data
from teamhub.modules.workspaces.context import current_workspace, workspace_view

from . import service

bp = Blueprint("projects", __name__, template_folder="templates")


@bp.route("/w/<int:ws_id>/projects", methods=["GET", "POST"])
@workspace_view
def index(ws_id: int):
    user = current_user()
    workspace = current_workspace()
    errors: dict[str, str] = {}
    values: dict = {}
    if request.method == "POST":
        values = form_data()
        data = {
            "name": values.get("name", ""),
            "key": values.get("key") or service.suggest_key(values.get("name", "")),
            "description": values.get("description", ""),
            "private": "private" in values,
        }
        try:
            project = service.create_project(user, workspace, data)
        except APIError as exc:
            errors = field_errors(exc) or {"form": exc.message}
        else:
            flash(i18n.t("projects.created", name=project.name), "success")
            return redirect(url_for("tasks.board", ws_id=ws_id, project_id=project.id))

    show_archived = request.args.get("archived") == "1"
    items = service.list_projects(user, workspace, archived=show_archived)
    counts: dict[int, int] = {}
    if modules.is_installed("tasks"):
        # Imported lazily: the tasks module is installed after projects.
        from teamhub.modules.tasks import service as tasks

        counts = tasks.open_task_counts(p.id for p in items)
    return (
        render_template(
            "projects/index.html",
            workspace=workspace,
            projects=items,
            open_counts=counts,
            show_archived=show_archived,
            values=values,
            errors=errors,
            can_create=permissions.can(user, "project.create", workspace),
        ),
        422 if errors else 200,
    )
