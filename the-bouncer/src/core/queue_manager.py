"""Queue management with seed handling and hot-reload sync.

Manages the queue of attendees waiting to be admitted by the bouncer.
Seed attendees (from event config) skip the queue and are pre-admitted.
Remaining profiles are queued in their original order.

Supports hot-reloading: when the CSV watcher detects changes, new attendees
are synced into the queue via sync_from_loader().
"""

from __future__ import annotations

import logging
from typing import Optional

from src.models.attendee import AttendeeProfile

logger = logging.getLogger(__name__)


class QueueManager:
    """Manages the admission queue, admitted list, and rejected list.

    Seed attendees are immediately placed in the admitted list.
    Non-seed attendees go into the queue in order.
    The bouncer calls next_in_queue() to get the next person, then
    either admit() or reject() them.

    Hot-reload:
        Call sync_from_loader() with a fresh list of profiles whenever the
        CSV is reloaded. New profiles (IDs not previously seen) are appended
        to the end of the queue.
    """

    def __init__(
        self, attendees: list[AttendeeProfile], seed_ids: list[str]
    ) -> None:
        """Initialize the queue.

        Args:
            attendees: All loaded attendee profiles.
            seed_ids: IDs of attendees already inside at event start.
                These are moved to the admitted list and do not enter the queue.
        """
        self._profiles: dict[str, AttendeeProfile] = {a.id: a for a in attendees}
        self._queue: list[AttendeeProfile] = []
        self._admitted: list[str] = []
        self._rejected: list[str] = []
        self._all_known_ids: set[str] = {a.id for a in attendees}

        # Seed attendees go straight to admitted
        seed_id_set = set(seed_ids)
        for sid in seed_ids:
            if sid in self._profiles:
                self._admitted.append(sid)
            else:
                logger.warning("Seed attendee ID '%s' not found in profiles", sid)

        # Remaining attendees (non-seed) go into the queue in order
        for attendee in attendees:
            if attendee.id not in seed_id_set:
                self._queue.append(attendee)

    def next_in_queue(self) -> Optional[AttendeeProfile]:
        """Peek at the next person in the queue without removing them.

        Returns:
            The next AttendeeProfile, or None if the queue is empty.
        """
        if self._queue:
            return self._queue[0]
        return None

    def admit(self, attendee_id: str) -> None:
        """Move an attendee from the queue to the admitted list.

        Args:
            attendee_id: The ID of the attendee to admit.

        Raises:
            ValueError: If the attendee is not at the front of the queue.
        """
        if not self._queue or self._queue[0].id != attendee_id:
            raise ValueError(
                f"Cannot admit '{attendee_id}': not at the front of the queue. "
                f"Front is '{self._queue[0].id if self._queue else 'empty'}'."
            )
        profile = self._queue.pop(0)
        self._admitted.append(profile.id)
        logger.info("Admitted: %s (%s)", profile.name, profile.id)

    def reject(self, attendee_id: str) -> None:
        """Move an attendee from the queue to the rejected list.

        Args:
            attendee_id: The ID of the attendee to reject.

        Raises:
            ValueError: If the attendee is not at the front of the queue.
        """
        if not self._queue or self._queue[0].id != attendee_id:
            raise ValueError(
                f"Cannot reject '{attendee_id}': not at the front of the queue. "
                f"Front is '{self._queue[0].id if self._queue else 'empty'}'."
            )
        profile = self._queue.pop(0)
        self._rejected.append(profile.id)
        logger.info("Rejected: %s (%s)", profile.name, profile.id)

    def sync_from_loader(self, profiles: list[AttendeeProfile]) -> list[str]:
        """Hot-reload sync: add any new attendees from a refreshed profile list.

        Called each tick by the event loop after the CSV watcher detects
        changes. Compares current known IDs with the new list and appends
        any new profiles to the end of the queue.

        Args:
            profiles: The complete refreshed list of AttendeeProfile objects
                from the CSV loader.

        Returns:
            List of newly added attendee IDs (empty if no changes).
        """
        new_ids: list[str] = []
        for profile in profiles:
            if profile.id not in self._all_known_ids:
                self._all_known_ids.add(profile.id)
                self._profiles[profile.id] = profile
                self._queue.append(profile)
                new_ids.append(profile.id)
                logger.info(
                    "Hot-reload: new attendee added to queue: %s (%s)",
                    profile.name,
                    profile.id,
                )

        if new_ids:
            logger.info(
                "Hot-reload sync complete: %d new attendee(s) added", len(new_ids)
            )

        return new_ids

    def get_profile(self, attendee_id: str) -> Optional[AttendeeProfile]:
        """Look up an attendee profile by ID.

        Args:
            attendee_id: The ID to look up.

        Returns:
            The AttendeeProfile, or None if not found.
        """
        return self._profiles.get(attendee_id)

    @property
    def queue_size(self) -> int:
        """Number of attendees currently waiting in the queue."""
        return len(self._queue)

    @property
    def admitted_count(self) -> int:
        """Number of attendees who have been admitted (including seeds)."""
        return len(self._admitted)

    @property
    def rejected_count(self) -> int:
        """Number of attendees who have been rejected."""
        return len(self._rejected)

    @property
    def admitted_ids(self) -> list[str]:
        """Ordered list of admitted attendee IDs."""
        return list(self._admitted)

    @property
    def rejected_ids(self) -> list[str]:
        """Ordered list of rejected attendee IDs."""
        return list(self._rejected)

    def is_queue_empty(self) -> bool:
        """Check if the queue is empty."""
        return len(self._queue) == 0

    def get_queue_snapshot(self) -> list[str]:
        """Get ordered list of IDs currently in the queue."""
        return [p.id for p in self._queue]

    def to_dict(self) -> dict:
        """Serialize the queue state for persistence."""
        return {
            "queue": [p.id for p in self._queue],
            "admitted": list(self._admitted),
            "rejected": list(self._rejected),
            "all_known_ids": sorted(self._all_known_ids),
        }

    @classmethod
    def from_dict(
        cls,
        data: dict,
        profiles: dict[str, AttendeeProfile],
    ) -> "QueueManager":
        """Restore queue state from a persistence dict.

        Args:
            data: Dict from to_dict().
            profiles: All known profiles keyed by ID.

        Returns:
            A restored QueueManager.
        """
        # Create a minimal instance
        instance = cls.__new__(cls)
        instance._profiles = dict(profiles)
        instance._admitted = list(data.get("admitted", []))
        instance._rejected = list(data.get("rejected", []))
        instance._all_known_ids = set(data.get("all_known_ids", []))
        instance._queue = []
        for pid in data.get("queue", []):
            if pid in profiles:
                instance._queue.append(profiles[pid])
        return instance
