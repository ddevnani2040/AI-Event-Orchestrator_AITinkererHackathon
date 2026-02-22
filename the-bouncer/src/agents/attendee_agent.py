"""Attendee Agent -- fully autonomous agent representing one person at the event.

Each instance runs the four-phase decision loop every tick:
    PERCEIVE (Haiku) -> EVALUATE (Sonnet) -> ACT (varies) -> REFLECT (Haiku)

Personality, energy, satisfaction, and goals drive all decisions. No external
system tells the agent what to do. Social dynamics (extrovert pulling in
introverts, making introductions) emerge from personality logic.
"""

from __future__ import annotations

import json
import logging
import random
from datetime import datetime, timezone
from typing import Any, TYPE_CHECKING

from src.agents.base_agent import BaseAgent, ReasoningTrace
from src.agents.conversation import (
    Conversation,
    ConversationMessage,
    create_conversation,
)
from src.api.claude_client import ClaudeClient, ModelTier
from src.core.event_bus import EventBus, Event, EventType
from src.models.attendee import (
    AttendeeProfile,
    AttendeeState,
    AttendeeStatus,
    PersonalityType,
)

if TYPE_CHECKING:
    from src.agents.agent_pool import AgentPool

logger = logging.getLogger(__name__)

# Energy costs per action (from AGENT.md)
ENERGY_COST = {
    "approach": {"extrovert": 0.02, "introvert": 0.05, "ambivert": 0.04},
    "join_group": {"extrovert": 0.08, "introvert": 0.12, "ambivert": 0.10},
    "continue_conversation": 0.03,
    "make_introduction": 0.10,
    "pull_in_wallflower": 0.05,
    "respond_to_spotlight": {"extrovert": 0.05, "introvert": 0.10, "ambivert": 0.07},
    "idle": -0.05,  # Recovery
    "wander": 0.0,
    "scan_room": 0.0,
}

APPROACH_COOLDOWN_TICKS = 3
IDLE_SATISFACTION_DECAY_THRESHOLD = 5
IDLE_SATISFACTION_DECAY_RATE = 0.03

LOCATIONS = [
    "near_stage", "bar", "corner_left", "corner_right",
    "center", "entrance", "lounge", "standing_tables",
]


