# Skills — The Bouncer System

## How It All Works (End-to-End)

```
YOU (the bouncer) sit at a terminal.
A queue of people want into your event.

Each "tick" (~5 min simulated time):

1. YOU see the next person's profile on screen.
   Their background, interests, role, influence for this event type.
   Your photo is analyzed for vibe.
   The system scores them and recommends admit/reject.
   YOU press [A] or [R]. Your call.

2. Inside the event, agents are ALIVE.
   Each admitted person becomes an autonomous agent.
   They look around the room. They see who's free.
   They decide to approach someone — or not.
   Extroverts approach wallflowers, make introductions between people.
   Introverts wait for the right moment, have deeper 1-on-1s.
   Groups form naturally when multiple people approach the same person.
   ALL of this happens on its own. No one tells them what to do.

3. The DJ reads the room.
   Every 5 ticks, the DJ checks: what are people actually talking about?
   Is energy dropping? Did new people with different interests just arrive?
   The DJ picks a new topic — or keeps the current one.
   Agents hear the topic and it influences who they approach next.

4. The Monitor tracks everything.
   Every action flows through the Event Bus.
   The Monitor computes satisfaction, detects anomalies,
   detects vibe shifts, and adjusts satisfaction formula weights.
   It feeds the dashboard so you can see everything.

5. The Orchestrator watches (doesn't touch).
   It reads the bus and produces high-level analysis.
   "Room is becoming an echo chamber."
   "Extroverts are bridging the ML and product clusters."
   This analysis feeds YOUR bouncer decisions — who to let in next.

6. YOU can inspect any agent's reasoning.
   See WHY Alice approached Bob. See WHY Eve introduced them.
   Every trace reflects the context at that moment — vibe, weights, everything.

7. State is saved. Next tick begins.
```

---

## Concrete Example: Tick 7

```
TICK 7 BEGINS
├── BOUNCER PHASE
│   Screen shows: "Raj Patel — Senior ML Engineer, Google"
│   Photo analyzed → Vibe: 0.72 (curious expression)
│   Orchestrator context: "Room is 65% ML, could use diversity BUT
│   Alice (ML researcher, satisfaction 0.4) needs a senior ML peer"
│   System scores: Fit 0.78, Diversity 0.35, Influence 0.7, Vibe 0.72
│   Recommendation: ADMIT (0.65)
│   You press [A] → Raj enters as a new autonomous agent
│
├── AGENTS ACT (all simultaneously, independently)
│
│   Alice (ML researcher, satisfaction 0.4, idle, introvert):
│   ├── PERCEIVE: Raj just entered (ML @ Google). Eve is free. Frank is in a group.
│   ├── EVALUATE: Raj is perfect for my goal (learn production ML).
│   │   But I'm introvert, energy 0.5 — do I approach?
│   │   Goal alignment is very high → yes, worth the energy.
│   ├── ACT: Approaches Raj → "Hi, I saw you're on the ML team at Google..."
│   └── REFLECT: Positive opening. Satisfaction 0.4 → 0.5.
│
│   Eve (recruiter, satisfaction 0.7, just finished talking to Bob, extrovert):
│   ├── PERCEIVE: Dave (idle 4 ticks, alone). Raj just entered (Alice approaching him).
│   │   I met Carol earlier (ML engineer) and Dave earlier (startup founder).
│   │   Carol mentioned she wants co-founders. Dave is looking for technical partners.
│   ├── EVALUATE: Dave is alone and I know Carol would be a great match for him.
│   │   My people_to_introduce: ["carol → dave (co-founder match)"]
│   │   Carol is free! This is the moment.
│   ├── ACT: Approaches Carol → "Carol! Remember Dave from earlier? He's building
│   │   that AI startup and looking for a technical co-founder. Come meet him!"
│   │   → introduction_made event + conversation_initiated with Carol + Dave
│   └── REFLECT: Love connecting people. Satisfaction 0.7 → 0.78.
│
│   Dave (startup founder, satisfaction 0.28, idle 4 ticks, ambivert):
│   ├── PERCEIVE: Eve is approaching with Carol. No one else free.
│   ├── EVALUATE: Eve is bringing someone to me? Carol is ML engineer...
│   │   My goal: find technical co-founder. This could be huge.
│   ├── ACT: Accepts → "Hey Carol! Eve mentioned you. Tell me about your work..."
│   └── REFLECT: Finally a real connection. Satisfaction 0.28 → 0.42.
│
│   Bob (PM, satisfaction 0.7, in group with Frank + Grace):
│   ├── PERCEIVE: In 3-person conversation about AI UX. Going well.
│   ├── EVALUATE: This is productive. Keep going.
│   ├── ACT: Continues → "That's a great point, Grace. What about the onboarding flow?"
│   └── REFLECT: Satisfaction stable at 0.72.
│
├── DJ (tick 7, not a DJ tick — next check at tick 10)
│   └── No action.
│
├── MONITOR COMPUTES
│   ├── Vibe state: "Finding Groove" → weights stable
│   ├── Active conversations: 3 (Alice-Raj, Eve-Carol-Dave, Bob-Frank-Grace)
│   │   Group ratio: 66% (2 of 3 are 3+ person)
│   ├── Idle agents: 5
│   ├── Satisfaction trend: rising (0.54 → 0.58)
│   ├── Anomaly: None new
│   ├── Notable: Eve made introduction (Carol → Dave) — extrovert bridging
│   └── Extrovert bridge count: 3 total this event
│
├── ORCHESTRATOR ANALYSIS
│   ├── Room assessment: "ML-heavy but Eve is bridging clusters effectively"
│   ├── Bouncer context: "Next admission: room could use someone in product/design
│   │   to balance. 3 introverts still idle — need more extroverts."
│   └── Narrative: "Eve's introduction of Carol to Dave was the highlight.
│        Dave's satisfaction jumped from 0.28 to 0.42 in one tick."
│
├── SCORING (with current vibe weights: w_topic=0.3, w_interaction=0.4, w_goal=0.3)
│   ├── Alice: 0.4 → 0.5 (good conversation with Raj)
│   ├── Raj: 0.5 (new, solid first interaction)
│   ├── Dave: 0.28 → 0.42 (introduction worked!)
│   ├── Eve: 0.7 → 0.78 (loves connecting people)
│   ├── Bob: 0.7 → 0.72 (steady group conversation)
│   └── Overall: 0.58
│
└── PERSIST → state saved
```

