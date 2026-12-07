import pytest

from teamhub.core import clock, events
from teamhub.core.events import Event, EventBus


def make_event(name: str = "task.created", **kwargs) -> Event:
    defaults = {"workspace_id": 1, "actor_id": 2, "entity_type": "task", "entity_id": 3}
    return Event(name=name, **{**defaults, **kwargs})


@pytest.mark.parametrize(
    ("pattern", "name", "expected"),
    [
        ("task.created", "task.created", True),
        ("task.*", "task.completed", True),
        ("task.*", "tasks.created", False),
        ("task.*", "comment.created", False),
        ("*", "anything.at_all", True),
        ("task.created", "task.created_twice", False),
    ],
)
def test_pattern_matching(pattern, name, expected):
    assert events.matches(pattern, name) is expected


def test_bus_calls_handlers_in_subscription_order():
    bus = EventBus()
    calls = []
    bus.subscribe("task.*", lambda e: calls.append(("wildcard", e.name)))
    bus.subscribe("task.created", lambda e: calls.append(("exact", e.name)))
    bus.emit(make_event())
    bus.emit(make_event("comment.created"))
    assert calls == [("wildcard", "task.created"), ("exact", "task.created")]


def test_subscribing_twice_is_idempotent():
    bus = EventBus()
    calls = []

    def handler(event):
        calls.append(event)

    bus.subscribe("task.created", handler)
    bus.subscribe("task.created", handler)
    bus.emit(make_event())
    assert len(calls) == 1
    bus.unsubscribe("task.created", handler)
    bus.unsubscribe("task.created", handler)
    bus.emit(make_event())
    assert len(calls) == 1


def test_handler_errors_propagate():
    bus = EventBus()

    def broken(event):
        raise RuntimeError("boom")

    bus.subscribe("*", broken)
    with pytest.raises(RuntimeError):
        bus.emit(make_event())


def test_event_defaults_to_clock_time(frozen_clock):
    event = make_event()
    assert event.occurred_at == clock.now()
    assert event.namespace == "task"
    assert event.data == {}


def test_publish_and_capture_use_the_app_bus(ctx):
    with events.capture("member.*") as captured:
        published = events.publish(
            "member.invited",
            workspace_id=9,
            actor_id=1,
            entity_type="invitation",
            entity_id=4,
            data={"email": "a@example.com", "role": "member"},
        )
        events.publish("workspace.updated", workspace_id=9, actor_id=1, entity_type="workspace", entity_id=9)
    assert captured == [published]
    assert published.data["role"] == "member"
    # The capturing handler is removed afterwards.
    assert all(handler != captured.append for _, handler in events.get_bus().subscriptions)


def test_each_app_has_its_own_bus(app):
    from teamhub import create_app

    other = create_app({"TESTING": True})
    assert events.get_bus(app) is not events.get_bus(other)