class AttendeeAgent(BaseAgent):
    """Fully autonomous attendee agent.

    Each attendee has a static profile (personality, interests, goals) and
    dynamic state (satisfaction, energy, mood) that evolves every tick through
    the perceive-evaluate-act-reflect loop.
    """

    def __init__(
        self,
        state: AttendeeState,
        bus: EventBus,
        claude_client: ClaudeClient,
        pool: AgentPool | None = None,
    ) -> None:
        super().__init__(
            agent_id=state.profile.id,
            agent_type="attendee",
            bus=bus,
            claude_client=claude_client,
        )
        self.state = state
        self.pool = pool
        self._current_tick: int = 0

        # Active conversation reference
        self.current_conversation: Conversation | None = None

        # Perception / evaluation / reflection outputs from the latest tick
        self._perception: dict = {}
        self._evaluation: dict = {}
        self._reflection: dict = {}

        # Pending approach from another agent (set by pool)
        self.pending_approach_from: str | None = None
        # Whether this agent is being spotlighted this tick
        self.spotlight_active: bool = False

        # Initialize goals progress if empty
        for goal in state.profile.goals:
            if goal not in state.goals_progress:
                state.goals_progress[goal] = 0.0

    @property
    def personality(self) -> str:
        return self.state.profile.personality_type.value

    @property
    def is_in_conversation(self) -> bool:
        return (
            self.current_conversation is not None
            and self.current_conversation.active
        )

    def _event_phase(self) -> str:
        if self.state.total_event_ticks <= 0:
            return "early"
        progress = self._current_tick / self.state.total_event_ticks
        if progress < 0.25:
            return "early"
        elif progress < 0.75:
            return "mid"
        return "late"

    async def tick(self, tick_number: int) -> None:
        """Execute one full decision loop: perceive -> evaluate -> act -> reflect."""
        if not self._active:
            return

        self._current_tick = tick_number
        self.state.tick_number = tick_number

        # Decrement approach cooldowns
        expired = [aid for aid, t in self.state.approach_cooldown.items() if t <= 1]
        for aid in expired:
            del self.state.approach_cooldown[aid]
        for aid in list(self.state.approach_cooldown.keys()):
            if aid not in expired:
                self.state.approach_cooldown[aid] -= 1

        try:
            self._perception = await self._perceive(tick_number)
            self._evaluation = await self._evaluate(tick_number)
            action_result = await self._act(tick_number)
            self._reflection = await self._reflect(tick_number, action_result)
            self._apply_reflection(tick_number)
        except Exception:
            logger.exception("Agent %s failed during tick %d", self.agent_id, tick_number)

    # ---------------------------------------------------------------
    # Phase 1: PERCEIVE (Haiku)
    # ---------------------------------------------------------------

    async def _perceive(self, tick: int) -> dict:
        events = self._get_events_since_tick(max(0, tick - 2))

        last_known = {
            "free_agents": self._perception.get("free_agents", []),
            "ongoing_conversations": self._perception.get("ongoing_conversations", []),
            "current_topic": self._perception.get("current_topic"),
            "wallflowers": self._perception.get("wallflowers", []),
        }

        people_met_lines = [
            f"  - {pid} (rapport: {rap:.1f})"
            for pid, rap in self.state.people_met.items()
        ]
        people_met_summary = "\n".join(people_met_lines) if people_met_lines else "No one yet."

        current_activity = "idle"
        if self.is_in_conversation:
            partners = [p for p in self.current_conversation.participants if p != self.agent_id]
            current_activity = f"in conversation with {', '.join(partners)}"

        prompt_vars = {
            "agent_name": self.state.profile.name,
            "agent_id": self.agent_id,
            "personality_type": self.personality,
            "current_location": self.state.location,
            "tick_number": str(tick),
            "total_event_ticks": str(self.state.total_event_ticks),
            "event_phase": self._event_phase(),
            "people_met_summary": people_met_summary,
            "current_activity": current_activity,
            "last_action": self.state.last_action or "none",
            "bus_messages": self._format_events_for_prompt(events),
            "last_known_state": json.dumps(last_known, indent=2),
        }

        prompt = self.prompts.load("attendee", "perceive", prompt_vars)
        response = await self._call_claude(prompt, tier=ModelTier.FAST, max_tokens=800)
        perception = self._parse_json_response(response)

        self._add_trace(ReasoningTrace(
            agent_id=self.agent_id, agent_type="attendee", tick=tick,
            timestamp=datetime.now(timezone.utc).isoformat(),
            phase="perceive",
            inputs={"bus_event_count": len(events)},
            output=perception,
        ))
        return perception

    # ---------------------------------------------------------------
    # Phase 2: EVALUATE (Sonnet)
    # ---------------------------------------------------------------

    async def _evaluate(self, tick: int) -> dict:
        profile = self.state.profile

        goals_progress_lines = [
            f"- {g}: {self.state.goals_progress.get(g, 0.0):.0%}"
            for g in profile.goals
        ]

        people_met_lines = [
            f"- {pid}: rapport {rap:.1f}" for pid, rap in self.state.people_met.items()
        ]

        cooldown_lines = [
            f"- {pid}: {t} ticks remaining"
            for pid, t in self.state.approach_cooldown.items()
        ]

        conv_summary = "Not currently in a conversation."
        if self.is_in_conversation:
            conv = self.current_conversation
            partners = [p for p in conv.participants if p != self.agent_id]
            conv_summary = (
                f"In {'group' if conv.is_group else '1-on-1'} conversation "
                f"(ID: {conv.id}) with {', '.join(partners)}. "
                f"Topic: {conv.topic or 'general'}. "
                f"Turns so far: {conv.total_turns}/{conv.max_turns}."
            )

        if self.pending_approach_from:
            conv_summary += (
                f"\n\nSOMEONE IS APPROACHING YOU: {self.pending_approach_from} "
                f"wants to start a conversation with you."
            )

        if self.spotlight_active:
            conv_summary += (
                "\n\nYOU ARE BEING SPOTLIGHTED BY THE DJ. Respond to the spotlight."
            )

        prompt_vars = {
            "agent_name": profile.name,
            "agent_id": self.agent_id,
            "personality_type": self.personality,
            "conversation_style": profile.conversation_style.value,
            "interests": ", ".join(profile.interests),
            "bio": profile.bio,
            "goals": ", ".join(profile.goals),
            "satisfaction": f"{self.state.satisfaction:.2f}",
            "energy": f"{self.state.energy:.2f}",
            "mood": self.state.mood,
            "current_location": self.state.location,
            "group_fatigue": f"{self.state.group_fatigue:.2f}",
            "consecutive_idle_ticks": str(self.state.consecutive_idle_ticks),
            "ticks_at_low_satisfaction": str(self.state.ticks_at_low_satisfaction),
            "tick_number": str(tick),
            "total_event_ticks": str(self.state.total_event_ticks),
            "event_phase": self._event_phase(),
            "goals_progress": "\n".join(goals_progress_lines),
            "people_met_details": "\n".join(people_met_lines) if people_met_lines else "No one yet.",
            "approach_cooldown_list": "\n".join(cooldown_lines) if cooldown_lines else "None.",
            "current_conversation_summary": conv_summary,
            "perception_output": json.dumps(self._perception, indent=2),
        }

        prompt = self.prompts.load("attendee", "evaluate", prompt_vars)
        response = await self._call_claude(prompt, tier=ModelTier.REASONING, max_tokens=600)
        evaluation = self._parse_json_response(response)

        valid_actions = {
            "scan_room", "approach", "join_group", "continue_conversation",
            "end_conversation", "decline_approach", "make_introduction",
            "pull_in_wallflower", "wander", "idle", "respond_to_spotlight",
            "exit_event",
        }

        action = evaluation.get("action", "idle")
        if action not in valid_actions:
            evaluation["action"] = "idle"

        confidence = evaluation.get("confidence", 0.5)
        if confidence < 0.3 and action not in ("idle", "scan_room"):
            evaluation["action"] = "scan_room"

        self._add_trace(ReasoningTrace(
            agent_id=self.agent_id, agent_type="attendee", tick=tick,
            timestamp=datetime.now(timezone.utc).isoformat(),
            phase="evaluate",
            inputs={"satisfaction": self.state.satisfaction, "energy": self.state.energy, "mood": self.state.mood},
            output=evaluation,
            confidence=confidence,
            alternatives_considered=evaluation.get("alternatives", []),
        ))
        return evaluation

    # ---------------------------------------------------------------
    # Phase 3: ACT
    # ---------------------------------------------------------------

    async def _act(self, tick: int) -> str:
        action = self._evaluation.get("action", "idle")
        target = self._evaluation.get("target")

        handlers = {
            "scan_room": self._act_scan_room,
            "approach": lambda t: self._act_approach(t, target),
            "join_group": lambda t: self._act_join_group(t, target),
            "continue_conversation": self._act_continue_conversation,
            "end_conversation": self._act_end_conversation,
            "decline_approach": lambda t: self._act_decline_approach(t, target),
            "make_introduction": lambda t: self._act_make_introduction(t, target),
            "pull_in_wallflower": lambda t: self._act_pull_in_wallflower(t, target),
            "wander": lambda t: self._act_wander(t, target),
            "idle": self._act_idle,
            "respond_to_spotlight": self._act_respond_to_spotlight,
            "exit_event": lambda t: self._act_exit(t, "chose_to_leave"),
        }

        handler = handlers.get(action, self._act_idle)
        try:
            result = await handler(tick)
        except Exception:
            logger.exception("Agent %s failed action %s", self.agent_id, action)
            result = f"action_failed: {action}"

        self.state.last_action = action

        self._add_trace(ReasoningTrace(
            agent_id=self.agent_id, agent_type="attendee", tick=tick,
            timestamp=datetime.now(timezone.utc).isoformat(),
            phase="act",
            inputs={"action": action, "target": target},
            output={"result": result},
        ))
        return result

    async def _act_scan_room(self, tick: int) -> str:
        self._emit_event(EventType.AGENT_IDLE, {
            "agent_id": self.agent_id,
            "idle_ticks": self.state.consecutive_idle_ticks,
            "mood": self.state.mood,
        }, tick)
        self.state.consecutive_idle_ticks += 1
        return "scanned room"

    async def _act_approach(self, tick: int, target: str | None) -> str:
        if not target:
            return "no target to approach"
        if target in self.state.approach_cooldown:
            return f"cannot approach {target}: cooldown active"

        cost = ENERGY_COST["approach"].get(self.personality, 0.05)
        self.state.energy = self._clamp(self.state.energy - cost, 0.0, 1.0)

        conv = create_conversation(
            participants=[self.agent_id, target],
            bus=self.bus,
            topic=self._pick_conversation_topic(target),
        )
        self.current_conversation = conv
        self.state.current_conversation_id = conv.id
        self.state.consecutive_idle_ticks = 0

        self._emit_event(EventType.CONVERSATION_STARTED, {
            "initiator_id": self.agent_id,
            "target_id": target,
            "conversation_id": conv.id,
            "opening_line": f"{self.state.profile.name} approaches {target}",
            "reason": self._evaluation.get("reason", ""),
        }, tick)

        if self.pool:
            self.pool.register_conversation(conv)
            target_agent = self.pool.get_attendee(target)
            if target_agent:
                target_agent.current_conversation = conv
                target_agent.state.current_conversation_id = conv.id
                target_agent.state.consecutive_idle_ticks = 0

        all_agents = self.pool.agents if self.pool else None
        await conv.next_turn(self, self.claude, all_agents)

        if target not in self.state.people_met:
            self.state.people_met[target] = 0.1

        return f"approached {target}, started conversation {conv.id}"

    async def _act_join_group(self, tick: int, target: str | None) -> str:
        if not target or not self.pool:
            return "no conversation to join"

        conv = self.pool.get_conversation(target)
        if not conv or not conv.active:
            return f"conversation {target} not found or inactive"
        if not conv.add_participant(self.agent_id):
            return f"could not join conversation {target}"

        cost = ENERGY_COST["join_group"].get(self.personality, 0.10)
        self.state.energy = self._clamp(self.state.energy - cost, 0.0, 1.0)

        self.current_conversation = conv
        self.state.current_conversation_id = conv.id
        self.state.consecutive_idle_ticks = 0

        self._emit_event(EventType.AGENT_JOINED_GROUP, {
            "agent_id": self.agent_id,
            "conversation_id": conv.id,
            "response": f"{self.state.profile.name} joins the conversation",
        }, tick)

        for pid in conv.participants:
            if pid != self.agent_id and pid not in self.state.people_met:
                self.state.people_met[pid] = 0.05

        return f"joined conversation {conv.id}"

    async def _act_continue_conversation(self, tick: int) -> str:
        if not self.is_in_conversation:
            return "not in a conversation"

        self.state.energy = self._clamp(
            self.state.energy - ENERGY_COST["continue_conversation"], 0.0, 1.0
        )
        self.state.consecutive_idle_ticks = 0

        all_agents = self.pool.agents if self.pool else None
        msg = await self.current_conversation.next_turn(self, self.claude, all_agents)
        if not msg:
            return "conversation has ended (max turns)"
        return f"continued conversation {self.current_conversation.id}: {msg.intent}"

    async def _act_end_conversation(self, tick: int) -> str:
        if not self.is_in_conversation:
            return "not in a conversation"

        conv = self.current_conversation
        conv_id = conv.id
        partners = [p for p in conv.participants if p != self.agent_id]

        for pid in partners:
            self.state.approach_cooldown[pid] = APPROACH_COOLDOWN_TICKS

        summary = conv.get_summary()
        self._emit_event(EventType.CONVERSATION_ENDED, {
            "agent_id": self.agent_id,
            "conversation_id": conv_id,
            "reason": self._evaluation.get("reason", "ended naturally"),
            "satisfaction_delta": summary.get("satisfaction_with_exchange", 0.5),
        }, tick)

        conv.remove_participant(self.agent_id)
        self.current_conversation = None
        self.state.current_conversation_id = None

        if self.pool:
            for pid in partners:
                partner = self.pool.get_attendee(pid)
                if partner and not conv.active:
                    partner.current_conversation = None
                    partner.state.current_conversation_id = None

        return f"ended conversation {conv_id}"

    async def _act_decline_approach(self, tick: int, target: str | None) -> str:
        declined_from = target or self.pending_approach_from
        if not declined_from:
            return "no approach to decline"

        self._emit_event(EventType.CONVERSATION_ENDED, {
            "agent_id": self.agent_id,
            "declined_from": declined_from,
            "reason": self._evaluation.get("reason", "not interested right now"),
        }, tick)

        self.pending_approach_from = None
        return f"declined approach from {declined_from}"

    async def _act_make_introduction(self, tick: int, target: str | list | None) -> str:
        if not target or not isinstance(target, list) or len(target) < 2:
            return "invalid introduction target"

        person_a, person_b = target[0], target[1]
        self.state.energy = self._clamp(
            self.state.energy - ENERGY_COST["make_introduction"], 0.0, 1.0
        )

        conv = create_conversation(
            participants=[self.agent_id, person_a, person_b],
            bus=self.bus,
            topic=self._evaluation.get("reason", "shared interests"),
            is_introduction=True,
            introducer_id=self.agent_id,
        )

        self.current_conversation = conv
        self.state.current_conversation_id = conv.id
        self.state.consecutive_idle_ticks = 0

        self._emit_event(EventType.INTRODUCTION_MADE, {
            "introducer_id": self.agent_id,
            "person_a_id": person_a,
            "person_b_id": person_b,
            "reason": self._evaluation.get("reason", "shared interests"),
        }, tick)

        if self.pool:
            self.pool.register_conversation(conv)
            for pid in [person_a, person_b]:
                other = self.pool.get_attendee(pid)
                if other:
                    other.current_conversation = conv
                    other.state.current_conversation_id = conv.id
                    other.state.consecutive_idle_ticks = 0

        for pid in [person_a, person_b]:
            if pid not in self.state.people_met:
                self.state.people_met[pid] = 0.1

        self.state.satisfaction = self._clamp(self.state.satisfaction + 0.15, 0.0, 1.0)
        return f"introduced {person_a} to {person_b}"

    async def _act_pull_in_wallflower(self, tick: int, target: str | None) -> str:
        if not target:
            return "no wallflower to approach"

        self.state.energy = self._clamp(
            self.state.energy - ENERGY_COST["pull_in_wallflower"], 0.0, 1.0
        )

        conv = create_conversation(
            participants=[self.agent_id, target],
            bus=self.bus,
            topic=self._pick_conversation_topic(target),
        )
        self.current_conversation = conv
        self.state.current_conversation_id = conv.id
        self.state.consecutive_idle_ticks = 0

        self._emit_event(EventType.CONVERSATION_STARTED, {
            "initiator_id": self.agent_id,
            "target_id": target,
            "conversation_id": conv.id,
            "opening_line": f"{self.state.profile.name} approaches {target} (wallflower rescue)",
            "reason": "noticed them standing alone",
        }, tick)

        if self.pool:
            self.pool.register_conversation(conv)
            target_agent = self.pool.get_attendee(target)
            if target_agent:
                target_agent.current_conversation = conv
                target_agent.state.current_conversation_id = conv.id
                target_agent.state.consecutive_idle_ticks = 0
                target_agent.state.satisfaction = self._clamp(
                    target_agent.state.satisfaction + 0.10, 0.0, 1.0
                )

        if target not in self.state.people_met:
            self.state.people_met[target] = 0.15

        all_agents = self.pool.agents if self.pool else None
        await conv.next_turn(self, self.claude, all_agents)
        return f"pulled in wallflower {target}"

    async def _act_wander(self, tick: int, target: str | None) -> str:
        new_location = target if target and target in LOCATIONS else random.choice(LOCATIONS)
        self.state.location = new_location
        self.state.consecutive_idle_ticks += 1

        self._emit_event(EventType.AGENT_IDLE, {
            "agent_id": self.agent_id,
            "idle_ticks": self.state.consecutive_idle_ticks,
            "mood": self.state.mood,
            "action": "wander",
            "new_location": new_location,
        }, tick)
        return f"wandered to {new_location}"

    async def _act_idle(self, tick: int) -> str:
        recovery = abs(ENERGY_COST["idle"])
        self.state.energy = self._clamp(self.state.energy + recovery, 0.0, 1.0)
        self.state.consecutive_idle_ticks += 1

        self._emit_event(EventType.AGENT_IDLE, {
            "agent_id": self.agent_id,
            "idle_ticks": self.state.consecutive_idle_ticks,
            "mood": self.state.mood,
        }, tick)
        return "idled (energy recovery)"

    async def _act_respond_to_spotlight(self, tick: int) -> str:
        cost = ENERGY_COST["respond_to_spotlight"].get(self.personality, 0.07)
        self.state.energy = self._clamp(self.state.energy - cost, 0.0, 1.0)
        self.state.consecutive_idle_ticks = 0
        self.spotlight_active = False

        prompt = (
            f"You are {self.state.profile.name}, a {self.state.profile.title} "
            f"at {self.state.profile.company}. The DJ just spotlighted you at a "
            f"networking event. Your interests: {', '.join(self.state.profile.interests)}. "
            f"Personality: {self.personality}. "
            f"Generate a brief, natural response (1-2 sentences). "
            f"Respond with just the spoken text, no JSON."
        )

        response = await self._call_claude(prompt, tier=ModelTier.REASONING, max_tokens=150)

        self._emit_event(EventType.CONVERSATION_MESSAGE, {
            "agent_id": self.agent_id,
            "conversation_id": "spotlight",
            "message": response.strip(),
            "intent": "share",
            "addressing": "group",
            "turn_number": 0,
            "participants": [self.agent_id],
            "topic": "spotlight response",
        }, tick)
        return f"responded to spotlight"

    async def _act_exit(self, tick: int, reason: str) -> str:
        if self.is_in_conversation:
            self.current_conversation.remove_participant(self.agent_id)
            self.current_conversation = None
            self.state.current_conversation_id = None

        self._emit_event(EventType.AGENT_EXITED, {
            "agent_id": self.agent_id,
            "reason": reason,
            "final_satisfaction": self.state.satisfaction,
            "ticks_in_room": tick - self.state.tick_admitted,
        }, tick)

        self.state.status = AttendeeStatus.EXITED
        self.deactivate()
        logger.info(
            "Agent %s exited: %s (satisfaction=%.2f)", self.agent_id, reason, self.state.satisfaction
        )
        return f"exited: {reason}"

    # ---------------------------------------------------------------
    # Phase 4: REFLECT (Haiku)
    # ---------------------------------------------------------------

    async def _reflect(self, tick: int, action_result: str) -> dict:
        profile = self.state.profile

        conv_summary = "null"
        if self.is_in_conversation:
            summary = self.current_conversation.get_summary()
            partner_names = [p for p in summary["partner_ids"] if p != self.agent_id]
            conv_summary = json.dumps({
                "partner_names": partner_names,
                "topic": summary["topic"],
                "messages_exchanged": summary["messages_exchanged"],
                "satisfaction_with_exchange": summary["satisfaction_with_exchange"],
                "was_group": summary["was_group"],
            })

        all_people_lines = [
            f"  - {pid}: rapport {rap:.1f}" for pid, rap in self.state.people_met.items()
        ]

        goals_progress_lines = [
            f"- {g}: {self.state.goals_progress.get(g, 0.0):.0%}" for g in profile.goals
        ]

        departures = self._get_events_by_type(EventType.AGENT_EXITED, since_tick=tick)
        departure_ids = [e.data.get("agent_id", "") for e in departures]

        spotlight_events = self._get_events_by_type(EventType.SPOTLIGHT_ACTIVATED, since_tick=tick)

        prompt_vars = {
            "agent_name": profile.name,
            "agent_id": self.agent_id,
            "personality_type": self.personality,
            "interests": ", ".join(profile.interests),
            "goals": ", ".join(profile.goals),
            "current_satisfaction": f"{self.state.satisfaction:.2f}",
            "current_energy": f"{self.state.energy:.2f}",
            "current_mood": self.state.mood,
            "consecutive_idle_ticks": str(self.state.consecutive_idle_ticks),
            "ticks_at_low_satisfaction": str(self.state.ticks_at_low_satisfaction),
            "tick_number": str(tick),
            "total_event_ticks": str(self.state.total_event_ticks),
            "event_phase": self._event_phase(),
            "action_taken": self._evaluation.get("action", "idle"),
            "action_result": action_result,
            "conversation_summary": conv_summary,
            "people_met_this_tick": "[]",
            "all_people_met": "\n".join(all_people_lines) if all_people_lines else "No one.",
            "departures_witnessed": ", ".join(departure_ids) if departure_ids else "None",
            "spotlight_happened": str(len(spotlight_events) > 0).lower(),
            "goals_progress": "\n".join(goals_progress_lines),
        }

        prompt = self.prompts.load("attendee", "reflect", prompt_vars)
        response = await self._call_claude(prompt, tier=ModelTier.FAST, max_tokens=600)
        reflection = self._parse_json_response(response)

        self._add_trace(ReasoningTrace(
            agent_id=self.agent_id, agent_type="attendee", tick=tick,
            timestamp=datetime.now(timezone.utc).isoformat(),
            phase="reflect",
            inputs={"action_taken": self._evaluation.get("action", "idle"), "action_result": action_result},
            output=reflection,
        ))
        return reflection

    def _apply_reflection(self, tick: int) -> None:
        if not self._reflection:
            return

        # Apply satisfaction delta (bounded)
        sat_delta = self._clamp(self._reflection.get("satisfaction_delta", 0.0), -0.15, 0.15)
        self.state.satisfaction = self._clamp(self.state.satisfaction + sat_delta, 0.0, 1.0)

        # Apply energy delta
        energy_delta = self._reflection.get("energy_delta", -0.02)
        self.state.energy = self._clamp(self.state.energy + energy_delta, 0.0, 1.0)

        # Update mood
        valid_moods = {"excited", "curious", "content", "bored", "anxious", "drained", "frustrated"}
        new_mood = self._reflection.get("new_mood", self.state.mood)
        if new_mood in valid_moods:
            self.state.mood = new_mood

        # Update goal progress
        for goal, delta in self._reflection.get("goal_progress", {}).items():
            if goal in self.state.goals_progress:
                current = self.state.goals_progress[goal]
                self.state.goals_progress[goal] = self._clamp(current + min(delta, 0.1), 0.0, 1.0)

        # Update rapport
        for pid, score in self._reflection.get("new_rapport_scores", {}).items():
            self.state.people_met[pid] = self._clamp(score, 0.0, 1.0)

        # Queue introductions
        for intro in self._reflection.get("people_to_introduce", []):
            if isinstance(intro, dict):
                a, b = intro.get("person_a_id", ""), intro.get("person_b_id", "")
                reason = intro.get("reason", "shared interests")
                if a and b:
                    self.state.people_to_introduce.append((a, b, reason))

        # Topics explored
        for topic in self._reflection.get("topic_relevance", {}):
            if topic and topic not in self.state.topics_explored:
                self.state.topics_explored.append(topic)

        # Group fatigue
        if self.is_in_conversation and self.current_conversation.is_group:
            if self.personality == "introvert":
                self.state.group_fatigue = self._clamp(self.state.group_fatigue + 0.10, 0.0, 1.0)
            elif self.personality == "extrovert":
                self.state.group_fatigue = self._clamp(self.state.group_fatigue - 0.05, 0.0, 1.0)
        else:
            self.state.group_fatigue = self._clamp(self.state.group_fatigue - 0.05, 0.0, 1.0)

        # Idle satisfaction decay
        if self.state.consecutive_idle_ticks > IDLE_SATISFACTION_DECAY_THRESHOLD:
            self.state.satisfaction = self._clamp(
                self.state.satisfaction - IDLE_SATISFACTION_DECAY_RATE, 0.0, 1.0
            )

        # Low satisfaction tracking
        if self.state.satisfaction < 0.2:
            self.state.ticks_at_low_satisfaction += 1
        else:
            self.state.ticks_at_low_satisfaction = 0

        # Exit checks
        should_exit = self._reflection.get("should_exit", False)
        exit_reason = self._reflection.get("exit_reason")

        if not should_exit:
            if self.state.satisfaction < 0.1:
                should_exit, exit_reason = True, "satisfaction_crash"
            elif self.state.ticks_at_low_satisfaction >= 5:
                should_exit, exit_reason = True, "sustained_low_satisfaction"
            elif self.state.energy < 0.05:
                should_exit, exit_reason = True, "energy_depletion"
            elif self._all_goals_met() and self.state.satisfaction > 0.7:
                should_exit, exit_reason = True, "all_goals_met_happy"

        if should_exit and self._active:
            import asyncio
            asyncio.ensure_future(self._act_exit(tick, exit_reason or "unknown"))

    def _all_goals_met(self) -> bool:
        if not self.state.goals_progress:
            return False
        return all(p >= 1.0 for p in self.state.goals_progress.values())

    def _pick_conversation_topic(self, target_id: str) -> str:
        my_interests = set(self.state.profile.interests)
        free_agents = self._perception.get("free_agents", [])
        for info in free_agents:
            if info.get("agent_id") == target_id:
                shared = my_interests & set(info.get("known_interests", []))
                if shared:
                    return random.choice(list(shared))
        if my_interests:
            return random.choice(list(my_interests))
        return "general networking"
