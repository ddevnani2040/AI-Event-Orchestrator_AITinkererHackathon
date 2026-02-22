"""Headless SimulationEngine for the web UI.

Extracts the simulation logic from src/ui/app.py into a pure-Python engine
with no Textual dependency. Phases: SETUP -> AUTO_SEED -> WARMUP -> BOUNCER_ACTIVE.

The engine exposes get_full_state() which returns everything the browser needs.
"""

from __future__ import annotations

import asyncio
import logging
import os
import random
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Optional

from src.agents.agent_pool import AgentPool
from src.api.claude_client import ClaudeClient
from src.bouncer.bouncer_flow import BouncerFlow
from src.bouncer.reaction_analyzer import ReactionAnalyzer, ReactionResult
from src.bouncer.scoring_engine import AdmissionScoringEngine
from src.bouncer.webcam import WebcamCapture
from src.core.event_bus import EventBus, Event, EventType
from src.models.attendee import (
    AttendeeProfile,
    AttendeeState,
    AttendeeStatus,
    PersonalityType,
)
from src.models.event import EventConfig, EventState, VibeState
from src.models.scoring import AdmissionScore, WeightProfile
from src.utils.csv_loader import load_attendees_from_csv

logger = logging.getLogger(__name__)


class Phase(Enum):
    SETUP = "setup"
    AUTO_SEED = "auto_seed"
    WARMUP = "warmup"
    BOUNCER_ACTIVE = "bouncer_active"


def _find_project_root() -> Path:
    current = Path(__file__).resolve().parent
    while current != current.parent:
        if (current / "data").is_dir():
            return current
        current = current.parent
    return Path(__file__).resolve().parent.parent.parent


