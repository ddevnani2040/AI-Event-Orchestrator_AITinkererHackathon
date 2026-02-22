# Session 3: Agents — Attendee, DJ, Orchestrator, Monitor, Agent Pool, Conversations

## Scope

This session implements all 5 agent types + the agent pool + conversation engine. Each agent is autonomous and communicates only through the event bus. Depends on Session 1 (models) and Session 2 (event bus, scoring).

## Files to Create

```
src/
├── agents/
│   ├── __init__.py
│   ├── base_agent.py           # Abstract base for all agent types
│   ├── attendee_agent.py       # Autonomous attendee with perceive→evaluate→act→reflect
│   ├── dj_agent.py             # DJ/Presenter — reads room, sets topics, spotlights
│   ├── orchestrator.py         # Pure observer — analyzes bus, feeds bouncer context
│   ├── monitor.py              # Metrics, vibe detection, adaptive weight adjustment
│   ├── agent_pool.py           # Manages all active agent instances
│   └── conversation.py         # Conversation engine — 1-on-1 and group via Claude API
```

## Key References — READ THESE FIRST

Each agent type has its own directory with full specs, skills, and prompt templates:

| Agent | Spec | Skills | Prompts |
|-------|------|--------|---------|
| Attendee | `src/agents/attendee/AGENT.md` | `src/agents/attendee/SKILLS.md` | `src/agents/attendee/prompts/*.md` |
| DJ | `src/agents/dj/AGENT.md` | `src/agents/dj/SKILLS.md` | `src/agents/dj/prompts/*.md` |
| Orchestrator | `src/agents/orchestrator/AGENT.md` | `src/agents/orchestrator/SKILLS.md` | `src/agents/orchestrator/prompts/*.md` |
| Monitor | `src/agents/monitor/AGENT.md` | `src/agents/monitor/SKILLS.md` | `src/agents/monitor/prompts/*.md` |
| Bouncer Advisor | `src/agents/bouncer_advisor/AGENT.md` | `src/agents/bouncer_advisor/SKILLS.md` | `src/agents/bouncer_advisor/prompts/*.md` |

Also read:
- **AGENTS.md** (root) — Event bus event types, interaction patterns, extrovert-introvert dynamics
- **SKILLS.md** (root) — Model routing, skill execution order, reasoning traces

## Base Agent (`src/agents/base_agent.py`)

```python
from abc import ABC, abstractmethod

class BaseAgent(ABC):
    def __init__(self, agent_id: str, agent_type: str, bus: EventBus, claude_client: ClaudeClient):
        self.agent_id = agent_id
        self.agent_type = agent_type
        self.bus = bus
        self.claude = claude_client
        self._active = True

    @abstractmethod
    async def tick(self, tick_number: int) -> None:
        """Execute one tick of this agent's behavior."""

    def deactivate(self) -> None:
        self._active = False

    @property
    def is_active(self) -> bool:
        return self._active
```

## Attendee Agent (`src/agents/attendee_agent.py`)

**Full spec: `src/agents/attendee/AGENT.md`**

The most complex agent. Each instance represents one person at the event.

### Decision Loop (4 phases, each is a separate Claude API call)

```
PERCEIVE (Haiku) → EVALUATE (Sonnet) → ACT (varies) → REFLECT (Haiku)
```

1. **Perceive** — Scan recent bus events, build room snapshot. Uses `prompts/perceive.md`. Output: structured JSON with free_agents, ongoing_conversations, wallflowers, new_arrivals.

2. **Evaluate** — Given personality + state + perception, decide what to do. Uses `prompts/evaluate.md`. Output: action + target + reason + confidence. 10 possible actions: scan_room, approach, join_group, continue_conversation, end_conversation, decline_approach, make_introduction, pull_in_wallflower, wander/idle, respond_to_spotlight.

