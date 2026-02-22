# Agents — The Bouncer System

## Core Principle: Fully Autonomous Agents, No Nudges

Agents are autonomous. They perceive the room, make their own decisions, and act independently. There is **no nudge system**. No agent tells another agent what to do — not the Orchestrator, not the system.

Social dynamics emerge from agent personalities. **Extroverted agents naturally pull introverted ones into conversations** — the same way it works at a real event. The outgoing person sees the quiet person standing alone and walks over. That's not orchestration, that's personality.

The Orchestrator is a pure **observer**. It watches the event bus, analyzes patterns, and feeds insights to the bouncer and dashboard. It influences who gets IN (via bouncer scoring context) but never what happens inside.

---

## Event Bus Architecture

```
┌──────────────────────────────────────────────────────────────────┐
│                         EVENT BUS                                 │
│                                                                    │
│  Every agent action emits a typed event. All events are:          │
│  - Timestamped (tick + wall clock)                                │
│  - Tagged with agent_id and event_type                            │
│  - Persisted to event log (append-only)                           │
│  - Available for any subscriber to consume                        │
│                                                                    │
│  Subscribers:                                                      │
│  - Monitor Agent (observes everything, computes metrics)           │
│  - Orchestrator (reads patterns, feeds analysis to bouncer/dash)  │
│  - DJ (reads room energy signals)                                  │
│  - Dashboard UI (renders real-time view)                           │
│  - State Persister (snapshots)                                     │
└──────────────────────────────────────────────────────────────────┘
```

### Event Types

| Event Type | Emitted By | Payload |
|------------|-----------|---------|
| `agent_entered` | System | `{agent_id, profile, tick}` |
| `agent_rejected` | System | `{agent_id, profile, reason, tick}` |
| `conversation_initiated` | Attendee | `{initiator_id, target_id, opening_line, reason}` |
| `conversation_joined` | Attendee | `{agent_id, conversation_id, response}` — supports 3+ person groups |
| `conversation_turn` | Attendee | `{agent_id, conversation_id, message, turn_number, participants}` |
| `conversation_ended` | Attendee | `{agent_id, conversation_id, reason, satisfaction_delta}` |
| `conversation_declined` | Attendee | `{agent_id, declined_from, reason}` |
| `introduction_made` | Attendee (extrovert) | `{introducer_id, person_a_id, person_b_id, reason}` |
| `topic_announced` | DJ | `{topic, previous_topic, reasoning}` |
| `spotlight_given` | DJ | `{target_agent_id, reason}` |
| `agent_idle` | Attendee | `{agent_id, idle_ticks, mood}` |
| `agent_wandering` | Attendee | `{agent_id, looking_for, scan_result}` |
| `satisfaction_updated` | Monitor | `{agent_id, old_score, new_score, components}` |
| `anomaly_detected` | Monitor | `{anomaly_type, severity, affected_agents}` |
| `vibe_shift` | Monitor | `{old_vibe, new_vibe, trigger, weight_adjustments}` |
| `agent_exited` | Attendee | `{agent_id, reason, final_satisfaction, ticks_in_room}` |
| `analysis_updated` | Orchestrator | `{room_assessment, trends, bouncer_context}` |

No nudge events. No intervention events. Agents act on their own.

---

## Agent Roles

| Role | Actor | Autonomy | What it does |
|------|-------|----------|-------------|
| **Bouncer** | Human user | Full | Sees profiles + provided photo analyzed, admits/rejects |
| **Attendee** | Claude Sonnet (per agent) | Fully autonomous | Decides who to approach, what to say, when to leave, who to introduce |
| **DJ/Presenter** | Claude Haiku | Semi-autonomous | Sets topics independently, reads room signals from bus |
| **Orchestrator** | Claude Sonnet | Pure observer | Watches bus, analyzes patterns, feeds context to bouncer + dashboard |
| **Monitor** | Computation + Haiku | Passive | Subscribes to all events, computes metrics, detects anomalies + vibe shifts |

---

## 1. Attendee Agent (Fully Autonomous)

**Actor:** Claude Sonnet (one instance per admitted attendee)
**Autonomy:** Full — all social decisions are self-driven

