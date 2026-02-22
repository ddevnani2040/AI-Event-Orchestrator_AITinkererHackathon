"""Typed append-only event bus with publish/subscribe/query.

The backbone of the system. All agent actions, system events, and inter-component
communication flow through typed events on this bus. Events are never modified or
deleted. No agent reads another agent's internal state -- they observe via bus events.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Optional
from uuid import uuid4

logger = logging.getLogger(__name__)


class EventType(Enum):
    """All event types in the system.

    Organized by source: agent actions, bouncer decisions, DJ actions,
    monitor observations, orchestrator analysis, and system lifecycle.
    """

    # Agent actions
    AGENT_APPROACHED = "agent_approached"
    AGENT_JOINED_GROUP = "agent_joined_group"
    CONVERSATION_STARTED = "conversation_started"
    CONVERSATION_MESSAGE = "conversation_message"
    CONVERSATION_ENDED = "conversation_ended"
    INTRODUCTION_MADE = "introduction_made"
    AGENT_EXITED = "agent_exited"
    AGENT_IDLE = "agent_idle"

    # Bouncer
    ATTENDEE_ADMITTED = "attendee_admitted"
    ATTENDEE_REJECTED = "attendee_rejected"

    # DJ
    TOPIC_CHANGED = "topic_changed"
    SPOTLIGHT_ACTIVATED = "spotlight_activated"

    # Monitor
    VIBE_SHIFT_DETECTED = "vibe_shift_detected"
    ANOMALY_DETECTED = "anomaly_detected"
    METRICS_UPDATED = "metrics_updated"

    # Orchestrator
    ANALYSIS_UPDATED = "analysis_updated"

    # System
    TICK_STARTED = "tick_started"
    TICK_ENDED = "tick_ended"


@dataclass
class Event:
    """An immutable event on the bus.

    Attributes:
        type: The event type enum value.
        tick: The simulation tick when this event occurred.
        timestamp: Wall-clock time when the event was created.
        source: Identifier of the emitter (agent_id or system component name).
        data: Arbitrary payload dict specific to the event type.
        id: Unique identifier for this event instance.
    """

    type: EventType
    tick: int
    timestamp: datetime
    source: str
    data: dict[str, Any]
    id: str = field(default_factory=lambda: str(uuid4()))


# Type alias for subscriber callbacks
EventCallback = Callable[[Event], None]


class EventBus:
    """Append-only event bus with typed subscriptions.

    Design rules:
    - Append-only: events are never modified or deleted.
    - Synchronous publish: simple callback model within publish().
    - Queryable: consumers can query recent events by type and tick range.
    - No agent reads another agent's internal state directly.
    """

    def __init__(self) -> None:
        self._events: list[Event] = []
        self._subscribers: dict[EventType, list[EventCallback]] = {}
        self._global_subscribers: list[EventCallback] = []

    def publish(self, event: Event) -> None:
        """Append event to the log and notify all relevant subscribers.

        Type-specific subscribers are notified first, then global subscribers
        (Monitor, Dashboard, etc.). Exceptions in callbacks are logged but do
        not prevent other subscribers from being notified.
        """
        self._events.append(event)
        logger.debug(
            "Event published: type=%s tick=%d source=%s id=%s",
            event.type.value,
            event.tick,
            event.source,
            event.id,
        )

        # Notify type-specific subscribers
        for callback in self._subscribers.get(event.type, []):
            try:
                callback(event)
            except Exception:
                logger.exception(
                    "Error in subscriber callback for event type %s",
                    event.type.value,
                )

        # Notify global subscribers (Monitor, Dashboard)
        for callback in self._global_subscribers:
            try:
                callback(event)
            except Exception:
                logger.exception(
                    "Error in global subscriber callback for event type %s",
                    event.type.value,
                )

    def subscribe(self, event_type: EventType, callback: EventCallback) -> None:
        """Subscribe to a specific event type.

        The callback will be invoked synchronously whenever an event of the
        given type is published.
        """
        if event_type not in self._subscribers:
            self._subscribers[event_type] = []
        self._subscribers[event_type].append(callback)

    def subscribe_all(self, callback: EventCallback) -> None:
        """Subscribe to ALL events.

        Used by Monitor (needs full observability) and Dashboard (renders
        everything). The callback is invoked for every published event.
        """
        self._global_subscribers.append(callback)

    def get_events(
        self,
        since_tick: Optional[int] = None,
        event_type: Optional[EventType] = None,
    ) -> list[Event]:
        """Query events with optional filters.

        Args:
            since_tick: If provided, only return events from this tick onward
                (inclusive).
            event_type: If provided, only return events of this type.

        Returns:
            Filtered list of events in chronological order.
        """
        result = self._events

        if since_tick is not None:
            result = [e for e in result if e.tick >= since_tick]

        if event_type is not None:
            result = [e for e in result if e.type == event_type]

        return result

    def get_recent(self, n: int = 20) -> list[Event]:
        """Get the last N events in chronological order."""
        return self._events[-n:] if len(self._events) >= n else list(self._events)

    @property
    def event_count(self) -> int:
        """Total number of events ever published."""
        return len(self._events)

    @property
    def all_events(self) -> list[Event]:
        """Read-only access to the full event log."""
        return list(self._events)

    def clear(self) -> None:
        """Clear all events and subscribers. Used primarily in tests."""
        self._events.clear()
        self._subscribers.clear()
        self._global_subscribers.clear()
