# The Bouncer: AI-Orchestrated Event Management System

## Project Overview

You hit Play. An event is already happening — people are mingling inside. A queue of new people want in. You're the bouncer.

- **You** decide who gets in. Camera captures your face as you see each profile. System analyzes your gut reaction, recommends, you decide.
- **Agents** inside are fully autonomous. They talk, introduce each other, form groups, get bored, leave.
- **Extroverts** pull in introverts, bridge clusters, make introductions. No system nudges — just personality.
- **The Monitor** tracks everything. Detects vibe shifts. Adjusts scoring weights in real-time.
- **The Orchestrator** watches and feeds YOU context. "Room needs diversity." "Satisfaction is dropping."
- **Agents can leave.** If they're not having a good time, they walk out. Small room = bad vibes for everyone.

Goal: keep the event alive and satisfying by curating who gets in.

## Play/Pause Model

- **Play** → event runs continuously, ticks advance automatically
- Starting room is **configurable** — can start from 0 people or a pre-seeded group
- Scoring doesn't activate until `min_meaningful_size` is reached (default: 5)
- Queue presents new people to the bouncer as ticks progress
- Bouncer dashboard shows each person's **name, details, and perceived addition to the room**
- Camera captures bouncer's face as they look at the profile → analyzed for gut reaction
- **Pause** → stop simulation, inspect any agent's reasoning, view full state
- Resume anytime

## Tech Stack

- **Python 3.11+** with asyncio
- **Anthropic SDK** — Claude API for all agent behavior + photo analysis (vision)
- **Textual** — terminal UI (bouncer screen + live event dashboard)
- **CSV** — attendee data input
- **JSON** — runtime state persistence

- **OpenCV** — camera capture of bouncer's face reaction

## Architecture

### Key Principles
1. **Agents are autonomous** — no system tells them what to do
2. **Social dynamics are emergent** — extroverts bridge, introverts go deep
3. **Agents can leave** — satisfaction too low → they exit → room shrinks → stakes are real
4. **Crowd size matters** — small room drags everyone's satisfaction down
5. **Orchestrator curates the guest list, not the party** — influences admission, not interaction

### Roles

| Role | Actor | Autonomy | What it does |
|------|-------|----------|-------------|
| Bouncer | Human user | Full | Sees profiles + photo analyzed, admits/rejects |
| Attendee Agents | Claude Sonnet (per agent) | Full | Approach, converse, introduce, leave — all self-driven |
| DJ/Presenter | Claude Haiku | Semi-autonomous | Reads room, sets topics, spotlights wallflowers |
| Orchestrator | Claude Sonnet | Pure observer | Analyzes event bus, feeds context to bouncer + dashboard |
| Monitor | Computation + Haiku | Passive | Metrics, anomalies, vibe shifts, adaptive weights |

### Event Bus
All agent actions emit typed events to a shared append-only bus. Subscribers: Monitor, Orchestrator, DJ, Dashboard. No agent controls another.

### Model Routing

| Task | Model |
|------|-------|
| Agent evaluate + act, conversations, orchestrator analysis | Sonnet |
| Agent perceive + reflect, DJ, Monitor | Haiku |
| Photo analysis (vision) | Sonnet |

## File Structure

