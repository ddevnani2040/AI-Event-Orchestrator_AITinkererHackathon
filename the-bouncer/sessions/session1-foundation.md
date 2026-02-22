# Session 1: Foundation — Data Models, Sample Data, Utilities, API Wrapper

## Scope

This session builds the foundational layer that all other sessions depend on. Nothing else can start until these files exist and pass tests.

## Files to Create

```
src/
├── __init__.py
├── models/
│   ├── __init__.py
│   ├── attendee.py          # Attendee dataclass, PersonalityType, ConversationStyle enums
│   ├── event.py             # EventConfig, EventState, VibeState
│   ├── interaction.py       # Interaction, ConversationRecord, GroupConversation
│   └── scoring.py           # SatisfactionScore, AdmissionScore, WeightProfile
├── api/
│   ├── __init__.py
│   ├── claude_client.py     # Thin async wrapper around anthropic SDK
│   └── prompts.py           # Prompt loader — reads from per-agent prompts/ dirs
├── utils/
│   ├── __init__.py
│   ├── csv_loader.py        # Load attendee CSV → list[Attendee]
│   └── json_state.py        # Save/load JSON state snapshots
data/
├── sample_attendees.csv     # 30-40 realistic profiles
├── event_configs/
│   ├── ai_meetup.json
│   ├── startup_mixer.json
│   └── generic.json
pyproject.toml
.env.example
```

## Key References

- **CLAUDE.md** (root) — Event config schema, tech stack, environment variables
- **AGENTS.md** (root) — Agent internal state dataclass (defines what fields Attendee needs)
- **src/agents/attendee/AGENT.md** — Full internal state definition with 25+ fields

## Data Model Details

### Attendee (`src/models/attendee.py`)

```python
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

class PersonalityType(Enum):
    EXTROVERT = "extrovert"
    INTROVERT = "introvert"
    AMBIVERT = "ambivert"

class ConversationStyle(Enum):
    STORYTELLER = "storyteller"
    QUESTIONER = "questioner"
    DEBATER = "debater"
    LISTENER = "listener"

class AttendeeStatus(Enum):
    IN_QUEUE = "in_queue"
    INSIDE = "inside"
    EXITED = "exited"
    REJECTED = "rejected"

@dataclass
class AttendeeProfile:
    """Static profile data loaded from CSV."""
    id: str
    name: str
    title: str
    company: str
    bio: str
    interests: list[str]
    goals: list[str]
    personality_type: PersonalityType
    conversation_style: ConversationStyle
    expertise_areas: list[str]
    linkedin_url: str = ""
    github_url: str = ""

@dataclass
class AttendeeState:
    """Dynamic runtime state for an active agent."""
    profile: AttendeeProfile
    status: AttendeeStatus = AttendeeStatus.IN_QUEUE
    satisfaction: float = 0.5
    energy: float = 1.0
    mood: str = "neutral"
    location: str = "entrance"
    people_met: dict[str, float] = field(default_factory=dict)  # agent_id → rapport
    conversation_history: list[str] = field(default_factory=list)
    ticks_at_low_satisfaction: int = 0
    goals_progress: dict[str, float] = field(default_factory=dict)
    topics_explored: list[str] = field(default_factory=list)
    approach_cooldown: dict[str, int] = field(default_factory=dict)
    group_fatigue: float = 0.0
    current_conversation_id: Optional[str] = None
    tick_admitted: int = 0
```

### EventConfig (`src/models/event.py`)

Must match the schema from CLAUDE.md:
```json
{
  "event_type": "ai_meetup",
  "ideal_room_size": 20,
  "max_capacity": 30,
  "seed_attendees": [],
  "min_meaningful_size": 5,
  "base_weights": { "w_topic": 0.25, "w_interaction": 0.35, "w_goal": 0.25, "w_crowd": 0.15 },
  "influence_ranks": { "ml_researcher": 0.85, ... },
  "topic_categories": [...],
  "exit_threshold_sustained": 0.2,
  "exit_threshold_immediate": 0.1,
  "exit_patience_ticks": 5
}
```

