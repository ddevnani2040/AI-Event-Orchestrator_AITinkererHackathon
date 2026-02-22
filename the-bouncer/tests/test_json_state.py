"""Tests for JSON state persistence — save/load round-trip."""

import json
import os
import tempfile

import pytest

from src.models.attendee import (
    AttendeeProfile,
    AttendeeState,
    AttendeeStatus,
    ConversationStyle,
    PersonalityType,
)
from src.models.event import EventConfig, EventState, VibeState
from src.models.interaction import ConversationRecord, GroupConversation
from src.utils.json_state import (
    get_latest_snapshot,
    list_snapshots,
    load_state,
    save_state,
)


def _make_config() -> EventConfig:
    return EventConfig.from_dict(
        {
            "event_type": "test",
            "ideal_room_size": 20,
            "max_capacity": 30,
            "seed_attendees": [],
            "min_meaningful_size": 5,
            "base_weights": {
                "w_topic": 0.25,
                "w_interaction": 0.35,
                "w_goal": 0.25,
                "w_crowd": 0.15,
            },
            "influence_ranks": {"engineer": 0.7},
            "topic_categories": ["Tech"],
            "exit_threshold_sustained": 0.2,
            "exit_threshold_immediate": 0.1,
            "exit_patience_ticks": 5,
        }
    )


def _make_event_state() -> EventState:
    config = _make_config()
    state = EventState(config=config)
    state.current_tick = 10
    state.room_size = 8
    state.vibe = VibeState.WARMING
    state.overall_satisfaction = 0.65
    state.total_admitted = 10
    state.total_exited = 2
    return state


def _make_profile(id: str = "att_001", name: str = "Alice") -> AttendeeProfile:
    return AttendeeProfile(
        id=id,
        name=name,
        title="Engineer",
        company="TestCo",
        bio="Test attendee.",
        interests=["AI", "ML"],
        goals=["Learn"],
        personality_type=PersonalityType.EXTROVERT,
        conversation_style=ConversationStyle.STORYTELLER,
        expertise_areas=["Python"],
    )


def _make_attendee_state(
    id: str = "att_001", name: str = "Alice"
) -> AttendeeState:
    profile = _make_profile(id, name)
    state = AttendeeState(profile=profile)
    state.status = AttendeeStatus.INSIDE
    state.satisfaction = 0.7
    state.energy = 0.8
    state.mood = "curious"
    state.location = "center"
    state.people_met = {"att_002": 0.6}
    state.topics_explored = ["LLMs"]
    return state


