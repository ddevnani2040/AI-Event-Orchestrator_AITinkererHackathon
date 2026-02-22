"""EventMemory: save and load full simulation state to/from JSON.

Provides snapshot persistence for pause/resume and full event log export
for post-event analysis. All state is serialized to plain JSON so it can
be inspected manually or loaded by analysis tools.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any

from src.core.event_bus import Event, EventBus, EventType

logger = logging.getLogger(__name__)


class EventState:
    """Complete simulation state at a point in time.

    Holds all the data needed to resume a paused simulation or to analyze
    a completed event.

    Attributes:
        tick: The current tick number.
        timestamp: Wall-clock time when the snapshot was taken.
        agent_states: Dict of agent_id -> serialized agent state.
        satisfaction_scores: Dict of agent_id -> current smoothed satisfaction.
        queue_state: Serialized QueueManager state.
        vibe_state: Current vibe state string.
        weight_profile: Current weight profile dict.
        event_config: The event config dict.
        overall_satisfaction: Current overall satisfaction score.
        metadata: Additional metadata (e.g., total events count, run info).
    """

    def __init__(
        self,
        tick: int = 0,
        timestamp: str | None = None,
        agent_states: dict[str, Any] | None = None,
        satisfaction_scores: dict[str, float] | None = None,
        queue_state: dict[str, Any] | None = None,
        vibe_state: str = "energetic",
        weight_profile: dict[str, float] | None = None,
        event_config: dict[str, Any] | None = None,
        overall_satisfaction: float = 0.0,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self.tick = tick
        self.timestamp = timestamp or datetime.utcnow().isoformat()
        self.agent_states = agent_states or {}
        self.satisfaction_scores = satisfaction_scores or {}
        self.queue_state = queue_state or {}
        self.vibe_state = vibe_state
        self.weight_profile = weight_profile or {}
        self.event_config = event_config or {}
        self.overall_satisfaction = overall_satisfaction
        self.metadata = metadata or {}

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a plain dict."""
        return {
            "tick": self.tick,
            "timestamp": self.timestamp,
            "agent_states": self.agent_states,
            "satisfaction_scores": self.satisfaction_scores,
            "queue_state": self.queue_state,
            "vibe_state": self.vibe_state,
            "weight_profile": self.weight_profile,
            "event_config": self.event_config,
            "overall_satisfaction": self.overall_satisfaction,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "EventState":
        """Deserialize from a plain dict."""
        return cls(
            tick=data.get("tick", 0),
            timestamp=data.get("timestamp"),
            agent_states=data.get("agent_states", {}),
            satisfaction_scores=data.get("satisfaction_scores", {}),
            queue_state=data.get("queue_state", {}),
            vibe_state=data.get("vibe_state", "energetic"),
            weight_profile=data.get("weight_profile", {}),
            event_config=data.get("event_config", {}),
            overall_satisfaction=data.get("overall_satisfaction", 0.0),
            metadata=data.get("metadata", {}),
        )


def _serialize_event(event: Event) -> dict[str, Any]:
    """Convert an Event to a JSON-serializable dict."""
    return {
        "id": event.id,
        "type": event.type.value,
        "tick": event.tick,
        "timestamp": event.timestamp.isoformat(),
        "source": event.source,
        "data": event.data,
    }


def _deserialize_event(data: dict[str, Any]) -> Event:
    """Reconstruct an Event from a serialized dict."""
    return Event(
        id=data["id"],
        type=EventType(data["type"]),
        tick=data["tick"],
        timestamp=datetime.fromisoformat(data["timestamp"]),
        source=data["source"],
        data=data.get("data", {}),
    )


class EventMemory:
    """Saves and loads full event state to/from JSON.

    Provides two persistence modes:
    1. State snapshots: Complete simulation state for pause/resume.
    2. Event log export: Full chronological event log for analysis.
    """

    def save_snapshot(self, path: str, state: EventState) -> None:
        """Save a complete state snapshot to JSON.

        The snapshot contains all agent states, scores, queue state, vibe,
        weights, and config. Used for pause/resume.

        Args:
            path: File path to write the JSON snapshot.
            state: The complete EventState to persist.
        """
        file_path = Path(path)
        file_path.parent.mkdir(parents=True, exist_ok=True)

        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(state.to_dict(), f, indent=2, default=str)

        logger.info(
            "State snapshot saved: tick=%d, agents=%d, path=%s",
            state.tick,
            len(state.agent_states),
            path,
        )

    def load_snapshot(self, path: str) -> EventState:
        """Load a state snapshot from JSON.

        Used to restore a paused simulation.

        Args:
            path: File path to the JSON snapshot.

        Returns:
            The restored EventState.

        Raises:
            FileNotFoundError: If the snapshot file doesn't exist.
            json.JSONDecodeError: If the file contains invalid JSON.
        """
        file_path = Path(path)

        with open(file_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        state = EventState.from_dict(data)
        logger.info(
            "State snapshot loaded: tick=%d, agents=%d, path=%s",
            state.tick,
            len(state.agent_states),
            path,
        )
        return state

    def save_event_log(self, path: str, bus: EventBus) -> None:
        """Export the full event log to JSON for analysis.

        Writes all events from the bus in chronological order. Each event
        is serialized with its type, tick, timestamp, source, and data.

        Args:
            path: File path to write the event log JSON.
            bus: The EventBus containing all events.
        """
        file_path = Path(path)
        file_path.parent.mkdir(parents=True, exist_ok=True)

        events = [_serialize_event(e) for e in bus.all_events]

        log_data = {
            "event_count": len(events),
            "exported_at": datetime.utcnow().isoformat(),
            "events": events,
        }

        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(log_data, f, indent=2, default=str)

        logger.info("Event log exported: %d events to %s", len(events), path)

    def load_event_log(self, path: str) -> list[Event]:
        """Load an event log from JSON.

        Useful for replaying or analyzing past events.

        Args:
            path: File path to the event log JSON.

        Returns:
            List of Event objects in chronological order.

        Raises:
            FileNotFoundError: If the log file doesn't exist.
            json.JSONDecodeError: If the file contains invalid JSON.
        """
        file_path = Path(path)

        with open(file_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        events = [_deserialize_event(e) for e in data.get("events", [])]
        logger.info("Event log loaded: %d events from %s", len(events), path)
        return events

    def save_tick_snapshot(
        self,
        base_dir: str,
        tick: int,
        state: EventState,
        bus: EventBus,
    ) -> None:
        """Save both state snapshot and event log for a specific tick.

        Creates files named by tick number in the base directory.

        Args:
            base_dir: Directory to write files into.
            tick: The tick number.
            state: The current EventState.
            bus: The EventBus with all events.
        """
        base = Path(base_dir)
        base.mkdir(parents=True, exist_ok=True)

        self.save_snapshot(str(base / f"state_tick_{tick:04d}.json"), state)
        self.save_event_log(str(base / f"events_tick_{tick:04d}.json"), bus)

        # Also maintain a "latest" snapshot for quick access
        self.save_snapshot(str(base / "state_latest.json"), state)