---

## Reasoning Traces

### Structure

```python
@dataclass
class ReasoningTrace:
    agent_id: str
    agent_type: str               # "attendee", "orchestrator", "dj", "monitor"
    tick: int
    timestamp: str
    phase: str                    # "perceive", "evaluate", "act", "reflect"
    inputs: dict                  # What the agent saw/received
    reasoning_steps: list[ReasoningStep]
    output: dict                  # What the agent decided/did
    confidence: float             # 0.0-1.0
    alternatives_considered: list[dict]
    events_emitted: list[str]
    vibe_context: dict            # Current vibe state + active weights
```

```python
@dataclass
class ReasoningStep:
    step_number: int
    description: str
    observation: str
    inference: str
    data_referenced: list[str]
```

### Step Inspector (Always Contextual)

Traces always reflect the context at that moment — vibe state, current weights, room composition, event progress. There's no separate "replay" mode. If the vibe was "Energy Dip" at tick 12, that's what the traces at tick 12 show.

```
┌─ EVE (Tick 7) ───────────────────────────────────────────────┐
│                                                                │
│  PERCEIVE                                                     │
│  ├─ Dave idle 4 ticks, standing alone                         │
│  ├─ Carol free, just finished talking to Hank                 │
│  ├─ Raj just entered, Alice approaching him                   │
│  └─ people_to_introduce: [carol → dave (co-founder match)]   │
│                                                                │
│  EVALUATE                                                     │
│  ├─ Priority: Make the introduction (carol → dave)            │
│  ├─ Both carol and dave are free RIGHT NOW — perfect timing   │
│  ├─ Personality: extrovert, high energy (0.8)                 │
│  ├─ Alternatives:                                             │
│  │   ├─ Approach Raj (new face) — but Alice is already there  │
│  │   └─ Join Bob's group — not as impactful as the intro      │
│  └─ Decision: Make introduction ✓                             │
│                                                                │
│  ACT                                                          │
│  ├─ introduction_made: carol → dave                           │
│  ├─ Approached Carol: "Carol! Remember Dave?"                 │
│  └─ 3-person conversation started: Eve + Carol + Dave         │
│                                                                │
│  REFLECT                                                      │
│  ├─ Satisfaction: 0.7 → 0.78 (love connecting people)        │
│  ├─ Goal progress: networking = 0.6 (made 4 intros today)    │
│  ├─ Vibe context: "Finding Groove", weights balanced          │
│  └─ Internal: "That felt great. Dave really needed this."    │
│                                                                │
│  [View raw trace JSON]                                        │
└────────────────────────────────────────────────────────────────┘
```

