"""Event subscribers for the tasks module."""

from teamhub.core import events
from teamhub.core.events import Event

from . import service


def drop_watchers(event: Event) -> None:
    """People who leave a workspace stop watching its tasks."""
    service.drop_watchers(event.workspace_id, event.data["user_id"])


def subscribe_handlers() -> None:
    events.subscribe("member.removed", drop_watchers)
