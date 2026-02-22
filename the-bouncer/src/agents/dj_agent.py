"""DJ / Presenter Agent -- semi-autonomous topic conductor.

The DJ reads the room independently via the Event Bus. Nobody tells the DJ what
to do. Every 5 ticks it runs: READ BUS -> ASSESS -> DECIDE -> ANNOUNCE.

Actions:
- KEEP: Room energy is good, conversations match topic. No announcement.
- SHIFT: Drift detected, energy decaying, or stale topic. Emit topic_changed.
- SPOTLIGHT: Wallflower has expertise relevant to active conversation. Emit spotlight_activated.

Model: Claude Haiku for all decision calls.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from src.agents.base_agent import BaseAgent, ReasoningTrace
from src.api.claude_client import ClaudeClient, ModelTier
from src.core.event_bus import EventBus, Event, EventType
from src.models.event import EventConfig

logger = logging.getLogger(__name__)

DJ_CYCLE_TICKS = 5


@dataclass
class DJWorldView:
    """The DJ's rolling world view, rebuilt every cycle."""

    current_topic: str
    ticks_on_topic: int
    room_interests: dict[str, float]
    conversation_topics_actual: list[str]
    energy_signals: dict[str, Any]
    new_arrivals: list[str]
    wallflower_interests: dict[str, list[str]]
    group_conversations: list[dict]


@dataclass
class SpotlightTarget:
    attendee_id: str
    expertise: str
    framing: str


@dataclass
class TopicDecision:
    action: str  # "keep", "shift", "spotlight"
    new_topic: str | None = None
    reason: str = ""
    transition_announcement: str | None = None
    spotlight: SpotlightTarget | None = None


