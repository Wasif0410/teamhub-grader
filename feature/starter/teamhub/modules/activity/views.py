"""Project activity page."""

from flask import Blueprint, abort, render_template

from teamhub.core.security import current_user
from teamhub.modules.projects import service as projects
from teamhub.modules.workspaces.context import current_workspace, workspace_view

from . import service

bp = Blueprint("activity", __name__, template_folder="templates")


@bp.get("/w/<int:ws_id>/projects/<int:project_id>/activity")
@workspace_view
def project_feed(ws_id: int, project_id: int):
    project = projects.get_project(project_id)
    if project is None or project.workspace_id != ws_id or not projects.can_view_project(current_user(), project):
        abort(404)
    return render_template(
        "activity/feed.html",
        workspace=current_workspace(),
        project=project,
        entries=service.recent(current_user(), project),
    )
