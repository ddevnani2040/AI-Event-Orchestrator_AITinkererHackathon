"""Conversation engine for The Bouncer -- handles 1-on-1 and group conversations.

Each Conversation object tracks participants, message history, turn management,
and group dynamics. The engine generates dialog through Claude API calls using
the converse.md prompt template.

Group conversations:
- Max 5 participants; attempts to add beyond that are silently rejected.
- Round-robin turns with random order each round.
- Introverts can pass (probability scales with group size).
- Addressing system: "group", "specific:<agent_id>", "responding_to:<agent_id>"
"""

from __future__ import annotations

import json
import logging
import random
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from src.api.claude_client import ClaudeClient, ModelTier
from src.api.prompts import PromptLoader
from src.core.event_bus import EventBus, Event, EventType

if TYPE_CHECKING:
    from src.agents.attendee_agent import AttendeeAgent

logger = logging.getLogger(__name__)

# Shared prompt loader
_prompt_loader = PromptLoader()

# Introvert pass probability by group size (from AGENT.md)
INTROVERT_PASS_PROBABILITY = {
    2: 0.0,   # 1-on-1 -- never pass
    3: 0.20,
    4: 0.35,
    5: 0.50,
}

MAX_GROUP_SIZE = 5
MAX_TURNS_1ON1 = 6
MAX_TURNS_GROUP = 10


@dataclass
class ConversationMessage:
    """A single message in a conversation."""

    speaker_id: str
    speaker_name: str
    message: str
    intent: str  # greeting, question, share, respond, joke, agree, challenge, introduce, farewell, listen
    addressing: str  # "group", "specific:<id>", "responding_to:<id>"
    turn_number: int
    satisfaction_with_exchange: float = 0.5
    pass_turn: bool = False
    suggest_topic: str | None = None