class DJAgent(BaseAgent):
    """Semi-autonomous DJ agent that reads the room and manages topics.

    Runs every 5 ticks. Reads conversation events, satisfaction signals,
    arrival data, and idle counts from the Event Bus. Decides whether to keep
    the current topic, shift to a new one, or spotlight a wallflower.
    """

    def __init__(
        self,
        bus: EventBus,
        claude_client: ClaudeClient,
        config: EventConfig,
    ) -> None:
        super().__init__(
            agent_id="dj",
            agent_type="dj",
            bus=bus,
            claude_client=claude_client,
        )
        self.config = config
        self.current_topic: str = ""
        self.ticks_on_topic: int = 0
        self._last_cycle_tick: int = 0
        self._world_view: DJWorldView | None = None
        self._topic_history: list[str] = []
        self._spotlighted_agents: set[str] = set()
        self._satisfaction_trend: list[float] = []

        if config.topic_categories:
            self.current_topic = config.topic_categories[0]
        else:
            self.current_topic = "General discussion"

    async def tick(self, tick_number: int) -> None:
        if not self._active:
            return
        if tick_number % DJ_CYCLE_TICKS != 0 and tick_number > 0:
            return

        logger.info("DJ executing cycle at tick %d", tick_number)

        try:
            self._world_view = self._read_room_signals(tick_number)
            assessment = await self._assess_room(tick_number)
            decision = await self._decide_action(tick_number, assessment)
            await self._execute_decision(tick_number, decision)
            self._last_cycle_tick = tick_number
        except Exception:
            logger.exception("DJ failed during tick %d", tick_number)

    def _read_room_signals(self, tick: int) -> DJWorldView:
        """Read the Event Bus and build the DJ's world view. Pure computation."""
        since = max(0, self._last_cycle_tick)

        # Conversation messages
        turn_events = self._get_events_by_type(EventType.CONVERSATION_MESSAGE, since_tick=since)
        conversation_topics = []
        for event in turn_events:
            topic = event.data.get("topic", "")
            if topic:
                conversation_topics.append(topic)

        # Satisfaction signals
        sat_events = self._get_events_by_type(EventType.METRICS_UPDATED, since_tick=since)
        sat_values = [e.data.get("new_score", 0.5) for e in sat_events if "new_score" in e.data]
        avg_sat = sum(sat_values) / len(sat_values) if sat_values else 0.5
        self._satisfaction_trend.append(avg_sat)
        self._satisfaction_trend = self._satisfaction_trend[-6:]

        if len(self._satisfaction_trend) >= 2:
            delta = self._satisfaction_trend[-1] - self._satisfaction_trend[-2]
            trend = "rising" if delta > 0.02 else "declining" if delta < -0.02 else "stable"
        else:
            trend = "stable"

        energy_signals = {"overall": avg_sat, "trend": trend, "history": self._satisfaction_trend[-4:]}

        # New arrivals
        arrival_events = self._get_events_by_type(EventType.ATTENDEE_ADMITTED, since_tick=since)
        new_arrivals = [e.data.get("agent_id", "") for e in arrival_events]

        # Wallflowers (idle 10+ ticks)
        idle_events = self._get_events_by_type(EventType.AGENT_IDLE, since_tick=since)
        wallflower_map: dict[str, list[str]] = {}
        for event in idle_events:
            aid = event.data.get("agent_id", "")
            idle_ticks = event.data.get("idle_ticks", 0)
            if idle_ticks >= 10 and aid not in self._spotlighted_agents:
                wallflower_map[aid] = []

        # Populate wallflower interests from arrival data
        all_arrivals = self._get_events_by_type(EventType.ATTENDEE_ADMITTED)
        for event in all_arrivals:
            aid = event.data.get("agent_id", "")
            if aid in wallflower_map:
                profile = event.data.get("profile", {})
                wallflower_map[aid] = profile.get("interests", []) + profile.get("expertise_areas", [])

        # Room interests
        room_interests: dict[str, float] = {}
        for event in all_arrivals:
            for interest in event.data.get("profile", {}).get("interests", []):
                room_interests[interest] = room_interests.get(interest, 0) + 1
        total = sum(room_interests.values()) or 1
        room_interests = {k: v / total for k, v in room_interests.items()}

        # Group conversations
        group_events = self._get_events_by_type(EventType.AGENT_JOINED_GROUP, since_tick=since)
        group_conversations = [
            {"conversation_id": e.data.get("conversation_id", ""), "agent_id": e.data.get("agent_id", "")}
            for e in group_events
        ]

        self.ticks_on_topic += DJ_CYCLE_TICKS

        return DJWorldView(
            current_topic=self.current_topic,
            ticks_on_topic=self.ticks_on_topic,
            room_interests=room_interests,
            conversation_topics_actual=conversation_topics,
            energy_signals=energy_signals,
            new_arrivals=new_arrivals,
            wallflower_interests=wallflower_map,
            group_conversations=group_conversations,
        )

    async def _assess_room(self, tick: int) -> dict:
        wv = self._world_view
        conv_events = self._get_events_by_type(EventType.CONVERSATION_MESSAGE, since_tick=max(0, self._last_cycle_tick))
        conv_lines = []
        for e in conv_events[-15:]:
            topic = e.data.get("topic", "unknown")
            msg = e.data.get("message", "")[:80]
            participants = e.data.get("participants", [])
            conv_lines.append(f"- [{', '.join(participants[:3])}] Topic: {topic} | \"{msg}\"")

        interest_lines = [f"  {k}: {v:.0%}" for k, v in sorted(wv.room_interests.items(), key=lambda x: -x[1])[:10]]
        wallflower_lines = [f"  - {aid}: {', '.join(ints[:3]) if ints else 'unknown'}" for aid, ints in wv.wallflower_interests.items()]

        prompt_vars = {
            "event_type": self.config.event_type,
            "current_topic": wv.current_topic,
            "ticks_on_topic": str(wv.ticks_on_topic),
            "room_interests": "\n".join(interest_lines) if interest_lines else "(No data)",
            "conversation_summaries": "\n".join(conv_lines) if conv_lines else "(No conversations)",
            "energy_level": json.dumps(wv.energy_signals),
            "new_arrivals": ", ".join(wv.new_arrivals) if wv.new_arrivals else "(None)",
            "wallflowers": "\n".join(wallflower_lines) if wallflower_lines else "(None)",
        }

        prompt = self.prompts.load("dj", "assess_room", prompt_vars)
        response = await self._call_claude(prompt, tier=ModelTier.FAST, max_tokens=500)

        self._add_trace(ReasoningTrace(
            agent_id=self.agent_id, agent_type="dj", tick=tick,
            timestamp=datetime.now(timezone.utc).isoformat(), phase="assess",
            inputs={"ticks_on_topic": wv.ticks_on_topic, "wallflower_count": len(wv.wallflower_interests)},
            output={"assessment": response[:200]},
        ))
        return {"raw_assessment": response}

    async def _decide_action(self, tick: int, assessment: dict) -> TopicDecision:
        wv = self._world_view

        conv_events = self._get_events_by_type(EventType.CONVERSATION_MESSAGE, since_tick=max(0, self._last_cycle_tick))
        conv_lines = [f"  - Topic: {e.data.get('topic', '')} | \"{e.data.get('message', '')[:60]}\"" for e in conv_events[-10:]]
        interest_lines = [f"  {k}: {v:.0%}" for k, v in sorted(wv.room_interests.items(), key=lambda x: -x[1])[:8]]
        wallflower_lines = [f"  - {aid}: {', '.join(ints[:3]) if ints else 'unknown'}" for aid, ints in wv.wallflower_interests.items()]

        available_topics = [t for t in self.config.topic_categories if t not in self._topic_history[-3:]]

        prompt_vars = {
            "event_type": self.config.event_type,
            "current_topic": wv.current_topic,
            "ticks_on_topic": str(wv.ticks_on_topic),
            "conversation_summaries": "\n".join(conv_lines) if conv_lines else "(None)",
            "energy_level": json.dumps(wv.energy_signals),
            "room_interests": "\n".join(interest_lines) if interest_lines else "(No data)",
            "new_arrivals": ", ".join(wv.new_arrivals) if wv.new_arrivals else "(None)",
            "wallflowers": "\n".join(wallflower_lines) if wallflower_lines else "(None)",
            "topic_categories": "\n".join(f"  - {t}" for t in available_topics) if available_topics else "(None)",
        }

        prompt = self.prompts.load("dj", "decide_topic", prompt_vars)
        response = await self._call_claude(prompt, tier=ModelTier.FAST, max_tokens=500)
        parsed = self._parse_json_response(response)

        action = parsed.get("action", "keep")
        decision = TopicDecision(action=action, reason=parsed.get("reason", ""))

        if action == "shift":
            decision.new_topic = parsed.get("new_topic", "")
            decision.transition_announcement = parsed.get("transition_announcement", "")

        spotlight_data = parsed.get("spotlight")
        if (action == "spotlight" or spotlight_data) and isinstance(spotlight_data, dict):
            if spotlight_data.get("attendee_id"):
                decision.spotlight = SpotlightTarget(
                    attendee_id=spotlight_data["attendee_id"],
                    expertise=spotlight_data.get("expertise", ""),
                    framing=spotlight_data.get("framing", ""),
                )

        self._add_trace(ReasoningTrace(
            agent_id=self.agent_id, agent_type="dj", tick=tick,
            timestamp=datetime.now(timezone.utc).isoformat(), phase="decide",
            inputs={"assessment": assessment.get("raw_assessment", "")[:200]},
            output={"action": decision.action, "new_topic": decision.new_topic},
        ))
        return decision

    async def _execute_decision(self, tick: int, decision: TopicDecision) -> None:
        if decision.action == "keep":
            self._emit_event(EventType.TOPIC_CHANGED, {
                "topic": self.current_topic,
                "previous_topic": self.current_topic,
                "reasoning": decision.reason,
                "action": "keep",
            }, tick)

        elif decision.action == "shift":
            new_topic = decision.new_topic or self.current_topic
            transition = decision.transition_announcement

            if not transition and new_topic != self.current_topic:
                transition = await self._generate_transition(tick, new_topic, decision.reason)

            old_topic = self.current_topic
            self._topic_history.append(old_topic)
            self.current_topic = new_topic
            self.ticks_on_topic = 0

            self._emit_event(EventType.TOPIC_CHANGED, {
                "topic": new_topic,
                "previous_topic": old_topic,
                "reasoning": decision.reason,
                "transition_announcement": transition,
                "action": "shift",
            }, tick)
            logger.info("DJ shifted topic from '%s' to '%s' at tick %d", old_topic, new_topic, tick)

        if decision.spotlight:
            spotlight = decision.spotlight
            announcement = await self._generate_spotlight(tick, spotlight)
            self._spotlighted_agents.add(spotlight.attendee_id)

            self._emit_event(EventType.SPOTLIGHT_ACTIVATED, {
                "target_agent_id": spotlight.attendee_id,
                "reason": spotlight.expertise,
                "announcement": announcement.get("announcement", ""),
                "relevant_conversation": announcement.get("relevant_conversation", ""),
                "suggested_connection": announcement.get("suggested_connection", ""),
            }, tick)
            logger.info("DJ spotlighted %s at tick %d", spotlight.attendee_id, tick)

    async def _generate_transition(self, tick: int, new_topic: str, reason: str) -> str:
        wv = self._world_view
        conv_events = self._get_events_by_type(EventType.CONVERSATION_MESSAGE, since_tick=max(0, self._last_cycle_tick))
        conv_lines = [f"  - [{e.data.get('topic', '')}] \"{e.data.get('message', '')[:60]}\"" for e in conv_events[-8:]]

        prompt_vars = {
            "event_type": self.config.event_type,
            "current_topic": self.current_topic,
            "ticks_on_topic": str(wv.ticks_on_topic if wv else 0),
            "new_topic": new_topic,
            "shift_reason": reason,
            "conversation_summaries": "\n".join(conv_lines) if conv_lines else "(None)",
            "energy_level": json.dumps(wv.energy_signals if wv else {"overall": 0.5, "trend": "stable"}),
        }

        prompt = self.prompts.load("dj", "transition", prompt_vars)
        response = await self._call_claude(prompt, tier=ModelTier.FAST, max_tokens=200)
        return response.strip().strip('"')

    async def _generate_spotlight(self, tick: int, target: SpotlightTarget) -> dict:
        conv_events = self._get_events_by_type(EventType.CONVERSATION_MESSAGE, since_tick=max(0, self._last_cycle_tick))
        conv_lines = [
            f"  - [{', '.join(e.data.get('participants', [])[:3])}] ({e.data.get('topic', '')}): \"{e.data.get('message', '')[:60]}\""
            for e in conv_events[-8:]
        ]

        prompt_vars = {
            "event_type": self.config.event_type,
            "current_topic": self.current_topic,
            "spotlight_attendee_id": target.attendee_id,
            "spotlight_expertise": target.expertise,
            "spotlight_idle_ticks": "10+",
            "conversation_summaries": "\n".join(conv_lines) if conv_lines else "(None)",
            "relevant_groups": "(active conversations listed above)",
        }

        prompt = self.prompts.load("dj", "spotlight", prompt_vars)
        response = await self._call_claude(prompt, tier=ModelTier.FAST, max_tokens=300)
        parsed = self._parse_json_response(response)
        if not parsed:
            parsed = {
                "announcement": f"Hey, {target.attendee_id} has expertise in {target.expertise}!",
                "relevant_conversation": self.current_topic,
                "suggested_connection": "",
            }
        return parsed
