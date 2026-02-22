"""Tests for QueueManager: queue operations, seed handling, hot-reload sync."""

import pytest

from src.models.attendee import (
    AttendeeProfile,
    PersonalityType,
    ConversationStyle,
)
from src.core.queue_manager import QueueManager


def _make_profile(
    id: str,
    name: str = "Test",
    personality: PersonalityType = PersonalityType.AMBIVERT,
) -> AttendeeProfile:
    """Helper to create a minimal test profile."""
    return AttendeeProfile(
        id=id,
        name=name,
        title="Engineer",
        company="TestCo",
        bio="A test attendee",
        interests=["AI"],
        goals=["Learn"],
        personality_type=personality,
        conversation_style=ConversationStyle.QUESTIONER,
        expertise_areas=["ML"],
    )


class TestQueueManagerInit:
    """Tests for queue initialization with seeds."""

    def test_seed_attendees_are_admitted(self):
        profiles = [_make_profile(f"att_{i}") for i in range(5)]
        qm = QueueManager(profiles, seed_ids=["att_0", "att_1"])

        assert qm.admitted_count == 2
        assert "att_0" in qm.admitted_ids
        assert "att_1" in qm.admitted_ids

    def test_non_seed_attendees_queued(self):
        profiles = [_make_profile(f"att_{i}") for i in range(5)]
        qm = QueueManager(profiles, seed_ids=["att_0"])

        assert qm.queue_size == 4
        assert qm.admitted_count == 1

    def test_no_seeds(self):
        profiles = [_make_profile(f"att_{i}") for i in range(3)]
        qm = QueueManager(profiles, seed_ids=[])

        assert qm.admitted_count == 0
        assert qm.queue_size == 3

    def test_all_seeds(self):
        profiles = [_make_profile(f"att_{i}") for i in range(3)]
        qm = QueueManager(profiles, seed_ids=["att_0", "att_1", "att_2"])

        assert qm.admitted_count == 3
        assert qm.queue_size == 0
        assert qm.is_queue_empty()

    def test_unknown_seed_id_warning(self):
        profiles = [_make_profile("att_0")]
        # "unknown_id" is not in profiles -- should warn but not crash
        qm = QueueManager(profiles, seed_ids=["unknown_id"])
        # The unknown seed is not in admitted (no profile found)
        assert qm.admitted_count == 0
        assert qm.queue_size == 1

    def test_queue_preserves_order(self):
        profiles = [_make_profile(f"att_{i}") for i in range(5)]
        qm = QueueManager(profiles, seed_ids=["att_2"])

        # Queue should be [att_0, att_1, att_3, att_4]
        snapshot = qm.get_queue_snapshot()
        assert snapshot == ["att_0", "att_1", "att_3", "att_4"]


class TestQueueOperations:
    """Tests for next_in_queue, admit, reject."""

    @pytest.fixture
    def qm(self):
        profiles = [_make_profile(f"att_{i}", name=f"Person {i}") for i in range(5)]
        return QueueManager(profiles, seed_ids=[])

    def test_next_in_queue(self, qm):
        person = qm.next_in_queue()
        assert person is not None
        assert person.id == "att_0"

    def test_next_in_queue_does_not_remove(self, qm):
        """Peek should not change the queue."""
        qm.next_in_queue()
        assert qm.queue_size == 5

    def test_admit(self, qm):
        qm.admit("att_0")
        assert qm.admitted_count == 1
        assert qm.queue_size == 4
        assert "att_0" in qm.admitted_ids
        # Next person should be att_1
        assert qm.next_in_queue().id == "att_1"

    def test_reject(self, qm):
        qm.reject("att_0")
        assert qm.rejected_count == 1
        assert qm.queue_size == 4
        assert "att_0" in qm.rejected_ids
        assert qm.next_in_queue().id == "att_1"

    def test_admit_wrong_id_raises(self, qm):
        with pytest.raises(ValueError, match="not at the front"):
            qm.admit("att_3")

    def test_reject_wrong_id_raises(self, qm):
        with pytest.raises(ValueError, match="not at the front"):
            qm.reject("att_3")

    def test_admit_from_empty_queue_raises(self):
        profiles = [_make_profile("att_0")]
        qm = QueueManager(profiles, seed_ids=["att_0"])
        with pytest.raises(ValueError):
            qm.admit("att_0")

    def test_next_in_queue_when_empty(self):
        qm = QueueManager([], seed_ids=[])
        assert qm.next_in_queue() is None

    def test_sequential_admits(self, qm):
        qm.admit("att_0")
        qm.admit("att_1")
        qm.reject("att_2")
        qm.admit("att_3")

        assert qm.admitted_count == 3
        assert qm.rejected_count == 1
        assert qm.queue_size == 1
        assert qm.next_in_queue().id == "att_4"


