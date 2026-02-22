"""Agent Pool -- manages all active agent instances.

Handles spawning/despawning attendee agents, holding singleton references
to the DJ, Orchestrator, and Monitor, running all agents concurrently each
tick, and maintaining the conversation registry.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any

from src.agents.base_agent import BaseAgent
from src.agents.attendee_agent import AttendeeAgent
from src.agents.dj_agent import DJAgent
from src.agents.orchestrator import OrchestratorAgent
from src.agents.monitor import MonitorAgent
from src.agents.conversation import Conversation
from src.api.claude_client import ClaudeClient
from src.core.event_bus import EventBus, Event, EventType
from src.models.attendee import AttendeeProfile, AttendeeState, AttendeeStatus
from src.models.event import EventConfig

logger = logging.getLogger(__name__)


class AgentPool:
    """Manages all active agent instances in the simulation.

    Responsibilities:
    - Spawn attendee agents when someone is admitted through the bouncer
    - Despawn agents when they exit the event
    - Hold references to the singleton DJ, Orchestrator, and Monitor
    - Run all attendee agents concurrently for each tick
    - Run system agents (DJ, Monitor, Orchestrator) in sequence after attendees
    - Maintain a registry of active conversations
    """

    def __init__(
        self,
        bus: EventBus,
        claude: ClaudeClient,
        config: EventConfig,
    ) -> None:
        self.bus = bus
        self.claude = claude
        self.config = config

        # Agent registries
        self.agents: dict[str, BaseAgent] = {}
        self._attendee_agents: dict[str, AttendeeAgent] = {}

        # System agents (singletons)
        self.dj: DJAgent | None = None
        self.orchestrator: OrchestratorAgent | None = None
        self.monitor: MonitorAgent | None = None

        # Conversation registry
        self._conversations: dict[str, Conversation] = {}

        # Track despawned agents for post-mortem
        self._exited_agents: dict[str, AttendeeAgent] = {}

    def initialize_system_agents(self) -> None:
        """Create and register the DJ, Orchestrator, and Monitor agents.

        Call this once during simulation setup, before the first tick.
        """
        self.dj = DJAgent(
            bus=self.bus,
            claude_client=self.claude,
            config=self.config,
        )
        self.agents["dj"] = self.dj

        self.orchestrator = OrchestratorAgent(
            bus=self.bus,
            claude_client=self.claude,
            config=self.config,
        )
        self.agents["orchestrator"] = self.orchestrator

        self.monitor = MonitorAgent(
            bus=self.bus,
            claude_client=self.claude,
            config=self.config,
        )
        self.agents["monitor"] = self.monitor

        logger.info("System agents initialized: DJ, Orchestrator, Monitor")

    def spawn_attendee(self, profile: AttendeeProfile, tick: int = 0) -> AttendeeAgent:
        """Create a new attendee agent instance when someone is admitted.

        Args:
            profile: The attendee's static profile data.
            tick: The tick at which they were admitted.

        Returns:
            The newly created AttendeeAgent.
        """
        state = AttendeeState(profile=profile)
        state.status = AttendeeStatus.INSIDE
        state.tick_admitted = tick
        state.total_event_ticks = getattr(self.config, "total_ticks", 20)

        # Initialize satisfaction and energy
        state.satisfaction = 0.5
        state.energy = 1.0
        state.mood = "curious"
        state.location = "entrance"

        agent = AttendeeAgent(
            state=state,
            bus=self.bus,
            claude_client=self.claude,
            pool=self,
        )

        self.agents[profile.id] = agent
        self._attendee_agents[profile.id] = agent

        # Emit attendee_admitted event
        self.bus.publish(Event(
            type=EventType.ATTENDEE_ADMITTED,
            tick=tick,
            timestamp=datetime.now(timezone.utc),
            source="agent_pool",
            data={
                "agent_id": profile.id,
                "profile": profile.to_dict(),
                "tick": tick,
            },
        ))

        logger.info(
            "Spawned attendee agent: %s (%s, %s) at tick %d",
            profile.name,
            profile.id,
            profile.personality_type.value,
            tick,
        )

        return agent

    def despawn_attendee(self, agent_id: str) -> None:
        """Remove an attendee agent when they exit the event.

        The agent is moved to the exited registry for post-mortem analysis.
        Any active conversation they're in is updated.
        """
        agent = self._attendee_agents.pop(agent_id, None)
        if agent:
            agent.deactivate()

            # Clean up any active conversation
            if agent.current_conversation:
                conv = agent.current_conversation
                conv.remove_participant(agent_id)
                agent.current_conversation = None
                agent.state.current_conversation_id = None

            self._exited_agents[agent_id] = agent

        self.agents.pop(agent_id, None)

        logger.info("Despawned attendee agent: %s", agent_id)

    async def run_all_attendees(self, tick: int) -> None:
        """Run all active attendee agents concurrently for one tick.

        Uses asyncio.gather to execute all attendee ticks in parallel.
        Exceptions in individual agents are logged but don't stop others.
        """
        active_agents = [
            agent for agent in self._attendee_agents.values()
            if agent.is_active
        ]

        if not active_agents:
            return

        logger.debug(
            "Running %d attendee agents for tick %d",
            len(active_agents),
            tick,
        )

        results = await asyncio.gather(
            *[agent.tick(tick) for agent in active_agents],
            return_exceptions=True,
        )

        # Log any exceptions
        for agent, result in zip(active_agents, results):
            if isinstance(result, Exception):
                logger.error(
                    "Agent %s raised exception during tick %d: %s",
                    agent.agent_id,
                    tick,
                    result,
                )

        # After all agents have acted, check for exits and despawn
        to_despawn = [
            aid for aid, agent in list(self._attendee_agents.items())
            if not agent.is_active
        ]
        for aid in to_despawn:
            self.despawn_attendee(aid)

    async def run_system_agents(self, tick: int) -> None:
        """Run DJ (every 5 ticks), Monitor, and Orchestrator in sequence.

        Order matters:
        1. DJ (every 5 ticks) - reads bus, may shift topic
        2. Monitor (every tick) - computes metrics, detects vibe/anomalies
        3. Orchestrator (every tick) - analyzes bus, feeds bouncer context

        This runs AFTER all attendees have acted for the tick.
        """
        # DJ runs every 5 ticks
        if self.dj and self.dj.is_active:
            try:
                await self.dj.tick(tick)
            except Exception:
                logger.exception("DJ failed during tick %d", tick)

        # Monitor runs every tick
        if self.monitor and self.monitor.is_active:
            try:
                await self.monitor.tick(tick)
            except Exception:
                logger.exception("Monitor failed during tick %d", tick)

        # Orchestrator runs every tick (after Monitor so it can see vibe shifts)
        if self.orchestrator and self.orchestrator.is_active:
            try:
                await self.orchestrator.tick(tick)
            except Exception:
                logger.exception("Orchestrator failed during tick %d", tick)

    async def run_tick(self, tick: int) -> None:
        """Run a complete tick: all attendees concurrently, then system agents.

        This is the main entry point for the event loop to advance the simulation.
        """
        await self.run_all_attendees(tick)
        await self.run_system_agents(tick)

    def register_conversation(self, conversation: Conversation) -> None:
        """Register a conversation in the pool's conversation registry."""
        self._conversations[conversation.id] = conversation

    def get_conversation(self, conversation_id: str) -> Conversation | None:
        """Look up a conversation by ID."""
        return self._conversations.get(conversation_id)

    def get_active_conversations(self) -> list[Conversation]:
        """Get all currently active conversations."""
        return [c for c in self._conversations.values() if c.active]

    @property
    def attendee_agents(self) -> list[AttendeeAgent]:
        """All currently active attendee agents."""
        return [a for a in self._attendee_agents.values() if a.is_active]

    @property
    def room_size(self) -> int:
        """Number of active attendees in the room."""
        return len(self.attendee_agents)

    @property
    def active_attendee_ids(self) -> list[str]:
        """IDs of all active attendees."""
        return [a.agent_id for a in self.attendee_agents]

    @property
    def exited_agents(self) -> dict[str, AttendeeAgent]:
        """Agents that have left the event (for post-mortem analysis)."""
        return self._exited_agents

    def get_agent(self, agent_id: str) -> BaseAgent | None:
        """Look up any agent by ID."""
        return self.agents.get(agent_id)

    def get_attendee(self, agent_id: str) -> AttendeeAgent | None:
        """Look up an attendee agent by ID."""
        return self._attendee_agents.get(agent_id)

    def get_agent_state_summary(self) -> dict[str, dict]:
        """Get a summary of all active agent states for debugging/dashboard."""
        summary = {}
        for aid, agent in self._attendee_agents.items():
            if agent.is_active:
                summary[aid] = {
                    "name": agent.state.profile.name,
                    "personality": agent.personality,
                    "satisfaction": agent.state.satisfaction,
                    "energy": agent.state.energy,
                    "mood": agent.state.mood,
                    "location": agent.state.location,
                    "in_conversation": agent.is_in_conversation,
                    "idle_ticks": agent.state.consecutive_idle_ticks,
                    "last_action": agent.state.last_action,
                }
        return summary

    def cleanup(self) -> None:
        """Deactivate all agents and clear registries. Call at simulation end."""
        for agent in self.agents.values():
            agent.deactivate()

        self.agents.clear()
        self._attendee_agents.clear()
        self._conversations.clear()

        logger.info("Agent pool cleaned up")
