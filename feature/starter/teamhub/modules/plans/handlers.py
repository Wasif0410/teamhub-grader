"""Event subscribers for the plans module."""

from teamhub.core import events
from teamhub.core.events import Event
from teamhub.modules.workspaces import service as workspaces

from . import service


def start_trial_for_new_workspace(event: Event) -> None:
    workspace = workspaces.get_workspace(event.workspace_id)
    if workspace is not None:
        service.start_trial(workspace, actor_id=event.actor_id)


def subscribe_handlers() -> None:
    events.subscribe("workspace.created", start_trial_for_new_workspace)