class TestQueueProperties:
    """Tests for queue state properties."""

    def test_is_queue_empty_initially(self):
        qm = QueueManager([], seed_ids=[])
        assert qm.is_queue_empty() is True

    def test_is_queue_empty_after_draining(self):
        profiles = [_make_profile("att_0")]
        qm = QueueManager(profiles, seed_ids=[])
        qm.admit("att_0")
        assert qm.is_queue_empty() is True

    def test_get_profile(self):
        profile = _make_profile("att_0", name="Alice")
        qm = QueueManager([profile], seed_ids=[])
        result = qm.get_profile("att_0")
        assert result is not None
        assert result.name == "Alice"

    def test_get_profile_not_found(self):
        qm = QueueManager([], seed_ids=[])
        assert qm.get_profile("nonexistent") is None


class TestHotReloadSync:
    """Tests for sync_from_loader (CSV hot-reload)."""

    def test_sync_adds_new_profiles(self):
        initial = [_make_profile(f"att_{i}") for i in range(3)]
        qm = QueueManager(initial, seed_ids=[])
        assert qm.queue_size == 3

        # Simulate CSV reload with 2 new profiles
        refreshed = initial + [
            _make_profile("att_3", name="Newcomer 3"),
            _make_profile("att_4", name="Newcomer 4"),
        ]
        new_ids = qm.sync_from_loader(refreshed)

        assert new_ids == ["att_3", "att_4"]
        assert qm.queue_size == 5

    def test_sync_no_duplicates(self):
        initial = [_make_profile("att_0")]
        qm = QueueManager(initial, seed_ids=[])

        # Reload with same profiles -- no new ones
        new_ids = qm.sync_from_loader(initial)
        assert new_ids == []
        assert qm.queue_size == 1

    def test_sync_preserves_existing_state(self):
        initial = [_make_profile(f"att_{i}") for i in range(3)]
        qm = QueueManager(initial, seed_ids=["att_0"])
        qm.admit("att_1")  # att_1 admitted from queue

        # After sync, admitted and rejected states are preserved
        refreshed = initial + [_make_profile("att_3")]
        new_ids = qm.sync_from_loader(refreshed)

        assert new_ids == ["att_3"]
        assert qm.admitted_count == 2  # att_0 (seed) + att_1 (admitted)
        assert qm.queue_size == 2  # att_2 (original) + att_3 (new)

    def test_sync_new_profiles_at_end_of_queue(self):
        initial = [_make_profile("att_0"), _make_profile("att_1")]
        qm = QueueManager(initial, seed_ids=[])

        refreshed = initial + [_make_profile("att_2")]
        qm.sync_from_loader(refreshed)

        # New profile should be at the end
        snapshot = qm.get_queue_snapshot()
        assert snapshot[-1] == "att_2"

    def test_sync_does_not_re_add_admitted(self):
        """Profiles already admitted should not be added back to queue."""
        initial = [_make_profile("att_0"), _make_profile("att_1")]
        qm = QueueManager(initial, seed_ids=["att_0"])

        # Reload with same set
        qm.sync_from_loader(initial)
        assert qm.queue_size == 1  # Only att_1
        assert "att_0" not in qm.get_queue_snapshot()


class TestQueueSerialization:
    """Tests for to_dict and from_dict."""

    def test_round_trip(self):
        profiles = [_make_profile(f"att_{i}") for i in range(5)]
        qm = QueueManager(profiles, seed_ids=["att_0"])
        qm.admit("att_1")
        qm.reject("att_2")

        data = qm.to_dict()
        profiles_map = {p.id: p for p in profiles}
        restored = QueueManager.from_dict(data, profiles_map)

        assert restored.admitted_count == qm.admitted_count
        assert restored.rejected_count == qm.rejected_count
        assert restored.queue_size == qm.queue_size
        assert restored.get_queue_snapshot() == qm.get_queue_snapshot()
        assert restored.admitted_ids == qm.admitted_ids
        assert restored.rejected_ids == qm.rejected_ids