```
the-bouncer/
├── CLAUDE.md
├── MEMORY.md
├── SKILLS.md
├── AGENTS.md
├── pyproject.toml
├── .env.example
├── data/
│   ├── sample_attendees.csv          # 30-40 profiles
│   ├── event_configs/
│   │   ├── ai_meetup.json            # includes seed_attendees, influence_ranks, ideal_room_size
│   │   ├── startup_mixer.json
│   │   └── generic.json
│   └── state/
├── src/
│   ├── models/
│   │   ├── attendee.py
│   │   ├── event.py
│   │   ├── interaction.py
│   │   └── scoring.py
│   ├── core/
│   │   ├── event_bus.py
│   │   ├── event_loop.py
│   │   ├── queue_manager.py
│   │   └── memory.py
│   ├── agents/
│   │   ├── base_agent.py
│   │   ├── attendee_agent.py
│   │   ├── orchestrator.py
│   │   ├── dj_agent.py
│   │   ├── monitor.py
│   │   ├── agent_pool.py
│   │   └── conversation.py
│   ├── bouncer/
│   │   ├── webcam.py                 # OpenCV camera capture + mock mode
│   │   ├── reaction_analyzer.py      # Claude Vision analysis of bouncer's face
│   │   ├── bouncer_flow.py
│   │   └── scoring_engine.py
│   ├── scoring/
│   │   ├── individual.py
│   │   ├── aggregate.py
│   │   └── context_weights.py
│   ├── ui/
│   │   ├── app.py
│   │   ├── screens/
│   │   │   ├── bouncer_screen.py
│   │   │   └── event_dashboard.py
│   │   └── styles/
│   │       ├── bouncer.tcss
│   │       └── dashboard.tcss
│   ├── api/
│   │   ├── claude_client.py
│   │   └── prompts.py
│   └── utils/
│       ├── csv_loader.py
│       └── json_state.py
├── tests/
│   ├── test_scoring.py
│   ├── test_queue_manager.py
│   ├── test_event_bus.py
│   └── test_agent_lifecycle.py
└── scripts/
    ├── generate_sample_data.py
    └── run_demo.py
```

## Core Loop

```
[PLAY pressed → event starts with seed attendees already inside]

Each tick (~5 min simulated):

1. BOUNCER PHASE
   Show next person from queue → photo analysis → score → user decides
   Orchestrator's room analysis feeds the scoring context

2. AGENT PHASE (all agents simultaneously, independently)
   Each agent: perceive → evaluate → act → reflect
   Actions: approach, converse, introduce, join group, leave group, idle, EXIT
   Extroverts pull in wallflowers, make introductions
   Group conversations form organically (3+ people)

3. EXIT CHECK
   Any agent with satisfaction < 0.2 for 5 ticks → leaves
   Any agent with satisfaction < 0.1 → leaves immediately
   Departures emit agent_exited event → other agents perceive it

4. DJ PHASE (every 5 ticks)
   Read room → decide topic action → announce/spotlight

5. MONITOR PHASE
   Compute metrics → detect vibe shift → adjust weights → detect anomalies
   CrowdEnergy = min(1.0, room_size / ideal_room_size)

6. ORCHESTRATOR PHASE
   Analyze bus → update bouncer context → update dashboard analysis

7. SCORING PHASE
   Individual: S_i(t) = 0.7*S_i(t-1) + 0.3*R_i(t)
   R_i(t) includes CrowdEnergy — small room hurts everyone
   Overall: S = Σ(rank_i * S_i) / Σ(rank_i)

8. PERSIST
   Save state + event log + traces to JSON

[PAUSE pressed → simulation stops, user can inspect everything]
```

## Scoring System

### Individual Satisfaction (Adaptive Weights + Crowd Factor)
```
S_i(t) = 0.7 * S_i(t-1) + 0.3 * R_i(t)

R_i(t) = w_topic(t) * TopicRelevance
       + w_interaction(t) * InteractionQuality
       + w_goal(t) * GoalAlignment
       + w_crowd(t) * CrowdEnergy

CrowdEnergy = min(1.0, room_size / ideal_room_size)
```

Weights shift based on vibe (detected by Monitor). Base weights per event type:
| Weight | AI Meetup | Startup Mixer | Generic |
|--------|-----------|---------------|---------|
| w_topic | 0.25 | 0.15 | 0.20 |
| w_interaction | 0.35 | 0.40 | 0.35 |
| w_goal | 0.25 | 0.30 | 0.30 |
| w_crowd | 0.15 | 0.15 | 0.15 |

### Agent Exit Conditions
```
S_i(t) < 0.2 for 5 consecutive ticks → agent leaves
S_i(t) < 0.1 at any point → agent leaves immediately
```

### Influence Rank (Event-Contextual)
Defined in event config. Same person, different influence at different events.
See AGENTS.md for the full rank table.