3. **Act** — Execute the chosen action. Different actions require different handling:
   - `approach` / `pull_in_wallflower` → emit `agent_approached` event
   - `continue_conversation` → generate message via conversation engine
   - `make_introduction` → emit `introduction_made` event
   - `end_conversation` → emit `conversation_ended` event
   - exit → emit `agent_exited` event

4. **Reflect** — Update internal state based on what happened. Uses `prompts/reflect.md`. Output: satisfaction_delta, energy_delta, mood transition, goal progress, exit check.

### Personality-Driven Behavior

From AGENT.md — approach priorities differ by personality:

**Extrovert**: New arrivals > wallflowers > random free agents > join group
**Introvert**: High-rapport people > small groups (2-3) > domain experts > free agents nearby
**Ambivert**: Depends on energy level. High energy = extrovert behavior. Low energy = introvert behavior.

### Exit Behavior

```python
# After reflect phase
if self.state.satisfaction < config.exit_threshold_immediate:
    self._exit("satisfaction_crash")
elif self.state.ticks_at_low_satisfaction >= config.exit_patience_ticks:
    self._exit("sustained_low_satisfaction")
```

Exit emits `agent_exited` event. Other agents perceive departures.

## Conversation Engine (`src/agents/conversation.py`)

Handles both 1-on-1 and group conversations. Each conversation is a separate object with participants, message history, and turn management.

```python
class Conversation:
    def __init__(self, conversation_id: str, participants: list[str], bus: EventBus):
        self.id = conversation_id
        self.participants = participants  # agent_ids
        self.messages: list[ConversationMessage] = []
        self.turn_index = 0
        self.max_turns = 6  # 1-on-1
        self.active = True

    async def next_turn(self, agent: AttendeeAgent, claude: ClaudeClient) -> ConversationMessage:
        """Generate next message from the current speaker."""
        # Uses prompts/converse.md
        # For groups: round-robin with introvert pass probability

    def add_participant(self, agent_id: str) -> None:
        """Someone joins an ongoing conversation (group formation)."""
        if len(self.participants) >= 5:
            return  # max group size
        self.participants.append(agent_id)
        self.max_turns = 10  # groups get more turns

    def remove_participant(self, agent_id: str) -> None:
        """Someone leaves the conversation."""
```

### Group Conversation Rules (from AGENTS.md)
- Max 5 participants, split if larger
- Round-robin turns
- Introverts can pass (20% chance in 3-person, 35% in 4, 50% in 5)
- Addressing system: `group`, `specific:<agent_id>`, `responding_to:<agent_id>`
- Groups form when two agents approach the same person

## DJ Agent (`src/agents/dj_agent.py`)

**Full spec: `src/agents/dj/AGENT.md`**

Semi-autonomous. Runs every 5 ticks. Reads room signals from the bus and decides:

1. **Read room** (`prompts/assess_room.md`, Haiku) — Analyze conversation topics, energy level, satisfaction trend, topic staleness
2. **Decide action** (`prompts/decide_topic.md`, Haiku) — MAINTAIN / SHIFT / SPOTLIGHT / ANNOUNCE
3. **Execute** — Generate topic transition (`prompts/transition.md`) or spotlight message (`prompts/spotlight.md`)

Emits: `topic_changed` or `spotlight_activated`

## Orchestrator (`src/agents/orchestrator.py`)

**Full spec: `src/agents/orchestrator/AGENT.md`**

Pure observer. Never touches agents. Runs after Monitor in each tick.

