"""Tests for CSV loader and hot-reload watcher."""

import csv
import os
import tempfile
import time

import pytest

from src.models.attendee import ConversationStyle, PersonalityType
from src.utils.csv_loader import (
    CSVChanges,
    CSVWatcher,
    load_attendees_from_csv,
)

# Path to the real sample CSV
SAMPLE_CSV = os.path.join(
    os.path.dirname(__file__), "..", "data", "sample_attendees.csv"
)


class TestLoadAttendeesFromCSV:
    def test_load_sample_csv(self):
        """Load the real sample CSV and verify all rows parse correctly."""
        profiles = load_attendees_from_csv(SAMPLE_CSV)
        assert len(profiles) >= 100  # Real attendee data

    def test_first_profile_fields(self):
        """Verify the first profile has expected field values."""
        profiles = load_attendees_from_csv(SAMPLE_CSV)
        first = profiles[0]
        assert first.id == "1"
        assert first.name == "Georgy Trushevskiy"
        assert first.title == "Founder"
        assert first.company == "TRU SYNTH"
        assert first.personality_type in list(PersonalityType)
        assert first.conversation_style in list(ConversationStyle)
        assert len(first.interests) >= 2
        assert len(first.goals) >= 1
        assert len(first.expertise_areas) >= 2

    def test_all_personality_types_present(self):
        """Verify the CSV has a mix of personality types."""
        profiles = load_attendees_from_csv(SAMPLE_CSV)
        types = {p.personality_type for p in profiles}
        assert PersonalityType.EXTROVERT in types
        assert PersonalityType.INTROVERT in types
        assert PersonalityType.AMBIVERT in types

    def test_all_conversation_styles_present(self):
        """Verify the CSV has a mix of conversation styles."""
        profiles = load_attendees_from_csv(SAMPLE_CSV)
        styles = {p.conversation_style for p in profiles}
        assert ConversationStyle.STORYTELLER in styles
        assert ConversationStyle.QUESTIONER in styles
        assert ConversationStyle.DEBATER in styles
        assert ConversationStyle.LISTENER in styles

    def test_unique_ids(self):
        """Verify all IDs are unique."""
        profiles = load_attendees_from_csv(SAMPLE_CSV)
        ids = [p.id for p in profiles]
        assert len(ids) == len(set(ids))

    def test_nonexistent_file_raises(self):
        """Loading a nonexistent file should raise FileNotFoundError."""
        with pytest.raises(FileNotFoundError):
            load_attendees_from_csv("/nonexistent/path.csv")