class Conversation:
    """Manages a single conversation between 2-5 agents.

    Handles turn order (randomized round-robin), introvert pass logic,
    message generation via Claude, and participant management.
    """

    def __init__(
        self,
        conversation_id: str,
        participants: list[str],
        bus: EventBus,
        topic: str | None = None,
        is_introduction: bool = False,
        introducer_id: str | None = None,
    ) -> None:
        self.id = conversation_id
        self.participants: list[str] = list(participants)
        self.bus = bus
        self.topic = topic
        self.messages: list[ConversationMessage] = []
        self.turn_index: int = 0
        self.round_number: int = 0
        self.active: bool = True
        self.is_introduction = is_introduction
        self.introducer_id = introducer_id

        # Set max turns based on conversation type
        self.max_turns = MAX_TURNS_GROUP if len(participants) > 2 else MAX_TURNS_1ON1

        # Track per-round order (shuffled each round)
        self._current_round_order: list[str] = []
        self._round_position: int = 0
        self._shuffle_round_order()

    @property
    def is_group(self) -> bool:
        """Whether this is a group conversation (3+ participants)."""
        return len(self.participants) >= 3

    @property
    def group_size(self) -> int:
        """Number of current participants."""
        return len(self.participants)

    @property
    def total_turns(self) -> int:
        """Total number of messages exchanged so far."""
        return len(self.messages)

    @property
    def is_opening(self) -> bool:
        """Whether this is the first turn of the conversation."""
        return self.total_turns == 0

    def _shuffle_round_order(self) -> None:
        """Randomize the speaking order for a new round."""
        self._current_round_order = list(self.participants)
        random.shuffle(self._current_round_order)
        self._round_position = 0
        self.round_number += 1

    def get_current_speaker_id(self) -> str | None:
        """Get the agent_id of whoever should speak next.

        Returns None if the conversation has ended or is at max turns.
        """
        if not self.active or self.total_turns >= self.max_turns:
            return None

        if self._round_position >= len(self._current_round_order):
            self._shuffle_round_order()

        # Ensure the speaker is still a participant (they might have left)
        while self._round_position < len(self._current_round_order):
            speaker = self._current_round_order[self._round_position]
            if speaker in self.participants:
                return speaker
            self._round_position += 1

        # All speakers in this round have left; start a new round
        if len(self.participants) >= 2:
            self._shuffle_round_order()
            return self._current_round_order[0] if self._current_round_order else None
        return None

    def advance_speaker(self) -> None:
        """Move to the next speaker in the round-robin."""
        self._round_position += 1
        if self._round_position >= len(self._current_round_order):
            self._shuffle_round_order()

    async def next_turn(
        self,
        agent: AttendeeAgent,
        claude: ClaudeClient,
        all_agents: dict[str, AttendeeAgent] | None = None,
    ) -> ConversationMessage | None:
        """Generate the next message from the current speaker.

        Uses prompts/converse.md with the speaker's personality and
        conversation context. For introverts in groups, may return a
        pass-turn message.

        Args:
            agent: The AttendeeAgent who is speaking this turn.
            claude: Claude API client for generating the message.
            all_agents: Dict of all agents keyed by ID, for looking up
                        participant info. Optional.

        Returns:
            ConversationMessage with the generated dialog, or None if
            the conversation is over.
        """
        if not self.active:
            return None

        state = agent.state
        profile = state.profile

        # Check introvert pass probability for group conversations
        if self.is_group and profile.personality_type.value == "introvert":
            pass_prob = INTROVERT_PASS_PROBABILITY.get(self.group_size, 0.50)
            if random.random() < pass_prob:
                pass_msg = ConversationMessage(
                    speaker_id=agent.agent_id,
                    speaker_name=profile.name,
                    message="",
                    intent="listen",
                    addressing="group",
                    turn_number=self.total_turns,
                    satisfaction_with_exchange=0.4,
                    pass_turn=True,
                )
                self.messages.append(pass_msg)
                self.turn_index += 1
                self.advance_speaker()
                return pass_msg

        # Build participant info for the prompt
        participants_info = self._build_participants_info(agent, all_agents)

        # Build message history for the prompt
        message_history = self._build_message_history()

        # Build goals progress string
        goals_progress_lines = []
        for goal in profile.goals:
            progress = state.goals_progress.get(goal, 0.0)
            goals_progress_lines.append(f"- {goal}: {progress:.0%}")
        goals_progress_str = "\n".join(goals_progress_lines) if goals_progress_lines else "No goals set."

        # Load and fill the converse prompt template
        prompt_vars = {
            "agent_name": profile.name,
            "agent_id": agent.agent_id,
            "personality_type": profile.personality_type.value,
            "conversation_style": profile.conversation_style.value,
            "interests": ", ".join(profile.interests),
            "bio": profile.bio,
            "goals": ", ".join(profile.goals),
            "satisfaction": f"{state.satisfaction:.2f}",
            "energy": f"{state.energy:.2f}",
            "mood": state.mood,
            "conversation_id": self.id,
            "is_group": str(self.is_group).lower(),
            "participant_count": str(self.group_size),
            "current_topic": self.topic or "general conversation",
            "turn_number": str(self.total_turns),
            "is_opening": str(self.is_opening).lower(),
            "is_introduction": str(self.is_introduction).lower(),
            "introducer_name": self._get_introducer_name(all_agents),
            "participants": participants_info,
            "message_history": message_history,
            "goals_progress": goals_progress_str,
        }

        prompt = _prompt_loader.load("attendee", "converse", prompt_vars)

        # Call Claude (Sonnet for conversations)
        response = await claude.complete(
            tier=ModelTier.REASONING,
            system="You are a simulation agent in a networking event. Respond with valid JSON.",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=500,
        )

        parsed = _parse_conversation_response(response)
        if not parsed:
            # Fallback: generate a minimal message
            parsed = {
                "message": "That's interesting, tell me more.",
                "intent": "listen",
                "addressing": "group" if self.is_group else f"specific:{self.participants[0]}",
                "satisfaction_with_exchange": 0.5,
                "pass_turn": False,
                "suggest_topic": None,
            }

        msg = ConversationMessage(
            speaker_id=agent.agent_id,
            speaker_name=profile.name,
            message=parsed.get("message", ""),
            intent=parsed.get("intent", "respond"),
            addressing=parsed.get("addressing", "group"),
            turn_number=self.total_turns,
            satisfaction_with_exchange=parsed.get("satisfaction_with_exchange", 0.5),
            pass_turn=parsed.get("pass_turn", False),
            suggest_topic=parsed.get("suggest_topic"),
        )

        self.messages.append(msg)
        self.turn_index += 1

        # Update topic if a new one was suggested
        if msg.suggest_topic:
            self.topic = msg.suggest_topic

        # Emit conversation message event
        turn_event = Event(
            type=EventType.CONVERSATION_MESSAGE,
            tick=agent._current_tick,
            timestamp=datetime.now(timezone.utc),
            source=agent.agent_id,
            data={
                "conversation_id": self.id,
                "message": msg.message,
                "intent": msg.intent,
                "addressing": msg.addressing,
                "turn_number": msg.turn_number,
                "participants": list(self.participants),
                "topic": self.topic,
                "pass_turn": msg.pass_turn,
                "satisfaction_with_exchange": msg.satisfaction_with_exchange,
            },
        )
        self.bus.publish(turn_event)

        self.advance_speaker()

        # Check if we've hit max turns
        if self.total_turns >= self.max_turns:
            self.active = False

        return msg

    def add_participant(self, agent_id: str) -> bool:
        """Add someone to the conversation (group formation).

        Returns True if successfully added, False if at max capacity
        or agent is already in the conversation.
        """
        if len(self.participants) >= MAX_GROUP_SIZE:
            return False
        if agent_id in self.participants:
            return False

        self.participants.append(agent_id)
        if len(self.participants) > 2:
            self.max_turns = MAX_TURNS_GROUP

        logger.info(
            "Agent %s joined conversation %s (now %d participants)",
            agent_id, self.id, len(self.participants),
        )
        return True

    def remove_participant(self, agent_id: str) -> None:
        """Remove someone from the conversation.

        If group drops to 1 person, the conversation ends.
        """
        if agent_id in self.participants:
            self.participants.remove(agent_id)
            logger.info(
                "Agent %s left conversation %s (%d remaining)",
                agent_id, self.id, len(self.participants),
            )

            if len(self.participants) < 2:
                self.active = False
                logger.info("Conversation %s ended (< 2 participants)", self.id)

    def end(self) -> None:
        """End the conversation."""
        self.active = False

    def get_summary(self) -> dict:
        """Get a summary of the conversation for agent reflection."""
        total_satisfaction = 0.0
        msg_count = 0

        for msg in self.messages:
            if not msg.pass_turn:
                msg_count += 1
                total_satisfaction += msg.satisfaction_with_exchange

        avg_satisfaction = total_satisfaction / msg_count if msg_count > 0 else 0.5

        topics_discussed = set()
        for msg in self.messages:
            if msg.suggest_topic:
                topics_discussed.add(msg.suggest_topic)

        return {
            "conversation_id": self.id,
            "partner_ids": list(self.participants),
            "topic": self.topic,
            "topics_discussed": list(topics_discussed),
            "messages_exchanged": msg_count,
            "satisfaction_with_exchange": avg_satisfaction,
            "was_group": self.is_group,
            "total_turns": self.total_turns,
        }

    def _build_participants_info(
        self,
        speaking_agent: AttendeeAgent,
        all_agents: dict[str, AttendeeAgent] | None,
    ) -> str:
        """Build participant info block for the prompt."""
        lines = []
        for pid in self.participants:
            if pid == speaking_agent.agent_id:
                continue

            if all_agents and pid in all_agents:
                other = all_agents[pid]
                other_profile = other.state.profile
                rapport = speaking_agent.state.people_met.get(pid, 0.0)
                known_interests = ", ".join(other_profile.interests[:3])
                notes = f"{other_profile.title} at {other_profile.company}"
                lines.append(
                    f"- **{other_profile.name}** ({other_profile.personality_type.value})\n"
                    f"  - Known interests: {known_interests}\n"
                    f"  - Your rapport with them: {rapport:.1f}\n"
                    f"  - What you know about them: {notes}"
                )
            else:
                rapport = speaking_agent.state.people_met.get(pid, 0.0)
                lines.append(
                    f"- **{pid}** (unknown)\n"
                    f"  - Known interests: unknown\n"
                    f"  - Your rapport with them: {rapport:.1f}\n"
                    f"  - What you know about them: (just met)"
                )

        return "\n".join(lines) if lines else "(No other participants found)"

    def _build_message_history(self) -> str:
        """Build message history block for the prompt."""
        if not self.messages:
            return "(This is the start of the conversation)"

        lines = []
        for msg in self.messages[-10:]:
            addressing_str = ""
            if msg.addressing and msg.addressing != "group":
                addressing_str = f" (to {msg.addressing})"

            if msg.pass_turn:
                lines.append(
                    f"**{msg.speaker_name}**{addressing_str}: *listens attentively*"
                )
            else:
                lines.append(
                    f"**{msg.speaker_name}**{addressing_str}: {msg.message}"
                )

        return "\n".join(lines)

    def _get_introducer_name(
        self, all_agents: dict[str, AttendeeAgent] | None
    ) -> str:
        """Get the name of the introducer, if this is an introduction."""
        if not self.is_introduction or not self.introducer_id:
            return "N/A"
        if all_agents and self.introducer_id in all_agents:
            return all_agents[self.introducer_id].state.profile.name
        return self.introducer_id


def create_conversation(
    participants: list[str],
    bus: EventBus,
    topic: str | None = None,
    is_introduction: bool = False,
    introducer_id: str | None = None,
) -> Conversation:
    """Factory function to create a new Conversation with a unique ID."""
    conversation_id = f"conv_{uuid.uuid4().hex[:8]}"
    return Conversation(
        conversation_id=conversation_id,
        participants=participants,
        bus=bus,
        topic=topic,
        is_introduction=is_introduction,
        introducer_id=introducer_id,
    )


def _parse_conversation_response(response: str) -> dict | None:
    """Parse a Claude conversation response into a structured dict."""
    cleaned = response.strip()

    if cleaned.startswith("```"):
        try:
            first_nl = cleaned.index("\n")
        except ValueError:
            return None
        last_fence = cleaned.rfind("```")
        if last_fence > first_nl:
            cleaned = cleaned[first_nl + 1 : last_fence].strip()

    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            try:
                return json.loads(cleaned[start : end + 1])
            except json.JSONDecodeError:
                pass
        logger.warning("Failed to parse conversation response: %s...", cleaned[:200])
        return None
