"""In-process domain event bus.

Services publish events after they have flushed their changes; subscribers run
synchronously, in the same database transaction, in subscription order. A
failing subscriber therefore fails the whole operation, which keeps derived
data (activity, audit, search index...) consistent with the source of truth.

Subscriptions are stored per application. Modules subscribe from their
``register(app)`` hook, which runs inside an application context::

    events.subscribe("task.completed", on_task_completed)
    events.subscribe("task.*", index_task)

Routes never publish events; that is the job of the service layer.
"""

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from flask import Flask, current_app

from teamhub.core import clock

log = logging.getLogger(__name__)

EXTENSION_KEY = "teamhub.events"


@dataclass(frozen=True)
class Event:
    name: str
    workspace_id: int
    actor_id: int | None
    entity_type: str
    entity_id: int
    data: dict[str, Any] = field(default_factory=dict)
    occurred_at: datetime = field(default_factory=clock.now)

    @property
    def namespace(self) -> str:
        return self.name.split(".", 1)[0]


Handler = Callable[[Event], None]


def matches(pattern: str, name: str) -> bool:
    """Whether an event ``name`` matches a subscription ``pattern``.

    Patterns are an exact name, ``"<namespace>.*"`` or ``"*"``.
    """
    if pattern == "*" or pattern == name:
        return True
    if pattern.endswith(".*"):
        return name.startswith(pattern[:-1])
    return False


class EventBus:
    def __init__(self) -> None:
        self._subscriptions: list[tuple[str, Handler]] = []

    def subscribe(self, pattern: str, handler: Handler) -> None:
        if (pattern, handler) not in self._subscriptions:
            self._subscriptions.append((pattern, handler))

    def unsubscribe(self, pattern: str, handler: Handler) -> None:
        try:
            self._subscriptions.remove((pattern, handler))
        except ValueError:
            pass

    def handlers_for(self, name: str) -> list[Handler]:
        return [handler for pattern, handler in self._subscriptions if matches(pattern, name)]

    def emit(self, event: Event) -> None:
        for handler in self.handlers_for(event.name):
            try:
                handler(event)
            except Exception:
                log.exception("event handler %r failed for %s", handler, event.name)
                raise

    @property
    def subscriptions(self) -> list[tuple[str, Handler]]:
        return list(self._subscriptions)


def init_app(app: Flask) -> None:
    app.extensions.setdefault(EXTENSION_KEY, EventBus())


def get_bus(app: Flask | None = None) -> EventBus:
    app = app or current_app._get_current_object()
    return app.extensions[EXTENSION_KEY]


def subscribe(pattern: str, handler: Handler) -> None:
    get_bus().subscribe(pattern, handler)


def unsubscribe(pattern: str, handler: Handler) -> None:
    get_bus().unsubscribe(pattern, handler)


def emit(event: Event) -> None:
    get_bus().emit(event)


def publish(
    name: str,
    *,
    workspace_id: int,
    actor_id: int | None,
    entity_type: str,
    entity_id: int,
    data: dict[str, Any] | None = None,
) -> Event:
    """Build an event stamped with the current time and emit it."""
    event = Event(
        name=name,
        workspace_id=workspace_id,
        actor_id=actor_id,
        entity_type=entity_type,
        entity_id=entity_id,
        data=dict(data or {}),
        occurred_at=clock.now(),
    )
    emit(event)
    return event


@contextmanager
def capture(pattern: str = "*") -> Iterator[list[Event]]:
    """Collect events matching ``pattern`` emitted inside the block."""
    captured: list[Event] = []
    handler: Handler = captured.append
    bus = get_bus()
    bus.subscribe(pattern, handler)
    try:
        yield captured
    finally:
        bus.unsubscribe(pattern, handler)