class TestSaveAndLoadState:
    def test_basic_roundtrip(self):
        """Save and load produces equivalent state objects."""
        with tempfile.NamedTemporaryFile(
            suffix=".json", delete=False
        ) as f:
            tmppath = f.name

        try:
            event_state = _make_event_state()
            attendee_states = [
                _make_attendee_state("att_001", "Alice"),
                _make_attendee_state("att_002", "Bob"),
            ]

            save_state(event_state, attendee_states, path=tmppath)
            loaded = load_state(tmppath)

            assert loaded["event_state"].current_tick == 10
            assert loaded["event_state"].room_size == 8
            assert loaded["event_state"].vibe == VibeState.WARMING
            assert loaded["event_state"].overall_satisfaction == 0.65

            assert len(loaded["attendee_states"]) == 2
            alice = loaded["attendee_states"][0]
            assert alice.profile.name == "Alice"
            assert alice.status == AttendeeStatus.INSIDE
            assert alice.satisfaction == 0.7
            assert alice.people_met == {"att_002": 0.6}
        finally:
            os.unlink(tmppath)

    def test_with_conversations(self):
        """Round-trip with conversation records."""
        with tempfile.NamedTemporaryFile(
            suffix=".json", delete=False
        ) as f:
            tmppath = f.name

        try:
            event_state = _make_event_state()
            conv = ConversationRecord(
                conversation_id="conv_001",
                tick_started=3,
                tick_ended=7,
                participant_ids=["att_001", "att_002"],
                topic="LLMs",
                quality=0.8,
            )
            conv.add_message("att_001", "Hey!", "group")
            conv.add_message("att_002", "Hi there!", "group")

            save_state(
                event_state, [], path=tmppath, conversations=[conv]
            )
            loaded = load_state(tmppath)

            assert "conversations" in loaded
            assert len(loaded["conversations"]) == 1
            loaded_conv = loaded["conversations"][0]
            assert loaded_conv.conversation_id == "conv_001"
            assert loaded_conv.duration == 4
            assert len(loaded_conv.messages) == 2
        finally:
            os.unlink(tmppath)

    def test_with_group_conversations(self):
        """Round-trip with group conversation records."""
        with tempfile.NamedTemporaryFile(
            suffix=".json", delete=False
        ) as f:
            tmppath = f.name

        try:
            event_state = _make_event_state()
            grp = GroupConversation(
                conversation_id="grp_001",
                tick_started=5,
                participant_ids=["att_001", "att_002", "att_003"],
                topic="Safety",
            )

            save_state(
                event_state, [], path=tmppath, group_conversations=[grp]
            )
            loaded = load_state(tmppath)

            assert "group_conversations" in loaded
            assert len(loaded["group_conversations"]) == 1
            loaded_grp = loaded["group_conversations"][0]
            assert loaded_grp.size == 3
        finally:
            os.unlink(tmppath)

    def test_with_metadata(self):
        """Round-trip with extra metadata."""
        with tempfile.NamedTemporaryFile(
            suffix=".json", delete=False
        ) as f:
            tmppath = f.name

        try:
            event_state = _make_event_state()
            metadata = {"simulation_id": "sim_001", "notes": "test run"}

            save_state(
                event_state, [], path=tmppath, metadata=metadata
            )
            loaded = load_state(tmppath)

            assert "metadata" in loaded
            assert loaded["metadata"]["simulation_id"] == "sim_001"
        finally:
            os.unlink(tmppath)

    def test_saved_at_timestamp(self):
        """The saved snapshot includes a timestamp."""
        with tempfile.NamedTemporaryFile(
            suffix=".json", delete=False
        ) as f:
            tmppath = f.name

        try:
            event_state = _make_event_state()
            save_state(event_state, [], path=tmppath)
            loaded = load_state(tmppath)
            assert loaded["saved_at"] != ""
            assert "T" in loaded["saved_at"]  # ISO format
        finally:
            os.unlink(tmppath)

    def test_load_nonexistent_raises(self):
        """Loading a nonexistent file raises FileNotFoundError."""
        with pytest.raises(FileNotFoundError):
            load_state("/nonexistent/snapshot.json")

    def test_json_is_valid(self):
        """The saved file is valid, human-readable JSON."""
        with tempfile.NamedTemporaryFile(
            suffix=".json", delete=False
        ) as f:
            tmppath = f.name

        try:
            event_state = _make_event_state()
            attendee_states = [_make_attendee_state()]
            save_state(event_state, attendee_states, path=tmppath)

            with open(tmppath, "r") as f:
                data = json.load(f)

            assert "event_state" in data
            assert "attendee_states" in data
            assert isinstance(data["attendee_states"], list)
        finally:
            os.unlink(tmppath)


class TestListSnapshots:
    def test_list_empty_directory(self):
        """Listing snapshots in an empty directory returns empty list."""
        with tempfile.TemporaryDirectory() as tmpdir:
            snapshots = list_snapshots(tmpdir)
            assert snapshots == []

    def test_list_snapshots(self):
        """Listing snapshots finds snapshot files."""
        with tempfile.TemporaryDirectory() as tmpdir:
            event_state = _make_event_state()

            path1 = os.path.join(tmpdir, "snapshot_tick_0001_20260101_000000.json")
            path2 = os.path.join(tmpdir, "snapshot_tick_0002_20260101_000100.json")

            save_state(event_state, [], path=path1)
            save_state(event_state, [], path=path2)

            snapshots = list_snapshots(tmpdir)
            assert len(snapshots) == 2

    def test_get_latest_snapshot(self):
        """Getting the latest snapshot returns the most recent file."""
        with tempfile.TemporaryDirectory() as tmpdir:
            event_state = _make_event_state()

            path1 = os.path.join(tmpdir, "snapshot_tick_0001_20260101_000000.json")
            path2 = os.path.join(tmpdir, "snapshot_tick_0010_20260101_001000.json")

            save_state(event_state, [], path=path1)
            save_state(event_state, [], path=path2)

            latest = get_latest_snapshot(tmpdir)
            assert latest is not None
            assert "tick_0010" in str(latest)

    def test_get_latest_empty(self):
        """Getting latest from empty directory returns None."""
        with tempfile.TemporaryDirectory() as tmpdir:
            latest = get_latest_snapshot(tmpdir)
            assert latest is None
