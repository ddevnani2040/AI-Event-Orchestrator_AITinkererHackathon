"""Abstract base class for all agent types in The Bouncer system.

Every agent (attendee, DJ, orchestrator, monitor) inherits from BaseAgent.
Agents communicate exclusively through the EventBus. No agent controls another.
"""

from __future__ import annotations

import json
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from src.core.event_bus import EventBus, Event, EventType
from src.api.claude_client import ClaudeClient, ModelTier
from src.api.prompts import PromptLoader

logger = logging.getLogger(__name__)

# Shared prompt loader instance for all agents
_prompt_loader = PromptLoader()


@dataclass
class ReasoningStep:
    """A single step in an agent's reasoning trace."""

    step_number: int
    description: str
    observation: str
    inference: str
    data_referenced: list[str] = field(default_factory=list)


@dataclass
class ReasoningTrace:
    """Complete reasoning trace for one phase of an agent's decision loop.

    Persisted with each state snapshot so the Step Inspector can show
    the reasoning AS IT WAS at that tick -- with the context, vibe, and
    weights that were active then.
    """

    agent_id: str
    agent_type: str  # "attendee", "orchestrator", "dj", "monitor"
    tick: int
    timestamp: str
    phase: str  # "perceive", "evaluate", "act", "reflect"
    inputs: dict = field(default_factory=dict)
    reasoning_steps: list[ReasoningStep] = field(default_factory=list)
    output: dict = field(default_factory=dict)
    confidence: float = 0.0
    alternatives_considered: list[dict] = field(default_factory=list)
    events_emitted: list[str] = field(default_factory=list)
    vibe_context: dict = field(default_factory=dict)


class BaseAgent(ABC):
    """Abstract base class for all agents in The Bouncer.

    Provides shared infrastructure: event bus access, Claude API client,
    active state tracking, reasoning trace management, and JSON parsing.

    Subclasses must implement tick() to define their per-tick behavior.
    """

    def __init__(
        self,
        agent_id: str,
        agent_type: str,
        bus: EventBus,
        claude_client: ClaudeClient,
    ) -> None:
        self.agent_id = agent_id
        self.agent_type = agent_type
        self.bus = bus
        self.claude = claude_client
        self.prompts = _prompt_loader
        self._active = True
        self._traces: list[ReasoningTrace] = []
        self._last_processed_event_index: int = 0

    @abstractmethod
    async def tick(self, tick_number: int) -> None:
        """Execute one tick of this agent's behavior.

        Each agent type implements its own decision loop:
        - Attendee: perceive -> evaluate -> act -> reflect
        - DJ: read room -> assess -> decide -> announce (every 5 ticks)
        - Monitor: compute metrics -> detect vibe -> detect anomalies -> summarize
        - Orchestrator: observe and analyze
        """

    def deactivate(self) -> None:
        """Mark this agent as inactive. It will no longer be ticked."""
        self._active = False
        logger.info("Agent %s (%s) deactivated", self.agent_id, self.agent_type)

    @property
    def is_active(self) -> bool:
        """Whether this agent should continue participating in ticks."""
        return self._active

    @property
    def traces(self) -> list[ReasoningTrace]:
        """All reasoning traces produced by this agent."""
        return self._traces

    def get_traces_for_tick(self, tick: int) -> list[ReasoningTrace]:
        """Get all reasoning traces for a specific tick."""
        return [t for t in self._traces if t.tick == tick]

    def _add_trace(self, trace: ReasoningTrace) -> None:
        """Record a reasoning trace for the Step Inspector."""
        self._traces.append(trace)

    def _get_new_events(self) -> list[Event]:
        """Get all events published to the bus since last check.

        Returns events in chronological order. Updates the internal
        cursor so the next call only returns newer events.
        """
        all_events = self.bus.get_events()
        new_events = all_events[self._last_processed_event_index:]
        self._last_processed_event_index = len(all_events)
        return new_events

    def _get_events_since_tick(self, since_tick: int) -> list[Event]:
        """Get all events from the bus emitted at or after a specific tick."""
        return self.bus.get_events(since_tick=since_tick)

    def _get_events_by_type(
        self, event_type: EventType, since_tick: int | None = None
    ) -> list[Event]:
        """Get all events of a specific type, optionally filtered by tick."""
        return self.bus.get_events(event_type=event_type, since_tick=since_tick)

    def _emit_event(
        self,
        event_type: EventType,
        data: dict[str, Any],
        tick: int,
    ) -> Event:
        """Publish an event to the bus and return it."""
        event = Event(
            type=event_type,
            tick=tick,
            timestamp=datetime.now(timezone.utc),
            source=self.agent_id,
            data=data,
        )
        self.bus.publish(event)
        logger.debug(
            "Agent %s emitted %s at tick %d",
            self.agent_id,
            event_type.value,
            tick,
        )
        return event

    async def _call_claude(
        self,
        prompt: str,
        tier: ModelTier = ModelTier.FAST,
        max_tokens: int | None = None,
    ) -> str:
        """Make a Claude API call with the given prompt.

        Wraps the prompt into the messages format expected by ClaudeClient.

        Args:
            prompt: The full prompt text (system + instructions combined).
            tier: Model tier (FAST=Haiku, REASONING=Sonnet).
            max_tokens: Override default max tokens.

        Returns:
            Claude's response text.
        """
        kwargs: dict[str, Any] = {
            "tier": tier,
            "system": "You are a simulation agent. Always respond with valid JSON when asked.",
            "messages": [{"role": "user", "content": prompt}],
        }
        if max_tokens is not None:
            kwargs["max_tokens"] = max_tokens
        return await self.claude.complete(**kwargs)

    @staticmethod
    def _parse_json_response(text: str) -> dict:
        """Extract and parse JSON from a Claude response.

        Handles responses that wrap JSON in markdown code blocks
        (```json ... ```) as well as raw JSON strings.
        """
        cleaned = text.strip()

        # Strip markdown code fences if present
        if cleaned.startswith("```"):
            try:
                first_newline = cleaned.index("\n")
            except ValueError:
                return {}
            last_fence = cleaned.rfind("```")
            if last_fence > first_newline:
                cleaned = cleaned[first_newline + 1 : last_fence].strip()

        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            # Try to find JSON object within the text
            start = cleaned.find("{")
            end = cleaned.rfind("}")
            if start != -1 and end != -1 and end > start:
                try:
                    return json.loads(cleaned[start : end + 1])
                except json.JSONDecodeError:
                    pass
            logger.warning(
                "Failed to parse JSON from Claude response: %s...",
                cleaned[:200],
            )
            return {}

    @staticmethod
    def _clamp(value: float, min_val: float, max_val: float) -> float:
        """Clamp a value to [min_val, max_val]."""
        return max(min_val, min(max_val, value))

    def _format_events_for_prompt(self, events: list[Event]) -> str:
        """Format a list of events as a readable string for prompt injection."""
        if not events:
            return "(No events)"

        lines = []
        for event in events:
            data_str = json.dumps(event.data, default=str)
            lines.append(
                f"[tick {event.tick}] {event.type.value} "
                f"from {event.source}: {data_str}"
            )
        return "\n".join(lines)