class SimulationEngine:
    """Headless simulation engine — no UI dependency."""

    def __init__(self) -> None:
        self.project_root = _find_project_root()
        self.phase = Phase.SETUP
        self.mock_mode = True

        # Core state
        self.bus = EventBus()
        self.event_config: Optional[EventConfig] = None
        self._event_state: Optional[EventState] = None

        # Attendee tracking
        self._all_attendees: list[AttendeeProfile] = []
        self._queue: list[AttendeeProfile] = []
        self._admitted: list[AttendeeState] = []
        self._rejected: list[str] = []
        self._known_ids: set[str] = set()

        # Bouncer subsystems
        self._bouncer_flow: Optional[BouncerFlow] = None
        self._scoring_engine: Optional[AdmissionScoringEngine] = None

        # Simulation loop
        self._tick = 0
        self._paused = True
        self._running = False
        self._tick_task: Optional[asyncio.Task] = None

        # Bouncer flow state
        self._presenting = False
        self._current_attendee_data: Optional[dict] = None
        self._bouncer_step = ""  # "profile", "addition", "waiting"
        self._decision_event: Optional[asyncio.Event] = None
        self._pending_decision: str = ""

        # Agent pool (real Claude agents) and Claude client
        self._pool: Optional[AgentPool] = None
        self._claude: Optional[ClaudeClient] = None

        # Dashboard data
        self._orchestrator_context = ""
        self._conversations: list[dict] = []
        self._reasoning_traces: dict[str, list[dict]] = {}
        self._predictions: list[dict] = []
        self._event_log: list[dict] = []
        self._dj_state: dict = {}

        # CSV path for hot-reload
        self._csv_path: Optional[Path] = None

        # Callbacks for state push
        self.on_state_changed: Optional[Any] = None

        # Auto-seed config
        self.auto_seed_count = 30
        self.warmup_ticks = 6

    async def initialize(
        self,
        config_path: str = "",
        csv_path: str = "",
        mock_mode: bool = True,
        auto_seed_count: int = 30,
        warmup_ticks: int = 6,
        max_capacity: int = 60,
    ) -> dict:
        """Load config and CSV, prepare the engine."""
        self.mock_mode = mock_mode or os.getenv("BOUNCER_MOCK_MODE") == "1"
        self.auto_seed_count = auto_seed_count
        self.warmup_ticks = warmup_ticks

        # Load event config
        if config_path:
            config_file = Path(config_path)
            if not config_file.is_absolute():
                config_file = self.project_root / config_path
        else:
            config_file = self.project_root / os.getenv(
                "BOUNCER_EVENT_CONFIG", "data/event_configs/ai_meetup.json"
            )

        if config_file.exists():
            self.event_config = EventConfig.from_json(str(config_file))
        else:
            self.event_config = EventConfig(
                event_type="ai_meetup",
                ideal_room_size=20,
                max_capacity=30,
                seed_attendees=[],
                min_meaningful_size=5,
                base_weights=WeightProfile(0.25, 0.35, 0.25, 0.15),
                influence_ranks={"ml_researcher": 0.85, "senior_engineer": 0.7},
                topic_categories=["LLMs in Production", "AI Safety"],
                exit_threshold_sustained=0.2,
                exit_threshold_immediate=0.1,
                exit_patience_ticks=5,
            )

        # Override max capacity if provided
        if max_capacity:
            self.event_config.max_capacity = max_capacity

        # Load CSV
        if csv_path:
            csv_file = Path(csv_path)
            if not csv_file.is_absolute():
                csv_file = self.project_root / csv_path
        else:
            csv_file = self.project_root / "data/sample_attendees.csv"

        self._csv_path = csv_file
        self._all_attendees = load_attendees_from_csv(csv_file)
        self._known_ids = {a.id for a in self._all_attendees}

        # All attendees start in the queue (auto-seed will pull from front)
        self._queue = list(self._all_attendees)
        self._admitted = []
        self._rejected = []

        # Initialize bouncer subsystems
        webcam = WebcamCapture(mock_mode=self.mock_mode)
        reaction_analyzer = ReactionAnalyzer(claude_client=None, mock_mode=self.mock_mode)
        self._scoring_engine = AdmissionScoringEngine(claude_client=None, mock_mode=self.mock_mode)
        self._bouncer_flow = BouncerFlow(
            webcam=webcam,
            reaction_analyzer=reaction_analyzer,
            scoring_engine=self._scoring_engine,
            event_config=self.event_config,
            mock_mode=self.mock_mode,
        )

        # Initialize Claude client and agent pool (for real mode)
        if not self.mock_mode:
            self._claude = ClaudeClient()
            self._pool = AgentPool(
                bus=self.bus,
                claude=self._claude,
                config=self.event_config,
            )
            self._pool.initialize_system_agents()
            self._add_log("Real Claude agents initialized (Haiku-only)")

        # Subscribe to bus for event log
        self.bus.subscribe_all(self._on_bus_event)

        # Init event state
        self._event_state = EventState(config=self.event_config)

        # Rank all attendees by admission score for auto-seeding
        await self._rank_attendees()

        self.phase = Phase.SETUP
        self._add_log(f"Loaded {len(self._all_attendees)} attendees from CSV")
        self._add_log(f"Event: {self.event_config.event_type} | Max: {self.event_config.max_capacity}")

        return self.get_full_state()

    async def _rank_attendees(self) -> None:
        """Rank all attendees by admission score for auto-seed ordering."""
        scored: list[tuple[float, AttendeeProfile]] = []
        for attendee in self._all_attendees:
            score = await self._scoring_engine.score(
                attendee=attendee,
                room_state=[],
                orchestrator_context="",
                bouncer_vibe=0.6,
                event_config=self.event_config,
            )
            scored.append((score.total, attendee))

        # Sort descending by score
        scored.sort(key=lambda x: x[0], reverse=True)
        self._queue = [a for _, a in scored]

    async def start(self) -> None:
        """Run the full flow: auto-seed -> warmup -> bouncer mode."""
        # Phase 1: Auto-seed
        self.phase = Phase.AUTO_SEED
        count = min(self.auto_seed_count, len(self._queue))
        self._add_log(f"Auto-seeding top {count} attendees...")
        await self._notify()

        seeded = self._queue[:count]
        self._queue = self._queue[count:]

        for attendee in seeded:
            if self._pool and not self.mock_mode:
                # Real mode: spawn actual agent via pool
                agent = self._pool.spawn_attendee(attendee, tick=0)
                self._admitted.append(agent.state)
            else:
                # Mock mode: create lightweight AttendeeState
                state = AttendeeState(profile=attendee, status=AttendeeStatus.INSIDE)
                state.satisfaction = round(random.uniform(0.45, 0.7), 2)
                state.energy = round(random.uniform(0.7, 1.0), 2)
                state.mood = "neutral"
                state.tick_admitted = 0
                self._admitted.append(state)

                self.bus.publish(Event(
                    type=EventType.ATTENDEE_ADMITTED,
                    tick=0,
                    timestamp=datetime.now(),
                    source="auto_seed",
                    data={"attendee_id": attendee.id, "attendee_name": attendee.name, "tick": 0},
                ))

        self._update_event_state()
        self._add_log(f"Seeded {count} attendees. Room: {len(self._admitted)}")
        await self._notify()

        # Phase 2: Warmup
        self.phase = Phase.WARMUP
        self._paused = False
        self._running = True
        self._add_log(f"Starting {self.warmup_ticks}-tick warmup (~{self.warmup_ticks * 5} min simulated)...")
        await self._notify()

        for i in range(self.warmup_ticks):
            if not self._running:
                break
            await self._run_one_tick()
            await self._notify()
            await asyncio.sleep(0.8)

        self._add_log("Warmup complete!")
        await self._notify()

        # Phase 3: Bouncer mode
        self.phase = Phase.BOUNCER_ACTIVE
        self._paused = True
        self._add_log(f"Bouncer mode active. {len(self._queue)} people in queue.")

        # Present first person
        if self._queue:
            await self._present_next()

        await self._notify()

    def admit(self) -> bool:
        """Admit the current person."""
        if self._presenting and self._bouncer_step == "waiting" and hasattr(self, '_decision_event'):
            self._pending_decision = "ADMIT"
            self._decision_event.set()
            return True
        return False

    def reject(self) -> bool:
        """Reject the current person."""
        if self._presenting and self._bouncer_step == "waiting" and hasattr(self, '_decision_event'):
            self._pending_decision = "REJECT"
            self._decision_event.set()
            return True
        return False

    def toggle_pause(self) -> bool:
        """Toggle play/pause. Returns new paused state."""
        if self.phase != Phase.BOUNCER_ACTIVE:
            return self._paused

        self._paused = not self._paused
        if not self._paused:
            self._running = True
            if self._tick_task is None or self._tick_task.done():
                self._tick_task = asyncio.create_task(self._run_tick_loop())
        return self._paused

    # --- Internal simulation ---

    async def _run_tick_loop(self) -> None:
        while self._running and not self._paused:
            await self._run_one_tick()
            await self._notify()
            await asyncio.sleep(0.8)

    async def _run_one_tick(self) -> None:
        self._tick += 1

        # CSV hot-reload
        self._check_csv_for_new_attendees()

        self.bus.publish(Event(
            type=EventType.TICK_STARTED,
            tick=self._tick,
            timestamp=datetime.now(),
            source="system",
            data={"tick": self._tick},
        ))

        # Bouncer phase (only in BOUNCER_ACTIVE)
        if self.phase == Phase.BOUNCER_ACTIVE and not self._presenting and self._queue:
            # Don't auto-present during tick loop; bouncer controls flow
            pass

        # Agent simulation
        if self.mock_mode:
            self._simulate_mock_tick()
        elif self._pool:
            await self._pool.run_tick(self._tick)
            self._sync_from_pool()

        self._update_event_state()

        self.bus.publish(Event(
            type=EventType.TICK_ENDED,
            tick=self._tick,
            timestamp=datetime.now(),
            source="system",
            data={"tick": self._tick},
        ))

    def _simulate_mock_tick(self) -> None:
        """Simulate agent activity with interest-based conversation matching.

        Not just random walks — conversations form based on shared interests,
        satisfaction depends on conversation quality, introverts struggle to
        find partners, extroverts bounce between groups.
        """
        active_agents = [a for a in self._admitted if a.status == AttendeeStatus.INSIDE]
        if not active_agents:
            return

        # --- PHASE 1: Form conversations based on interest overlap ---
        self._conversations = []
        in_convo: set[str] = set()

        # Sort by energy (extroverts/high-energy initiate)
        initiators = sorted(active_agents, key=lambda a: (
            1.0 if a.profile.personality_type == PersonalityType.EXTROVERT else 0.3,
            a.energy,
        ), reverse=True)

        topics = self.event_config.topic_categories or ["General Discussion"]

        for agent in initiators:
            if agent.profile.id in in_convo:
                continue
            if agent.energy < 0.3:
                continue  # Too tired to initiate

            # Find best conversation partner based on interest overlap
            candidates = [
                a for a in active_agents
                if a.profile.id != agent.profile.id
                and a.profile.id not in in_convo
                and a.energy > 0.2
            ]
            if not candidates:
                continue

            # Score each candidate by interest overlap
            my_interests = set(i.lower() for i in agent.profile.interests + agent.profile.expertise_areas)
            scored_candidates = []
            for c in candidates:
                their_interests = set(i.lower() for i in c.profile.interests + c.profile.expertise_areas)
                overlap = len(my_interests & their_interests)
                # Extroverts are easier to approach
                approach_bonus = 0.3 if c.profile.personality_type == PersonalityType.EXTROVERT else 0
                # Rapport from previous meetings
                rapport = agent.people_met.get(c.profile.id, 0)
                score = overlap * 0.5 + approach_bonus + rapport * 0.3 + random.uniform(0, 0.5)
                scored_candidates.append((score, c))

            scored_candidates.sort(key=lambda x: x[0], reverse=True)

            # Conversation happens if best match is decent (or extrovert forces it)
            if not scored_candidates:
                continue
            best_score, partner = scored_candidates[0]
            is_extrovert = agent.profile.personality_type == PersonalityType.EXTROVERT

            if best_score < 0.5 and not is_extrovert:
                continue  # Introvert won't approach weak match

            # Form conversation
            participants = [agent, partner]
            in_convo.add(agent.profile.id)
            in_convo.add(partner.profile.id)

            # Maybe pull in a third person (extroverts do this)
            if is_extrovert and random.random() < 0.25 and len(scored_candidates) > 1:
                _, third = scored_candidates[1]
                if third.profile.id not in in_convo:
                    participants.append(third)
                    in_convo.add(third.profile.id)

            # Find the most relevant topic
            all_interests = set()
            for p in participants:
                all_interests.update(i.lower() for i in p.profile.interests)
            best_topic = topics[0] if topics else "General"
            best_topic_score = 0
            for t in topics:
                t_words = set(t.lower().split())
                match = sum(1 for i in all_interests if any(w in i for w in t_words))
                if match > best_topic_score:
                    best_topic_score = match
                    best_topic = t

            # Conversation quality based on interest overlap between all participants
            pairwise_overlaps = []
            for i, p1 in enumerate(participants):
                for p2 in participants[i+1:]:
                    s1 = set(x.lower() for x in p1.profile.interests + p1.profile.expertise_areas)
                    s2 = set(x.lower() for x in p2.profile.interests + p2.profile.expertise_areas)
                    pairwise_overlaps.append(len(s1 & s2))
            avg_overlap = sum(pairwise_overlaps) / max(1, len(pairwise_overlaps))
            quality = min(1.0, avg_overlap / 3 + random.uniform(0.1, 0.3))

            turn = random.randint(1, 6)
            max_turns = 6 if len(participants) == 2 else 10

            # Contact exchange likelihood: high quality + deep conversation + aligned goals
            contact_likelihood = min(0.95, quality * 0.4 + (turn / max_turns) * 0.3 + random.uniform(0, 0.2))

            self._conversations.append({
                "participants": [p.profile.name for p in participants],
                "topic": best_topic,
                "turn": turn,
                "max_turns": max_turns,
                "quality": round(quality, 2),
                "contact_likelihood": round(contact_likelihood, 2),
            })

            # Update agent state for participants
            for p in participants:
                p.last_action = "conversing"
                p.consecutive_idle_ticks = 0
                # Build rapport
                for other in participants:
                    if other.profile.id != p.profile.id:
                        current_rapport = p.people_met.get(other.profile.id, 0)
                        p.people_met[other.profile.id] = min(1.0, current_rapport + quality * 0.15)

        # Mark non-conversing agents as idle
        for agent in active_agents:
            if agent.profile.id not in in_convo:
                agent.last_action = "idle"
                agent.consecutive_idle_ticks += 1

        # --- PHASE 2: Update satisfaction based on what actually happened ---
        for agent in active_agents:
            # Satisfaction delta depends on whether they're in a conversation
            if agent.profile.id in in_convo:
                # Find their conversation quality
                my_convos = [c for c in self._conversations if agent.profile.name in c["participants"]]
                if my_convos:
                    best_quality = max(c["quality"] for c in my_convos)
                    # Good conversation = satisfaction boost
                    delta = best_quality * 0.15 + random.uniform(-0.02, 0.05)
                else:
                    delta = random.uniform(-0.03, 0.05)
            else:
                # Idle = satisfaction drops, especially for extroverts
                idle_penalty = -0.08 if agent.profile.personality_type == PersonalityType.EXTROVERT else -0.04
                idle_penalty -= agent.consecutive_idle_ticks * 0.02  # Gets worse over time
                delta = idle_penalty + random.uniform(-0.02, 0.02)

            # Energy decay
            agent.energy = max(0.1, agent.energy - random.uniform(0.02, 0.06))

            # Low energy = harder to maintain satisfaction
            if agent.energy < 0.3:
                delta -= 0.03

            # EMA: S(t) = 0.7 * S(t-1) + 0.3 * new_signal
            raw = max(0.0, min(1.0, agent.satisfaction + delta))
            agent.satisfaction = round(0.7 * agent.satisfaction + 0.3 * raw, 3)
            agent.satisfaction = max(0.05, min(1.0, agent.satisfaction))

            # Mood reflects satisfaction
            if agent.satisfaction > 0.7:
                agent.mood = random.choice(["excited", "engaged", "happy"])
            elif agent.satisfaction > 0.5:
                agent.mood = random.choice(["neutral", "interested", "calm"])
            elif agent.satisfaction > 0.3:
                agent.mood = random.choice(["bored", "restless", "disengaged"])
            else:
                agent.mood = random.choice(["frustrated", "wanting to leave", "checked out"])

        # --- PHASE 3: Exit check ---
        for agent in active_agents:
            if agent.satisfaction < self.event_config.exit_threshold_immediate:
                agent.status = AttendeeStatus.EXITED
                self._add_log(f"{agent.profile.name} left — satisfaction crashed ({agent.satisfaction:.0%})")
                self.bus.publish(Event(
                    type=EventType.AGENT_EXITED, tick=self._tick,
                    timestamp=datetime.now(), source=agent.profile.id,
                    data={"agent_id": agent.profile.id, "agent_name": agent.profile.name},
                ))
            elif agent.satisfaction < self.event_config.exit_threshold_sustained:
                agent.ticks_at_low_satisfaction += 1
                if agent.ticks_at_low_satisfaction >= self.event_config.exit_patience_ticks:
                    agent.status = AttendeeStatus.EXITED
                    self._add_log(f"{agent.profile.name} left — sustained low satisfaction ({agent.ticks_at_low_satisfaction} ticks)")
                    self.bus.publish(Event(
                        type=EventType.AGENT_EXITED, tick=self._tick,
                        timestamp=datetime.now(), source=agent.profile.id,
                        data={"agent_id": agent.profile.id, "agent_name": agent.profile.name},
                    ))
            else:
                agent.ticks_at_low_satisfaction = 0

        # Refresh after exits
        active_agents = [a for a in self._admitted if a.status == AttendeeStatus.INSIDE]

        # --- PHASE 4: Orchestrator, DJ, Predictions ---
        if self._tick % 2 == 0:
            self._generate_mock_orchestrator(active_agents)

        if self._tick % 5 == 0:
            topics_list = self.event_config.topic_categories or ["General Discussion"]
            self._dj_state = {
                "current_topic": random.choice(topics_list),
                "action": random.choice(["HOLDING", "SHIFTED", "MONITORING"]),
                "last_change_tick": self._tick if random.random() < 0.3 else self._dj_state.get("last_change_tick", 0),
                "reason": random.choice([
                    "Topic gaining traction, holding steady.",
                    "Previous topic stale, shifting to match newcomer interests.",
                    "Multiple idle agents — trying new topic to re-engage.",
                    "High satisfaction with current topic, monitoring.",
                ]),
                "next_check_tick": self._tick + 5,
            }

        # Predictions based on actual state
        self._predictions = []
        for a in sorted(active_agents, key=lambda x: x.satisfaction)[:8]:
            if a.satisfaction < 0.2:
                action = f"will leave in ~{max(1, self.event_config.exit_patience_ticks - a.ticks_at_low_satisfaction)} ticks"
                conf = 0.9
            elif a.satisfaction < 0.35:
                action = "at risk — needs a good conversation"
                conf = 0.7
            elif a.consecutive_idle_ticks > 3:
                action = f"idle {a.consecutive_idle_ticks} ticks — looking for partner"
                conf = 0.8
            elif a.satisfaction > 0.7 and a.profile.personality_type == PersonalityType.EXTROVERT:
                action = "likely to pull someone into conversation"
                conf = 0.6
            elif a.satisfaction > 0.6:
                action = "engaged — satisfaction stable"
                conf = 0.5
            else:
                action = "moderate — could go either way"
                conf = 0.4
            self._predictions.append({
                "agent": a.profile.name.split()[0],
                "action": action,
                "confidence": round(conf, 1),
            })

    def _generate_mock_orchestrator(self, active_agents: list[AttendeeState]) -> None:
        room_count = len(active_agents)
        if room_count == 0:
            self._orchestrator_context = "Room is empty. Need to seed attendees."
            return

        satisfaction_avg = sum(a.satisfaction for a in active_agents) / room_count
        idle_count = len([a for a in active_agents if a.consecutive_idle_ticks > 2])

        personality_counts: dict[str, int] = {}
        for a in active_agents:
            pt = a.profile.personality_type.value
            personality_counts[pt] = personality_counts.get(pt, 0) + 1

        parts = []
        if satisfaction_avg < 0.4:
            parts.append("Satisfaction is dropping — room needs fresh energy or a topic shift.")
        elif satisfaction_avg > 0.6:
            parts.append("Room vibe is positive — conversations are productive.")
        else:
            parts.append("Room is finding its groove — satisfaction is moderate.")

        if idle_count > 2:
            parts.append(f"{idle_count} people idle — extroverts needed to activate them.")

        extrovert_ratio = personality_counts.get("extrovert", 0) / max(1, room_count)
        if extrovert_ratio < 0.3:
            parts.append("Room is introvert-heavy — could use more social energy.")

        # Diversity assessment
        title_words: set[str] = set()
        for a in active_agents:
            for w in a.profile.title.lower().split():
                title_words.add(w)
        if "designer" not in title_words and "design" not in title_words:
            parts.append("No design perspective in the room — consider admitting designers.")
        if "product" not in title_words:
            parts.append("Missing product management voice.")

        at_risk = [a for a in active_agents if a.satisfaction < 0.3]
        if at_risk:
            names = ", ".join(a.profile.name.split()[0] for a in at_risk[:3])
            parts.append(f"At risk: {names} — low satisfaction, may leave soon.")

        self._orchestrator_context = " ".join(parts)

    def _sync_from_pool(self) -> None:
        """Sync dashboard data from real AgentPool after a tick."""
        if not self._pool:
            return

        # Sync conversations from pool
        active_convos = self._pool.get_active_conversations()
        self._conversations = []
        for conv in active_convos:
            summary = conv.get_summary()
            self._conversations.append({
                "participants": [p for p in conv.participants],
                "topic": conv.topic or "general",
                "turn": conv.total_turns,
                "max_turns": conv.max_turns,
                "quality": round(summary.get("satisfaction_with_exchange", 0.5), 2),
                "contact_likelihood": round(min(0.95, summary.get("satisfaction_with_exchange", 0.5) * 0.5 + conv.total_turns / conv.max_turns * 0.3), 2),
            })

        # Sync orchestrator analysis
        if self._pool.orchestrator and self._pool.orchestrator.last_analysis:
            analysis = self._pool.orchestrator.last_analysis
            self._orchestrator_context = analysis.event_narrative or analysis.vibe_assessment or ""

        # Sync DJ state
        if self._pool.dj:
            dj = self._pool.dj
            self._dj_state = {
                "current_topic": dj.current_topic,
                "action": "HOLDING",
                "last_change_tick": dj._last_cycle_tick,
                "reason": "",
                "next_check_tick": dj._last_cycle_tick + 5,
            }

        # Sync admitted list status from pool (agents that exited)
        for state in self._admitted:
            if state.profile.id in self._pool._exited_agents:
                state.status = AttendeeStatus.EXITED

        # Generate predictions from real agent state
        active_agents = self._pool.attendee_agents
        self._predictions = []
        for agent in sorted(active_agents, key=lambda a: a.state.satisfaction)[:8]:
            a = agent.state
            if a.satisfaction < 0.2:
                action = f"will leave in ~{max(1, 5 - a.ticks_at_low_satisfaction)} ticks"
                conf = 0.9
            elif a.satisfaction < 0.35:
                action = "at risk — needs a good conversation"
                conf = 0.7
            elif a.consecutive_idle_ticks > 3:
                action = f"idle {a.consecutive_idle_ticks} ticks — looking for partner"
                conf = 0.8
            elif a.satisfaction > 0.7 and a.profile.personality_type == PersonalityType.EXTROVERT:
                action = "likely to pull someone into conversation"
                conf = 0.6
            elif a.satisfaction > 0.6:
                action = "engaged — satisfaction stable"
                conf = 0.5
            else:
                action = "moderate — could go either way"
                conf = 0.4
            self._predictions.append({
                "agent": a.profile.name.split()[0],
                "action": action,
                "confidence": round(conf, 1),
            })

    def _update_event_state(self) -> None:
        active = [a for a in self._admitted if a.status == AttendeeStatus.INSIDE]
        self._event_state.current_tick = self._tick
        self._event_state.room_size = len(active)
        self._event_state.total_admitted = len(self._admitted)
        self._event_state.total_rejected = len(self._rejected)
        self._event_state.queue_remaining = len(self._queue)
        self._event_state.active_conversations = len(self._conversations)
        exited = [a for a in self._admitted if a.status == AttendeeStatus.EXITED]
        self._event_state.total_exited = len(exited)

        if active:
            self._event_state.overall_satisfaction = sum(a.satisfaction for a in active) / len(active)
        else:
            self._event_state.overall_satisfaction = 0.5

        # Crowd energy: composite of conversation ratio, idle ratio, satisfaction, and fill
        # NOT just headcount — it's about how alive the room feels
        room_size = len(active)
        if room_size == 0:
            self._event_state.crowd_energy = 0.0
        else:
            # What % of people are actually in conversations?
            conversing = len([a for a in active if a.last_action == "conversing"])
            convo_ratio = conversing / room_size

            # What % are idle too long?
            idle_long = len([a for a in active if a.consecutive_idle_ticks > 2])
            idle_penalty = idle_long / room_size

            # Average satisfaction
            avg_sat = self._event_state.overall_satisfaction

            # Fill ratio — some base energy from just having people
            fill = min(1.0, room_size / max(1, self.event_config.ideal_room_size))

            # Weighted composite
            energy = (
                0.30 * convo_ratio      # Conversations drive energy
                + 0.25 * avg_sat        # Happy people = energetic room
                + 0.25 * fill           # More people = more energy (up to ideal)
                - 0.20 * idle_penalty   # Idle people drag energy down
            )
            self._event_state.crowd_energy = round(max(0.05, min(1.0, energy)), 2)

        # Update vibe state based on satisfaction AND energy
        sat = self._event_state.overall_satisfaction
        energy = self._event_state.crowd_energy
        combined = sat * 0.6 + energy * 0.4

        if combined > 0.6:
            self._event_state.vibe = VibeState.BUZZING
        elif combined > 0.45:
            self._event_state.vibe = VibeState.WARMING
        elif combined > 0.3:
            self._event_state.vibe = VibeState.COOLING
        elif len(active) < self.event_config.min_meaningful_size:
            self._event_state.vibe = VibeState.COLD
        else:
            self._event_state.vibe = VibeState.DEAD

    # --- Dynamic room-aware scoring ---

    def _compute_contextual_score(self, attendee: AttendeeProfile) -> dict:
        """Score an attendee based on what the room currently needs.

        Returns dict with fit, diversity, influence, vibe, total, recommendation, addition.
        """
        active = [a for a in self._admitted if a.status == AttendeeStatus.INSIDE]
        room_size = len(active)
        max_cap = self.event_config.max_capacity

        # --- FIT SCORE ---
        # How well do their interests/expertise match event topics?
        event_topics = set(t.lower() for t in (self.event_config.topic_categories or []))
        candidate_areas = set(a.lower() for a in attendee.expertise_areas + attendee.interests)
        if event_topics:
            overlap = len(candidate_areas & event_topics) + sum(
                1 for c in candidate_areas for t in event_topics
                if c in t or t in c
            )
            fit = min(1.0, overlap / max(1, len(event_topics)) * 0.5 + 0.3)
        else:
            fit = 0.5
        # Add noise
        fit = max(0.1, min(1.0, fit + random.uniform(-0.1, 0.1)))

        # --- DIVERSITY SCORE ---
        # How different are they from who's already in the room?
        room_expertise: dict[str, int] = {}
        room_titles: dict[str, int] = {}
        room_companies: set[str] = set()
        room_personalities: dict[str, int] = {}
        for a in active:
            for e in a.profile.expertise_areas:
                key = e.lower().strip()
                room_expertise[key] = room_expertise.get(key, 0) + 1
            for w in a.profile.title.lower().split():
                room_titles[w] = room_titles.get(w, 0) + 1
            if a.profile.company:
                room_companies.add(a.profile.company.lower().strip())
            pt = a.profile.personality_type.value
            room_personalities[pt] = room_personalities.get(pt, 0) + 1

        # Expertise overlap penalty — more overlap = lower diversity
        expertise_overlap = sum(
            room_expertise.get(e.lower().strip(), 0)
            for e in attendee.expertise_areas
        )
        max_possible = len(attendee.expertise_areas) * room_size if attendee.expertise_areas else 1
        overlap_ratio = expertise_overlap / max(1, max_possible)
        diversity = max(0.1, 1.0 - overlap_ratio * 3)  # Heavy penalty for overlap

        # Bonus for new company
        if attendee.company and attendee.company.lower().strip() not in room_companies:
            diversity = min(1.0, diversity + 0.15)

        # Bonus for underrepresented personality
        total_personalities = sum(room_personalities.values()) or 1
        my_personality = attendee.personality_type.value
        my_ratio = room_personalities.get(my_personality, 0) / total_personalities
        if my_ratio < 0.25:
            diversity = min(1.0, diversity + 0.1)

        # Check for truly unique skills
        candidate_unique = set(e.lower().strip() for e in attendee.expertise_areas)
        room_all_expertise = set(room_expertise.keys())
        novel_skills = candidate_unique - room_all_expertise
        if novel_skills:
            diversity = min(1.0, diversity + len(novel_skills) * 0.08)

        diversity = max(0.05, min(1.0, diversity + random.uniform(-0.05, 0.05)))

        # --- INFLUENCE SCORE ---
        from src.bouncer.scoring_engine import _match_influence_rank
        influence = _match_influence_rank(attendee, self.event_config.influence_ranks)

        # --- CAPACITY PRESSURE ---
        # As room fills up, the bar gets higher. Above 80% capacity, scores get compressed.
        fill_ratio = room_size / max(1, max_cap)
        capacity_penalty = 0.0
        if fill_ratio > 0.8:
            capacity_penalty = (fill_ratio - 0.8) * 1.5  # Up to 0.3 penalty at 100%
        elif fill_ratio > 0.6:
            capacity_penalty = (fill_ratio - 0.6) * 0.5  # Mild pressure

        # --- TOTAL ---
        # Weighted: fit 30%, diversity 35%, influence 20%, room_need 15%
        # Room need: how much does the room NEED this person right now?
        room_sat = self._event_state.overall_satisfaction if self._event_state else 0.5
        idle_agents = len([a for a in active if a.consecutive_idle_ticks > 2])

        room_need = 0.5
        if attendee.personality_type == PersonalityType.EXTROVERT and idle_agents > 3:
            room_need = 0.8  # Room needs social energy
        if room_sat < 0.4:
            room_need = min(1.0, room_need + 0.2)  # Room needs fresh blood

        total = (
            0.30 * fit
            + 0.35 * diversity
            + 0.20 * influence
            + 0.15 * room_need
            - capacity_penalty
        )
        total = round(max(0.05, min(1.0, total)), 2)

        # Dynamic threshold — harder to get in as room fills
        threshold = 0.45 + fill_ratio * 0.2  # 0.45 at empty, 0.65 at full
        recommendation = "ADMIT" if total >= threshold else "REJECT"

        # --- PERCEIVED ADDITION ---
        addition_parts = []
        if novel_skills:
            addition_parts.append(f"Brings unique expertise in {', '.join(list(novel_skills)[:3])}.")
        elif candidate_unique:
            overlap_skills = candidate_unique & room_all_expertise
            if overlap_skills:
                addition_parts.append(f"Overlaps with existing {', '.join(list(overlap_skills)[:2])} expertise.")
            else:
                addition_parts.append(f"Brings {', '.join(attendee.expertise_areas[:2])} perspective.")

        if attendee.company:
            if attendee.company.lower().strip() not in room_companies:
                addition_parts.append(f"First person from {attendee.company}.")
            else:
                addition_parts.append(f"Another {attendee.company} employee (already represented).")

        if attendee.personality_type == PersonalityType.EXTROVERT and idle_agents > 2:
            addition_parts.append(f"Extrovert energy could activate {idle_agents} idle people.")
        elif attendee.personality_type == PersonalityType.INTROVERT:
            addition_parts.append("Introvert — will need existing conversations to join.")

        if fill_ratio > 0.8:
            addition_parts.append(f"Room is {int(fill_ratio*100)}% full — high bar for admission.")

        if not addition_parts:
            addition_parts.append(f"Looking to {attendee.goals[0].lower() if attendee.goals else 'network'}.")

        addition = " ".join(addition_parts)

        return {
            "fit": round(fit, 2),
            "diversity": round(diversity, 2),
            "influence": round(influence, 2),
            "room_need": round(room_need, 2),
            "total": total,
            "recommendation": recommendation,
            "addition": addition,
            "threshold": round(threshold, 2),
        }

    # --- Bouncer flow (no camera — direct contextual scoring) ---

    async def _present_next(self) -> None:
        """Present the next person in queue with room-aware scoring."""
        # Enforce capacity
        active_count = len([a for a in self._admitted if a.status == AttendeeStatus.INSIDE])
        if active_count >= self.event_config.max_capacity:
            self._current_attendee_data = None
            self._presenting = False
            self._bouncer_step = ""
            self._add_log(f"Room is at max capacity ({self.event_config.max_capacity}). No more admissions.")
            await self._notify()
            return

        if not self._queue:
            self._current_attendee_data = None
            self._presenting = False
            self._bouncer_step = ""
            self._add_log("Queue empty — all attendees processed.")
            await self._notify()
            return

        attendee = self._queue[0]
        self._presenting = True

        # Step 1: Show profile
        self._bouncer_step = "profile"
        self._current_attendee_data = {
            "id": attendee.id,
            "name": attendee.name,
            "title": attendee.title,
            "company": attendee.company,
            "bio": attendee.bio,
            "interests": attendee.interests,
            "goals": attendee.goals,
            "personality": attendee.personality_type.value,
            "style": attendee.conversation_style.value,
            "expertise": attendee.expertise_areas,
            "addition": "",
            "scores": None,
            "recommendation": "",
        }
        await self._notify()

        try:
            # Step 2: Compute contextual score
            score_data = self._compute_contextual_score(attendee)

            self._current_attendee_data["addition"] = score_data["addition"]
            self._current_attendee_data["scores"] = {
                "fit": score_data["fit"],
                "diversity": score_data["diversity"],
                "influence": score_data["influence"],
                "room_need": score_data["room_need"],
                "total": score_data["total"],
            }
            self._current_attendee_data["recommendation"] = score_data["recommendation"]
            self._current_attendee_data["threshold"] = score_data["threshold"]
            self._bouncer_step = "waiting"
            self._add_log(f"Presenting: {attendee.name} (score: {score_data['total']:.2f} → {score_data['recommendation']})")
            await self._notify()

            # Step 3: Wait for user decision
            self._decision_event = asyncio.Event()
            await self._decision_event.wait()
            decision = self._pending_decision

            # Process decision
            self._queue.pop(0)
            if decision == "ADMIT":
                self._admit_attendee(attendee)
            else:
                self._reject_attendee(attendee)

            self._presenting = False
            self._bouncer_step = ""

            # Run a tick to simulate room dynamics after admission
            await self._run_one_tick()

            # Present next (check capacity again)
            await self._present_next()

        except asyncio.CancelledError:
            self._presenting = False
        except Exception:
            logger.exception("Error in bouncer flow")
            self._presenting = False
            self._bouncer_step = ""

    def _admit_attendee(self, attendee: AttendeeProfile) -> None:
        if self._pool and not self.mock_mode:
            agent = self._pool.spawn_attendee(attendee, tick=self._tick)
            self._admitted.append(agent.state)
        else:
            state = AttendeeState(profile=attendee, status=AttendeeStatus.INSIDE)
            state.satisfaction = 0.5
            state.tick_admitted = self._tick
            self._admitted.append(state)

            self.bus.publish(Event(
                type=EventType.ATTENDEE_ADMITTED,
                tick=self._tick,
                timestamp=datetime.now(),
                source="bouncer",
                data={"attendee_id": attendee.id, "attendee_name": attendee.name, "tick": self._tick},
            ))
        self._add_log(f"ADMITTED: {attendee.name} ({attendee.title} @ {attendee.company})")

    def _reject_attendee(self, attendee: AttendeeProfile) -> None:
        self._rejected.append(attendee.id)

        self.bus.publish(Event(
            type=EventType.ATTENDEE_REJECTED,
            tick=self._tick,
            timestamp=datetime.now(),
            source="bouncer",
            data={"attendee_id": attendee.id, "attendee_name": attendee.name, "tick": self._tick},
        ))
        self._add_log(f"REJECTED: {attendee.name} ({attendee.title} @ {attendee.company})")

    # (Bouncer flow callbacks removed — using direct scoring without camera)

    # --- Bus event handler ---

    def _on_bus_event(self, event: Event) -> None:
        data = event.data
        entry = ""
        if event.type == EventType.ATTENDEE_ADMITTED:
            entry = f"{data.get('attendee_name', '?')} admitted"
        elif event.type == EventType.ATTENDEE_REJECTED:
            entry = f"{data.get('attendee_name', '?')} rejected"
        elif event.type == EventType.CONVERSATION_STARTED:
            entry = "Conversation started"
        elif event.type == EventType.AGENT_EXITED:
            entry = f"{data.get('agent_name', data.get('agent_id', '?'))} left the event"
        elif event.type == EventType.TOPIC_CHANGED:
            entry = f"Topic changed to {data.get('topic', '?')}"
        elif event.type == EventType.VIBE_SHIFT_DETECTED:
            entry = f"Vibe shift: {data.get('new_vibe', '?')}"

        # Don't double-add if _add_log already caught it
        # Only add bus-driven entries for non-bouncer events
        if entry and event.source not in ("bouncer", "auto_seed", "system"):
            self._event_log.insert(0, {"tick": event.tick, "text": entry})
            if len(self._event_log) > 100:
                self._event_log = self._event_log[:100]

    # --- CSV hot-reload ---

    def _check_csv_for_new_attendees(self) -> None:
        if not self._csv_path or not self._csv_path.exists():
            return
        try:
            all_attendees = load_attendees_from_csv(self._csv_path)
        except Exception:
            return

        new_count = 0
        for attendee in all_attendees:
            if attendee.id not in self._known_ids:
                self._known_ids.add(attendee.id)
                self._queue.append(attendee)
                new_count += 1
                self._add_log(f"New attendee from CSV: {attendee.name}")

        if new_count > 0:
            self._add_log(f"Added {new_count} new attendees to queue")

    # --- State export ---

    def _get_agent_dicts(self) -> list[dict]:
        result = []

        if self._pool and not self.mock_mode:
            # Real mode: read from pool's live agents
            for agent in self._pool.attendee_agents:
                a = agent.state
                result.append({
                    "id": a.profile.id,
                    "name": a.profile.name,
                    "title": a.profile.title,
                    "company": a.profile.company,
                    "satisfaction": round(a.satisfaction, 2),
                    "energy": round(a.energy, 2),
                    "mood": a.mood,
                    "status": a.last_action or "idle",
                    "consecutive_idle_ticks": a.consecutive_idle_ticks,
                    "personality_type": a.profile.personality_type.value,
                    "location": a.location,
                    "in_conversation": agent.is_in_conversation,
                })
        else:
            # Mock mode: read from self._admitted
            for a in self._admitted:
                if a.status != AttendeeStatus.INSIDE:
                    continue
                result.append({
                    "id": a.profile.id,
                    "name": a.profile.name,
                    "title": a.profile.title,
                    "company": a.profile.company,
                    "satisfaction": round(a.satisfaction, 2),
                    "energy": round(a.energy, 2),
                    "mood": a.mood,
                    "status": a.last_action or "idle",
                    "consecutive_idle_ticks": a.consecutive_idle_ticks,
                    "personality_type": a.profile.personality_type.value,
                })

        # Sort by satisfaction descending
        result.sort(key=lambda x: x["satisfaction"], reverse=True)
        return result

    def get_full_state(self) -> dict:
        """Return everything the UI needs in one dict."""
        active = [a for a in self._admitted if a.status == AttendeeStatus.INSIDE]
        room_size = len(active)
        conversing = len([a for a in active if a.last_action == "conversing"])
        idle_short = len([a for a in active if a.last_action == "idle" and a.consecutive_idle_ticks <= 2])
        idle_long = len([a for a in active if a.consecutive_idle_ticks > 2])
        at_risk = len([a for a in active if a.satisfaction < 0.3])
        exits = len([a for a in self._admitted if a.status == AttendeeStatus.EXITED])

        # Compute room metrics ratios
        convo_ratio = conversing / max(1, room_size)
        idle_ratio = idle_long / max(1, room_size)
        avg_convo_quality = 0.0
        avg_contact_likelihood = 0.0
        if self._conversations:
            avg_convo_quality = sum(c.get("quality", 0.5) for c in self._conversations) / len(self._conversations)
            avg_contact_likelihood = sum(c.get("contact_likelihood", 0) for c in self._conversations) / len(self._conversations)

        # Per-person "current value" score — how much is each person contributing right now?
        agents_data = self._get_agent_dicts()
        for ad in agents_data:
            # Current contribution = satisfaction + conversation quality + rapport network size
            agent_state = next((a for a in active if a.profile.id == ad["id"]), None)
            if agent_state:
                rapport_count = len([v for v in agent_state.people_met.values() if v > 0.1])
                is_conversing = 1.0 if ad["status"] == "conversing" else 0.0
                contribution = (
                    0.35 * ad["satisfaction"]
                    + 0.25 * is_conversing
                    + 0.20 * min(1.0, rapport_count / max(1, room_size) * 5)
                    + 0.20 * agent_state.energy
                )
                ad["contribution"] = round(contribution, 2)
                ad["connections"] = rapport_count
            else:
                ad["contribution"] = 0
                ad["connections"] = 0

        return {
            "type": "state_update",
            "phase": self.phase.value,
            "tick": self._tick,
            "paused": self._paused,
            "event_type": self.event_config.event_type if self.event_config else "",
            "room": {
                "size": room_size,
                "max": self.event_config.max_capacity if self.event_config else 60,
                "queue": len(self._queue),
                "satisfaction": round(self._event_state.overall_satisfaction, 2) if self._event_state else 0.5,
                "crowd_energy": round(self._event_state.crowd_energy, 2) if self._event_state else 0,
                "vibe": self._event_state.vibe.value if self._event_state else "cold",
                "exits": exits,
                "at_risk": at_risk,
                "active_conversations": len(self._conversations),
                "idle_count": idle_long,
                # New ratios
                "convo_ratio": round(convo_ratio, 2),
                "idle_ratio": round(idle_ratio, 2),
                "avg_convo_quality": round(avg_convo_quality, 2),
                "avg_contact_likelihood": round(avg_contact_likelihood, 2),
                "conversing": conversing,
                "idle_short": idle_short,
                "idle_long": idle_long,
            },
            "current_attendee": self._current_attendee_data,
            "bouncer_step": self._bouncer_step,
            "agents": agents_data,
            "conversations": self._conversations,
            "orchestrator_notes": self._orchestrator_context,
            "dj": self._dj_state,
            "predictions": self._predictions,
            "event_log": self._event_log[:50],
        }

    # --- Comparison / What-If Simulation ---

    def get_all_attendees_for_comparison(self) -> list[dict]:
        """Return every attendee (admitted + queue + rejected) for the comparison UI."""
        result = []
        admitted_ids = {a.profile.id for a in self._admitted}
        rejected_ids = set(self._rejected)

        for profile in self._all_attendees:
            # Determine current status
            if profile.id in admitted_ids:
                state = next((a for a in self._admitted if a.profile.id == profile.id), None)
                current_status = "admitted"
                satisfaction = round(state.satisfaction, 2) if state else 0.5
                exited = state.status == AttendeeStatus.EXITED if state else False
            elif profile.id in rejected_ids:
                current_status = "rejected"
                satisfaction = 0.5
                exited = False
            else:
                current_status = "queue"
                satisfaction = 0.5
                exited = False

            result.append({
                "id": profile.id,
                "name": profile.name,
                "title": profile.title,
                "company": profile.company,
                "personality": profile.personality_type.value,
                "interests": profile.interests[:3],
                "current_status": current_status,
                "satisfaction": satisfaction,
                "exited": exited,
            })

        return result

    def _simulate_comparison_tick(self, agents: list[AttendeeState]) -> tuple[list[dict], list[AttendeeState]]:
        """Run one tick of simulation on an isolated agent list.

        Same logic as _simulate_mock_tick but operates on the provided list
        without touching self._conversations, self._event_log, or publishing bus events.
        Returns (conversations_list, agents) after mutation.
        """
        import copy

        active_agents = [a for a in agents if a.status == AttendeeStatus.INSIDE]
        if not active_agents:
            return [], agents

        conversations = []
        in_convo: set[str] = set()

        # Sort by energy (extroverts/high-energy initiate)
        initiators = sorted(active_agents, key=lambda a: (
            1.0 if a.profile.personality_type == PersonalityType.EXTROVERT else 0.3,
            a.energy,
        ), reverse=True)

        topics = self.event_config.topic_categories or ["General Discussion"]

        for agent in initiators:
            if agent.profile.id in in_convo:
                continue
            if agent.energy < 0.3:
                continue

            candidates = [
                a for a in active_agents
                if a.profile.id != agent.profile.id
                and a.profile.id not in in_convo
                and a.energy > 0.2
            ]
            if not candidates:
                continue

            my_interests = set(i.lower() for i in agent.profile.interests + agent.profile.expertise_areas)
            scored_candidates = []
            for c in candidates:
                their_interests = set(i.lower() for i in c.profile.interests + c.profile.expertise_areas)
                overlap = len(my_interests & their_interests)
                approach_bonus = 0.3 if c.profile.personality_type == PersonalityType.EXTROVERT else 0
                rapport = agent.people_met.get(c.profile.id, 0)
                score = overlap * 0.5 + approach_bonus + rapport * 0.3 + random.uniform(0, 0.5)
                scored_candidates.append((score, c))

            scored_candidates.sort(key=lambda x: x[0], reverse=True)
            if not scored_candidates:
                continue

            best_score, partner = scored_candidates[0]
            is_extrovert = agent.profile.personality_type == PersonalityType.EXTROVERT

            if best_score < 0.5 and not is_extrovert:
                continue

            participants = [agent, partner]
            in_convo.add(agent.profile.id)
            in_convo.add(partner.profile.id)

            if is_extrovert and random.random() < 0.25 and len(scored_candidates) > 1:
                _, third = scored_candidates[1]
                if third.profile.id not in in_convo:
                    participants.append(third)
                    in_convo.add(third.profile.id)

            # Find best topic
            all_interests = set()
            for p in participants:
                all_interests.update(i.lower() for i in p.profile.interests)
            best_topic = topics[0] if topics else "General"
            best_topic_score = 0
            for t in topics:
                t_words = set(t.lower().split())
                match = sum(1 for i in all_interests if any(w in i for w in t_words))
                if match > best_topic_score:
                    best_topic_score = match
                    best_topic = t

            # Quality
            pairwise_overlaps = []
            for i, p1 in enumerate(participants):
                for p2 in participants[i+1:]:
                    s1 = set(x.lower() for x in p1.profile.interests + p1.profile.expertise_areas)
                    s2 = set(x.lower() for x in p2.profile.interests + p2.profile.expertise_areas)
                    pairwise_overlaps.append(len(s1 & s2))
            avg_overlap = sum(pairwise_overlaps) / max(1, len(pairwise_overlaps))
            quality = min(1.0, avg_overlap / 3 + random.uniform(0.1, 0.3))

            turn = random.randint(1, 6)
            max_turns = 6 if len(participants) == 2 else 10

            conversations.append({
                "participants": [p.profile.name for p in participants],
                "topic": best_topic,
                "turn": turn,
                "max_turns": max_turns,
                "quality": round(quality, 2),
            })

            for p in participants:
                p.last_action = "conversing"
                p.consecutive_idle_ticks = 0
                for other in participants:
                    if other.profile.id != p.profile.id:
                        current_rapport = p.people_met.get(other.profile.id, 0)
                        p.people_met[other.profile.id] = min(1.0, current_rapport + quality * 0.15)

        # Mark idle
        for agent in active_agents:
            if agent.profile.id not in in_convo:
                agent.last_action = "idle"
                agent.consecutive_idle_ticks += 1

        # Update satisfaction
        for agent in active_agents:
            if agent.profile.id in in_convo:
                my_convos = [c for c in conversations if agent.profile.name in c["participants"]]
                if my_convos:
                    best_quality = max(c["quality"] for c in my_convos)
                    delta = best_quality * 0.15 + random.uniform(-0.02, 0.05)
                else:
                    delta = random.uniform(-0.03, 0.05)
            else:
                idle_penalty = -0.08 if agent.profile.personality_type == PersonalityType.EXTROVERT else -0.04
                idle_penalty -= agent.consecutive_idle_ticks * 0.02
                delta = idle_penalty + random.uniform(-0.02, 0.02)

            agent.energy = max(0.1, agent.energy - random.uniform(0.02, 0.06))
            if agent.energy < 0.3:
                delta -= 0.03

            raw = max(0.0, min(1.0, agent.satisfaction + delta))
            agent.satisfaction = round(0.7 * agent.satisfaction + 0.3 * raw, 3)
            agent.satisfaction = max(0.05, min(1.0, agent.satisfaction))

        # Exit check
        for agent in active_agents:
            if agent.satisfaction < self.event_config.exit_threshold_immediate:
                agent.status = AttendeeStatus.EXITED
            elif agent.satisfaction < self.event_config.exit_threshold_sustained:
                agent.ticks_at_low_satisfaction += 1
                if agent.ticks_at_low_satisfaction >= self.event_config.exit_patience_ticks:
                    agent.status = AttendeeStatus.EXITED
            else:
                agent.ticks_at_low_satisfaction = 0

        return conversations, agents

    def simulate_comparison(self, pool_a_ids: list[str], pool_b_ids: list[str], num_ticks: int = 10) -> dict:
        """Run parallel simulations for two pools and return predicted metrics."""
        import copy

        def build_agents(ids: list[str]) -> list[AttendeeState]:
            """Build agent list: deep-copy admitted, fresh state for others."""
            agents = []
            for aid in ids:
                # Check if already admitted
                existing = next((a for a in self._admitted if a.profile.id == aid), None)
                if existing:
                    agents.append(copy.deepcopy(existing))
                else:
                    # Find profile from all attendees
                    profile = next((p for p in self._all_attendees if p.id == aid), None)
                    if profile:
                        state = AttendeeState(profile=profile, status=AttendeeStatus.INSIDE)
                        state.satisfaction = round(random.uniform(0.45, 0.7), 2)
                        state.energy = round(random.uniform(0.7, 1.0), 2)
                        state.mood = "neutral"
                        state.tick_admitted = 0
                        agents.append(state)
            return agents

        def run_pool(ids: list[str]) -> dict:
            agents = build_agents(ids)
            all_convos = []
            for _ in range(num_ticks):
                convos, agents = self._simulate_comparison_tick(agents)
                all_convos = convos  # Keep last tick's convos

            # Compute final metrics
            active = [a for a in agents if a.status == AttendeeStatus.INSIDE]
            room_size = len(active)
            exits = len([a for a in agents if a.status == AttendeeStatus.EXITED])
            at_risk = len([a for a in active if a.satisfaction < 0.3])

            avg_satisfaction = sum(a.satisfaction for a in active) / max(1, room_size)

            # Crowd energy
            if room_size == 0:
                crowd_energy = 0.0
            else:
                conversing = len([a for a in active if a.last_action == "conversing"])
                convo_ratio = conversing / room_size
                idle_long = len([a for a in active if a.consecutive_idle_ticks > 2])
                idle_penalty = idle_long / room_size
                fill = min(1.0, room_size / max(1, self.event_config.ideal_room_size))
                crowd_energy = max(0.05, min(1.0,
                    0.30 * convo_ratio + 0.25 * avg_satisfaction + 0.25 * fill - 0.20 * idle_penalty
                ))

            # Vibe
            combined = avg_satisfaction * 0.6 + crowd_energy * 0.4
            if combined > 0.6:
                vibe = "buzzing"
            elif combined > 0.45:
                vibe = "warming"
            elif combined > 0.3:
                vibe = "cooling"
            elif room_size < self.event_config.min_meaningful_size:
                vibe = "cold"
            else:
                vibe = "dead"

            avg_convo_quality = 0.0
            if all_convos:
                avg_convo_quality = sum(c.get("quality", 0.5) for c in all_convos) / len(all_convos)

            return {
                "agents": [
                    {
                        "id": a.profile.id,
                        "name": a.profile.name,
                        "satisfaction": round(a.satisfaction, 2),
                        "status": a.status.value if hasattr(a.status, 'value') else str(a.status),
                    }
                    for a in agents
                ],
                "metrics": {
                    "avg_satisfaction": round(avg_satisfaction, 3),
                    "crowd_energy": round(crowd_energy, 3),
                    "vibe": vibe,
                    "exits": exits,
                    "conversations": len(all_convos),
                    "at_risk": at_risk,
                    "avg_convo_quality": round(avg_convo_quality, 3),
                },
            }

        return {
            "pool_a": run_pool(pool_a_ids),
            "pool_b": run_pool(pool_b_ids),
        }

    # --- Helpers ---

    def _add_log(self, text: str) -> None:
        self._event_log.insert(0, {"tick": self._tick, "text": text})
        if len(self._event_log) > 100:
            self._event_log = self._event_log[:100]

    async def _notify(self) -> None:
        if self.on_state_changed:
            await self.on_state_changed(self.get_full_state())