---

## Attendee Agent Skills

### `perceive_room`
**Model:** Haiku | **Trigger:** Start of each tick

Agent scans the event bus for current room state.

**Input:** Recent events from bus, room roster, current DJ topic
**Output:**
```json
{
  "free_agents": [{"id": "raj", "summary": "ML @ Google", "relevance": 0.9}],
  "ongoing_conversations": [
    {"id": "conv_3", "agents": ["bob", "frank", "grace"], "topic": "AI UX", "joinable": true}
  ],
  "current_topic": "LLMs in Production",
  "new_arrivals": ["raj"],
  "wallflowers": ["dave"],
  "people_to_introduce": [{"a": "carol", "b": "dave", "reason": "co-founder match"}]
}
```

### `evaluate_options`
**Model:** Sonnet | **Trigger:** After perceive_room

Agent decides what to do based on personality, goals, energy, perception.

**Input:** Perception + internal state (satisfaction, energy, mood, goals_progress, personality, history)
**Output:**
```json
{
  "action": "make_introduction",
  "targets": ["carol", "dave"],
  "reason": "Both free, strong co-founder match, I'm energized and love connecting people",
  "confidence": 0.9,
  "personality_driver": "extrovert social instinct + remembered connection",
  "alternatives": [
    {"action": "approach", "target": "raj", "reason": "new face", "score": 0.5},
    {"action": "join_group", "target": "conv_3", "reason": "AI UX is interesting", "score": 0.4}
  ]
}
```

### `generate_conversation_message`
**Model:** Sonnet | **Trigger:** Each conversation turn

**Input:** Conversation history, participant profiles (may be 3+), current topic, own personality/mood, group dynamics
**Output:**
```json
{
  "message": "Carol, you HAVE to meet Dave. He's building that AI startup I mentioned and needs a technical co-founder. Dave, Carol has been doing ML infrastructure for 5 years.",
  "intent": "facilitate_introduction",
  "addressing": ["carol", "dave"],
  "satisfaction_with_exchange": 0.8
}
```

Group conversation additions:
- `addressing` field — who the message is directed at (relevant in 3+ groups)
- Agent may "pass" a turn (emit shorter message or stay quiet)
- Introverts generate shorter messages in groups, more substantive in 1-on-1

### `decide_conversation_continuation`
**Model:** Haiku | **Trigger:** After each turn

```json
{
  "decision": "leave_graceful",
  "reason": "My introduction job is done — Carol and Dave are talking. I'll let them connect.",
  "energy_cost": 0.03
}
```

Options: `continue`, `end_graceful`, `suggest_topic_change`, `invite_someone`, `leave_graceful` (for introductions — the connector leaves)

### `reflect_and_update`
**Model:** Haiku | **Trigger:** End of tick

Updates satisfaction, mood, energy, goals, and notes future introductions.

**Output:**
```json
{
  "satisfaction_delta": +0.08,
  "new_mood": "excited",
  "energy_delta": -0.05,
  "goal_progress": {"networking": 0.6, "recruiting": 0.2},
  "internal_thought": "Great tick. Connected Carol and Dave. Want to find more people to introduce.",
  "people_to_introduce": [{"a": "alice", "b": "raj", "reason": "both ML, would benefit from comparing notes"}],
  "topic_relevance": 0.6,
  "interaction_quality": 0.85,
  "goal_alignment": 0.7
}
```

---

## Orchestrator Skills (Pure Observer)

