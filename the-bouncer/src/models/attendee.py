"""Attendee data models — static profile and dynamic runtime state."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class PersonalityType(Enum):
    """Core personality classification that drives social behavior."""

    EXTROVERT = "extrovert"
    INTROVERT = "introvert"
    AMBIVERT = "ambivert"


class ConversationStyle(Enum):
    """How an attendee naturally communicates in conversations."""

    STORYTELLER = "storyteller"
    QUESTIONER = "questioner"
    DEBATER = "debater"
    LISTENER = "listener"


class AttendeeStatus(Enum):
    """Lifecycle status of an attendee in the simulation."""

    IN_QUEUE = "in_queue"
    INSIDE = "inside"
    EXITED = "exited"
    REJECTED = "rejected"


@dataclass
class AttendeeProfile:
    """Static profile data loaded from CSV.

    These fields never change during a simulation run. They represent the
    attendee's identity, background, and preferences as provided in the
    input data.
    """

    id: str
    name: str
    title: str
    company: str
    bio: str
    interests: list[str]
    goals: list[str]
    personality_type: PersonalityType
    conversation_style: ConversationStyle
    expertise_areas: list[str]
    linkedin_url: str = ""
    github_url: str = ""

    def to_dict(self) -> dict:
        """Serialize to a plain dictionary for JSON persistence."""
        return {
            "id": self.id,
            "name": self.name,
            "title": self.title,
            "company": self.company,
            "bio": self.bio,
            "interests": self.interests,
            "goals": self.goals,
            "personality_type": self.personality_type.value,
            "conversation_style": self.conversation_style.value,
            "expertise_areas": self.expertise_areas,
            "linkedin_url": self.linkedin_url,
            "github_url": self.github_url,
        }

    @classmethod
    def from_dict(cls, data: dict) -> AttendeeProfile:
        """Deserialize from a plain dictionary."""
        return cls(
            id=data["id"],
            name=data["name"],
            title=data["title"],
            company=data["company"],
            bio=data["bio"],
            interests=data["interests"],
            goals=data["goals"],
            personality_type=PersonalityType(data["personality_type"]),
            conversation_style=ConversationStyle(data["conversation_style"]),
            expertise_areas=data["expertise_areas"],
            linkedin_url=data.get("linkedin_url", ""),
            github_url=data.get("github_url", ""),
        )


@dataclass
class AttendeeState:
    """Dynamic runtime state for an active agent.

    Wraps an AttendeeProfile with mutable fields that change every tick.
    The profile itself remains immutable; all dynamic data lives here.
    """

    profile: AttendeeProfile

    # Lifecycle
    status: AttendeeStatus = AttendeeStatus.IN_QUEUE

    # Dynamic state (changes every tick)
    satisfaction: float = 0.5
    energy: float = 1.0
    mood: str = "neutral"
    location: str = "entrance"

    # Relational state
    people_met: dict[str, float] = field(default_factory=dict)  # agent_id -> rapport
    conversation_history: list[str] = field(default_factory=list)
    current_conversation_id: Optional[str] = None
    people_to_introduce: list[tuple[str, str, str]] = field(
        default_factory=list
    )  # (person_a_id, person_b_id, reason)
    wallflowers_noticed: list[str] = field(default_factory=list)

    # Progress tracking
    goals_progress: dict[str, float] = field(default_factory=dict)
    topics_explored: list[str] = field(default_factory=list)
    ticks_at_low_satisfaction: int = 0
    tick_admitted: int = 0
    tick_number: int = 0
    total_event_ticks: int = 0

    # Behavioral modifiers
    approach_cooldown: dict[str, int] = field(
        default_factory=dict
    )  # agent_id -> ticks remaining
    group_fatigue: float = 0.0
    last_action: str = ""
    consecutive_idle_ticks: int = 0

    def to_dict(self) -> dict:
        """Serialize full state to a plain dictionary for JSON persistence."""
        return {
            "profile": self.profile.to_dict(),
            "status": self.status.value,
            "satisfaction": self.satisfaction,
            "energy": self.energy,
            "mood": self.mood,
            "location": self.location,
            "people_met": self.people_met,
            "conversation_history": self.conversation_history,
            "current_conversation_id": self.current_conversation_id,
            "people_to_introduce": [
                list(intro) for intro in self.people_to_introduce
            ],
            "wallflowers_noticed": self.wallflowers_noticed,
            "goals_progress": self.goals_progress,
            "topics_explored": self.topics_explored,
            "ticks_at_low_satisfaction": self.ticks_at_low_satisfaction,
            "tick_admitted": self.tick_admitted,
            "tick_number": self.tick_number,
            "total_event_ticks": self.total_event_ticks,
            "approach_cooldown": self.approach_cooldown,
            "group_fatigue": self.group_fatigue,
            "last_action": self.last_action,
            "consecutive_idle_ticks": self.consecutive_idle_ticks,
        }

    @classmethod
    def from_dict(cls, data: dict) -> AttendeeState:
        """Deserialize from a plain dictionary."""
        profile = AttendeeProfile.from_dict(data["profile"])
        state = cls(profile=profile)
        state.status = AttendeeStatus(data.get("status", "in_queue"))
        state.satisfaction = data.get("satisfaction", 0.5)
        state.energy = data.get("energy", 1.0)
        state.mood = data.get("mood", "neutral")
        state.location = data.get("location", "entrance")
        state.people_met = data.get("people_met", {})
        state.conversation_history = data.get("conversation_history", [])
        state.current_conversation_id = data.get("current_conversation_id")
        state.people_to_introduce = [
            tuple(intro) for intro in data.get("people_to_introduce", [])
        ]
        state.wallflowers_noticed = data.get("wallflowers_noticed", [])
        state.goals_progress = data.get("goals_progress", {})
        state.topics_explored = data.get("topics_explored", [])
        state.ticks_at_low_satisfaction = data.get("ticks_at_low_satisfaction", 0)
        state.tick_admitted = data.get("tick_admitted", 0)
        state.tick_number = data.get("tick_number", 0)
        state.total_event_ticks = data.get("total_event_ticks", 0)
        state.approach_cooldown = data.get("approach_cooldown", {})
        state.group_fatigue = data.get("group_fatigue", 0.0)
        state.last_action = data.get("last_action", "")
        state.consecutive_idle_ticks = data.get("consecutive_idle_ticks", 0)
        return state