### Internal State
```python
@dataclass
class AttendeeState:
    profile: AttendeeProfile       # Static: name, role, interests, personality
    satisfaction: float             # 0.0-1.0, EMA-updated
    energy: float                   # 0.0-1.0, decays over time
    mood: str                       # "excited", "engaged", "neutral", "bored", "frustrated"
    current_conversation: str|None  # conversation_id or None (may be group conversation)
    conversation_history: list      # Who they've talked to, topics, quality
    goals_progress: dict            # Tracking against attendance goals
    ticks_idle: int                 # How long since last conversation
    ticks_in_room: int              # How long at the event
    known_attendees: list[str]      # People they've met
    perceived_room: dict            # Subjective view of who's around
    people_to_introduce: list       # "I should introduce Alice to Bob" — multi-tick memory
```

### Agent Decision Loop (each tick)
```
1. PERCEIVE  — Scan the room: who's here, who's free, what's the topic, any group convos I could join?
2. EVALUATE  — Given my goals, energy, mood, and who's available, what should I do?
3. ACT       — Execute the chosen action
4. REFLECT   — Update satisfaction, mood, energy. Note anyone I should introduce later.
```

### Autonomous Actions

| Action | When | What Happens |
|--------|------|-------------|
| **Scan Room** | Every tick | Perceives who's free, who's in conversations, what topic is active, any group convos |
| **Approach Someone** | Finds an interesting free person | Emits `conversation_initiated` |
| **Join a Group** | Hears an interesting ongoing conversation | Emits `conversation_joined` — conversation becomes 3+ person group |
| **Continue Conversation** | Already talking | Emits `conversation_turn` |
| **End Conversation** | Bored, goal met, or energy low | Emits `conversation_ended` gracefully |
| **Decline Approach** | Someone approaches but poor match/low energy | Emits `conversation_declined` |
| **Make Introduction** | Extrovert has met two people who should know each other | Emits `introduction_made`, approaches both |
| **Pull In Wallflower** | Extrovert sees someone standing alone | Approaches them or brings them into current group |
| **Wander/Idle** | No one interesting or recharging | Emits `agent_wandering` or `agent_idle` |
| **Respond to Spotlight** | DJ highlights them | Reacts based on personality |

### How Agents Choose Who to Approach

Priority depends on personality type:

**Extroverts** prioritize:
1. New faces (novelty-seeking)
2. Anyone standing alone (social instinct to include)
3. Interesting group conversations they could join
4. Goal-aligned people
5. Anyone — extroverts don't like dead air