1. **Analyze** (`prompts/analyze.md`, Sonnet) — Read all bus events since last analysis. Produce:
   - Room composition summary (who's here, skill gaps, cluster analysis)
   - Satisfaction trends (who's thriving, who's at risk)
   - Diversity assessment
   - Recommendations for bouncer ("Room needs fintech expertise", "Morale dropping")

2. **Output** — Emits `analysis_updated` event with `OrchestratorAnalysis` struct. This feeds the bouncer dashboard and scoring.

The Orchestrator **influences admission, not interaction**. It tells the bouncer what the room needs. It never tells agents what to do.

## Monitor (`src/agents/monitor.py`)

**Full spec: `src/agents/monitor/AGENT.md`**

Computation + Haiku. Runs every tick.

1. **Compute metrics** — Room size, avg satisfaction, satisfaction distribution, conversation count, idle count, exit count
2. **Detect vibe** (`prompts/detect_vibe.md`, Haiku) — Classify current vibe: ENERGETIC / FOCUSED / DECLINING / RECOVERING / STALE
3. **Detect anomalies** (`prompts/detect_anomalies.md`, Haiku) — Sudden drops, clustering, death spiral risk
4. **Adjust weights** — Based on vibe state, shift the scoring formula weights (see Session 2 context_weights.py)
5. **Summarize** (`prompts/summarize.md`, Haiku) — Human-readable summary for dashboard

Emits: `vibe_shift_detected`, `anomaly_detected`, `metrics_updated`

## Agent Pool (`src/agents/agent_pool.py`)

Manages all active agent instances. Handles spawn/despawn.

```python
class AgentPool:
    def __init__(self, bus: EventBus, claude: ClaudeClient, config: EventConfig):
        self.agents: dict[str, BaseAgent] = {}
        self.dj: DJAgent = None
        self.orchestrator: OrchestratorAgent = None
        self.monitor: MonitorAgent = None

    def spawn_attendee(self, profile: AttendeeProfile) -> AttendeeAgent:
        """Create new attendee agent instance when someone is admitted."""

    def despawn_attendee(self, agent_id: str) -> None:
        """Remove agent when they exit the event."""

    async def run_all_attendees(self, tick: int) -> None:
        """Run all attendee agents concurrently for one tick."""
        await asyncio.gather(*[
            agent.tick(tick) for agent in self.attendee_agents if agent.is_active
        ])

    async def run_system_agents(self, tick: int) -> None:
        """Run DJ (every 5 ticks), Monitor, Orchestrator in sequence."""

    @property
    def attendee_agents(self) -> list[AttendeeAgent]: ...

    @property
    def room_size(self) -> int: ...

    @property
    def active_attendee_ids(self) -> list[str]: ...
```

## Model Routing Summary

| Component | Model | Calls per tick |
|-----------|-------|---------------|
| Attendee perceive | Haiku | N (one per agent) |
| Attendee evaluate | Sonnet | N |
| Attendee converse | Sonnet | N (only those in conversations) |
| Attendee reflect | Haiku | N |
| DJ (every 5 ticks) | Haiku | 2-3 |
| Monitor | Haiku | 2-3 |
| Orchestrator | Sonnet | 1 |

## Tests

```
tests/
├── test_attendee_agent.py    # Decision loop, exit behavior, personality differences
├── test_conversation.py      # 1-on-1 turns, group formation, introvert pass
├── test_dj_agent.py          # Topic shift triggers
├── test_monitor.py           # Vibe detection, anomaly detection
├── test_agent_pool.py        # Spawn/despawn, concurrent tick execution
```

## Dependencies on Other Sessions

- **Session 1**: All models (AttendeeProfile, AttendeeState, EventConfig, etc.), Claude client, prompt loader
- **Session 2**: EventBus, EventType, Event, scoring functions, WeightProfile, QueueManager

## Completion Criteria

1. Attendee agent completes full perceive→evaluate→act→reflect loop with real Claude API calls
2. Conversations generate realistic dialog (test with 2 agents)
3. Group conversations form when 3rd agent approaches a pair
4. Extrovert agent approaches wallflowers more often than introverts do
5. Agent exits when satisfaction stays below 0.2 for 5 ticks
6. DJ shifts topic when staleness is detected
7. Monitor detects vibe shifts and adjusts weights
8. Orchestrator produces room analysis without touching agents
9. Agent pool runs N agents concurrently
10. `pytest tests/` passes
