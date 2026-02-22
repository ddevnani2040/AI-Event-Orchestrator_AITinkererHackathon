# Session 2: Core Engine — Event Bus, Memory, Queue, Scoring, Event Loop

## Scope

This session builds the runtime engine: event bus, state persistence, queue management, scoring system with adaptive weights + crowd factor, and the main event loop. Depends on Session 1 (data models must exist).

## Files to Create

```
src/
├── core/
│   ├── __init__.py
│   ├── event_bus.py         # Typed append-only event bus with subscribe/publish
│   ├── event_loop.py        # Main tick-based simulation loop with play/pause
│   ├── queue_manager.py     # Queue management — present next person to bouncer
│   └── memory.py            # EventMemory — save/load full state to JSON
├── scoring/
│   ├── __init__.py
│   ├── individual.py        # Per-attendee satisfaction (EMA + adaptive weights)
│   ├── aggregate.py         # Weighted overall event satisfaction
│   └── context_weights.py   # Event-type weight profiles + vibe-based adjustments
```

## Key References

- **CLAUDE.md** (root) — Core loop phases, scoring formulas, event config schema
- **MEMORY.md** (root) — All scoring formulas, weight profiles, exit conditions, vibe patterns
- **AGENTS.md** (root) — Event bus (17 event types), monitor vibe detection
- **SKILLS.md** (root) — Monitoring stack, step inspector

## Event Bus (`src/core/event_bus.py`)

The backbone of the system. All communication flows through typed events.

### Event Types (from AGENTS.md)

```python
from dataclasses import dataclass, field
from typing import Any, Callable, Optional
from enum import Enum
import asyncio
from datetime import datetime

class EventType(Enum):
    # Agent actions
    AGENT_APPROACHED = "agent_approached"
    AGENT_JOINED_GROUP = "agent_joined_group"
    CONVERSATION_STARTED = "conversation_started"
    CONVERSATION_MESSAGE = "conversation_message"
    CONVERSATION_ENDED = "conversation_ended"
    INTRODUCTION_MADE = "introduction_made"
    AGENT_EXITED = "agent_exited"
    AGENT_IDLE = "agent_idle"

    # Bouncer
    ATTENDEE_ADMITTED = "attendee_admitted"
    ATTENDEE_REJECTED = "attendee_rejected"

    # DJ
    TOPIC_CHANGED = "topic_changed"
    SPOTLIGHT_ACTIVATED = "spotlight_activated"

    # Monitor
    VIBE_SHIFT_DETECTED = "vibe_shift_detected"
    ANOMALY_DETECTED = "anomaly_detected"
    METRICS_UPDATED = "metrics_updated"

    # Orchestrator
    ANALYSIS_UPDATED = "analysis_updated"

    # System
    TICK_STARTED = "tick_started"
    TICK_ENDED = "tick_ended"

@dataclass
class Event:
    type: EventType
    tick: int
    timestamp: datetime
    source: str              # agent_id or system component
    data: dict[str, Any]
    id: str = field(default_factory=lambda: str(uuid4()))

class EventBus:
    """Append-only event bus with typed subscriptions."""

    def __init__(self):
        self._events: list[Event] = []
        self._subscribers: dict[EventType, list[Callable]] = {}
        self._global_subscribers: list[Callable] = []

    def publish(self, event: Event) -> None:
        """Append event and notify subscribers."""
        self._events.append(event)
        # Notify type-specific subscribers
        for callback in self._subscribers.get(event.type, []):
            callback(event)
        # Notify global subscribers (Monitor, Dashboard)
        for callback in self._global_subscribers:
            callback(event)

    def subscribe(self, event_type: EventType, callback: Callable) -> None:
        """Subscribe to a specific event type."""

    def subscribe_all(self, callback: Callable) -> None:
        """Subscribe to ALL events (for Monitor, Dashboard)."""

    def get_events(self, since_tick: Optional[int] = None, event_type: Optional[EventType] = None) -> list[Event]:
        """Query events with optional filters."""

    def get_recent(self, n: int = 20) -> list[Event]:
        """Get last N events."""
```

### Key Design Rules
- **Append-only** — events are never modified or deleted
- **No agent reads another agent's internal state** — only observe via bus events
- **Synchronous publish** — simple callback model, no async needed for the bus itself
- **Queryable** — agents can query recent events by type and tick range

## Scoring (`src/scoring/`)

### Individual Satisfaction (`individual.py`)

```python
def compute_satisfaction(
    previous_satisfaction: float,
    topic_relevance: float,      # 0-1, from conversation analysis
    interaction_quality: float,   # 0-1, from conversation analysis
    goal_alignment: float,        # 0-1, from reflection
    crowd_energy: float,          # min(1.0, room_size / ideal_room_size)
    weights: WeightProfile,       # current adaptive weights
    alpha: float = 0.7            # EMA smoothing factor
) -> SatisfactionScore:
    raw = (
        weights.w_topic * topic_relevance
        + weights.w_interaction * interaction_quality
        + weights.w_goal * goal_alignment
        + weights.w_crowd * crowd_energy
    )
    smoothed = alpha * previous_satisfaction + (1 - alpha) * raw
    return SatisfactionScore(raw_score=raw, smoothed_score=smoothed, ...)
```

### CrowdEnergy

```python
def compute_crowd_energy(room_size: int, ideal_room_size: int) -> float:
    return min(1.0, room_size / ideal_room_size)
```

At 3 people in a room designed for 20: `CrowdEnergy = 0.15`. Even great conversations can't compensate.

### Aggregate Satisfaction (`aggregate.py`)