### Scoring Models (`src/models/scoring.py`)

```python
@dataclass
class WeightProfile:
    w_topic: float
    w_interaction: float
    w_goal: float
    w_crowd: float

@dataclass
class SatisfactionScore:
    agent_id: str
    tick: int
    raw_score: float          # R_i(t)
    smoothed_score: float     # S_i(t) after EMA
    components: dict[str, float]  # breakdown by weight

@dataclass
class AdmissionScore:
    attendee_id: str
    fit_score: float
    diversity_bonus: float
    influence_value: float
    bouncer_vibe_score: float
    total: float              # weighted combination
    recommendation: str       # "ADMIT" or "REJECT"
```

### Claude API Wrapper (`src/api/claude_client.py`)

Thin async wrapper. Model routing:
| Task | Model |
|------|-------|
| Agent evaluate + act, conversations, orchestrator analysis | claude-sonnet-4-6 |
| Agent perceive + reflect, DJ, Monitor | claude-haiku-4-5-20251001 |
| Photo analysis (vision) | claude-sonnet-4-6 |

### Prompt Loader (`src/api/prompts.py`)

Reads `.md` files from `src/agents/{agent_type}/prompts/` and fills `{{template_vars}}` using a simple string replacement. Each prompt file is a complete system prompt template.

### CSV Format (`data/sample_attendees.csv`)

```csv
id,name,title,company,bio,interests,goals,personality_type,conversation_style,expertise_areas,linkedin_url,github_url
att_001,Sarah Chen,ML Research Lead,DeepMind,"Building foundation models...",
"LLMs;AI Safety;Multimodal","Learn about production deployment;Find collaborators",
extrovert,storyteller,"NLP;Transformers;RLHF","","github.com/sarah-chen"
```

Generate 30-40 realistic profiles with a good mix:
- ~35% extrovert, ~30% introvert, ~35% ambivert
- Mix of ML researchers, engineers, founders, PMs, investors, journalists, community organizers
- Realistic interests and goals for an AI meetup
- Varied conversation styles

### Event Configs

Create 3 configs matching the schema in CLAUDE.md. Each has different:
- `ideal_room_size` and `max_capacity`
- `base_weights` (AI meetup weights topic higher, startup mixer weights interaction higher)
- `influence_ranks` (ML researcher high at AI meetup, founder high at startup mixer)
- `topic_categories` specific to the event type
- `seed_attendees` — list of attendee IDs to start inside (or empty for cold start)

## Tests

```
tests/
├── test_models.py         # Validate dataclass creation, enum values
├── test_csv_loader.py     # Load sample CSV, verify parsing
└── test_json_state.py     # Save/load round-trip
```

## Dependencies

- `anthropic` SDK
- `opencv-python` (listed in pyproject.toml but not used in this session)
- `textual` (listed but not used in this session)

## pyproject.toml

```toml
[build-system]
requires = ["setuptools>=68.0"]
build-backend = "setuptools.backends._legacy:_Backend"

[project]
name = "the-bouncer"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = [
    "anthropic>=0.40.0",
    "textual>=0.47.0",
    "opencv-python>=4.8.0",
    "python-dotenv>=1.0.0",
]

[project.optional-dependencies]
dev = [
    "pytest>=7.4.0",
    "pytest-asyncio>=0.21.0",
]
```

## Completion Criteria

1. `from src.models.attendee import AttendeeProfile, AttendeeState, PersonalityType` works
2. `from src.models.event import EventConfig` loads and validates JSON configs
3. CSV loader parses all 30-40 profiles without errors
4. Claude client can make a simple Haiku call (test with `ANTHROPIC_API_KEY`)
5. Prompt loader reads a template and fills variables
6. `pytest tests/` passes