### `observe_and_analyze`
**Model:** Sonnet | **Trigger:** Every tick

Reads all events from the bus. Produces analysis — no actions on agents.

**Output:**
```json
{
  "room_assessment": "ML-heavy but extroverts are bridging clusters effectively",
  "satisfaction_trend": "rising",
  "social_health": "well-connected, 3 extroverts acting as bridges",
  "concerns": ["3 introverts idle 5+ ticks", "no one from product/design yet"],
  "bouncer_context": {
    "room_needs": "product/design perspective, more extroverts",
    "diversity_gap": "business/strategy roles underrepresented",
    "admission_bias": "favor gregarious personalities to activate idle introverts"
  },
  "event_narrative": "Eve's introduction of Carol to Dave was the highlight of this tick. Dave's satisfaction jumped significantly. The ML cluster is well-served; room needs diversity in other directions."
}
```

This feeds the bouncer advisor's scoring and the dashboard's analysis panel.

---

## DJ Skills

### `read_room_signals`
**Model:** None (computation) | **Trigger:** Every 5 ticks

Reads event bus: conversation content, satisfaction trends, arrivals, idle counts.

### `decide_topic_action`
**Model:** Haiku | **Trigger:** Every 5 ticks

```json
{
  "action": "shift_topic",
  "new_topic": "AI Agent Frameworks",
  "reason": "3 new agent developers admitted, current topic stale (8 ticks). Conversations have naturally drifted toward agents already — ratifying the drift.",
  "transition_announcement": "I see everyone's already talking about agents — let's make it official! What's the state of AI agent frameworks in 2026?",
  "spotlight": {
    "agent_id": "carol",
    "reason": "Carol builds agent systems but has been quiet. Drawing her in."
  }
}
```

---

## Monitor Skills

### `compute_metrics`
**Model:** None (computation) | **Trigger:** Every tick

Computes all dashboard metrics from bus data. Pure math.

### `detect_vibe_shift`
**Model:** Haiku | **Trigger:** Every tick

Analyzes event bus patterns to detect vibe changes and adjust satisfaction weights.

**Output:**
```json
{
  "previous_vibe": "Finding Groove",
  "current_vibe": "Peak Engagement",
  "trigger": "3 high-quality conversations this tick, satisfaction rising 3 ticks straight",
  "weight_adjustment": {
    "w_topic": 0.25,
    "w_interaction": 0.35,
    "w_goal": 0.40
  },
  "reasoning": "People are getting what they came for. Goal alignment matters most now."
}
```

### `detect_anomalies`
**Model:** Haiku | **Trigger:** Every tick

Scans for anomaly patterns. Emits `anomaly_detected` events.

### `generate_event_summary`
**Model:** Haiku | **Trigger:** Every 5 ticks + end of event

Human-readable summary of what happened.

---

## Bouncer Advisor Skills

### `analyze_profile_fit`
**Model:** Sonnet | **Trigger:** Bouncer phase

Scores how well someone fits the event. Uses event type + Orchestrator's room assessment.

### `analyze_diversity_contribution`
**Model:** Sonnet | **Trigger:** Bouncer phase

Scores diversity add based on Orchestrator's diversity gap analysis.

### `capture_and_analyze_reaction`
**Model:** Sonnet (Vision) | **Trigger:** Bouncer phase (after profile is displayed)

Camera captures the bouncer's face as they look at the attendee's profile. Claude Vision analyzes the expression — this is the bouncer's unfiltered gut reaction.

**Flow:**
1. Profile appears on dashboard with name, details, perceived room addition
2. 2-3 second delay for bouncer to read and react
3. Camera captures single frame of bouncer's face
4. Claude Vision analyzes the expression

**Input:** Captured camera frame (base64 image)
**Output:**
```json
{
  "vibe_score": 0.72,
  "expression_description": "Raised eyebrows, slight lean forward — genuine interest/curiosity",
  "confidence": 0.8
}
```

Mock mode (`BOUNCER_MOCK_MODE=1`): Skips camera, returns random 0.3-0.9.

### `compute_admission_score`
**Model:** None (computation) | **Trigger:** Bouncer phase

```
A_j = 0.35*FitScore + 0.20*DiversityBonus + 0.20*InfluenceValue + 0.25*BouncerVibeScore
```