class TestCSVWatcherWithTempFiles:
    """Test the CSVWatcher using temporary files to simulate live edits."""

    def _write_csv(self, path: str, rows: list[dict]) -> None:
        """Helper to write a CSV file from a list of row dicts."""
        fieldnames = [
            "id", "name", "title", "company", "bio", "interests", "goals",
            "personality_type", "conversation_style", "expertise_areas",
            "linkedin_url", "github_url",
        ]
        with open(path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for row in rows:
                writer.writerow(row)

    def _make_row(self, id: str, name: str = "Test User", **kwargs) -> dict:
        """Helper to create a CSV row dict with defaults."""
        defaults = {
            "id": id,
            "name": name,
            "title": "Engineer",
            "company": "TestCo",
            "bio": "A test user.",
            "interests": "AI;ML",
            "goals": "Learn;Network",
            "personality_type": "extrovert",
            "conversation_style": "storyteller",
            "expertise_areas": "Python",
            "linkedin_url": "",
            "github_url": "",
        }
        defaults.update(kwargs)
        return defaults

    def test_initial_poll(self):
        """First poll loads all profiles as new."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False
        ) as f:
            tmppath = f.name

        try:
            self._write_csv(tmppath, [
                self._make_row("att_001", "Alice"),
                self._make_row("att_002", "Bob"),
            ])
            watcher = CSVWatcher(tmppath)
            changes = watcher.poll()

            assert changes.has_changes is True
            assert len(changes.new_profiles) == 2
            assert changes.modified_profiles == []
            assert changes.removed_ids == []
        finally:
            os.unlink(tmppath)

    def test_no_change_returns_empty(self):
        """Polling without file modification returns no changes."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False
        ) as f:
            tmppath = f.name

        try:
            self._write_csv(tmppath, [self._make_row("att_001", "Alice")])
            watcher = CSVWatcher(tmppath)
            watcher.poll()  # initial load

            changes = watcher.poll()
            assert changes.has_changes is False
        finally:
            os.unlink(tmppath)

    def test_detect_new_row(self):
        """Adding a new row to the CSV is detected as a new profile."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False
        ) as f:
            tmppath = f.name

        try:
            self._write_csv(tmppath, [self._make_row("att_001", "Alice")])
            watcher = CSVWatcher(tmppath)
            watcher.poll()  # initial load

            # Give filesystem time to register a new mtime
            time.sleep(0.1)

            # Add a new row
            self._write_csv(tmppath, [
                self._make_row("att_001", "Alice"),
                self._make_row("att_002", "Bob"),
            ])

            changes = watcher.poll()
            assert changes.has_changes is True
            assert len(changes.new_profiles) == 1
            assert changes.new_profiles[0].id == "att_002"
            assert changes.new_profiles[0].name == "Bob"
        finally:
            os.unlink(tmppath)

    def test_detect_modified_row(self):
        """Changing a field in an existing row is detected as a modification."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False
        ) as f:
            tmppath = f.name

        try:
            self._write_csv(tmppath, [self._make_row("att_001", "Alice")])
            watcher = CSVWatcher(tmppath)
            watcher.poll()  # initial load

            time.sleep(0.1)

            # Modify Alice's name
            self._write_csv(tmppath, [
                self._make_row("att_001", "Alice Updated", title="Senior Engineer"),
            ])

            changes = watcher.poll()
            assert changes.has_changes is True
            assert len(changes.modified_profiles) == 1
            assert changes.modified_profiles[0].name == "Alice Updated"
            assert changes.modified_profiles[0].title == "Senior Engineer"
        finally:
            os.unlink(tmppath)

    def test_detect_removed_row(self):
        """Removing a row from the CSV is detected as a removal."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False
        ) as f:
            tmppath = f.name

        try:
            self._write_csv(tmppath, [
                self._make_row("att_001", "Alice"),
                self._make_row("att_002", "Bob"),
            ])
            watcher = CSVWatcher(tmppath)
            watcher.poll()  # initial load

            time.sleep(0.1)

            # Remove Bob
            self._write_csv(tmppath, [self._make_row("att_001", "Alice")])

            changes = watcher.poll()
            assert changes.has_changes is True
            assert changes.removed_ids == ["att_002"]
        finally:
            os.unlink(tmppath)

    def test_callback_invoked(self):
        """The on_change callback is called when changes are detected."""
        callback_results: list[CSVChanges] = []

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False
        ) as f:
            tmppath = f.name

        try:
            self._write_csv(tmppath, [self._make_row("att_001", "Alice")])
            watcher = CSVWatcher(tmppath, on_change=callback_results.append)
            watcher.poll()  # initial load triggers callback

            assert len(callback_results) == 1
            assert len(callback_results[0].new_profiles) == 1
        finally:
            os.unlink(tmppath)

    def test_profiles_property(self):
        """The profiles property returns the current state."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False
        ) as f:
            tmppath = f.name

        try:
            self._write_csv(tmppath, [
                self._make_row("att_001", "Alice"),
                self._make_row("att_002", "Bob"),
            ])
            watcher = CSVWatcher(tmppath)
            watcher.poll()

            profiles = watcher.profiles
            assert len(profiles) == 2
            assert "att_001" in profiles
            assert profiles["att_001"].name == "Alice"

            profile_list = watcher.profile_list
            assert len(profile_list) == 2
        finally:
            os.unlink(tmppath)

    def test_file_not_found(self):
        """Initializing with a nonexistent file raises FileNotFoundError."""
        watcher = CSVWatcher("/nonexistent/file.csv")
        with pytest.raises(FileNotFoundError):
            watcher.poll()
