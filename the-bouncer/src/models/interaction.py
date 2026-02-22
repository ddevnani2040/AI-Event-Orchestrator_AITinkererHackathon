"""Interaction and conversation data models."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


class InteractionType(Enum):
    """Type of social interaction between agents."""

    APPROACH = "approach"
    CONVERSATION = "conversation"
    INTRODUCTION = "introduction"
    GROUP_JOIN = "group_join"
    GROUP_LEAVE = "group_leave"
    DECLINE = "decline"
    SPOTLIGHT_RESPONSE = "spotlight_response"
    EXIT = "exit"


@dataclass
class Interaction:
    """A single interaction event between agents.

    Represents one atomic social action that occurred during the simulation.
    Published to the event bus for other agents and observers to perceive.
    """

    interaction_id: str
    tick: int
    interaction_type: InteractionType
    initiator_id: str
    target_ids: list[str]
    topic: str = ""
    content: str = ""
    quality: float = 0.0  # 0.0 - 1.0 subjective quality rating
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a plain dictionary."""
        return {
            "interaction_id": self.interaction_id,
            "tick": self.tick,
            "interaction_type": self.interaction_type.value,
            "initiator_id": self.initiator_id,
            "target_ids": self.target_ids,
            "topic": self.topic,
            "content": self.content,
            "quality": self.quality,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Interaction:
        """Deserialize from a plain dictionary."""
        return cls(
            interaction_id=data["interaction_id"],
            tick=data["tick"],
            interaction_type=InteractionType(data["interaction_type"]),
            initiator_id=data["initiator_id"],
            target_ids=data["target_ids"],
            topic=data.get("topic", ""),
            content=data.get("content", ""),
            quality=data.get("quality", 0.0),
            metadata=data.get("metadata", {}),
        )


@dataclass
class ConversationRecord:
    """A full conversation between two agents over multiple turns.

    Tracks the complete exchange including topic, each message, and
    the assessed quality of the interaction.
    """

    conversation_id: str
    tick_started: int
    tick_ended: Optional[int] = None
    participant_ids: list[str] = field(default_factory=list)
    topic: str = ""
    messages: list[dict[str, str]] = field(
        default_factory=list
    )  # [{speaker_id, content, addressing}]
    quality: float = 0.0
    ended_by: Optional[str] = None  # agent_id who ended the conversation

    @property
    def duration(self) -> int:
        """Number of ticks the conversation lasted."""
        if self.tick_ended is None:
            return 0
        return self.tick_ended - self.tick_started

    @property
    def is_active(self) -> bool:
        """Whether this conversation is still ongoing."""
        return self.tick_ended is None

    def add_message(
        self, speaker_id: str, content: str, addressing: str = "group"
    ) -> None:
        """Append a message to the conversation."""
        self.messages.append(
            {
                "speaker_id": speaker_id,
                "content": content,
                "addressing": addressing,
            }
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a plain dictionary."""
        return {
            "conversation_id": self.conversation_id,
            "tick_started": self.tick_started,
            "tick_ended": self.tick_ended,
            "participant_ids": self.participant_ids,
            "topic": self.topic,
            "messages": self.messages,
            "quality": self.quality,
            "ended_by": self.ended_by,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ConversationRecord:
        """Deserialize from a plain dictionary."""
        return cls(
            conversation_id=data["conversation_id"],
            tick_started=data["tick_started"],
            tick_ended=data.get("tick_ended"),
            participant_ids=data.get("participant_ids", []),
            topic=data.get("topic", ""),
            messages=data.get("messages", []),
            quality=data.get("quality", 0.0),
            ended_by=data.get("ended_by"),
        )


@dataclass
class GroupConversation:
    """A multi-participant conversation (3-5 people).

    Extends ConversationRecord with group-specific mechanics like turn order,
    pass tracking, and sub-conversation detection.
    """

    conversation_id: str
    tick_started: int
    tick_ended: Optional[int] = None
    participant_ids: list[str] = field(default_factory=list)
    topic: str = ""
    messages: list[dict[str, str]] = field(default_factory=list)
    quality: float = 0.0
    ended_by: Optional[str] = None

    # Group-specific fields
    max_participants: int = 5
    turn_order: list[str] = field(default_factory=list)
    passes_this_round: dict[str, int] = field(
        default_factory=dict
    )  # agent_id -> pass count
    sub_conversations: list[tuple[str, str, int]] = field(
        default_factory=list
    )  # (agent_a, agent_b, consecutive_turns)

    @property
    def size(self) -> int:
        """Number of current participants."""
        return len(self.participant_ids)

    @property
    def is_full(self) -> bool:
        """Whether the group has reached max capacity."""
        return self.size >= self.max_participants

    @property
    def is_active(self) -> bool:
        """Whether this group conversation is still ongoing."""
        return self.tick_ended is None

    def add_participant(self, agent_id: str) -> bool:
        """Add a participant to the group. Returns False if full."""
        if self.is_full or agent_id in self.participant_ids:
            return False
        self.participant_ids.append(agent_id)
        self.passes_this_round[agent_id] = 0
        return True

    def remove_participant(self, agent_id: str) -> None:
        """Remove a participant from the group."""
        if agent_id in self.participant_ids:
            self.participant_ids.remove(agent_id)
        self.passes_this_round.pop(agent_id, None)

    def add_message(
        self, speaker_id: str, content: str, addressing: str = "group"
    ) -> None:
        """Append a message to the group conversation."""
        self.messages.append(
            {
                "speaker_id": speaker_id,
                "content": content,
                "addressing": addressing,
            }
        )

    def record_pass(self, agent_id: str) -> None:
        """Record that an agent passed their turn (listening)."""
        self.passes_this_round[agent_id] = (
            self.passes_this_round.get(agent_id, 0) + 1
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a plain dictionary."""
        return {
            "conversation_id": self.conversation_id,
            "tick_started": self.tick_started,
            "tick_ended": self.tick_ended,
            "participant_ids": self.participant_ids,
            "topic": self.topic,
            "messages": self.messages,
            "quality": self.quality,
            "ended_by": self.ended_by,
            "max_participants": self.max_participants,
            "turn_order": self.turn_order,
            "passes_this_round": self.passes_this_round,
            "sub_conversations": [list(sc) for sc in self.sub_conversations],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> GroupConversation:
        """Deserialize from a plain dictionary."""
        return cls(
            conversation_id=data["conversation_id"],
            tick_started=data["tick_started"],
            tick_ended=data.get("tick_ended"),
            participant_ids=data.get("participant_ids", []),
            topic=data.get("topic", ""),
            messages=data.get("messages", []),
            quality=data.get("quality", 0.0),
            ended_by=data.get("ended_by"),
            max_participants=data.get("max_participants", 5),
            turn_order=data.get("turn_order", []),
            passes_this_round=data.get("passes_this_round", {}),
            sub_conversations=[
                tuple(sc) for sc in data.get("sub_conversations", [])
            ],
        )