**Introverts** prioritize:
1. Strong goal alignment (only approach if clearly worth it)
2. Someone they already know from a previous conversation (comfort)
3. Small group (2-person convo, not a big group)
4. Stay idle if nothing compelling (and that's OK)

**Mixed/Ambiverts:**
1. Goal alignment
2. Interest overlap
3. Novelty balanced with comfort
4. Will join groups but won't initiate them

### The Extrovert-Introvert Dynamic (Key Social Mechanic)

This replaces the old nudge system. It's emergent behavior from personality:

**Extroverts naturally:**
- See an introvert standing alone → approach them ("Hey, you look like you're new here!")
- After a good 1-on-1, introduce their new contact to someone else ("Alice, you HAVE to meet Bob, he's working on the same thing")
- Bring introverts into group conversations ("Carol, come join us, we're talking about agents")
- Act as social connectors — they build bridges between people who would never approach each other

**Introverts naturally:**
- Wait to be approached (don't initiate as often)
- Prefer 1-on-1 over group settings
- Have deeper, longer conversations when they connect
- Won't be pulled into groups easily (may decline if energy is low)
- Slowly warm up — second conversation with someone is more open than first

**The result:** Extroverts create the social fabric. Introverts provide depth. Neither is "better" — the event needs both. The bouncer's admission decisions affect this balance.

### Group Conversations (3+ Agents)

When two agents approach the same person simultaneously, it becomes a group:
```
Alice (idle) perceives Carol (free) → approaches Carol
Bob (idle) perceives Carol (free) → approaches Carol (same tick)
→ Group conversation forms: Alice + Bob + Carol
→ conversation_id shared, all three contribute turns
```

Agents can also actively join ongoing conversations:
```
Dave hears Alice-Bob discussing ML pipelines →
Dave's interest: ML engineering → high relevance →
Dave emits conversation_joined →
Conversation is now Alice + Bob + Dave
```

Group conversation dynamics:
- Max group size: 5 (larger groups split naturally)
- Turn order: Round-robin among participants, but agents can "pass" (stay quiet)
- Introverts speak less in groups (shorter messages, fewer turns)
- Extroverts facilitate ("What do you think, Carol?")
- Any agent can leave at any time without ending the whole conversation

### Agent Exit Behavior

Agents can leave the event. This is a critical mechanic — it creates real stakes.

```
IF satisfaction < 0.2 for 5 consecutive ticks → agent leaves
IF satisfaction < 0.1 at any point → agent leaves immediately
```

When an agent leaves:
- Emits `agent_exited` event with reason and final satisfaction
- Removed from agent pool
- Other agents perceive the departure in their next tick
- Conversation partners of the departing agent are interrupted (conversation ends)
- If a popular/high-energy person leaves, it can cascade — their partners' satisfaction drops
- Monitor tracks departures and may trigger "Room Dead Zone" anomaly if too many leave

**Death spiral risk:** Small room → CrowdEnergy drops → satisfaction drops → more people leave → even smaller room. The bouncer needs to admit people faster to prevent this.

### Behavioral Dynamics

| Internal State | Behavioral Shift |
|----------------|-----------------|
| High satisfaction (> 0.7) | Introduces people to each other, longer conversations, joins groups |
| Low satisfaction (< 0.3) | Shorter conversations, considers leaving early, sticks to familiar faces |
| High energy | Approaches new people, joins/creates group conversations |
| Low energy | Seeks 1-on-1 with familiar faces, takes breaks, shorter interactions |
| Just admitted (first 2 ticks) | Scans room, approaches first person matching any interest |
| Late in event (tick > 15) | Exchanges contacts with best connections, closing remarks |
| After bad conversation | Mood dips, less likely to approach immediately |
| After great conversation | Mood boost, mentally notes "I should introduce them to X" |

---

## 2. Orchestrator (Pure Observer)

**Actor:** Claude Sonnet
**Autonomy:** Observe only — never acts on agents

### What the Orchestrator Does
The Orchestrator watches everything on the event bus and produces **analysis**, not interventions:

1. **Feeds the Bouncer Advisor** — "The room is 70% ML engineers, we need diversity. This next person adds fintech perspective." This directly affects admission scoring.
2. **Feeds the Dashboard** — Higher-level analysis beyond raw metrics. "The event is becoming an echo chamber." "Satisfaction is rising because of the topic shift." "The extroverts are doing a good job pulling people in."
3. **Provides Reasoning Context** — When the user inspects any agent's trace, the Orchestrator's analysis gives the big-picture context ("This is happening because...").

### What the Orchestrator Does NOT Do
- Does not send nudges to agents
- Does not suggest who should talk to whom
- Does not coordinate with the DJ (DJ reads the bus independently)
- Does not intervene in any conversation or agent behavior

### Orchestrator's Analysis (from Event Bus)
```python
@dataclass
class OrchestratorAnalysis:
    tick: int
    room_composition: dict              # Background/role distribution
    satisfaction_trend: str             # "rising", "stable", "declining"
    vibe_assessment: str                # Natural language: "Room feels energized"
    social_network_health: str          # "Well-connected" / "Fragmented" / "Cliquey"
    diversity_assessment: str           # "Homogeneous" / "Diverse" / "Polarized"
    bouncer_context: dict               # What the bouncer should know for next admission
    notable_patterns: list[str]         # "Extroverts are bridging ML and product people"
    concerns: list[str]                 # "3 introverts have been idle for 5+ ticks"
    event_narrative: str                # Running story of the event for the human
```

### Why This Matters
The Orchestrator's analysis of room composition and needs directly affects who gets admitted. This is how the system "steers" the event without controlling agents — by curating the guest list. An event organizer doesn't tell people who to talk to, but they're very deliberate about who they invite.

---

## 3. DJ/Presenter Agent (Semi-Autonomous)

**Actor:** Claude Haiku
**Autonomy:** Makes topic decisions independently, reads room from bus

### DJ's Perception (from Event Bus)
```python
@dataclass
class DJWorldView:
    current_topic: str
    ticks_on_topic: int
    room_interests: dict[str, int]            # Interest → count of agents with it
    conversation_topics_actual: list[str]      # What people are ACTUALLY talking about
    energy_signals: list                       # Satisfaction trends, idle counts
    new_arrivals: list[AttendeeProfile]        # People admitted since last DJ check
    wallflower_interests: list[str]            # What idle people care about
    group_conversations: list                  # Active group convos and their topics
```

### DJ Decision Loop (every 5 ticks)
```
1. READ BUS   — Consume events since last check
2. ASSESS     — Is the topic working? What are people actually discussing? Energy level?
3. DECIDE     — Keep topic, shift topic, or spotlight someone
4. ANNOUNCE   — Emit topic_announced or spotlight_given event
```

### Conversation Drift Detection
The DJ reads `conversation_turn` events to see what people are *actually* talking about. If the room has drifted from the DJ's topic:
- **Ratify the drift** — "I see everyone's talking about agents now — let's make that official!"
- **Course correct** — "Great tangent, let's bring it back to deployment strategies"
- **Do nothing** — If conversations are going well, don't interrupt

### Spotlight Mechanic
When the DJ spotlights a wallflower, it's a **public event** on the bus. Extroverted agents react by approaching the spotlighted person. Introverts note it for their next evaluation.

---

## 4. Monitor Agent (Observability Layer)

**Actor:** Computation + Claude Haiku
**Autonomy:** Passive — observes only

### Real-Time Metrics (Every Tick)
| Metric | Source |
|--------|--------|
| **Overall Satisfaction** | `Σ(influence_rank_i * S_i) / Σ(influence_rank_i)` — influence rank is event-contextual |
| **Satisfaction Distribution** | Histogram of all agent scores |
| **Active Conversations** | Count, including group size breakdown |
| **Idle Agents** | Count + list |
| **Conversation Quality** | Mean of recent quality scores |
| **Topic Adherence** | % of conversations mentioning DJ's topic |
| **Social Network Graph** | Who has talked to whom (edges = quality, thickness = frequency) |
| **Extrovert Bridge Count** | How many introductions have extroverts made |
| **Group Conversation Ratio** | % of conversations that are 3+ people |
| **Energy Trend** | Rolling average of satisfaction deltas |

### Vibe Shift Detection (Critical — Drives Formula Adaptation)

The Monitor detects when the event's vibe shifts and adjusts satisfaction formula weights:

| Vibe State | Detection | Weight Adjustment |
|------------|-----------|-------------------|
| **Opening Energy** (tick 1-3) | Early event, people arriving | Boost `w_interaction` (first impressions matter most) |
| **Finding Groove** (tick 4-8) | Conversations forming, topics settling | Balanced weights |
| **Peak Engagement** | Satisfaction rising, many active conversations | Boost `w_goal` (people are getting what they came for) |
| **Energy Dip** | Satisfaction declining, idle count rising | Boost `w_topic` (fresh topic could re-energize) |
| **Topic Shift Buzz** | DJ just changed topic, new conversations forming | Boost `w_topic` temporarily |
| **Late Event Wind-Down** (tick 16+) | People wrapping up, shorter conversations | Boost `w_goal` (did you achieve what you came for?) |
| **VIP Arrival** | High-influence person just entered | Boost `w_interaction` for agents near the VIP |
| **Fragmented Room** | Multiple isolated clusters, low cross-group interaction | Boost `w_interaction` (connecting matters more than topic) |

The Monitor emits `vibe_shift` events with the new weight adjustments. The scoring system reads these.

### Anomaly Detection (Every Tick)
| Anomaly | Detection | Severity |
|---------|-----------|----------|
| **Wallflower** | Agent idle 3+ ticks | Medium |
| **Satisfaction Crash** | Agent drops >0.3 in one tick | High |
| **Clique Formation** | Same 3+ agents repeatedly grouping | Medium |
| **Conversation Dominator** | One agent in 4+ consecutive conversations | Low |
| **Topic Fatigue** | Topic 10+ ticks, satisfaction declining | Medium |
| **Room Dead Zone** | Overall satisfaction < 0.3 | Critical |
| **Ghost Agent** | No events for 5+ ticks | High |
| **Social Imbalance** | All extroverts talking only to each other | Medium |

---

## 5. Bouncer Advisor

**Actor:** Claude Sonnet + Vision
**Autonomy:** Advisory only — human always decides

### Live Camera Capture of Bouncer's Reaction

When a new person's profile appears on the bouncer's dashboard, a camera captures the bouncer's face **as they're looking at the profile**. This is their gut reaction — their unfiltered first impression.

Flow:
1. Profile appears on dashboard (name, role, company, interests, perceived addition to room)
2. Short delay (2-3 seconds) for the bouncer to read and react
3. Camera captures a single frame of the bouncer's face
4. Claude Vision analyzes the expression → `vibe_score` (0.0-1.0)
5. Combined with fit/diversity/influence → admission recommendation shown
6. Bouncer presses [A] or [R]

In mock mode (`BOUNCER_MOCK_MODE=1`), the camera capture is skipped and vibe_score is randomly generated.

### Admission Scoring
The Orchestrator's room analysis feeds directly into admission scoring:
```
A_j = 0.35*FitScore + 0.20*DiversityBonus + 0.20*InfluenceValue + 0.25*BouncerVibeScore
```

Where:
- **FitScore** — How well does this person's profile match the event type?
- **DiversityBonus** — How much diversity do they add to the current room composition?
- **InfluenceValue** — Their influence rank for THIS event type (see below)
- **BouncerVibeScore** — Photo-based vibe analysis of the bouncer's reaction

---

## Influence Rank: Event-Contextual

Influence rank is NOT a fixed property of the person. It's determined by the event type.

| Role | AI Meetup | Startup Mixer | Generic |
|------|-----------|---------------|---------|
| ML Researcher | 0.85 | 0.3 | 0.5 |
| Founder/CEO | 0.5 | 0.9 | 0.7 |
| VC/Investor | 0.3 | 0.85 | 0.6 |
| Senior Engineer | 0.7 | 0.5 | 0.6 |
| Product Manager | 0.4 | 0.6 | 0.5 |
| Junior Developer | 0.2 | 0.15 | 0.2 |
| AI Safety Researcher | 0.9 | 0.2 | 0.4 |
| Community Organizer | 0.4 | 0.4 | 0.8 |
| Tech Journalist | 0.6 | 0.7 | 0.6 |

Defined in the event config JSON. The same person has different influence at different events. This affects:
- How much their satisfaction weights in the overall score
- Their admission `InfluenceValue` component

---

## Configurable Starting Room

The event can start with 0 people or a pre-seeded group. Configurable in event config:
```json
{
  "seed_attendees": [],           // empty = start from 0
  "seed_attendees": ["id_1", "id_2", "id_3", "id_4", "id_5"],  // or pre-seeded
  "min_meaningful_size": 5        // scoring doesn't kick in until this many people
}
```

**When room is below `min_meaningful_size`:**
- Metrics are shown as "N/A — room too small"
- Satisfaction scoring is paused (everyone starts at baseline 0.5)
- Exit behavior is disabled (no one leaves a party that hasn't started yet)
- Bouncer dashboard shows: "Room filling up... [3/5 minimum]"
- Once threshold is crossed, scoring activates and the event "begins"

This prevents meaningless metrics when you only have 3 people standing around.

---

## Satisfaction Formula: Adaptive Weights

The satisfaction formula's weights are NOT static. They shift based on the event's current vibe (detected by Monitor):

```
S_i(t) = α * S_i(t-1) + (1-α) * R_i(t)

R_i(t) = w_topic(t) * TopicRelevance + w_interaction(t) * InteractionQuality + w_goal(t) * GoalAlignment
```

Where `α = 0.7` (decay factor, locked) but `w_topic(t)`, `w_interaction(t)`, `w_goal(t)` shift based on:
- Current vibe state (from Monitor's vibe shift detection)
- Event type base weights (from event config)
- Time in event (early vs. mid vs. late)

**Example:** At an AI Meetup, base weights are `w_topic=0.3, w_interaction=0.4, w_goal=0.3`. But if the Monitor detects "Energy Dip" vibe, weights shift to `w_topic=0.45, w_interaction=0.3, w_goal=0.25` — meaning a fresh topic matters more than interaction quality when energy is low.

The scoring components themselves come from the agent's own `reflect` phase. Claude generates them as part of the agent's internal monologue — the agent assesses "how relevant was that topic to me? how good was the conversation? did it help my goals?" This is subjective by design — different agents will rate the same conversation differently.

---

## Interaction Patterns (Fully Emergent)

### Pattern: Organic 1-on-1
```
Alice (idle) perceives Bob (free, ML background) →
Alice decides Bob matches her interest → approaches →
Bob perceives Alice's approach → accepts →
3 turns of conversation →
Alice satisfied, ends conversation gracefully →
Both update satisfaction
```

### Pattern: Group Forms Naturally
```
Alice and Dave both perceive Carol (free) on the same tick →
Both approach Carol → group conversation forms (Alice + Dave + Carol) →
Turn order: Alice → Dave → Carol → Alice → ... →
Conversation runs until someone leaves →
Later, Bob hears the group discussing ML pipelines → joins →
Now 4-person conversation
```

### Pattern: Extrovert Pulls In Introvert
```
Eve (extrovert, high energy) finishes conversation with Frank →
Eve perceives Carol (introvert, idle 4 ticks) →
Eve's personality: sees alone person → social instinct to include →
Eve approaches Carol: "Hey! I don't think we've met yet..." →
Carol (introvert): evaluates Eve — different field but friendly →
Carol accepts → 1-on-1 conversation begins →
Carol's mood improves from "bored" to "engaged"
```

### Pattern: Extrovert Makes Introduction
```
Eve talked to both Alice (ML) and Bob (ML ops) in previous ticks →
Eve's people_to_introduce list: ["alice should meet bob — both ML"] →
Eve perceives both Alice and Bob are free →
Eve emits introduction_made event →
Eve approaches Alice: "Alice, you HAVE to meet Bob, he's building ML pipelines at Stripe" →
Eve brings Bob over → group conversation: Eve + Alice + Bob →
Eve may leave after a few turns (her job as connector is done) →
Alice and Bob continue talking
```

### Pattern: DJ Topic Shift Cascade
```
DJ reads bus: conversations drifted to AI agents →
DJ emits topic_announced: "AI Agent Frameworks" →
Agents perceive new topic in their next tick →
Agents with agent expertise become more approachable (higher energy) →
Extroverts notice: "There are agent experts here now!" →
New conversations form organically around the topic →
Introverts with agent expertise get approached more →
Monitor tracks: topic adherence high, satisfaction rising
```

---

## Communication Protocol

```
                    ┌─────────────┐
                    │  EVENT BUS  │
                    └──────┬──────┘
                           │
           ┌───────────────┼───────────────┐
           │               │               │
    ┌──────▼──────┐ ┌──────▼──────┐ ┌──────▼──────┐
    │  Attendee   │ │  Attendee   │ │  Attendee   │  ... (N agents)
    │  Agent A    │ │  Agent B    │ │  Agent C    │
    │             │ │             │ │             │
    │ perceive→   │ │ perceive→   │ │ perceive→   │
    │ evaluate→   │ │ evaluate→   │ │ evaluate→   │
    │ act→        │ │ act→        │ │ act→        │
    │ reflect→    │ │ reflect→    │ │ reflect→    │
    └──────┬──────┘ └──────┬──────┘ └──────┬──────┘
           │               │               │
           └───────────────┼───────────────┘
                           │ (all events)
                    ┌──────▼──────┐
                    │   MONITOR   │ computes metrics, detects anomalies + vibe shifts
                    └──────┬──────┘
                           │
                    ┌──────▼──────┐
                    │ ORCHESTRATOR│ pure observer: analyzes patterns, feeds bouncer + dashboard
                    └─────────────┘

    ┌─────────────┐                    ┌─────────────┐
    │     DJ      │←── reads bus ──────│  EVENT BUS  │
    │             │──── emits topics ──→│             │
    └─────────────┘                    └─────────────┘

    ┌─────────────┐
    │   BOUNCER   │←── human sees profiles + photo analysis
    │  (human)    │     bouncer advisor uses orchestrator's room context
    └─────────────┘
```

No agent controls another. Social dynamics emerge from personality.

---

## Reasoning Traces (Always Contextual)

Every agent produces a reasoning trace every tick. Traces naturally reflect the current context — they change as the event evolves, the vibe shifts, new people enter, and conversations happen.

The Step Inspector shows all traces for any tick. The user can inspect WHY any agent did anything:
- Why did Alice approach Bob? (Her goals, his profile, her energy level)
- Why did Dave stay idle? (Low energy, no one matching his interests)
- Why did Eve introduce Alice to Bob? (She met both, saw the connection)
- Why did the DJ shift the topic? (Energy dip, new arrivals with different interests)

Traces are persisted with each state snapshot. Looking at tick 5's traces shows the reasoning AS IT WAS at tick 5 — with the context, vibe, and weights that were active then.
