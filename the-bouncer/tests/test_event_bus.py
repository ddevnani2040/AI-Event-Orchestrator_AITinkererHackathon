"""Tests for the EventBus: publish, subscribe, query, filtering."""

from datetime import datetime

import pytest

from src.core.event_bus import Event, EventBus, EventType


def _make_event(
    event_type: EventType = EventType.TICK_STARTED,
    tick: int = 1,
    source: str = "test",
    data: dict | None = None,
) -> Event:
    """Helper to create a test event."""
    return Event(
        type=event_type,
        tick=tick,
        timestamp=datetime.utcnow(),
        source=source,
        data=data or {},
    )


class TestEventBusPublish:
    """Tests for publishing events."""

    def test_publish_appends_event(self):
        bus = EventBus()
        event = _make_event()
        bus.publish(event)
        assert bus.event_count == 1
        assert bus.all_events[0] is event

    def test_publish_multiple_events(self):
        bus = EventBus()
        for i in range(10):
            bus.publish(_make_event(tick=i))
        assert bus.event_count == 10

    def test_publish_preserves_order(self):
        bus = EventBus()
        events = [_make_event(tick=i) for i in range(5)]
        for e in events:
            bus.publish(e)
        assert [e.tick for e in bus.all_events] == [0, 1, 2, 3, 4]

    def test_events_are_append_only(self):
        bus = EventBus()
        bus.publish(_make_event(tick=1))
        bus.publish(_make_event(tick=2))
        # Cannot modify events in place
        all_events = bus.all_events
        assert len(all_events) == 2
        # Returned list is a copy
        all_events.clear()
        assert bus.event_count == 2


class TestEventBusSubscribe:
    """Tests for type-specific subscriptions."""

    def test_subscribe_receives_matching_events(self):
        bus = EventBus()
        received = []
        bus.subscribe(EventType.ATTENDEE_ADMITTED, lambda e: received.append(e))

        bus.publish(_make_event(EventType.ATTENDEE_ADMITTED))
        bus.publish(_make_event(EventType.ATTENDEE_REJECTED))
        bus.publish(_make_event(EventType.ATTENDEE_ADMITTED))

        assert len(received) == 2
        assert all(e.type == EventType.ATTENDEE_ADMITTED for e in received)

    def test_subscribe_does_not_receive_other_types(self):
        bus = EventBus()
        received = []
        bus.subscribe(EventType.TOPIC_CHANGED, lambda e: received.append(e))

        bus.publish(_make_event(EventType.ATTENDEE_ADMITTED))
        bus.publish(_make_event(EventType.AGENT_EXITED))

        assert len(received) == 0

    def test_multiple_subscribers_same_type(self):
        bus = EventBus()
        received_a = []
        received_b = []
        bus.subscribe(EventType.TICK_STARTED, lambda e: received_a.append(e))
        bus.subscribe(EventType.TICK_STARTED, lambda e: received_b.append(e))

        bus.publish(_make_event(EventType.TICK_STARTED))

        assert len(received_a) == 1
        assert len(received_b) == 1

    def test_subscriber_exception_does_not_prevent_others(self):
        bus = EventBus()
        received = []

        def failing_callback(e):
            raise RuntimeError("I fail")

        bus.subscribe(EventType.TICK_STARTED, failing_callback)
        bus.subscribe(EventType.TICK_STARTED, lambda e: received.append(e))

        # Should not raise, and second subscriber should still get called
        bus.publish(_make_event(EventType.TICK_STARTED))
        assert len(received) == 1


class TestEventBusSubscribeAll:
    """Tests for global (all-event) subscriptions."""

    def test_subscribe_all_receives_everything(self):
        bus = EventBus()
        received = []
        bus.subscribe_all(lambda e: received.append(e))

        bus.publish(_make_event(EventType.TICK_STARTED))
        bus.publish(_make_event(EventType.ATTENDEE_ADMITTED))
        bus.publish(_make_event(EventType.AGENT_EXITED))

        assert len(received) == 3

    def test_both_specific_and_global_subscribers_fire(self):
        bus = EventBus()
        specific = []
        global_all = []
        bus.subscribe(EventType.TICK_STARTED, lambda e: specific.append(e))
        bus.subscribe_all(lambda e: global_all.append(e))

        bus.publish(_make_event(EventType.TICK_STARTED))

        assert len(specific) == 1
        assert len(global_all) == 1

    def test_global_subscriber_exception_does_not_block(self):
        bus = EventBus()
        received = []

        def failing_global(e):
            raise ValueError("boom")

        bus.subscribe_all(failing_global)
        bus.subscribe_all(lambda e: received.append(e))

        bus.publish(_make_event(EventType.TICK_STARTED))
        assert len(received) == 1


