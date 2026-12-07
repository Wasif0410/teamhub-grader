"""Event subscribers for the projects module."""

from teamhub.core import events
from teamhub.core.events import Event

from . import service


def drop_project_memberships(event: Event) -> None:
    """People who leave a workspace also leave its projects."""
    service.drop_memberships(event.workspace_id, event.data["user_id"])


def subscribe_handlers() -> None:
    events.subscribe("member.removed", drop_project_memberships)
