"""Event configuration and runtime state models."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

from src.models.scoring import WeightProfile


class VibeState(Enum):
    """Current vibe of the event, detected by the Monitor agent."""

    COLD = "cold"  # Few people, low energy
    WARMING = "warming"  # Building momentum
    BUZZING = "buzzing"  # Peak engagement
    COOLING = "cooling"  # Energy declining
    DEAD = "dead"  # Critical low — people leaving


@dataclass
class EventConfig:
    """Static event configuration loaded from JSON.

    Defines the rules and parameters for a specific event type. Loaded once
    at startup and referenced throughout the simulation.
    """

    event_type: str
    ideal_room_size: int
    max_capacity: int
    seed_attendees: list[str]
    min_meaningful_size: int
    base_weights: WeightProfile
    influence_ranks: dict[str, float]
    topic_categories: list[str]
    exit_threshold_sustained: float
    exit_threshold_immediate: float
    exit_patience_ticks: int

    @classmethod
    def from_json(cls, path: str | Path) -> EventConfig:
        """Load an EventConfig from a JSON file on disk."""
        path = Path(path)
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return cls.from_dict(data)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EventConfig:
        """Construct an EventConfig from a plain dictionary."""
        weights = data["base_weights"]
        return cls(
            event_type=data["event_type"],
            ideal_room_size=data["ideal_room_size"],
            max_capacity=data["max_capacity"],
            seed_attendees=data.get("seed_attendees", []),
            min_meaningful_size=data.get("min_meaningful_size", 5),
            base_weights=WeightProfile(
                w_topic=weights["w_topic"],
                w_interaction=weights["w_interaction"],
                w_goal=weights["w_goal"],
                w_crowd=weights["w_crowd"],
            ),
            influence_ranks=data.get("influence_ranks", {}),
            topic_categories=data.get("topic_categories", []),
            exit_threshold_sustained=data.get("exit_threshold_sustained", 0.2),
            exit_threshold_immediate=data.get("exit_threshold_immediate", 0.1),
            exit_patience_ticks=data.get("exit_patience_ticks", 5),
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a plain dictionary for JSON persistence."""
        return {
            "event_type": self.event_type,
            "ideal_room_size": self.ideal_room_size,
            "max_capacity": self.max_capacity,
            "seed_attendees": self.seed_attendees,
            "min_meaningful_size": self.min_meaningful_size,
            "base_weights": {
                "w_topic": self.base_weights.w_topic,
                "w_interaction": self.base_weights.w_interaction,
                "w_goal": self.base_weights.w_goal,
                "w_crowd": self.base_weights.w_crowd,
            },
            "influence_ranks": self.influence_ranks,
            "topic_categories": self.topic_categories,
            "exit_threshold_sustained": self.exit_threshold_sustained,
            "exit_threshold_immediate": self.exit_threshold_immediate,
            "exit_patience_ticks": self.exit_patience_ticks,
        }

    def save_json(self, path: str | Path) -> None:
        """Write this config to a JSON file."""
        path = Path(path)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, indent=2)


@dataclass
class EventState:
    """Runtime state of the entire event simulation.

    Updated every tick. Captures current room composition, metrics,
    and simulation progress.
    """

    config: EventConfig
    current_tick: int = 0
    vibe: VibeState = VibeState.COLD
    room_size: int = 0
    total_admitted: int = 0
    total_rejected: int = 0
    total_exited: int = 0
    queue_remaining: int = 0
    overall_satisfaction: float = 0.5
    crowd_energy: float = 0.0
    active_conversations: int = 0
    active_groups: int = 0
    current_weights: WeightProfile | None = None

    def __post_init__(self) -> None:
        if self.current_weights is None:
            self.current_weights = WeightProfile(
                w_topic=self.config.base_weights.w_topic,
                w_interaction=self.config.base_weights.w_interaction,
                w_goal=self.config.base_weights.w_goal,
                w_crowd=self.config.base_weights.w_crowd,
            )

    def compute_crowd_energy(self) -> float:
        """CrowdEnergy = min(1.0, room_size / ideal_room_size)."""
        if self.config.ideal_room_size <= 0:
            return 0.0
        self.crowd_energy = min(1.0, self.room_size / self.config.ideal_room_size)
        return self.crowd_energy

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a plain dictionary."""
        return {
            "config": self.config.to_dict(),
            "current_tick": self.current_tick,
            "vibe": self.vibe.value,
            "room_size": self.room_size,
            "total_admitted": self.total_admitted,
            "total_rejected": self.total_rejected,
            "total_exited": self.total_exited,
            "queue_remaining": self.queue_remaining,
            "overall_satisfaction": self.overall_satisfaction,
            "crowd_energy": self.crowd_energy,
            "active_conversations": self.active_conversations,
            "active_groups": self.active_groups,
            "current_weights": {
                "w_topic": self.current_weights.w_topic,
                "w_interaction": self.current_weights.w_interaction,
                "w_goal": self.current_weights.w_goal,
                "w_crowd": self.current_weights.w_crowd,
            }
            if self.current_weights
            else None,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EventState:
        """Deserialize from a plain dictionary."""
        config = EventConfig.from_dict(data["config"])
        state = cls(config=config)
        state.current_tick = data.get("current_tick", 0)
        state.vibe = VibeState(data.get("vibe", "cold"))
        state.room_size = data.get("room_size", 0)
        state.total_admitted = data.get("total_admitted", 0)
        state.total_rejected = data.get("total_rejected", 0)
        state.total_exited = data.get("total_exited", 0)
        state.queue_remaining = data.get("queue_remaining", 0)
        state.overall_satisfaction = data.get("overall_satisfaction", 0.5)
        state.crowd_energy = data.get("crowd_energy", 0.0)
        state.active_conversations = data.get("active_conversations", 0)
        state.active_groups = data.get("active_groups", 0)
        cw = data.get("current_weights")
        if cw:
            state.current_weights = WeightProfile(
                w_topic=cw["w_topic"],
                w_interaction=cw["w_interaction"],
                w_goal=cw["w_goal"],
                w_crowd=cw["w_crowd"],
            )
        return state
