"""Orchestrator Agent -- pure observer that analyzes the event bus.

The Orchestrator NEVER touches agents. It NEVER sends nudges. It NEVER
intervenes in conversations. It watches, analyzes, and reports.

Output feeds two consumers:
1. The Bouncer Advisor -- room analysis helps decide who to admit next
2. The Dashboard -- narrative context for the human operator

It influences admission, not interaction. Like a real event organizer:
curate the guest list, don't micromanage the party.

Model: Claude Sonnet
Cadence: Every tick (after all agents have acted)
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


@dataclass
class OrchestratorAnalysis:
    """Complete analysis output from the Orchestrator.

    Consumed by the Bouncer Advisor (bouncer_context) and the
    Dashboard (everything else). No agent reads this.
    """

    tick: int
    room_composition: dict = field(default_factory=dict)
    satisfaction_trend: str = "stable"  # "rising", "stable", "declining"
    vibe_assessment: str = ""
    social_network_health: str = ""
    diversity_assessment: str = ""
    bouncer_context: dict = field(default_factory=dict)
    notable_patterns: list[str] = field(default_factory=list)
    concerns: list[str] = field(default_factory=list)
    event_narrative: str = ""

    def to_dict(self) -> dict:
        """Serialize to dictionary for event data."""
        return {
            "tick": self.tick,
            "room_composition": self.room_composition,
            "satisfaction_trend": self.satisfaction_trend,
            "vibe_assessment": self.vibe_assessment,
            "social_network_health": self.social_network_health,
            "diversity_assessment": self.diversity_assessment,
            "bouncer_context": self.bouncer_context,
            "notable_patterns": self.notable_patterns,
            "concerns": self.concerns,
            "event_narrative": self.event_narrative,
        }


class OrchestratorAgent(BaseAgent):
    """Pure observer agent that analyzes the event bus every tick.

    Produces OrchestratorAnalysis containing:
    - Room composition summary (who's here, role distribution)
    - Satisfaction trends (who's thriving, who's at risk)
    - Social network health (connected vs fragmented)
    - Diversity assessment
    - Bouncer context (room_needs, diversity_gap, admission_bias)
    - Event narrative for the dashboard

    Emits: analysis_updated event (consumed by Bouncer Advisor and Dashboard only)
    """

    def __init__(
        self,
        bus: EventBus,
        claude_client: ClaudeClient,
        config: EventConfig,
    ) -> None:
        super().__init__(
            agent_id="orchestrator",
            agent_type="orchestrator",
            bus=bus,
            claude_client=claude_client,
        )
        self.config = config
        self._last_analysis: OrchestratorAnalysis | None = None
        self._satisfaction_history: list[float] = []
        self._social_graph: dict[str, dict[str, int]] = {}  # agent_id -> {other_id: interaction_count}

    @property
    def last_analysis(self) -> OrchestratorAnalysis | None:
        """The most recent analysis produced by the Orchestrator."""
        return self._last_analysis

    async def tick(self, tick_number: int) -> None:
        """Observe and analyze the event bus. Runs every tick."""
        if not self._active:
            return

        try:
            analysis = await self._observe_and_analyze(tick_number)
            self._last_analysis = analysis

            # Emit analysis_updated event
            self._emit_event(
                EventType.ANALYSIS_UPDATED,
                {
                    "room_assessment": analysis.vibe_assessment,
                    "satisfaction_trend": analysis.satisfaction_trend,
                    "social_health": analysis.social_network_health,
                    "concerns": analysis.concerns,
                    "bouncer_context": analysis.bouncer_context,
                    "event_narrative": analysis.event_narrative,
                    "notable_patterns": analysis.notable_patterns,
                    "trends": {
                        "satisfaction": analysis.satisfaction_trend,
                        "diversity": analysis.diversity_assessment,
                    },
                },
                tick_number,
            )

        except Exception:
            logger.exception("Orchestrator failed during tick %d", tick_number)

    async def _observe_and_analyze(self, tick: int) -> OrchestratorAnalysis:
        """Read all bus events and produce comprehensive analysis. Model: Sonnet."""

        # Gather all relevant data from the bus
        events_this_tick = self._get_events_since_tick(tick)
        all_events = self.bus.get_events()

        # Build room roster from attendee_admitted and agent_exited events
        room_roster = self._build_room_roster()

        # Build satisfaction scores
        satisfaction_scores = self._build_satisfaction_scores()

        # Update social graph
        self._update_social_graph(events_this_tick)
        social_network = self._format_social_graph()

        # Get current vibe from most recent vibe_shift_detected event
        current_vibe = "unknown"
        vibe_events = self._get_events_by_type(EventType.VIBE_SHIFT_DETECTED)
        if vibe_events:
            current_vibe = vibe_events[-1].data.get("new_vibe", "unknown")

        # Get current DJ topic
        topic_events = self._get_events_by_type(EventType.TOPIC_CHANGED)
        current_topic = "not set"
        ticks_on_topic = 0
        if topic_events:
            current_topic = topic_events[-1].data.get("topic", "not set")
            ticks_on_topic = tick - topic_events[-1].tick

        # Format events for the prompt
        events_str = self._format_events_for_prompt(events_this_tick[-30:])

        # Previous analysis summary
        prev_analysis_str = "(First tick -- no previous analysis)"
        if self._last_analysis:
            prev_analysis_str = json.dumps({
                "room_assessment": self._last_analysis.vibe_assessment,
                "satisfaction_trend": self._last_analysis.satisfaction_trend,
                "concerns": self._last_analysis.concerns[:3],
            }, indent=2)

        # Build prompt variables
        room_size = len(room_roster)

        prompt_vars = {
            "tick": str(tick),
            "event_type": self.config.event_type,
            "room_size": str(room_size),
            "ideal_room_size": str(self.config.ideal_room_size),
            "current_vibe": current_vibe,
            "current_topic": current_topic,
            "ticks_on_topic": str(ticks_on_topic),
            "room_roster": self._format_room_roster(room_roster),
            "events_this_tick": events_str,
            "satisfaction_scores": self._format_satisfaction_scores(satisfaction_scores),
            "social_network": social_network,
            "previous_analysis": prev_analysis_str,
        }

        prompt = self.prompts.load("orchestrator", "analyze", prompt_vars)

        response = await self._call_claude(
            prompt, tier=ModelTier.REASONING, max_tokens=800
        )

        parsed = self._parse_json_response(response)

        # Build OrchestratorAnalysis from response
        bouncer_context = parsed.get("bouncer_context", {})
        if not isinstance(bouncer_context, dict):
            bouncer_context = {
                "room_needs": str(bouncer_context),
                "diversity_gap": "",
                "admission_bias": "",
            }

        analysis = OrchestratorAnalysis(
            tick=tick,
            room_composition=self._compute_room_composition(room_roster),
            satisfaction_trend=parsed.get("satisfaction_trend", "stable"),
            vibe_assessment=parsed.get("room_assessment", ""),
            social_network_health=parsed.get("social_health", ""),
            diversity_assessment=bouncer_context.get("diversity_gap", ""),
            bouncer_context=bouncer_context,
            notable_patterns=parsed.get("notable_patterns", []),
            concerns=parsed.get("concerns", []),
            event_narrative=parsed.get("event_narrative", ""),
        )

        # Record trace
        self._add_trace(
            ReasoningTrace(
                agent_id=self.agent_id,
                agent_type="orchestrator",
                tick=tick,
                timestamp=datetime.now(timezone.utc).isoformat(),
                phase="analyze",
                inputs={
                    "room_size": room_size,
                    "event_count": len(events_this_tick),
                    "current_vibe": current_vibe,
                },
                output=analysis.to_dict(),
            )
        )

        return analysis

    def _build_room_roster(self) -> list[dict]:
        """Build the current room roster from bus events."""
        entered: dict[str, dict] = {}
        exited: set[str] = set()

        for event in self.bus.get_events():
            if event.type == EventType.ATTENDEE_ADMITTED:
                aid = event.data.get("agent_id", "")
                profile = event.data.get("profile", {})
                entered[aid] = profile
            elif event.type == EventType.AGENT_EXITED:
                aid = event.data.get("agent_id", "")
                exited.add(aid)

        roster = []
        for aid, profile in entered.items():
            if aid not in exited:
                roster.append({"agent_id": aid, **profile})

        return roster

    def _build_satisfaction_scores(self) -> dict[str, float]:
        """Build current satisfaction scores from the most recent events."""
        scores: dict[str, float] = {}

        for event in self.bus.get_events():
            if event.type == EventType.METRICS_UPDATED:
                aid = event.data.get("agent_id", "")
                score = event.data.get("new_score", 0.5)
                if aid:
                    scores[aid] = score

        return scores

    def _update_social_graph(self, events: list[Event]) -> None:
        """Update the social interaction graph based on new events."""
        for event in events:
            if event.type in (
                EventType.CONVERSATION_STARTED,
                EventType.CONVERSATION_MESSAGE,
            ):
                participants = event.data.get("participants", [])
                if not participants:
                    # For conversation_started, build from initiator/target
                    initiator = event.data.get("initiator_id", "")
                    target = event.data.get("target_id", "")
                    if initiator and target:
                        participants = [initiator, target]

                for i, p1 in enumerate(participants):
                    for p2 in participants[i + 1:]:
                        if p1 not in self._social_graph:
                            self._social_graph[p1] = {}
                        if p2 not in self._social_graph:
                            self._social_graph[p2] = {}
                        self._social_graph[p1][p2] = (
                            self._social_graph[p1].get(p2, 0) + 1
                        )
                        self._social_graph[p2][p1] = (
                            self._social_graph[p2].get(p1, 0) + 1
                        )

            elif event.type == EventType.INTRODUCTION_MADE:
                introducer = event.data.get("introducer_id", "")
                person_a = event.data.get("person_a_id", "")
                person_b = event.data.get("person_b_id", "")
                for p1, p2 in [
                    (introducer, person_a),
                    (introducer, person_b),
                    (person_a, person_b),
                ]:
                    if p1 and p2:
                        if p1 not in self._social_graph:
                            self._social_graph[p1] = {}
                        if p2 not in self._social_graph:
                            self._social_graph[p2] = {}
                        self._social_graph[p1][p2] = (
                            self._social_graph[p1].get(p2, 0) + 1
                        )
                        self._social_graph[p2][p1] = (
                            self._social_graph[p2].get(p1, 0) + 1
                        )

    def _format_social_graph(self) -> str:
        """Format the social graph for the prompt."""
        if not self._social_graph:
            return "(No interactions recorded yet)"

        lines = []
        seen_pairs: set[tuple[str, str]] = set()
        for p1, connections in self._social_graph.items():
            for p2, count in connections.items():
                pair = tuple(sorted([p1, p2]))
                if pair not in seen_pairs:
                    seen_pairs.add(pair)
                    lines.append(f"  {p1} <-> {p2}: {count} interactions")

        return "\n".join(lines[:20]) if lines else "(No interactions)"

    def _format_room_roster(self, roster: list[dict]) -> str:
        """Format room roster for the prompt."""
        if not roster:
            return "(Room is empty)"

        lines = []
        for person in roster:
            name = person.get("name", person.get("agent_id", "?"))
            title = person.get("title", "")
            personality = person.get("personality_type", "")
            interests = person.get("interests", [])
            interest_str = ", ".join(interests[:3]) if interests else ""
            lines.append(
                f"  - {name} ({title}, {personality}): {interest_str}"
            )

        return "\n".join(lines)

    def _format_satisfaction_scores(self, scores: dict[str, float]) -> str:
        """Format satisfaction scores for the prompt."""
        if not scores:
            return "(No satisfaction data)"

        lines = []
        for aid, score in sorted(scores.items(), key=lambda x: x[1]):
            lines.append(f"  {aid}: {score:.2f}")

        return "\n".join(lines)

    def _compute_room_composition(self, roster: list[dict]) -> dict:
        """Compute role/interest distribution from the roster."""
        composition: dict[str, int] = {}

        for person in roster:
            title = person.get("title", "unknown")
            # Simplify titles to categories
            title_lower = title.lower()
            if "engineer" in title_lower or "developer" in title_lower:
                category = "engineer"
            elif "researcher" in title_lower:
                category = "researcher"
            elif "founder" in title_lower or "ceo" in title_lower:
                category = "founder"
            elif "product" in title_lower or "pm" in title_lower:
                category = "product"
            elif "design" in title_lower:
                category = "design"
            elif "investor" in title_lower or "vc" in title_lower:
                category = "investor"
            else:
                category = "other"

            composition[category] = composition.get(category, 0) + 1

        return composition