class TestEventBusQuery:
    """Tests for event querying with filters."""

    def test_get_events_no_filter(self):
        bus = EventBus()
        for i in range(5):
            bus.publish(_make_event(tick=i))
        assert len(bus.get_events()) == 5

    def test_get_events_since_tick(self):
        bus = EventBus()
        for i in range(10):
            bus.publish(_make_event(tick=i))
        result = bus.get_events(since_tick=7)
        assert len(result) == 3
        assert [e.tick for e in result] == [7, 8, 9]

    def test_get_events_by_type(self):
        bus = EventBus()
        bus.publish(_make_event(EventType.TICK_STARTED, tick=1))
        bus.publish(_make_event(EventType.ATTENDEE_ADMITTED, tick=1))
        bus.publish(_make_event(EventType.TICK_STARTED, tick=2))
        bus.publish(_make_event(EventType.AGENT_EXITED, tick=2))

        result = bus.get_events(event_type=EventType.TICK_STARTED)
        assert len(result) == 2
        assert all(e.type == EventType.TICK_STARTED for e in result)

    def test_get_events_combined_filters(self):
        bus = EventBus()
        bus.publish(_make_event(EventType.TICK_STARTED, tick=1))
        bus.publish(_make_event(EventType.TICK_STARTED, tick=5))
        bus.publish(_make_event(EventType.ATTENDEE_ADMITTED, tick=5))
        bus.publish(_make_event(EventType.TICK_STARTED, tick=10))

        result = bus.get_events(since_tick=5, event_type=EventType.TICK_STARTED)
        assert len(result) == 2
        assert all(e.type == EventType.TICK_STARTED and e.tick >= 5 for e in result)

    def test_get_recent(self):
        bus = EventBus()
        for i in range(50):
            bus.publish(_make_event(tick=i))

        recent = bus.get_recent(10)
        assert len(recent) == 10
        assert recent[0].tick == 40
        assert recent[-1].tick == 49

    def test_get_recent_fewer_than_n(self):
        bus = EventBus()
        bus.publish(_make_event(tick=1))
        bus.publish(_make_event(tick=2))

        recent = bus.get_recent(20)
        assert len(recent) == 2


class TestEventBusClear:
    """Tests for the clear method."""

    def test_clear_removes_everything(self):
        bus = EventBus()
        bus.subscribe(EventType.TICK_STARTED, lambda e: None)
        bus.subscribe_all(lambda e: None)
        bus.publish(_make_event())

        bus.clear()

        assert bus.event_count == 0
        # After clear, new events should not trigger old subscribers
        bus.publish(_make_event())
        assert bus.event_count == 1


class TestEventTypes:
    """Verify all expected event types exist."""

    def test_all_event_types_defined(self):
        expected = [
            "AGENT_APPROACHED",
            "AGENT_JOINED_GROUP",
            "CONVERSATION_STARTED",
            "CONVERSATION_MESSAGE",
            "CONVERSATION_ENDED",
            "INTRODUCTION_MADE",
            "AGENT_EXITED",
            "AGENT_IDLE",
            "ATTENDEE_ADMITTED",
            "ATTENDEE_REJECTED",
            "TOPIC_CHANGED",
            "SPOTLIGHT_ACTIVATED",
            "VIBE_SHIFT_DETECTED",
            "ANOMALY_DETECTED",
            "METRICS_UPDATED",
            "ANALYSIS_UPDATED",
            "TICK_STARTED",
            "TICK_ENDED",
        ]
        for name in expected:
            assert hasattr(EventType, name), f"Missing EventType.{name}"

    def test_event_type_values_are_strings(self):
        for et in EventType:
            assert isinstance(et.value, str)


class TestEventDataclass:
    """Tests for the Event dataclass."""

    def test_event_has_auto_id(self):
        e = _make_event()
        assert e.id is not None
        assert len(e.id) > 0

    def test_events_have_unique_ids(self):
        ids = {_make_event().id for _ in range(100)}
        assert len(ids) == 100

    def test_event_stores_data(self):
        e = _make_event(data={"key": "value", "count": 42})
        assert e.data["key"] == "value"
        assert e.data["count"] == 42
