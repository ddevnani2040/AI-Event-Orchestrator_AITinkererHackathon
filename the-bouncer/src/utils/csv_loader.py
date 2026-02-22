"""CSV loader with hot-reload support for attendee profiles.

Loads attendee data from CSV into AttendeeProfile objects. Supports real-time
hot-reloading: the user can edit the CSV while the simulation is running and
new or modified attendees will be detected automatically.

Hot-reload uses polling via os.path.getmtime (no extra dependencies).

Usage:
    # One-shot load
    profiles = load_attendees_from_csv("data/sample_attendees.csv")

    # Hot-reload watcher
    watcher = CSVWatcher("data/sample_attendees.csv")
    changes = watcher.poll()  # call each tick
    if changes.new_profiles:
        print(f"New attendees: {[p.name for p in changes.new_profiles]}")
    if changes.modified_profiles:
        print(f"Modified attendees: {[p.name for p in changes.modified_profiles]}")
"""

from __future__ import annotations

import csv
import io
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from src.models.attendee import (
    AttendeeProfile,
    ConversationStyle,
    PersonalityType,
)

logger = logging.getLogger(__name__)


def _parse_semicolon_list(value: str) -> list[str]:
    """Parse a semicolon-delimited string into a list of stripped strings."""
    if not value or not value.strip():
        return []
    return [item.strip() for item in value.split(";") if item.strip()]


# Keywords used to fuzzy-map free-text personality descriptions to enum values
_EXTROVERT_KEYWORDS = {
    "energetic", "bold", "confident", "enthusiastic", "serial", "community",
    "connector", "visionary", "prolific", "relentless", "entrepreneur",
    "open-source", "advocate", "hacker", "warm", "engaging", "playful",
}
_INTROVERT_KEYWORDS = {
    "analytical", "methodical", "focused", "academic", "research", "rigorous",
    "systematic", "deep", "scientific", "principled", "security", "reliability",
    "precise", "careful", "quiet", "thorough", "database", "backend",
    "infrastructure", "quantum",
}

# Keywords used to fuzzy-map free-text style descriptions to enum values
_STORYTELLER_KEYWORDS = {
    "creative", "imaginative", "poetic", "playful", "warm", "engaging",
    "enthusiastic", "energetic", "artistic", "humorous", "innovative",
    "aesthetic", "design",
}
_QUESTIONER_KEYWORDS = {
    "curious", "analytical", "intellectual", "reflective", "thoughtful",
    "philosophical", "research", "exploratory", "inquisitive",
}
_DEBATER_KEYWORDS = {
    "bold", "direct", "confident", "no-nonsense", "precise", "rigorous",
    "strategic", "challenging", "sharp", "concise", "ambitious",
}
_LISTENER_KEYWORDS = {
    "collaborative", "empathetic", "inclusive", "friendly", "professional",
    "measured", "approachable", "supportive", "patient", "structured",
}


def _fuzzy_personality(text: str) -> PersonalityType:
    """Map free-text personality description to the closest PersonalityType enum."""
    lower = text.strip().lower()
    # Try exact match first
    try:
        return PersonalityType(lower)
    except ValueError:
        pass
    words = set(lower.replace("-", " ").split())
    ext_score = len(words & _EXTROVERT_KEYWORDS)
    int_score = len(words & _INTROVERT_KEYWORDS)
    if ext_score > int_score:
        return PersonalityType.EXTROVERT
    elif int_score > ext_score:
        return PersonalityType.INTROVERT
    return PersonalityType.AMBIVERT


def _fuzzy_style(text: str) -> ConversationStyle:
    """Map free-text conversation style to the closest ConversationStyle enum."""
    lower = text.strip().lower()
    # Try exact match first
    try:
        return ConversationStyle(lower)
    except ValueError:
        pass
    words = set(lower.replace("-", " ").split())
    scores = {
        ConversationStyle.STORYTELLER: len(words & _STORYTELLER_KEYWORDS),
        ConversationStyle.QUESTIONER: len(words & _QUESTIONER_KEYWORDS),
        ConversationStyle.DEBATER: len(words & _DEBATER_KEYWORDS),
        ConversationStyle.LISTENER: len(words & _LISTENER_KEYWORDS),
    }
    best = max(scores, key=scores.get)
    if scores[best] > 0:
        return best
    return ConversationStyle.LISTENER