InfluenceValue comes from event-contextual rank (see AGENTS.md).

### `present_recommendation`
**Model:** Sonnet | **Trigger:** Bouncer phase

Generates the recommendation card with scores, reasoning, and Orchestrator's room context.

---

## Dashboard Layout

```
┌─────────────────────────────────────────────────────────────────────────┐
│  THE BOUNCER — AI Meetup                          Tick 7 | Running     │
├───────────────────────────────────┬─────────────────────────────────────┤
│  BOUNCER                          │  EVENT FEED (live)                  │
│                                   │                                     │
│  Next: Raj Patel                  │  7:01 Alice → Raj (1-on-1)         │
│  Senior ML Engineer, Google       │  7:01 Eve introduces Carol → Dave   │
│  Interests: LLMs, ML ops, RAG    │  7:02 Bob + Frank + Grace (group)   │
│  Goals: Learn, network            │  7:02 Dave satisfaction 0.28→0.42  │
│                                   │  7:03 Vibe: "Finding Groove"       │
│  PERCEIVED ADDITION:              │                                     │
│  "Fills ML senior gap. Alice      │                                     │
│   (ML researcher) needs a peer    │                                     │
│   who does production ML."        │                                     │
│  ───────────────────              │                                     │
│  Fit:       ████████░░ 0.78      │                                     │
│  Diversity: ███░░░░░░░ 0.35      │                                     │
│  Influence: ███████░░░ 0.70      │                                     │
│  Vibe:      ███████░░░ 0.72      │                                     │
│  ───────────────────              │                                     │
│  Score: 0.65 → ADMIT             │                                     │
│  [A] Admit  [R] Reject           │                                     │
├───────────────────────────────────┼─────────────────────────────────────┤
│  ROOM (13 people)                 │  METRICS                            │
│                                   │                                     │
│  1:1 Alice ↔ Raj (ML)           │  Overall Satisfaction: 0.58 ↑       │
│  GRP Eve + Carol + Dave (intro)  │  ████████████░░░░░░░░ 58%          │
│  GRP Bob + Frank + Grace (UX)   │                                     │
│  --- Hank (1 tick idle)           │  Active Conversations: 3            │
│  --- Kim (2 ticks idle)          │  Group Ratio: 66%                   │
│  --- Leo, Maya, Nora (idle)      │  Extrovert Bridges: 3              │
│                                   │  Admission Rate: 80%                │
│  [I] Inspect Agent                │                                     │
│                                   │  Vibe: "Finding Groove"            │
│                                   │  Topic: "LLMs in Production" (7t)  │
├───────────────────────────────────┴─────────────────────────────────────┤
│  ORCHESTRATOR ANALYSIS                                                  │
│  "ML-heavy but Eve bridging clusters. Room needs product/design.       │
│   Dave's satisfaction jumped after Eve's introduction — extrovert       │
│   social dynamics working as intended."                                 │
├─────────────────────────────────────────────────────────────────────────┤
│  STEP INSPECTOR (press [I] on agent to expand)                         │
│  Last: Eve introduced Carol→Dave | Alice→Raj (organic) | DJ: no action │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## Skill Execution Order (Per Tick)

```
WITHIN each agent (sequential):
  perceive_room → evaluate_options → generate_conversation_message →
  decide_conversation_continuation → reflect_and_update

ACROSS agents (parallel — all agents act simultaneously):
  Agent A: perceive → evaluate → act → reflect
  Agent B: perceive → evaluate → act → reflect     (same time)
  Agent C: perceive → evaluate → act → reflect
  ...

ORCHESTRATOR (after agents, reads bus):
  observe_and_analyze → output to bouncer + dashboard

DJ (every 5 ticks, after agents):
  read_room_signals → decide_topic_action

MONITOR (every tick, after all actions):
  compute_metrics → detect_vibe_shift → detect_anomalies →
  generate_event_summary (every 5 ticks)

BOUNCER (start of tick, before agents):
  analyze_profile_fit → analyze_diversity → analyze_photo →
  compute_score → present_recommendation → human decides
```

Bouncer runs first (admission), then agents act (including the newly admitted one), then observers process.
