"""Main tick-based simulation loop with play/pause and all 8 phases.

The EventLoop is the central orchestrator of the simulation. Each tick
executes 8 phases in sequence (from CLAUDE.md):

    1. BOUNCER PHASE   -- present next person from queue, wait for decision
    2. AGENT PHASE     -- all agents perceive -> evaluate -> act -> reflect (concurrent)
    3. EXIT CHECK      -- check satisfaction thresholds, remove exiting agents
    4. DJ PHASE        -- every 5 ticks, DJ reads room and acts
    5. MONITOR PHASE   -- compute metrics, detect vibe, adjust weights
    6. ORCHESTRATOR PHASE -- analyze bus, update bouncer context
    7. SCORING PHASE   -- update individual + overall satisfaction
    8. PERSIST         -- save state snapshot

Timing:
    - Each tick represents ~5 min of simulated event time.
    - In real time, a tick completes when all Claude API calls finish.
    - Agent phase runs all agents concurrently via asyncio.gather.
    - Scoring doesn't activate until min_meaningful_size agents are inside.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any, Callable, Coroutine, Optional, Protocol

from src.core.event_bus import Event, EventBus, EventType
from src.core.memory import EventMemory, EventState
from src.core.queue_manager import QueueManager
from src.models.scoring import WeightProfile
from src.scoring.aggregate import compute_overall_satisfaction
from src.scoring.context_weights import VibeState, adjust_weights
from src.scoring.individual import (
    compute_crowd_energy,
    compute_satisfaction,
    should_exit,
    update_low_satisfaction_counter,
)

logger = logging.getLogger(__name__)


# --- Protocol interfaces for pluggable components ---
# These define what the event loop expects from Session 3+ components.
# Concrete implementations will be provided when those sessions are built.


class BouncerHandler(Protocol):
    """Interface for the bouncer phase handler."""

    async def handle_bouncer_phase(
        self,
        tick: int,
        queue_manager: QueueManager,
        bus: EventBus,
    ) -> Optional[str]:
        """Present the next person to the bouncer and get a decision.

        Returns:
            The admitted attendee's ID, or None if rejected/skipped/queue empty.
        """
        ...


class AgentHandler(Protocol):
    """Interface for running all agent actions in a tick."""

    async def run_agents(
        self,
        tick: int,
        active_agent_ids: list[str],
        bus: EventBus,
    ) -> dict[str, dict[str, float]]:
        """Run perceive -> evaluate -> act -> reflect for all agents.

        Returns:
            Dict of agent_id -> scoring components dict with keys:
            topic_relevance, interaction_quality, goal_alignment.
        """
        ...


class DJHandler(Protocol):
    """Interface for the DJ phase."""

    async def run_dj_phase(self, tick: int, bus: EventBus) -> None:
        """DJ reads the room and optionally changes topic or spotlights."""
        ...


class MonitorHandler(Protocol):
    """Interface for the monitor phase."""

    async def run_monitor_phase(
        self,
        tick: int,
        bus: EventBus,
        agent_satisfactions: dict[str, float],
        room_size: int,
    ) -> Optional[VibeState]:
        """Compute metrics, detect vibe shifts, detect anomalies.

        Returns:
            The current VibeState (or None if unchanged).
        """
        ...


class OrchestratorHandler(Protocol):
    """Interface for the orchestrator phase."""

    async def run_orchestrator_phase(self, tick: int, bus: EventBus) -> None:
        """Analyze bus events and update bouncer context / dashboard."""
        ...


class CSVWatcher(Protocol):
    """Interface for the CSV hot-reload watcher."""

    def check_for_changes(self) -> Optional[list]:
        """Check if the CSV has been modified.

        Returns:
            A fresh list of AttendeeProfile objects if changes detected,
            or None if no changes.
        """
        ...


class EventLoop:
    """Central simulation loop with play/pause and all 8 tick phases.

    The event loop manages the lifecycle of the simulation. It coordinates
    all components (bouncer, agents, DJ, monitor, orchestrator) through
    well-defined phase interfaces.

    Usage:
        loop = EventLoop(config, bus, queue_manager, ...)
        await loop.start()  # Runs until stopped

        loop.pause()   # Pause the simulation
        loop.resume()  # Resume
        loop.stop()    # Stop completely
    """

    def __init__(
        self,
        config: dict[str, Any],
        bus: EventBus,
        queue_manager: QueueManager,
        memory: EventMemory,
        bouncer_handler: Optional[BouncerHandler] = None,
        agent_handler: Optional[AgentHandler] = None,
        dj_handler: Optional[DJHandler] = None,
        monitor_handler: Optional[MonitorHandler] = None,
        orchestrator_handler: Optional[OrchestratorHandler] = None,
        csv_watcher: Optional[CSVWatcher] = None,
        state_dir: str = "data/state",
    ) -> None:
        """Initialize the event loop.

        Args:
            config: Event configuration dict (matches EventConfig schema).
            bus: The shared EventBus instance.
            queue_manager: The QueueManager with loaded profiles.
            memory: EventMemory for state persistence.
            bouncer_handler: Handles presenting profiles to the bouncer.
            agent_handler: Runs all agent actions each tick.
            dj_handler: Handles DJ topic/spotlight decisions.
            monitor_handler: Computes metrics and detects vibe shifts.
            orchestrator_handler: Analyzes patterns and feeds bouncer context.
            csv_watcher: Optional CSV hot-reload watcher.
            state_dir: Directory for state snapshots.
        """
        self.config = config
        self.bus = bus
        self.queue_manager = queue_manager
        self.memory = memory
        self.state_dir = state_dir

        # Pluggable handlers (None until Session 3+ provides them)
        self._bouncer_handler = bouncer_handler
        self._agent_handler = agent_handler
        self._dj_handler = dj_handler
        self._monitor_handler = monitor_handler
        self._orchestrator_handler = orchestrator_handler
        self._csv_watcher = csv_watcher

        # Simulation state
        self.tick: int = 0
        self.running: bool = False
        self.paused: bool = False

        # Scoring state
        self._agent_satisfactions: dict[str, float] = {}
        self._agent_low_ticks: dict[str, int] = {}
        self._influence_ranks: dict[str, float] = {}
        self._active_agent_ids: list[str] = []
        self._overall_satisfaction: float = 0.0

        # Vibe and weight state
        self._current_vibe: VibeState = VibeState.ENERGETIC
        self._base_weights = WeightProfile(
            w_topic=config.get("base_weights", {}).get("w_topic", 0.20),
            w_interaction=config.get("base_weights", {}).get("w_interaction", 0.35),
            w_goal=config.get("base_weights", {}).get("w_goal", 0.30),
            w_crowd=config.get("base_weights", {}).get("w_crowd", 0.15),
        )
        self._current_weights: WeightProfile = adjust_weights(
            self._base_weights, self._current_vibe
        )

        # Config values
        self._ideal_room_size: int = config.get("ideal_room_size", 20)
        self._max_capacity: int = config.get("max_capacity", 30)
        self._min_meaningful_size: int = config.get("min_meaningful_size", 5)
        self._exit_threshold_sustained: float = config.get(
            "exit_threshold_sustained", 0.2
        )
        self._exit_threshold_immediate: float = config.get(
            "exit_threshold_immediate", 0.1
        )
        self._exit_patience_ticks: int = config.get("exit_patience_ticks", 5)
        self._dj_interval: int = config.get("dj_interval", 5)

        # Callbacks for external listeners (e.g., UI)
        self._on_tick_complete: list[Callable[[int], None]] = []

    async def start(self) -> None:
        """Initialize seed attendees and run the simulation loop.

        Seeds the admitted agents with the baseline satisfaction (0.5).
        Then enters the main tick loop, running until stop() is called.
        """
        self.running = True
        self.paused = False

        # Initialize seed attendees
        seed_ids = self.queue_manager.admitted_ids
        for agent_id in seed_ids:
            self._agent_satisfactions[agent_id] = 0.5
            self._agent_low_ticks[agent_id] = 0
            self._active_agent_ids.append(agent_id)

        # Load influence ranks from config
        self._influence_ranks = dict(self.config.get("influence_ranks", {}))

        logger.info(
            "Event loop starting: %d seed attendees, %d in queue, "
            "ideal_room=%d, min_meaningful=%d",
            len(seed_ids),
            self.queue_manager.queue_size,
            self._ideal_room_size,
            self._min_meaningful_size,
        )

        # Main loop
        while self.running:
            if self.paused:
                await asyncio.sleep(0.1)
                continue

            await self.run_tick()

            # Notify external listeners
            for callback in self._on_tick_complete:
                try:
                    callback(self.tick)
                except Exception:
                    logger.exception("Error in on_tick_complete callback")

        logger.info("Event loop stopped at tick %d", self.tick)

    async def run_tick(self) -> None:
        """Execute one complete tick -- all 8 phases in sequence.

        This is the heart of the simulation. Each phase is well-defined
        and runs in order. Phases with no handler installed are skipped
        gracefully (allowing incremental development).
        """
        self.tick += 1
        now = datetime.utcnow()

        logger.info("=== TICK %d START ===", self.tick)

        self.bus.publish(
            Event(
                type=EventType.TICK_STARTED,
                tick=self.tick,
                timestamp=now,
                source="system",
                data={
                    "active_agents": len(self._active_agent_ids),
                    "queue_size": self.queue_manager.queue_size,
                    "overall_satisfaction": self._overall_satisfaction,
                    "vibe": self._current_vibe.value,
                },
            )
        )

        # --- Hot-reload check: sync CSV changes before bouncer phase ---
        await self._phase_csv_sync()

        # --- Phase 1: BOUNCER PHASE ---
        await self._phase_bouncer()

        # --- Phase 2: AGENT PHASE ---
        agent_scores = await self._phase_agents()

        # --- Phase 3: EXIT CHECK ---
        await self._phase_exit_check()

        # --- Phase 4: DJ PHASE (every N ticks) ---
        if self.tick % self._dj_interval == 0:
            await self._phase_dj()

        # --- Phase 5: MONITOR PHASE ---
        await self._phase_monitor()

        # --- Phase 6: ORCHESTRATOR PHASE ---
        await self._phase_orchestrator()

        # --- Phase 7: SCORING PHASE ---
        await self._phase_scoring(agent_scores)

        # --- Phase 8: PERSIST ---
        await self._phase_persist()

        self.bus.publish(
            Event(
                type=EventType.TICK_ENDED,
                tick=self.tick,
                timestamp=datetime.utcnow(),
                source="system",
                data={
                    "active_agents": len(self._active_agent_ids),
                    "overall_satisfaction": self._overall_satisfaction,
                    "vibe": self._current_vibe.value,
                    "exits_this_tick": [],  # Populated by exit check
                },
            )
        )

        logger.info("=== TICK %d END ===", self.tick)

    # -------------------------------------------------------------------------
    # Phase implementations
    # -------------------------------------------------------------------------

    async def _phase_csv_sync(self) -> None:
        """Check for CSV hot-reload changes and sync new attendees."""
        if self._csv_watcher is None:
            return

        try:
            new_profiles = self._csv_watcher.check_for_changes()
            if new_profiles is not None:
                new_ids = self.queue_manager.sync_from_loader(new_profiles)
                if new_ids:
                    logger.info(
                        "CSV hot-reload: %d new attendee(s) added to queue",
                        len(new_ids),
                    )
        except Exception:
            logger.exception("Error during CSV hot-reload sync")

    async def _phase_bouncer(self) -> None:
        """Phase 1: Present next person from queue, wait for bouncer decision.

        If no bouncer handler is installed, auto-admits the next person
        (useful for testing without the bouncer UI).
        """
        if self.queue_manager.is_queue_empty():
            logger.debug("Bouncer phase: queue empty, nothing to present")
            return

        if len(self._active_agent_ids) >= self._max_capacity:
            logger.info("Bouncer phase: room at max capacity (%d)", self._max_capacity)
            return

        next_attendee = self.queue_manager.next_in_queue()
        if next_attendee is None:
            return

        admitted_id: Optional[str] = None

        if self._bouncer_handler is not None:
            try:
                admitted_id = await self._bouncer_handler.handle_bouncer_phase(
                    self.tick, self.queue_manager, self.bus
                )
            except Exception:
                logger.exception("Error in bouncer handler")
        else:
            # Auto-admit mode (no bouncer handler)
            admitted_id = next_attendee.id
            self.queue_manager.admit(next_attendee.id)

        if admitted_id is not None:
            # Initialize the new agent's state
            self._agent_satisfactions[admitted_id] = 0.5
            self._agent_low_ticks[admitted_id] = 0
            self._active_agent_ids.append(admitted_id)

            self.bus.publish(
                Event(
                    type=EventType.ATTENDEE_ADMITTED,
                    tick=self.tick,
                    timestamp=datetime.utcnow(),
                    source="bouncer",
                    data={
                        "attendee_id": admitted_id,
                        "room_size": len(self._active_agent_ids),
                        "queue_remaining": self.queue_manager.queue_size,
                    },
                )
            )
            logger.info(
                "Bouncer admitted: %s (room now %d)",
                admitted_id,
                len(self._active_agent_ids),
            )

    async def _phase_agents(self) -> dict[str, dict[str, float]]:
        """Phase 2: All agents perceive -> evaluate -> act -> reflect.

        Agents run concurrently via asyncio.gather. Each agent produces
        scoring components (topic_relevance, interaction_quality,
        goal_alignment) from its reflect phase.

        Returns:
            Dict of agent_id -> {topic_relevance, interaction_quality,
            goal_alignment} for the scoring phase.
        """
        if not self._active_agent_ids:
            return {}

        if self._agent_handler is not None:
            try:
                return await self._agent_handler.run_agents(
                    self.tick, list(self._active_agent_ids), self.bus
                )
            except Exception:
                logger.exception("Error in agent handler")
                return {}
        else:
            # No agent handler: return neutral scores for all agents
            return {
                aid: {
                    "topic_relevance": 0.5,
                    "interaction_quality": 0.5,
                    "goal_alignment": 0.5,
                }
                for aid in self._active_agent_ids
            }

    async def _phase_exit_check(self) -> None:
        """Phase 3: Check satisfaction thresholds and remove exiting agents.

        Exit conditions (from MEMORY.md):
        - S_i < 0.2 for 5 consecutive ticks -> agent leaves
        - S_i < 0.1 at any point -> agent leaves immediately

        Exit behavior is disabled when room is below min_meaningful_size
        (no one leaves a party that hasn't started yet).
        """
        if len(self._active_agent_ids) < self._min_meaningful_size:
            logger.debug(
                "Exit check skipped: room below min_meaningful_size (%d < %d)",
                len(self._active_agent_ids),
                self._min_meaningful_size,
            )
            return

        exiting: list[tuple[str, str]] = []  # (agent_id, reason)

        for agent_id in list(self._active_agent_ids):
            satisfaction = self._agent_satisfactions.get(agent_id, 0.5)
            ticks_low = self._agent_low_ticks.get(agent_id, 0)

            exit_now, reason = should_exit(
                current_satisfaction=satisfaction,
                ticks_at_low=ticks_low,
                exit_threshold_sustained=self._exit_threshold_sustained,
                exit_threshold_immediate=self._exit_threshold_immediate,
                exit_patience_ticks=self._exit_patience_ticks,
            )

            if exit_now:
                exiting.append((agent_id, reason))

        # Process exits
        for agent_id, reason in exiting:
            self._active_agent_ids.remove(agent_id)
            final_sat = self._agent_satisfactions.pop(agent_id, 0.0)
            self._agent_low_ticks.pop(agent_id, None)

            self.bus.publish(
                Event(
                    type=EventType.AGENT_EXITED,
                    tick=self.tick,
                    timestamp=datetime.utcnow(),
                    source=agent_id,
                    data={
                        "agent_id": agent_id,
                        "reason": reason,
                        "final_satisfaction": final_sat,
                        "room_size_after": len(self._active_agent_ids),
                    },
                )
            )
            logger.warning(
                "Agent exited: %s (satisfaction=%.3f, reason=%s)",
                agent_id,
                final_sat,
                reason,
            )

        if exiting:
            logger.info(
                "%d agent(s) exited this tick. Room now %d",
                len(exiting),
                len(self._active_agent_ids),
            )

    async def _phase_dj(self) -> None:
        """Phase 4: DJ reads room and acts (every N ticks)."""
        if self._dj_handler is not None:
            try:
                await self._dj_handler.run_dj_phase(self.tick, self.bus)
            except Exception:
                logger.exception("Error in DJ handler")
        else:
            logger.debug("DJ phase: no handler installed, skipping")

    async def _phase_monitor(self) -> None:
        """Phase 5: Compute metrics, detect vibe shifts, adjust weights."""
        if self._monitor_handler is not None:
            try:
                new_vibe = await self._monitor_handler.run_monitor_phase(
                    tick=self.tick,
                    bus=self.bus,
                    agent_satisfactions=dict(self._agent_satisfactions),
                    room_size=len(self._active_agent_ids),
                )
                if new_vibe is not None and new_vibe != self._current_vibe:
                    old_vibe = self._current_vibe
                    self._current_vibe = new_vibe
                    self._current_weights = adjust_weights(
                        self._base_weights, new_vibe
                    )

                    self.bus.publish(
                        Event(
                            type=EventType.VIBE_SHIFT_DETECTED,
                            tick=self.tick,
                            timestamp=datetime.utcnow(),
                            source="monitor",
                            data={
                                "old_vibe": old_vibe.value,
                                "new_vibe": new_vibe.value,
                                "new_weights": {
                                    "w_topic": self._current_weights.w_topic,
                                    "w_interaction": self._current_weights.w_interaction,
                                    "w_goal": self._current_weights.w_goal,
                                    "w_crowd": self._current_weights.w_crowd,
                                },
                            },
                        )
                    )
                    logger.info(
                        "Vibe shift: %s -> %s", old_vibe.value, new_vibe.value
                    )
            except Exception:
                logger.exception("Error in monitor handler")
        else:
            logger.debug("Monitor phase: no handler installed, skipping")

    async def _phase_orchestrator(self) -> None:
        """Phase 6: Analyze bus events, update bouncer context and dashboard."""
        if self._orchestrator_handler is not None:
            try:
                await self._orchestrator_handler.run_orchestrator_phase(
                    self.tick, self.bus
                )
            except Exception:
                logger.exception("Error in orchestrator handler")
        else:
            logger.debug("Orchestrator phase: no handler installed, skipping")

    async def _phase_scoring(
        self, agent_scores: dict[str, dict[str, float]]
    ) -> None:
        """Phase 7: Update individual and overall satisfaction scores.

        Scoring is disabled until the room reaches min_meaningful_size.
        When below threshold, all agents stay at baseline 0.5.

        Uses the current vibe-adjusted weights and CrowdEnergy.
        """
        room_size = len(self._active_agent_ids)
        scoring_active = room_size >= self._min_meaningful_size

        if not scoring_active:
            logger.debug(
                "Scoring skipped: room below min_meaningful_size (%d < %d)",
                room_size,
                self._min_meaningful_size,
            )
            # Keep everyone at baseline
            for agent_id in self._active_agent_ids:
                self._agent_satisfactions[agent_id] = 0.5
                self._agent_low_ticks[agent_id] = 0
            self._overall_satisfaction = 0.0
            return

        # Compute CrowdEnergy for this tick
        crowd_energy = compute_crowd_energy(room_size, self._ideal_room_size)

        # Update each agent's satisfaction
        for agent_id in self._active_agent_ids:
            scores = agent_scores.get(agent_id, {})
            topic_rel = scores.get("topic_relevance", 0.5)
            interaction_q = scores.get("interaction_quality", 0.5)
            goal_align = scores.get("goal_alignment", 0.5)

            prev_satisfaction = self._agent_satisfactions.get(agent_id, 0.5)

            result = compute_satisfaction(
                agent_id=agent_id,
                tick=self.tick,
                previous_satisfaction=prev_satisfaction,
                topic_relevance=topic_rel,
                interaction_quality=interaction_q,
                goal_alignment=goal_align,
                crowd_energy=crowd_energy,
                weights=self._current_weights,
            )

            self._agent_satisfactions[agent_id] = result.smoothed_score

            # Update low-satisfaction counter
            self._agent_low_ticks[agent_id] = update_low_satisfaction_counter(
                current_satisfaction=result.smoothed_score,
                ticks_at_low=self._agent_low_ticks.get(agent_id, 0),
                threshold=self._exit_threshold_sustained,
            )

        # Compute overall satisfaction
        self._overall_satisfaction = compute_overall_satisfaction(
            agent_satisfactions=self._agent_satisfactions,
            influence_ranks=self._influence_ranks,
        )

        self.bus.publish(
            Event(
                type=EventType.METRICS_UPDATED,
                tick=self.tick,
                timestamp=datetime.utcnow(),
                source="scoring",
                data={
                    "overall_satisfaction": self._overall_satisfaction,
                    "crowd_energy": crowd_energy,
                    "room_size": room_size,
                    "agent_satisfactions": dict(self._agent_satisfactions),
                    "vibe": self._current_vibe.value,
                    "weights": {
                        "w_topic": self._current_weights.w_topic,
                        "w_interaction": self._current_weights.w_interaction,
                        "w_goal": self._current_weights.w_goal,
                        "w_crowd": self._current_weights.w_crowd,
                    },
                },
            )
        )

        logger.info(
            "Scoring: overall=%.3f, crowd_energy=%.2f, room=%d, vibe=%s",
            self._overall_satisfaction,
            crowd_energy,
            room_size,
            self._current_vibe.value,
        )

    async def _phase_persist(self) -> None:
        """Phase 8: Save state snapshot to JSON."""
        try:
            state = EventState(
                tick=self.tick,
                timestamp=datetime.utcnow().isoformat(),
                agent_states={},  # Populated by agent handler in future
                satisfaction_scores=dict(self._agent_satisfactions),
                queue_state=self.queue_manager.to_dict(),
                vibe_state=self._current_vibe.value,
                weight_profile={
                    "w_topic": self._current_weights.w_topic,
                    "w_interaction": self._current_weights.w_interaction,
                    "w_goal": self._current_weights.w_goal,
                    "w_crowd": self._current_weights.w_crowd,
                },
                event_config=self.config,
                overall_satisfaction=self._overall_satisfaction,
                metadata={
                    "active_agents": len(self._active_agent_ids),
                    "total_events": self.bus.event_count,
                },
            )
            self.memory.save_snapshot(
                f"{self.state_dir}/state_latest.json", state
            )
        except Exception:
            logger.exception("Error saving state snapshot at tick %d", self.tick)

    # -------------------------------------------------------------------------
    # Control methods
    # -------------------------------------------------------------------------

    def pause(self) -> None:
        """Pause the simulation. Tick in progress will complete first."""
        self.paused = True
        logger.info("Event loop paused at tick %d", self.tick)

    def resume(self) -> None:
        """Resume a paused simulation."""
        self.paused = False
        logger.info("Event loop resumed at tick %d", self.tick)

    def stop(self) -> None:
        """Stop the simulation. Current tick will complete first."""
        self.running = False
        logger.info("Event loop stopping at tick %d", self.tick)

    def on_tick_complete(self, callback: Callable[[int], None]) -> None:
        """Register a callback to be called after each tick completes.

        Args:
            callback: A function that takes the completed tick number.
        """
        self._on_tick_complete.append(callback)

    # -------------------------------------------------------------------------
    # State accessors
    # -------------------------------------------------------------------------

    @property
    def active_agent_count(self) -> int:
        """Number of agents currently inside the event."""
        return len(self._active_agent_ids)

    @property
    def active_agent_ids(self) -> list[str]:
        """List of agent IDs currently inside."""
        return list(self._active_agent_ids)

    @property
    def overall_satisfaction(self) -> float:
        """Current overall event satisfaction."""
        return self._overall_satisfaction

    @property
    def current_vibe(self) -> VibeState:
        """Current detected vibe state."""
        return self._current_vibe

    @property
    def current_weights(self) -> WeightProfile:
        """Current vibe-adjusted weight profile."""
        return self._current_weights

    @property
    def is_scoring_active(self) -> bool:
        """Whether scoring is active (enough people in the room)."""
        return len(self._active_agent_ids) >= self._min_meaningful_size

    def get_agent_satisfaction(self, agent_id: str) -> Optional[float]:
        """Get an agent's current smoothed satisfaction."""
        return self._agent_satisfactions.get(agent_id)

    def get_all_satisfactions(self) -> dict[str, float]:
        """Get all agent satisfactions."""
        return dict(self._agent_satisfactions)

    def set_vibe(self, vibe: VibeState) -> None:
        """Manually set the vibe state (for testing or manual override)."""
        old_vibe = self._current_vibe
        self._current_vibe = vibe
        self._current_weights = adjust_weights(self._base_weights, vibe)
        logger.info("Vibe manually set: %s -> %s", old_vibe.value, vibe.value)
