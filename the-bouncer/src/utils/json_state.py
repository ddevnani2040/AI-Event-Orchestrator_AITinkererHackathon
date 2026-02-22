"""JSON state persistence — save and load simulation snapshots.

Supports saving the full simulation state (event state + all attendee states)
to JSON files in data/state/, and loading them back for replay or inspection.

Usage:
    # Save current state
    save_state(
        event_state=event_state,
        attendee_states=attendee_states,
        path="data/state/snapshot_tick_42.json",
    )

    # Load a saved state
    state = load_state("data/state/snapshot_tick_42.json")
    event_state = state["event_state"]
    attendee_states = state["attendee_states"]
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from src.models.attendee import AttendeeState
from src.models.event import EventState
from src.models.interaction import ConversationRecord, GroupConversation

logger = logging.getLogger(__name__)

# Default state directory
_STATE_DIR = Path(__file__).parent.parent.parent / "data" / "state"


def save_state(
    event_state: EventState,
    attendee_states: list[AttendeeState],
    path: Optional[str | Path] = None,
    conversations: Optional[list[ConversationRecord]] = None,
    group_conversations: Optional[list[GroupConversation]] = None,
    metadata: Optional[dict[str, Any]] = None,
) -> Path:
    """Save a full simulation snapshot to a JSON file.

    Args:
        event_state: Current event state.
        attendee_states: List of all attendee states (inside, queued, exited).
        path: File path to save to. Auto-generates a timestamped filename if None.
        conversations: Optional list of active/completed 1-on-1 conversations.
        group_conversations: Optional list of active/completed group conversations.
        metadata: Optional extra metadata to include in the snapshot.

    Returns:
        The Path where the file was saved.
    """
    if path is None:
        _STATE_DIR.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        tick = event_state.current_tick
        path = _STATE_DIR / f"snapshot_tick_{tick:04d}_{timestamp}.json"
    else:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)

    snapshot: dict[str, Any] = {
        "saved_at": datetime.now(timezone.utc).isoformat(),
        "event_state": event_state.to_dict(),
        "attendee_states": [a.to_dict() for a in attendee_states],
    }

    if conversations is not None:
        snapshot["conversations"] = [c.to_dict() for c in conversations]

    if group_conversations is not None:
        snapshot["group_conversations"] = [g.to_dict() for g in group_conversations]

    if metadata is not None:
        snapshot["metadata"] = metadata

    with open(path, "w", encoding="utf-8") as f:
        json.dump(snapshot, f, indent=2, ensure_ascii=False)

    logger.info("State saved to %s (%d attendees)", path, len(attendee_states))
    return path


def load_state(path: str | Path) -> dict[str, Any]:
    """Load a simulation snapshot from a JSON file.

    Returns a dictionary containing:
      - "saved_at": ISO timestamp string
      - "event_state": EventState object
      - "attendee_states": list[AttendeeState]
      - "conversations": list[ConversationRecord] (if present)
      - "group_conversations": list[GroupConversation] (if present)
      - "metadata": dict (if present)

    Args:
        path: Path to the JSON snapshot file.

    Returns:
        Dictionary of deserialized state objects.

    Raises:
        FileNotFoundError: If the snapshot file does not exist.
        json.JSONDecodeError: If the file contains invalid JSON.
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"State file not found: {path}")

    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    result: dict[str, Any] = {
        "saved_at": data.get("saved_at", ""),
        "event_state": EventState.from_dict(data["event_state"]),
        "attendee_states": [
            AttendeeState.from_dict(a) for a in data.get("attendee_states", [])
        ],
    }

    if "conversations" in data:
        result["conversations"] = [
            ConversationRecord.from_dict(c) for c in data["conversations"]
        ]

    if "group_conversations" in data:
        result["group_conversations"] = [
            GroupConversation.from_dict(g) for g in data["group_conversations"]
        ]

    if "metadata" in data:
        result["metadata"] = data["metadata"]

    logger.info(
        "State loaded from %s: tick=%d, %d attendees",
        path,
        result["event_state"].current_tick,
        len(result["attendee_states"]),
    )
    return result


def list_snapshots(state_dir: Optional[str | Path] = None) -> list[Path]:
    """List all snapshot files in the state directory, sorted by name.

    Args:
        state_dir: Directory to scan. Uses the default data/state/ if None.

    Returns:
        Sorted list of snapshot file paths.
    """
    directory = Path(state_dir) if state_dir else _STATE_DIR
    if not directory.exists():
        return []
    return sorted(directory.glob("snapshot_*.json"))


def get_latest_snapshot(state_dir: Optional[str | Path] = None) -> Optional[Path]:
    """Get the most recent snapshot file.

    Args:
        state_dir: Directory to scan. Uses the default data/state/ if None.

    Returns:
        Path to the latest snapshot, or None if no snapshots exist.
    """
    snapshots = list_snapshots(state_dir)
    return snapshots[-1] if snapshots else None