def _parse_row(row: dict[str, str]) -> AttendeeProfile:
    """Parse a single CSV row dict into an AttendeeProfile.

    Handles both exact enum values and free-text descriptions for
    personality_type and conversation_style by fuzzy-matching keywords.

    Args:
        row: Dictionary from csv.DictReader with column headers as keys.

    Returns:
        A fully constructed AttendeeProfile.

    Raises:
        ValueError: If required fields are missing.
    """
    personality = _fuzzy_personality(row.get("personality_type", "ambivert"))
    style = _fuzzy_style(row.get("conversation_style", "listener"))

    return AttendeeProfile(
        id=row["id"].strip(),
        name=row["name"].strip(),
        title=row["title"].strip(),
        company=row["company"].strip(),
        bio=row["bio"].strip(),
        interests=_parse_semicolon_list(row["interests"]),
        goals=_parse_semicolon_list(row["goals"]),
        personality_type=personality,
        conversation_style=style,
        expertise_areas=_parse_semicolon_list(row["expertise_areas"]),
        linkedin_url=(row.get("linkedin_url") or "").strip(),
        github_url=(row.get("github_url") or "").strip(),
    )


def load_attendees_from_csv(path: str | Path) -> list[AttendeeProfile]:
    """Load all attendee profiles from a CSV file.

    Args:
        path: Path to the CSV file.

    Returns:
        List of parsed AttendeeProfile objects.

    Raises:
        FileNotFoundError: If the CSV file does not exist.
        ValueError: If a row has invalid data.
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"CSV file not found: {path}")

    profiles: list[AttendeeProfile] = []
    with open(path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row_num, row in enumerate(reader, start=2):  # row 1 is header
            try:
                profile = _parse_row(row)
                profiles.append(profile)
            except (ValueError, KeyError) as e:
                logger.error("Error parsing CSV row %d: %s", row_num, e)
                raise

    logger.info("Loaded %d attendee profiles from %s", len(profiles), path)
    return profiles


def _load_profiles_dict(path: Path) -> dict[str, AttendeeProfile]:
    """Load CSV into a dict keyed by attendee ID for diff comparison."""
    profiles = load_attendees_from_csv(path)
    return {p.id: p for p in profiles}


def _profile_has_changed(old: AttendeeProfile, new: AttendeeProfile) -> bool:
    """Compare two profiles field-by-field to detect modifications."""
    return (
        old.name != new.name
        or old.title != new.title
        or old.company != new.company
        or old.bio != new.bio
        or old.interests != new.interests
        or old.goals != new.goals
        or old.personality_type != new.personality_type
        or old.conversation_style != new.conversation_style
        or old.expertise_areas != new.expertise_areas
        or old.linkedin_url != new.linkedin_url
        or old.github_url != new.github_url
    )


@dataclass
class CSVChanges:
    """Result of a CSVWatcher poll — describes what changed since last check."""

    new_profiles: list[AttendeeProfile] = field(default_factory=list)
    modified_profiles: list[AttendeeProfile] = field(default_factory=list)
    removed_ids: list[str] = field(default_factory=list)

    @property
    def has_changes(self) -> bool:
        """Whether any changes were detected."""
        return bool(self.new_profiles or self.modified_profiles or self.removed_ids)


class CSVWatcher:
    """Watches a CSV file for changes and reports new/modified/removed attendees.

    Uses polling via os.path.getmtime to detect file changes. No external
    dependencies required. Call poll() each simulation tick or on a timer.

    The watcher tracks:
      - New rows added to the CSV (new attendee IDs)
      - Modified rows (same ID, different field values)
      - Removed rows (IDs that were present before but are now gone)

    Usage:
        watcher = CSVWatcher("data/sample_attendees.csv")

        # In your simulation loop:
        changes = watcher.poll()
        for profile in changes.new_profiles:
            spawn_agent(profile)
        for profile in changes.modified_profiles:
            update_agent(profile)
        for removed_id in changes.removed_ids:
            despawn_agent(removed_id)
    """

    def __init__(
        self,
        path: str | Path,
        on_change: Optional[Callable[[CSVChanges], None]] = None,
    ) -> None:
        """Initialize the watcher.

        Args:
            path: Path to the CSV file to watch.
            on_change: Optional callback invoked when changes are detected.
        """
        self._path = Path(path)
        self._on_change = on_change
        self._last_mtime: float = 0.0
        self._profiles: dict[str, AttendeeProfile] = {}
        self._initialized = False

    @property
    def path(self) -> Path:
        """The CSV file path being watched."""
        return self._path

    @property
    def profiles(self) -> dict[str, AttendeeProfile]:
        """Current snapshot of all profiles, keyed by ID."""
        return dict(self._profiles)

    @property
    def profile_list(self) -> list[AttendeeProfile]:
        """Current profiles as a list, in insertion order."""
        return list(self._profiles.values())

    def initialize(self) -> list[AttendeeProfile]:
        """Perform the initial load and establish the baseline.

        Returns:
            All profiles from the initial CSV load.

        Raises:
            FileNotFoundError: If the CSV file does not exist.
        """
        if not self._path.exists():
            raise FileNotFoundError(f"CSV file not found: {self._path}")

        self._last_mtime = os.path.getmtime(self._path)
        self._profiles = _load_profiles_dict(self._path)
        self._initialized = True

        logger.info(
            "CSVWatcher initialized with %d profiles from %s",
            len(self._profiles),
            self._path,
        )
        return list(self._profiles.values())

    def poll(self) -> CSVChanges:
        """Check for file changes and return a diff.

        If the file has not been modified since the last poll, returns an
        empty CSVChanges with has_changes=False.

        On first call, performs initialization automatically if not already done.

        Returns:
            CSVChanges describing new, modified, and removed profiles.
        """
        if not self._initialized:
            initial = self.initialize()
            # On first poll, everything is "new"
            changes = CSVChanges(new_profiles=initial)
            if self._on_change and changes.has_changes:
                self._on_change(changes)
            return changes

        # Check if file was modified
        if not self._path.exists():
            logger.warning("CSV file no longer exists: %s", self._path)
            return CSVChanges()

        current_mtime = os.path.getmtime(self._path)
        if current_mtime <= self._last_mtime:
            return CSVChanges()

        # File was modified — reload and diff
        logger.info("CSV file change detected: %s", self._path)
        self._last_mtime = current_mtime

        try:
            new_profiles = _load_profiles_dict(self._path)
        except Exception as e:
            logger.error(
                "Error reloading CSV after change: %s. Keeping old state.", e
            )
            return CSVChanges()

        changes = self._diff(self._profiles, new_profiles)
        self._profiles = new_profiles

        if changes.has_changes:
            logger.info(
                "CSV changes: %d new, %d modified, %d removed",
                len(changes.new_profiles),
                len(changes.modified_profiles),
                len(changes.removed_ids),
            )
            if self._on_change:
                self._on_change(changes)

        return changes

    @staticmethod
    def _diff(
        old: dict[str, AttendeeProfile],
        new: dict[str, AttendeeProfile],
    ) -> CSVChanges:
        """Compute the diff between two profile snapshots."""
        old_ids = set(old.keys())
        new_ids = set(new.keys())

        added_ids = new_ids - old_ids
        removed_ids = old_ids - new_ids
        common_ids = old_ids & new_ids

        new_profiles = [new[pid] for pid in sorted(added_ids)]
        removed = sorted(removed_ids)

        modified_profiles = []
        for pid in sorted(common_ids):
            if _profile_has_changed(old[pid], new[pid]):
                modified_profiles.append(new[pid])

        return CSVChanges(
            new_profiles=new_profiles,
            modified_profiles=modified_profiles,
            removed_ids=removed,
        )