```python
def compute_overall_satisfaction(
    agent_satisfactions: dict[str, float],   # agent_id → S_i
    influence_ranks: dict[str, float],        # agent_id → rank (0-1)
) -> float:
    """Influence-rank-weighted average."""
    numerator = sum(influence_ranks.get(aid, 0.3) * sat for aid, sat in agent_satisfactions.items())
    denominator = sum(influence_ranks.get(aid, 0.3) for aid in agent_satisfactions)
    return numerator / denominator if denominator > 0 else 0.0
```

### Adaptive Weights (`context_weights.py`)

Base weights come from event config. Monitor detects vibe shifts and adjusts:

```python
class VibeState(Enum):
    ENERGETIC = "energetic"
    FOCUSED = "focused"
    DECLINING = "declining"
    RECOVERING = "recovering"
    STALE = "stale"

def adjust_weights(base: WeightProfile, vibe: VibeState) -> WeightProfile:
    """Shift weights based on detected vibe."""
    adjustments = {
        VibeState.DECLINING: {"w_topic": +0.05, "w_interaction": -0.05},
        VibeState.ENERGETIC: {"w_goal": +0.05, "w_crowd": -0.05},
        VibeState.STALE: {"w_topic": +0.10, "w_interaction": -0.05, "w_goal": -0.05},
        VibeState.FOCUSED: {"w_interaction": +0.05, "w_crowd": -0.05},
        VibeState.RECOVERING: {},  # no adjustment, let it stabilize
    }
    # Apply adjustments, ensure all weights stay positive and sum to 1.0
```

## Queue Manager (`src/core/queue_manager.py`)

```python
class QueueManager:
    def __init__(self, attendees: list[AttendeeProfile], seed_ids: list[str]):
        """
        attendees: all loaded profiles
        seed_ids: IDs already inside at start (from event config)
        Remaining profiles go into the queue in order.
        """
        self._queue: list[AttendeeProfile] = []
        self._admitted: list[str] = list(seed_ids)
        self._rejected: list[str] = []

    def next_in_queue(self) -> Optional[AttendeeProfile]:
        """Get next person for the bouncer to evaluate."""

    def admit(self, attendee_id: str) -> None:
        """Move from queue to admitted."""

    def reject(self, attendee_id: str) -> None:
        """Move from queue to rejected."""

    @property
    def queue_size(self) -> int: ...

    @property
    def admitted_count(self) -> int: ...

    def is_queue_empty(self) -> bool: ...
```

## Memory / State Persistence (`src/core/memory.py`)

```python
class EventMemory:
    """Saves and loads full event state to/from JSON."""

    def save_snapshot(self, path: str, state: EventState) -> None:
        """Save complete state: all agents, bus events, scores, tick number."""

    def load_snapshot(self, path: str) -> EventState:
        """Restore from snapshot. Used for pause/resume."""

    def save_event_log(self, path: str, bus: EventBus) -> None:
        """Export full event log for analysis."""
```

## Event Loop (`src/core/event_loop.py`)

The central orchestration loop. Follows the core loop from CLAUDE.md exactly:

```python
class EventLoop:
    def __init__(self, config: EventConfig, bus: EventBus, ...):
        self.tick = 0
        self.running = False
        self.paused = False

    async def start(self):
        """Initialize seed attendees, start the loop."""

    async def run_tick(self):
        """Execute one complete tick — all 8 phases."""
        self.tick += 1
        bus.publish(Event(type=EventType.TICK_STARTED, tick=self.tick, ...))

        # 1. BOUNCER PHASE — present next person, wait for decision
        # 2. AGENT PHASE — all agents perceive → evaluate → act → reflect (concurrent)
        # 3. EXIT CHECK — check satisfaction thresholds, remove exiting agents
        # 4. DJ PHASE — every 5 ticks, DJ reads room and acts
        # 5. MONITOR PHASE — compute metrics, detect vibe, adjust weights
        # 6. ORCHESTRATOR PHASE — analyze bus, update bouncer context
        # 7. SCORING PHASE — update individual + overall satisfaction
        # 8. PERSIST — save state snapshot

        bus.publish(Event(type=EventType.TICK_ENDED, tick=self.tick, ...))

    def pause(self): self.paused = True
    def resume(self): self.paused = False
    def stop(self): self.running = False
```

### Tick Timing
- Each tick = ~5 min simulated event time
- In real time, a tick completes when all Claude API calls finish
- Agent phase runs all agents concurrently (asyncio.gather)
- Scoring doesn't activate until `min_meaningful_size` agents are inside

## Tests

```
tests/
├── test_event_bus.py        # Publish, subscribe, query, filtering
├── test_scoring.py          # Individual satisfaction, CrowdEnergy, aggregate, adaptive weights
├── test_queue_manager.py    # Queue operations, seed handling
└── test_event_loop.py       # Tick phases execute in order (mock agents)
```

## Dependencies on Session 1

- `src/models/attendee.py` — AttendeeProfile, AttendeeState
- `src/models/event.py` — EventConfig, EventState
- `src/models/scoring.py` — SatisfactionScore, WeightProfile
- `src/utils/json_state.py` — JSON serialization helpers

## Completion Criteria

1. Event bus publishes and delivers events to subscribers correctly
2. Scoring produces correct values: test with known inputs, verify EMA smoothing
3. CrowdEnergy = 0.15 when room_size=3, ideal=20
4. Adaptive weights shift correctly for each VibeState and sum to 1.0
5. Queue manager handles seed attendees correctly (they skip the queue)
6. Event loop executes all 8 phases in order (test with mocked agents)
7. State persistence round-trips correctly (save → load → verify equality)
8. `pytest tests/` passes
