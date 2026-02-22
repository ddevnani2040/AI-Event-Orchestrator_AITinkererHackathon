"""Monitor Agent -- passive observability layer for the event.

The Monitor subscribes to ALL events on the Event Bus. It computes real-time
metrics, detects vibe shifts that adjust satisfaction formula weights, flags
anomalies, and generates periodic summaries.

It NEVER acts on agents. It NEVER intervenes. It observes, computes, and reports.

Model: Computation (metrics) + Claude Haiku (vibe detection, anomalies, summaries)
Cadence: Every tick (summaries every 5 ticks)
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
from src.models.scoring import WeightProfile

logger = logging.getLogger(__name__)

SUMMARY_INTERVAL = 5

# Anomaly severity levels
SEVERITY_LOW = "low"
SEVERITY_MEDIUM = "medium"
SEVERITY_HIGH = "high"
SEVERITY_CRITICAL = "critical"


@dataclass
class MetricsSnapshot:
    """Complete metrics snapshot for the dashboard."""

    tick: int = 0
    overall_satisfaction: float = 0.5
    satisfaction_distribution: dict[str, int] = field(default_factory=dict)
    active_conversations: int = 0
    conversation_breakdown: dict[str, int] = field(default_factory=dict)
    idle_agents: list[dict] = field(default_factory=list)
    idle_count: int = 0
    conversation_quality_mean: float = 0.5
    topic_adherence: float = 0.5
    social_network: dict[str, Any] = field(default_factory=dict)
    extrovert_bridge_count: int = 0
    group_conversation_ratio: float = 0.0
    energy_trend: float = 0.0
    crowd_energy: float = 1.0
    room_size: int = 0
    ideal_room_size: int = 20

    def to_dict(self) -> dict:
        return {
            "tick": self.tick,
            "overall_satisfaction": self.overall_satisfaction,
            "satisfaction_distribution": self.satisfaction_distribution,
            "active_conversations": self.active_conversations,
            "conversation_breakdown": self.conversation_breakdown,
            "idle_agents": self.idle_agents,
            "idle_count": self.idle_count,
            "conversation_quality_mean": self.conversation_quality_mean,
            "topic_adherence": self.topic_adherence,
            "social_network": self.social_network,
            "extrovert_bridge_count": self.extrovert_bridge_count,
            "group_conversation_ratio": self.group_conversation_ratio,
            "energy_trend": self.energy_trend,
            "crowd_energy": self.crowd_energy,
            "room_size": self.room_size,
            "ideal_room_size": self.ideal_room_size,
        }


@dataclass
class Anomaly:
    """A detected anomaly in the event dynamics."""

    type: str  # wallflower, satisfaction_crash, clique_formation, etc.
    severity: str  # low, medium, high, critical
    affected_agents: list[str] = field(default_factory=list)
    details: str = ""
    tick_detected: int = 0
    is_new: bool = True


@dataclass
class EventSummary:
    """Human-readable summary of a period of the event."""

    summary_type: str  # "periodic" or "end_of_event"
    tick_range: tuple[int, int] = (0, 0)
    headline: str = ""
    highlights: list[str] = field(default_factory=list)
    concerns: list[str] = field(default_factory=list)
    metrics_snapshot: dict = field(default_factory=dict)
    vibe_state: str = ""


class MonitorAgent(BaseAgent):
    """Passive monitor that computes metrics, detects vibes, and flags anomalies.

    Runs every tick. Produces:
    1. MetricsSnapshot (pure computation, no LLM)
    2. Vibe shift detection (Haiku)
    3. Anomaly detection (Haiku)
    4. Event summary every 5 ticks (Haiku)

    Emits: metrics_updated, vibe_shift_detected, anomaly_detected events
    """

    def __init__(
        self,
        bus: EventBus,
        claude_client: ClaudeClient,
        config: EventConfig,
    ) -> None:
        super().__init__(
            agent_id="monitor",
            agent_type="monitor",
            bus=bus,
            claude_client=claude_client,
        )
        self.config = config

        # State tracking
        self.current_vibe: str = "Opening Energy"
        self._vibe_since_tick: int = 0
        self._current_metrics: MetricsSnapshot | None = None
        self._metrics_history: list[MetricsSnapshot] = []
        self._active_anomalies: list[Anomaly] = []
        self._summaries: list[EventSummary] = []
        self._satisfaction_history: list[float] = []  # per-tick overall satisfaction
        self._last_summary_tick: int = 0

        # Running counters
        self._introduction_count: int = 0
        self._social_edges: list[dict] = []  # [{from, to, quality, frequency}]

        # Satisfaction tracking per agent
        self._agent_satisfaction: dict[str, float] = {}  # agent_id -> current satisfaction
        self._agent_prev_satisfaction: dict[str, float] = {}  # for delta tracking

        # Track active conversations
        self._active_conversation_participants: dict[str, list[str]] = {}  # conv_id -> [agent_ids]

        # Idle tracking
        self._idle_ticks: dict[str, int] = {}  # agent_id -> consecutive idle ticks

        # Room roster
        self._room_agents: set[str] = set()
        self._agent_profiles: dict[str, dict] = {}  # agent_id -> profile data

        # Base weights from config
        self._base_weights = self._get_base_weights()
        self._current_weights = dict(self._base_weights)

    def _get_base_weights(self) -> dict[str, float]:
        """Extract base weights from event config."""
        base = self.config.base_weights
        if base and isinstance(base, WeightProfile):
            return {
                "w_topic": base.w_topic,
                "w_interaction": base.w_interaction,
                "w_goal": base.w_goal,
                "w_crowd": base.w_crowd,
            }
        elif base and isinstance(base, dict):
            return {
                "w_topic": base.get("w_topic", 0.25),
                "w_interaction": base.get("w_interaction", 0.35),
                "w_goal": base.get("w_goal", 0.25),
                "w_crowd": base.get("w_crowd", 0.15),
            }
        return {
            "w_topic": 0.25,
            "w_interaction": 0.35,
            "w_goal": 0.25,
            "w_crowd": 0.15,
        }

    @property
    def current_metrics(self) -> MetricsSnapshot | None:
        """The most recent metrics snapshot."""
        return self._current_metrics

    @property
    def active_anomalies(self) -> list[Anomaly]:
        """Currently active (unresolved) anomalies."""
        return self._active_anomalies

    @property
    def summaries(self) -> list[EventSummary]:
        """All generated event summaries."""
        return self._summaries

    async def tick(self, tick_number: int) -> None:
        """Run the full monitor pipeline every tick."""
        if not self._active:
            return

        try:
            # Process new events to update internal state
            self._process_new_events(tick_number)

            # Step 1: Compute metrics (pure computation)
            metrics = self._compute_metrics(tick_number)
            self._current_metrics = metrics
            self._metrics_history.append(metrics)

            # Step 2: Detect vibe shift (Haiku)
            await self._detect_vibe_shift(tick_number, metrics)

            # Step 3: Detect anomalies (Haiku)
            await self._detect_anomalies(tick_number, metrics)

            # Step 4: Generate summary every SUMMARY_INTERVAL ticks
            if tick_number > 0 and tick_number % SUMMARY_INTERVAL == 0:
                await self._generate_summary(tick_number)

            # Emit metrics_updated event (aggregate satisfaction signals)
            for aid, sat in self._agent_satisfaction.items():
                prev = self._agent_prev_satisfaction.get(aid, 0.5)
                if abs(sat - prev) > 0.01:
                    self._emit_event(
                        EventType.METRICS_UPDATED,
                        {
                            "agent_id": aid,
                            "old_score": prev,
                            "new_score": sat,
                            "components": {
                                "crowd_energy": metrics.crowd_energy,
                                "overall": metrics.overall_satisfaction,
                            },
                        },
                        tick_number,
                    )

            self._agent_prev_satisfaction = dict(self._agent_satisfaction)

        except Exception:
            logger.exception("Monitor failed during tick %d", tick_number)

    def _process_new_events(self, tick: int) -> None:
        """Process new events from the bus to update internal tracking state."""
        new_events = self._get_new_events()

        for event in new_events:
            etype = event.type
            data = event.data

            if etype == EventType.ATTENDEE_ADMITTED:
                aid = data.get("agent_id", "")
                self._room_agents.add(aid)
                self._agent_satisfaction[aid] = 0.5  # starting satisfaction
                profile = data.get("profile", {})
                self._agent_profiles[aid] = profile
                self._idle_ticks[aid] = 0

            elif etype == EventType.AGENT_EXITED:
                aid = data.get("agent_id", "")
                self._room_agents.discard(aid)
                self._agent_satisfaction.pop(aid, None)
                self._idle_ticks.pop(aid, None)

            elif etype == EventType.CONVERSATION_STARTED:
                conv_id = data.get("conversation_id", "")
                initiator = data.get("initiator_id", "")
                target = data.get("target_id", "")
                participants = data.get("participants", [])
                if not participants and initiator and target:
                    participants = [initiator, target]
                self._active_conversation_participants[conv_id] = list(participants)
                # Reset idle tracking
                for p in participants:
                    self._idle_ticks[p] = 0

            elif etype == EventType.AGENT_JOINED_GROUP:
                conv_id = data.get("conversation_id", "")
                aid = data.get("agent_id", "")
                if conv_id in self._active_conversation_participants:
                    if aid not in self._active_conversation_participants[conv_id]:
                        self._active_conversation_participants[conv_id].append(aid)
                self._idle_ticks[aid] = 0

            elif etype == EventType.CONVERSATION_ENDED:
                conv_id = data.get("conversation_id", "")
                self._active_conversation_participants.pop(conv_id, None)

            elif etype == EventType.CONVERSATION_MESSAGE:
                aid = event.source
                sat = data.get("satisfaction_with_exchange")
                if sat is not None and aid in self._agent_satisfaction:
                    # Use conversation satisfaction as a signal
                    # Blend it with existing satisfaction
                    current = self._agent_satisfaction[aid]
                    self._agent_satisfaction[aid] = 0.7 * current + 0.3 * sat
                if aid:
                    self._idle_ticks[aid] = 0

                # Track social edges
                participants = data.get("participants", [])
                for i, p1 in enumerate(participants):
                    for p2 in participants[i + 1:]:
                        self._update_social_edge(
                            p1, p2,
                            quality=sat if sat else 0.5,
                        )

            elif etype == EventType.INTRODUCTION_MADE:
                self._introduction_count += 1

            elif etype == EventType.AGENT_IDLE:
                aid = data.get("agent_id", "")
                idle_count = data.get("idle_ticks", 0)
                self._idle_ticks[aid] = idle_count

    def _update_social_edge(
        self, agent_a: str, agent_b: str, quality: float
    ) -> None:
        """Update or create a social network edge."""
        for edge in self._social_edges:
            if (
                (edge["from"] == agent_a and edge["to"] == agent_b)
                or (edge["from"] == agent_b and edge["to"] == agent_a)
            ):
                edge["frequency"] += 1
                edge["quality"] = (edge["quality"] + quality) / 2
                return

        self._social_edges.append({
            "from": agent_a,
            "to": agent_b,
            "quality": quality,
            "frequency": 1,
        })

    def _compute_metrics(self, tick: int) -> MetricsSnapshot:
        """Compute all dashboard metrics. Pure computation, no LLM."""
        ideal_room_size = self.config.ideal_room_size
        room_size = len(self._room_agents)

        # CrowdEnergy = min(1.0, room_size / ideal_room_size)
        crowd_energy = min(1.0, room_size / ideal_room_size) if ideal_room_size > 0 else 1.0

        # Overall satisfaction (influence-weighted)
        overall_satisfaction = self._compute_overall_satisfaction(self.config.influence_ranks)

        # Track satisfaction history for energy trend
        self._satisfaction_history.append(overall_satisfaction)
        self._satisfaction_history = self._satisfaction_history[-10:]

        # Energy trend (rolling average of deltas over last 5 ticks)
        energy_trend = 0.0
        if len(self._satisfaction_history) >= 2:
            deltas = [
                self._satisfaction_history[i] - self._satisfaction_history[i - 1]
                for i in range(1, len(self._satisfaction_history))
            ]
            recent_deltas = deltas[-5:]
            energy_trend = sum(recent_deltas) / len(recent_deltas)

        # Satisfaction distribution (histogram)
        distribution = {
            "0.0-0.2": 0,
            "0.2-0.4": 0,
            "0.4-0.6": 0,
            "0.6-0.8": 0,
            "0.8-1.0": 0,
        }
        for sat in self._agent_satisfaction.values():
            if sat < 0.2:
                distribution["0.0-0.2"] += 1
            elif sat < 0.4:
                distribution["0.2-0.4"] += 1
            elif sat < 0.6:
                distribution["0.4-0.6"] += 1
            elif sat < 0.8:
                distribution["0.6-0.8"] += 1
            else:
                distribution["0.8-1.0"] += 1

        # Active conversations and breakdown
        active_convs = {
            cid: participants
            for cid, participants in self._active_conversation_participants.items()
            if len(participants) >= 2
        }
        active_count = len(active_convs)

        one_on_one = sum(1 for p in active_convs.values() if len(p) == 2)
        group_3 = sum(1 for p in active_convs.values() if len(p) == 3)
        group_4 = sum(1 for p in active_convs.values() if len(p) == 4)
        group_5 = sum(1 for p in active_convs.values() if len(p) >= 5)

        conversation_breakdown = {
            "one_on_one": one_on_one,
            "group_3": group_3,
            "group_4": group_4,
            "group_5": group_5,
        }

        group_ratio = (
            (group_3 + group_4 + group_5) / active_count
            if active_count > 0
            else 0.0
        )

        # Idle agents
        idle_agents = [
            {"id": aid, "idle_ticks": ticks}
            for aid, ticks in self._idle_ticks.items()
            if ticks >= 1 and aid in self._room_agents
        ]
        idle_count = len([a for a in idle_agents if a["idle_ticks"] >= 2])

        # Conversation quality mean
        quality_values = [e["quality"] for e in self._social_edges if e["quality"] > 0]
        conversation_quality_mean = (
            sum(quality_values) / len(quality_values) if quality_values else 0.5
        )

        # Topic adherence
        topic_events = self._get_events_by_type(EventType.TOPIC_CHANGED)
        current_dj_topic = ""
        if topic_events:
            current_dj_topic = topic_events[-1].data.get("topic", "")

        recent_turns = self._get_events_by_type(
            EventType.CONVERSATION_MESSAGE,
            since_tick=max(0, tick - 5),
        )
        if recent_turns and current_dj_topic:
            on_topic = sum(
                1 for t in recent_turns
                if current_dj_topic.lower() in str(t.data.get("topic", "")).lower()
                or current_dj_topic.lower() in str(t.data.get("message", "")).lower()
            )
            topic_adherence = on_topic / len(recent_turns) if recent_turns else 0.5
        else:
            topic_adherence = 0.5

        return MetricsSnapshot(
            tick=tick,
            overall_satisfaction=overall_satisfaction,
            satisfaction_distribution=distribution,
            active_conversations=active_count,
            conversation_breakdown=conversation_breakdown,
            idle_agents=idle_agents,
            idle_count=idle_count,
            conversation_quality_mean=conversation_quality_mean,
            topic_adherence=topic_adherence,
            social_network={"edges": self._social_edges[-50:]},
            extrovert_bridge_count=self._introduction_count,
            group_conversation_ratio=group_ratio,
            energy_trend=energy_trend,
            crowd_energy=crowd_energy,
            room_size=room_size,
            ideal_room_size=ideal_room_size,
        )

    def _compute_overall_satisfaction(
        self, influence_ranks: dict[str, float]
    ) -> float:
        """Compute influence-weighted overall satisfaction."""
        if not self._agent_satisfaction:
            return 0.5

        numerator = 0.0
        denominator = 0.0

        for aid, sat in self._agent_satisfaction.items():
            profile = self._agent_profiles.get(aid, {})
            title = profile.get("title", "").lower()

            # Look up influence rank by matching title to role keywords
            rank = 0.5  # default
            for role, role_rank in influence_ranks.items():
                if role.lower().replace("_", " ") in title:
                    rank = role_rank
                    break

            numerator += rank * sat
            denominator += rank

        return numerator / denominator if denominator > 0 else 0.5

    async def _detect_vibe_shift(
        self, tick: int, metrics: MetricsSnapshot
    ) -> None:
        """Detect if the room's vibe has shifted. Model: Haiku."""
        # Build satisfaction trend values
        trend_values = ", ".join(
            f"{v:.2f}" for v in self._satisfaction_history[-5:]
        )

        # Gather notable events this tick
        events_this_tick = self._get_events_since_tick(tick)
        notable_lines = []
        for event in events_this_tick[:10]:
            notable_lines.append(
                f"  - {event.type.value}: {json.dumps(event.data, default=str)[:100]}"
            )
        notable_str = "\n".join(notable_lines) if notable_lines else "(No events)"

        # Arrivals and departures this tick
        arrivals = [
            e for e in events_this_tick if e.type == EventType.ATTENDEE_ADMITTED
        ]
        departures = [
            e for e in events_this_tick if e.type == EventType.AGENT_EXITED
        ]
        ad_lines = []
        for a in arrivals:
            ad_lines.append(f"  Arrived: {a.data.get('agent_id', '?')}")
        for d in departures:
            ad_lines.append(f"  Departed: {d.data.get('agent_id', '?')}")
        ad_str = "\n".join(ad_lines) if ad_lines else "(No arrivals or departures)"

        # Idle agents string
        idle_str = ", ".join(
            f"{a['id']} ({a['idle_ticks']} ticks)"
            for a in metrics.idle_agents[:5]
        ) or "(None)"

        prompt_vars = {
            "tick": str(tick),
            "event_type": self.config.event_type,
            "current_vibe": self.current_vibe,
            "vibe_since_tick": str(self._vibe_since_tick),
            "room_size": str(metrics.room_size),
            "ideal_room_size": str(metrics.ideal_room_size),
            "overall_satisfaction": f"{metrics.overall_satisfaction:.2f}",
            "satisfaction_trend_values": trend_values,
            "active_conversations": str(metrics.active_conversations),
            "idle_count": str(metrics.idle_count),
            "idle_agents": idle_str,
            "conversation_quality_mean": f"{metrics.conversation_quality_mean:.2f}",
            "energy_trend": f"{metrics.energy_trend:+.3f}",
            "crowd_energy": f"{metrics.crowd_energy:.2f}",
            "group_conversation_ratio": f"{metrics.group_conversation_ratio:.2f}",
            "extrovert_bridge_count": str(metrics.extrovert_bridge_count),
            "notable_events": notable_str,
            "arrivals_departures": ad_str,
            "base_w_topic": str(self._base_weights["w_topic"]),
            "base_w_interaction": str(self._base_weights["w_interaction"]),
            "base_w_goal": str(self._base_weights["w_goal"]),
            "base_w_crowd": str(self._base_weights["w_crowd"]),
        }

        prompt = self.prompts.load("monitor", "detect_vibe", prompt_vars)

        response = await self._call_claude(
            prompt, tier=ModelTier.FAST, max_tokens=400
        )

        parsed = self._parse_json_response(response)

        if parsed.get("shifted", False):
            new_vibe = parsed.get("current_vibe", self.current_vibe)
            old_vibe = self.current_vibe
            trigger = parsed.get("trigger", "")
            weight_adjustment = parsed.get("weight_adjustment", self._current_weights)

            self.current_vibe = new_vibe
            self._vibe_since_tick = tick
            self._current_weights = weight_adjustment

            self._emit_event(
                EventType.VIBE_SHIFT_DETECTED,
                {
                    "old_vibe": old_vibe,
                    "new_vibe": new_vibe,
                    "trigger": trigger,
                    "weight_adjustments": weight_adjustment,
                    "reasoning": parsed.get("reasoning", ""),
                },
                tick,
            )

            logger.info(
                "Vibe shifted from '%s' to '%s' at tick %d: %s",
                old_vibe,
                new_vibe,
                tick,
                trigger,
            )

        # Record trace
        self._add_trace(
            ReasoningTrace(
                agent_id=self.agent_id,
                agent_type="monitor",
                tick=tick,
                timestamp=datetime.now(timezone.utc).isoformat(),
                phase="detect_vibe",
                inputs={
                    "current_vibe": self.current_vibe,
                    "overall_satisfaction": metrics.overall_satisfaction,
                    "energy_trend": metrics.energy_trend,
                },
                output=parsed,
            )
        )

    async def _detect_anomalies(
        self, tick: int, metrics: MetricsSnapshot
    ) -> None:
        """Detect anomaly patterns. Model: Haiku."""
        # Build agent states for prompt
        agent_state_lines = []
        for aid in list(self._room_agents)[:15]:
            sat = self._agent_satisfaction.get(aid, 0.5)
            idle = self._idle_ticks.get(aid, 0)
            profile = self._agent_profiles.get(aid, {})
            personality = profile.get("personality_type", "unknown")
            agent_state_lines.append(
                f"  {aid}: satisfaction={sat:.2f}, idle_ticks={idle}, personality={personality}"
            )
        agent_states_str = "\n".join(agent_state_lines) if agent_state_lines else "(No agents)"

        # Conversation history (recent)
        recent_turns = self._get_events_by_type(
            EventType.CONVERSATION_MESSAGE, since_tick=max(0, tick - 5)
        )
        conv_lines = []
        for event in recent_turns[-15:]:
            participants = event.data.get("participants", [])
            topic = event.data.get("topic", "")
            conv_lines.append(
                f"  tick {event.tick}: [{', '.join(participants[:3])}] ({topic})"
            )
        conv_history_str = "\n".join(conv_lines) if conv_lines else "(No recent conversations)"

        # Social graph
        graph_lines = []
        for edge in self._social_edges[-20:]:
            graph_lines.append(
                f"  {edge['from']} <-> {edge['to']}: "
                f"quality={edge['quality']:.1f}, freq={edge['frequency']}"
            )
        graph_str = "\n".join(graph_lines) if graph_lines else "(No graph data)"

        # Idle report
        idle_lines = []
        for aid, ticks in sorted(self._idle_ticks.items(), key=lambda x: -x[1]):
            if ticks >= 2 and aid in self._room_agents:
                idle_lines.append(f"  {aid}: {ticks} consecutive ticks idle")
        idle_str = "\n".join(idle_lines[:10]) if idle_lines else "(No idle agents)"

        # Satisfaction changes this tick
        sat_change_lines = []
        for aid, current in self._agent_satisfaction.items():
            prev = self._agent_prev_satisfaction.get(aid, 0.5)
            delta = current - prev
            if abs(delta) > 0.05:
                sat_change_lines.append(
                    f"  {aid}: {prev:.2f} -> {current:.2f} (delta: {delta:+.2f})"
                )
        sat_changes_str = (
            "\n".join(sat_change_lines) if sat_change_lines else "(No significant changes)"
        )

        # Active anomalies
        active_anomaly_lines = []
        for anomaly in self._active_anomalies:
            active_anomaly_lines.append(
                f"  [{anomaly.type}] severity={anomaly.severity}, "
                f"agents={anomaly.affected_agents}, detected_tick={anomaly.tick_detected}"
            )
        active_anomalies_str = (
            "\n".join(active_anomaly_lines)
            if active_anomaly_lines
            else "(None)"
        )

        prompt_vars = {
            "tick": str(tick),
            "event_type": self.config.event_type,
            "room_size": str(metrics.room_size),
            "current_vibe": self.current_vibe,
            "overall_satisfaction": f"{metrics.overall_satisfaction:.2f}",
            "agent_states": agent_states_str,
            "conversation_history": conv_history_str,
            "social_graph": graph_str,
            "idle_report": idle_str,
            "satisfaction_changes": sat_changes_str,
            "active_anomalies": active_anomalies_str,
        }

        prompt = self.prompts.load("monitor", "detect_anomalies", prompt_vars)

        response = await self._call_claude(
            prompt, tier=ModelTier.FAST, max_tokens=500
        )

        parsed = self._parse_json_response(response)

        # Process new anomalies
        new_anomalies = parsed.get("anomalies", [])
        for anomaly_data in new_anomalies:
            if not isinstance(anomaly_data, dict):
                continue

            anomaly = Anomaly(
                type=anomaly_data.get("type", "unknown"),
                severity=anomaly_data.get("severity", SEVERITY_MEDIUM),
                affected_agents=anomaly_data.get("affected_agents", []),
                details=anomaly_data.get("details", ""),
                tick_detected=anomaly_data.get("tick_detected", tick),
                is_new=anomaly_data.get("is_new", True),
            )

            if anomaly.is_new:
                self._active_anomalies.append(anomaly)

                self._emit_event(
                    EventType.ANOMALY_DETECTED,
                    {
                        "anomaly_type": anomaly.type,
                        "severity": anomaly.severity,
                        "affected_agents": anomaly.affected_agents,
                        "details": anomaly.details,
                        "tick_detected": anomaly.tick_detected,
                    },
                    tick,
                )

                logger.info(
                    "Anomaly detected at tick %d: %s (%s) - %s",
                    tick,
                    anomaly.type,
                    anomaly.severity,
                    anomaly.details[:80],
                )

        # Process resolved anomalies
        resolved = parsed.get("resolved_anomalies", [])
        for resolved_data in resolved:
            if not isinstance(resolved_data, dict):
                continue
            resolved_type = resolved_data.get("type", "")
            self._active_anomalies = [
                a for a in self._active_anomalies if a.type != resolved_type
            ]

        # Record trace
        self._add_trace(
            ReasoningTrace(
                agent_id=self.agent_id,
                agent_type="monitor",
                tick=tick,
                timestamp=datetime.now(timezone.utc).isoformat(),
                phase="detect_anomalies",
                inputs={
                    "room_size": metrics.room_size,
                    "active_anomaly_count": len(self._active_anomalies),
                },
                output=parsed,
            )
        )

    async def _generate_summary(self, tick: int) -> None:
        """Generate a periodic event summary. Model: Haiku."""
        tick_start = self._last_summary_tick + 1
        tick_end = tick

        # Gather metrics for the period
        period_metrics = [
            m for m in self._metrics_history
            if tick_start <= m.tick <= tick_end
        ]

        if not period_metrics:
            return

        sat_start = period_metrics[0].overall_satisfaction
        sat_end = period_metrics[-1].overall_satisfaction
        sat_trend = (
            "rising" if sat_end > sat_start + 0.02
            else "declining" if sat_end < sat_start - 0.02
            else "stable"
        )

        room_start = period_metrics[0].room_size
        room_end = period_metrics[-1].room_size

        # Count arrivals and departures in this period
        arrivals = self._get_events_by_type(
            EventType.ATTENDEE_ADMITTED, since_tick=tick_start
        )
        departures = self._get_events_by_type(
            EventType.AGENT_EXITED, since_tick=tick_start
        )
        arrival_names = [e.data.get("agent_id", "?") for e in arrivals if e.tick <= tick_end]
        departure_names = [e.data.get("agent_id", "?") for e in departures if e.tick <= tick_end]

        # Average metrics
        avg_convs = sum(m.active_conversations for m in period_metrics) / len(period_metrics)
        avg_group_ratio = sum(m.group_conversation_ratio for m in period_metrics) / len(period_metrics)

        # Bridges this period
        bridges_period = sum(
            1 for e in self._get_events_by_type(EventType.INTRODUCTION_MADE, since_tick=tick_start)
            if e.tick <= tick_end
        )

        # Vibe history
        vibe_events = [
            e for e in self._get_events_by_type(EventType.VIBE_SHIFT_DETECTED)
            if tick_start <= e.tick <= tick_end
        ]
        vibe_lines = [
            f"  tick {e.tick}: {e.data.get('old_vibe')} -> {e.data.get('new_vibe')}"
            for e in vibe_events
        ]
        vibe_str = "\n".join(vibe_lines) if vibe_lines else "(No vibe shifts)"

        # Notable events
        notable_events = self._get_events_since_tick(tick_start)
        notable_lines = []
        for e in notable_events:
            if e.tick > tick_end:
                break
            if e.type in (
                EventType.INTRODUCTION_MADE,
                EventType.SPOTLIGHT_ACTIVATED,
                EventType.AGENT_EXITED,
                EventType.TOPIC_CHANGED,
            ):
                notable_lines.append(
                    f"  tick {e.tick}: {e.type.value} - "
                    f"{json.dumps(e.data, default=str)[:100]}"
                )
        notable_str = "\n".join(notable_lines[:10]) if notable_lines else "(No notable events)"

        # Anomalies
        anomaly_lines = [
            f"  {a.type} ({a.severity}): {a.details[:60]}" for a in self._active_anomalies
        ]
        anomalies_str = "\n".join(anomaly_lines) if anomaly_lines else "(None)"

        # Satisfaction highlights
        biggest_improvement = "N/A"
        biggest_decline = "N/A"
        highest_sat = "N/A"
        lowest_sat = "N/A"

        if self._agent_satisfaction:
            sorted_by_sat = sorted(
                self._agent_satisfaction.items(), key=lambda x: x[1]
            )
            lowest_sat = f"{sorted_by_sat[0][0]}: {sorted_by_sat[0][1]:.2f}"
            highest_sat = f"{sorted_by_sat[-1][0]}: {sorted_by_sat[-1][1]:.2f}"

        prompt_vars = {
            "summary_type": "periodic",
            "tick_start": str(tick_start),
            "tick_end": str(tick_end),
            "event_type": self.config.event_type,
            "satisfaction_start": f"{sat_start:.2f}",
            "satisfaction_end": f"{sat_end:.2f}",
            "satisfaction_trend": sat_trend,
            "room_size_start": str(room_start),
            "room_size_end": str(room_end),
            "arrivals_count": str(len(arrival_names)),
            "arrivals_names": ", ".join(arrival_names) if arrival_names else "none",
            "departures_count": str(len(departure_names)),
            "departures_names": ", ".join(departure_names) if departure_names else "none",
            "avg_active_conversations": f"{avg_convs:.1f}",
            "avg_group_ratio": f"{avg_group_ratio:.2f}",
            "bridges_this_period": str(bridges_period),
            "total_bridges": str(self._introduction_count),
            "vibe_history": vibe_str,
            "notable_events": notable_str,
            "anomalies_detected": anomalies_str,
            "anomalies_resolved": "(See anomaly detection output)",
            "biggest_improvement": biggest_improvement,
            "biggest_decline": biggest_decline,
            "highest_satisfaction": highest_sat,
            "lowest_satisfaction": lowest_sat,
        }

        prompt = self.prompts.load("monitor", "summarize", prompt_vars)

        response = await self._call_claude(
            prompt, tier=ModelTier.FAST, max_tokens=500
        )

        parsed = self._parse_json_response(response)

        summary = EventSummary(
            summary_type=parsed.get("summary_type", "periodic"),
            tick_range=(tick_start, tick_end),
            headline=parsed.get("headline", ""),
            highlights=parsed.get("highlights", []),
            concerns=parsed.get("concerns", []),
            metrics_snapshot=parsed.get("metrics_snapshot", {}),
            vibe_state=parsed.get("vibe_state", self.current_vibe),
        )

        self._summaries.append(summary)
        self._last_summary_tick = tick

        # Record trace
        self._add_trace(
            ReasoningTrace(
                agent_id=self.agent_id,
                agent_type="monitor",
                tick=tick,
                timestamp=datetime.now(timezone.utc).isoformat(),
                phase="summarize",
                inputs={"tick_range": [tick_start, tick_end]},
                output=parsed,
            )
        )

        logger.info(
            "Monitor summary (ticks %d-%d): %s",
            tick_start,
            tick_end,
            summary.headline[:80],
        )

    async def generate_end_of_event_summary(self, tick: int) -> EventSummary | None:
        """Generate a comprehensive end-of-event summary. Called once at event end."""
        self._last_summary_tick = 0  # Force full range
        await self._generate_summary(tick)
        if self._summaries:
            last = self._summaries[-1]
            last.summary_type = "end_of_event"
            return last
        return None
