"""HTML pages: project board, task detail and the forms posted from them."""

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from teamhub.core import i18n, modules, permissions
from teamhub.core.errors import APIError
from teamhub.core.security import current_user
from teamhub.core.validation import field_errors
from teamhub.modules.projects import service as projects
from teamhub.modules.workspaces.context import current_workspace, workspace_view

from . import labels, service
from .models import PRIORITIES, STATUSES, Task

bp = Blueprint("tasks", __name__, template_folder="templates")

TASK_FORM_FIELDS = ("title", "description", "status", "priority", "assignee_id", "due_date", "start_date", "estimate")


def _describe_error(exc: APIError) -> str:
    fields = field_errors(exc)
    return "; ".join(f"{name}: {message}" for name, message in fields.items()) or exc.message


def _task(ws_id: int, task_id: int) -> Task:
    task = service.get_task(task_id)
    if task is None or task.workspace_id != ws_id or not projects.can_view_project(current_user(), task.project):
        abort(404)
    return task


def _detail(task: Task):
    return redirect(url_for("tasks.detail", ws_id=task.workspace_id, task_id=task.id))


@bp.get("/w/<int:ws_id>/projects/<int:project_id>/board")
@workspace_view
def board(ws_id: int, project_id: int):
    user = current_user()
    project = projects.get_project(project_id)
    if project is None or project.workspace_id != ws_id or not projects.can_view_project(user, project):
        abort(404)
    mine = request.args.get("mine") == "1"
    return render_template(
        "tasks/board.html",
        workspace=current_workspace(),
        project=project,
        columns=service.board_columns(user, project, {"assignee": "me"} if mine else None),
        statuses=STATUSES,
        mine=mine,
        today=current_workspace().today(),
        can_create=permissions.can(user, "task.create", project),
    )


@bp.post("/w/<int:ws_id>/projects/<int:project_id>/tasks")
@workspace_view
def create(ws_id: int, project_id: int):
    project = projects.get_project(project_id)
    if project is None or project.workspace_id != ws_id:
        abort(404)
    try:
        task = service.create_task(current_user(), project, {"title": request.form.get("title", "")})
    except APIError as exc:
        flash(_describe_error(exc), "error")
    else:
        flash(i18n.t("tasks.created", task=task.key), "success")
    return redirect(url_for("tasks.board", ws_id=ws_id, project_id=project_id))


@bp.get("/w/<int:ws_id>/tasks/<int:task_id>")
@workspace_view
def detail(ws_id: int, task_id: int):
    user = current_user()
    workspace = current_workspace()
    task = _task(ws_id, task_id)
    comments = None
    if modules.is_installed("comments"):
        # Imported lazily: the comments module is installed after tasks.
        from teamhub.modules.comments import service as comment_service

        comments = comment_service.list_comments(user, task)
    return render_template(
        "tasks/detail.html",
        workspace=workspace,
        project=task.project,
        task=task,
        comments=comments,
        labels=labels.list_labels(user, workspace),
        status_options=[(status, i18n.t(f"statuses.{status}")) for status in STATUSES],
        priority_options=[(priority, i18n.t(f"priorities.{priority}")) for priority in PRIORITIES],
        assignee_options=[(person.id, person.name) for person in projects.users_who_can_view(task.project)],
        today=workspace.today(),
        due_soon=service.is_due_soon(task, workspace),
        can_edit=permissions.can(user, "task.edit", task),
        can_delete=permissions.can(user, "task.delete", task),
    )


@bp.post("/w/<int:ws_id>/tasks/<int:task_id>")
@workspace_view
def update(ws_id: int, task_id: int):
    task = _task(ws_id, task_id)
    data = {name: request.form[name] for name in TASK_FORM_FIELDS if name in request.form}
    data["label_ids"] = [int(value) for value in request.form.getlist("label_ids") if value.isdigit()]
    try:
        service.update_task(current_user(), task, data)
    except APIError as exc:
        flash(_describe_error(exc), "error")
    else:
        flash(i18n.t("tasks.saved"), "success")
    return _detail(task)


@bp.post("/w/<int:ws_id>/tasks/<int:task_id>/complete")
@workspace_view
def toggle_done(ws_id: int, task_id: int):
    task = _task(ws_id, task_id)
    try:
        if task.is_done:
            service.reopen_task(current_user(), task)
        else:
            service.complete_task(current_user(), task)
    except APIError as exc:
        flash(exc.message, "error")
    return _detail(task)


@bp.post("/w/<int:ws_id>/tasks/<int:task_id>/delete")
@workspace_view
def delete(ws_id: int, task_id: int):
    task = _task(ws_id, task_id)
    project_id, key = task.project_id, task.key
    try:
        service.delete_task(current_user(), task)
    except APIError as exc:
        flash(exc.message, "error")
        return _detail(task)
    flash(i18n.t("tasks.deleted", task=key), "info")
    return redirect(url_for("tasks.board", ws_id=ws_id, project_id=project_id))
