# Orchestrator Agent

## Overview

The Orchestrator is a **PURE OBSERVER**. It watches the Event Bus and produces analysis. It NEVER sends nudges. It NEVER tells agents what to do. It NEVER intervenes in conversations. It does not coordinate with the DJ. It does not suggest who should talk to whom. It does not touch any agent's behavior or state.

The Orchestrator is like a real event organizer -- curate the guest list, don't micromanage the party.

**Model:** Claude Sonnet
**Autonomy:** Observe only -- never acts on agents
**Tick Cadence:** Every tick

---

## What the Orchestrator Does

The Orchestrator reads all events from the Event Bus every tick and produces analysis that feeds three consumers:

### 1. The Bouncer Advisor

The Orchestrator's room analysis directly affects admission scoring. It tells the bouncer what the room needs:

- "Room is 70% ML engineers, needs diversity. Next person adds fintech perspective."
- "3 introverts have been idle for 5+ ticks -- room needs more extroverts to pull them in."
- "Product/design roles are completely absent. Favor candidates with that background."

This is the primary mechanism by which the system "steers" the event -- not by controlling agents, but by curating who gets through the door.

### 2. The Dashboard

Higher-level analysis beyond raw metrics. The Orchestrator provides narrative context:

- "Extroverts are bridging the ML and product clusters effectively."
- "Satisfaction is dropping because the topic has been stale for 10 ticks."
- "The event is becoming an echo chamber -- everyone is discussing the same thing."
- "Eve's introduction of Carol to Dave was the highlight of this tick."

### 3. Reasoning Context

When the user inspects any agent's trace in the Step Inspector, the Orchestrator's analysis provides the big-picture narrative of what was happening at that moment -- the event context, the vibe, the room dynamics. This is the "why" behind the "what."

---

## What the Orchestrator Does NOT Do

- Does NOT send nudges to agents
- Does NOT suggest who should talk to whom
- Does NOT coordinate with the DJ (the DJ reads the bus independently)
- Does NOT intervene in any conversation
- Does NOT modify any agent's state, mood, energy, or behavior
- Does NOT emit any events that agents consume

---

## OrchestratorAnalysis

Every tick, the Orchestrator produces this analysis object:

```python
@dataclass
class OrchestratorAnalysis:
    tick: int                           # Current simulation tick
    room_composition: dict              # Background/role distribution of current attendees
    satisfaction_trend: str             # "rising", "stable", "declining"
    vibe_assessment: str                # Natural language: "Room feels energized and connected"
    social_network_health: str          # "Well-connected" / "Fragmented" / "Cliquey"
    diversity_assessment: str           # "Homogeneous" / "Diverse" / "Polarized"
    bouncer_context: dict               # What the bouncer should know for the next admission decision
    notable_patterns: list[str]         # "Extroverts are bridging ML and product people"
    concerns: list[str]                 # "3 introverts have been idle for 5+ ticks"
    event_narrative: str                # Running story of the event for the human
```

### Field Details

| Field | Type | Description |
|-------|------|-------------|
| `tick` | `int` | The tick number this analysis corresponds to |
| `room_composition` | `dict` | Counts and percentages by role, background, interest area. E.g. `{"ml_engineer": 5, "product": 1, "founder": 2}` |
| `satisfaction_trend` | `str` | One of `"rising"`, `"stable"`, `"declining"` -- based on rolling average direction |
| `vibe_assessment` | `str` | Free-form natural language description of the room's energy and mood |
| `social_network_health` | `str` | Assessment of the conversation graph -- are people connected or isolated? |
| `diversity_assessment` | `str` | How varied is the room? Role diversity, background diversity, interest diversity |
| `bouncer_context` | `dict` | Contains `room_needs`, `diversity_gap`, and `admission_bias` -- feeds directly into bouncer scoring |
| `notable_patterns` | `list[str]` | Interesting dynamics the Orchestrator has spotted |
| `concerns` | `list[str]` | Issues that may need attention (via admission decisions, not intervention) |
| `event_narrative` | `str` | Human-readable story of what happened this tick and the event arc so far |

---

## Event Bus Integration

### Events Read (ALL of them)

The Orchestrator subscribes to every event type on the bus:

- `agent_entered` -- Track room composition changes
- `agent_rejected` -- Track admission patterns
- `conversation_initiated` -- Track who is connecting with whom
- `conversation_joined` -- Track group formation
- `conversation_turn` -- Track conversation content and quality
- `conversation_ended` -- Track conversation outcomes
- `conversation_declined` -- Track social friction
- `introduction_made` -- Track extrovert bridging behavior
- `topic_announced` -- Track DJ decisions
- `spotlight_given` -- Track DJ interventions
- `agent_idle` -- Track wallflowers and disengagement
- `agent_wandering` -- Track unmatched attendees
- `satisfaction_updated` -- Track individual satisfaction changes
- `anomaly_detected` -- Track Monitor findings
- `vibe_shift` -- Track room energy state changes
- `agent_exited` -- Track departures and their impact

### Events Emitted

- `analysis_updated` -- Contains `room_assessment`, `trends`, and `bouncer_context`. This event is consumed by the Bouncer Advisor and Dashboard only. No agent reads this event.

---

## Bouncer Context Structure

The `bouncer_context` field in OrchestratorAnalysis has three components that feed directly into the Bouncer Advisor's scoring:

```python
bouncer_context = {
    "room_needs": str,        # "Product/design perspective, more extroverts"
    "diversity_gap": str,     # "Business/strategy roles underrepresented"
    "admission_bias": str     # "Favor gregarious personalities to activate idle introverts"
}
```

- **room_needs** -- What roles, backgrounds, or personality types would improve the current mix
- **diversity_gap** -- Which dimensions of diversity are lacking (role, expertise, personality type)
- **admission_bias** -- Suggested weighting shift for the next admission (e.g., favor extroverts when wallflower count is high)

---

## Why This Matters

The Orchestrator is the system's only lever for influencing event dynamics without breaking agent autonomy. By analyzing the room and feeding that analysis to the bouncer, it creates a feedback loop:

```
Room dynamics -> Orchestrator observes -> Bouncer context updated ->
Bouncer admits/rejects based on context -> New attendee changes room dynamics
```

An event organizer doesn't tell guests who to talk to. But they are very deliberate about who they invite.