### Admission Score
```
A_j = 0.35*FitScore + 0.20*DiversityBonus + 0.20*InfluenceValue + 0.25*BouncerVibeScore
```

## Event Config Schema

```json
{
  "event_type": "ai_meetup",
  "ideal_room_size": 20,
  "max_capacity": 30,
  "seed_attendees": ["id_1", "id_2", "id_3", "id_4", "id_5"],  // or [] for empty start
  "min_meaningful_size": 5,
  "base_weights": {
    "w_topic": 0.25,
    "w_interaction": 0.35,
    "w_goal": 0.25,
    "w_crowd": 0.15
  },
  "influence_ranks": {
    "ml_researcher": 0.85,
    "founder_ceo": 0.5,
    "vc_investor": 0.3,
    "senior_engineer": 0.7,
    "product_manager": 0.4,
    "junior_developer": 0.2,
    "ai_safety_researcher": 0.9,
    "community_organizer": 0.4,
    "tech_journalist": 0.6
  },
  "topic_categories": [
    "LLMs in Production",
    "AI Safety",
    "Open Source Models",
    "Agent Frameworks",
    "RAG vs Fine-tuning"
  ],
  "exit_threshold_sustained": 0.2,
  "exit_threshold_immediate": 0.1,
  "exit_patience_ticks": 5
}
```

## Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `ANTHROPIC_API_KEY` | Yes | Claude API key |
| `BOUNCER_MOCK_MODE` | No | `1` for demo (mock photo analysis, simulated agents) |
| `BOUNCER_EVENT_CONFIG` | No | Path to event config JSON |
| `BOUNCER_LOG_LEVEL` | No | Logging level (default: INFO) |

## Development Commands

```bash
pip install -e ".[dev]"
BOUNCER_MOCK_MODE=1 python scripts/run_demo.py
python -m src.ui.app --config data/event_configs/ai_meetup.json
pytest tests/
```

## Build Order

### Phase 1: Foundation
1. Data models (`src/models/`)
2. Event Bus (`src/core/event_bus.py`)
3. Sample CSV (30-40 profiles) + event configs
4. Utilities (`src/utils/`)
5. Claude API wrapper + prompts (`src/api/`)

### Phase 2: Core Engine
6. EventMemory persistence (`src/core/memory.py`)
7. Queue manager (`src/core/queue_manager.py`)
8. Scoring with adaptive weights + crowd factor (`src/scoring/`)
9. Base agent class (`src/agents/base_agent.py`)
10. Conversation engine with group support (`src/agents/conversation.py`)

### Phase 3: Autonomous Agents
11. Attendee agent with exit behavior (`src/agents/attendee_agent.py`)
12. DJ agent (`src/agents/dj_agent.py`)
13. Monitor with vibe detection (`src/agents/monitor.py`)
14. Orchestrator — pure observer (`src/agents/orchestrator.py`)
15. Agent pool with spawn/despawn (`src/agents/agent_pool.py`)

### Phase 4: Bouncer
16. Camera capture + mock mode (`src/bouncer/webcam.py`)
17. Reaction analyzer (`src/bouncer/reaction_analyzer.py`)
18. Admission scoring engine (`src/bouncer/scoring_engine.py`)
19. Bouncer flow coordinator (`src/bouncer/bouncer_flow.py`)

### Phase 5: UI + Integration
19. Bouncer screen (`src/ui/screens/bouncer_screen.py`)
20. Event dashboard + step inspector (`src/ui/screens/event_dashboard.py`)
21. Main app with play/pause + event loop (`src/ui/app.py`, `src/core/event_loop.py`)
22. Demo script + tests

## Cross-References
- **AGENTS.md** — Agent specs, event bus, interaction patterns, group convos, extrovert dynamics, influence ranks
- **SKILLS.md** — Skills, reasoning traces, monitoring stack, dashboard layout, concrete examples
- **MEMORY.md** — All architecture decisions, scoring formulas, exit conditions, vibe patterns
