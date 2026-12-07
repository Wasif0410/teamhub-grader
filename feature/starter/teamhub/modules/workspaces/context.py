"""Helpers for HTML views that live inside a workspace (``/w/<ws_id>/...``)."""

from collections.abc import Callable
from functools import wraps
from typing import Any

from flask import abort, g, session

from teamhub.core import i18n
from teamhub.core.security import current_user, login_required

from . import service
from .models import Membership, Workspace

LAST_WORKSPACE_KEY = "workspace_id"


def workspace_view(view: Callable) -> Callable:
    """Load ``g.workspace`` and ``g.membership`` from the ``ws_id`` URL argument.

    Anonymous users are sent to the login page; non-members get a 404. The
    workspace is remembered as the user's last visited one and its locale is
    applied unless the user picked their own.
    """

    @wraps(view)
    @login_required
    def wrapper(*args: Any, ws_id: int, **kwargs: Any) -> Any:
        user = current_user()
        workspace = service.get_workspace(ws_id)
        membership = service.get_membership(user.id, ws_id) if workspace is not None else None
        if membership is None:
            abort(404)
        g.workspace = workspace
        g.membership = membership
        session[LAST_WORKSPACE_KEY] = workspace.id
        i18n.set_locale(i18n.resolve_locale(user.locale, workspace.locale))
        return view(*args, ws_id=ws_id, **kwargs)

    return wrapper


def current_workspace() -> Workspace:
    return g.workspace


def current_membership() -> Membership:
    return g.membership
