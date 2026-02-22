# Monitor Agent

## Overview

The Monitor is the event's **passive observability layer**. It subscribes to ALL events on the Event Bus. It computes real-time metrics, detects vibe shifts that adjust satisfaction formula weights, and flags anomalies. It is mostly computation, with Claude Haiku used for pattern interpretation and vibe detection where pure math is not enough.

The Monitor never acts on agents. It never intervenes. It observes, computes, and reports.

**Model:** Computation + Claude Haiku (for pattern interpretation)
**Autonomy:** Passive -- observes only
**Tick Cadence:** Every tick (summaries every 5 ticks)

---

## Key Responsibilities

### 1. Real-Time Metrics (Every Tick)

The Monitor computes all dashboard metrics from Event Bus data. These are pure computation -- no LLM needed.

| Metric | Formula / Source |
|--------|-----------------|
| **Overall Satisfaction** | `SUM(influence_rank_i * S_i) / SUM(influence_rank_i)` -- influence rank is event-contextual |
| **Satisfaction Distribution** | Histogram of all agent satisfaction scores -- shows spread, not just average |
| **Active Conversations** | Count of ongoing conversations, including group size breakdown (1:1 vs 3+ person) |
| **Idle Agents** | Count + list of agent IDs with idle tick counts |
| **Conversation Quality** | Mean of recent conversation quality scores from agent reflections |
| **Topic Adherence** | Percentage of active conversations that reference the DJ's current topic |
| **Social Network Graph** | Who has talked to whom -- edges weighted by conversation quality, thickness by frequency |
| **Extrovert Bridge Count** | Total `introduction_made` events this session -- how many connections extroverts have created |
| **Group Conversation Ratio** | Percentage of active conversations that are 3+ person groups |
| **Energy Trend** | Rolling average of satisfaction deltas over the last 5 ticks -- direction and magnitude |

### 2. CrowdEnergy Computation

```
CrowdEnergy = min(1.0, room_size / ideal_room_size)
```

This factor enters every agent's satisfaction formula. When the room is smaller than ideal, CrowdEnergy < 1.0 and drags everyone's satisfaction down. At 3 people in a room designed for 20, CrowdEnergy = 0.15.

This creates the death spiral risk: small room -> low CrowdEnergy -> satisfaction drops -> agents leave -> even smaller room. The bouncer needs to admit people faster to prevent this.

### 3. Vibe Shift Detection (Every Tick)

The Monitor detects when the event's vibe shifts and adjusts satisfaction formula weights accordingly. This is where Haiku is used -- pure computation cannot reliably detect emergent mood shifts.

| Vibe State | Detection Signal | Weight Adjustment |
|------------|-----------------|-------------------|
| **Opening Energy** (tick 1-3) | Early event, people arriving, first conversations forming | Boost `w_interaction` (first impressions matter most) |
| **Finding Groove** (tick 4-8) | Conversations stabilizing, topics settling, initial matches found | Balanced weights (no adjustment) |
| **Peak Engagement** | Satisfaction rising steadily, many active conversations, low idle count | Boost `w_goal` (people are getting what they came for) |
| **Energy Dip** | Satisfaction declining, idle count rising, conversation quality dropping | Boost `w_topic` (fresh topic could re-energize) |
| **Topic Shift Buzz** | DJ just changed topic, new conversations forming rapidly | Boost `w_topic` temporarily (topic is driving new connections) |
| **Late Event Wind-Down** (tick 16+) | People wrapping up, shorter conversations, contact exchanges | Boost `w_goal` (did you achieve what you came for?) |
| **VIP Arrival** | High-influence person just entered, multiple agents approaching them | Boost `w_interaction` for agents near the VIP |
| **Fragmented Room** | Multiple isolated clusters, low cross-group interaction, few bridges | Boost `w_interaction` (connecting matters more than topic) |

When a vibe shift is detected, the Monitor emits a `vibe_shift` event with the new weight adjustments. The scoring system reads these events and applies the adjusted weights.

### 4. Anomaly Detection (Every Tick)

The Monitor scans for anomaly patterns every tick. Haiku is used to interpret edge cases where simple thresholds are not enough.

| Anomaly | Detection Rule | Severity |
|---------|---------------|----------|
| **Wallflower** | Agent has been idle for 3+ consecutive ticks | Medium |
| **Satisfaction Crash** | Agent's satisfaction dropped by more than 0.3 in a single tick | High |
| **Clique Formation** | Same 3+ agents have been in conversations together 3+ times with no outside interaction | Medium |
| **Conversation Dominator** | One agent has been in 4+ consecutive conversations without a break | Low |
| **Topic Fatigue** | Current topic has been active for 10+ ticks AND overall satisfaction is declining | Medium |
| **Room Dead Zone** | Overall satisfaction has dropped below 0.3 | Critical |
| **Ghost Agent** | An agent has emitted no events of any kind for 5+ ticks | High |
| **Social Imbalance** | All extroverts are only talking to each other, no introvert interactions in 5+ ticks | Medium |

Anomalies are emitted as `anomaly_detected` events on the bus. The Orchestrator reads them to inform bouncer context. The Dashboard displays them to the human operator.

### 5. Event Summaries (Every 5 Ticks + End)

Every 5 ticks (and at event end), the Monitor generates a human-readable summary of what happened. This uses Haiku to turn raw metrics into narrative.

---

## Event Bus Integration

### Events Read (ALL of them)

The Monitor subscribes to every event type:

- `agent_entered` -- Update room size, recalculate CrowdEnergy
- `agent_rejected` -- Track admission rate
- `conversation_initiated` -- Track new conversations, update social graph
- `conversation_joined` -- Track group formation, update social graph
- `conversation_turn` -- Track conversation content for topic adherence, quality signals
- `conversation_ended` -- Track conversation outcomes, satisfaction deltas
- `conversation_declined` -- Track social friction
- `introduction_made` -- Increment extrovert bridge count, update social graph
- `topic_announced` -- Track topic changes for adherence calculation, detect Topic Shift Buzz
- `spotlight_given` -- Track DJ interventions
- `agent_idle` -- Track idle counts for wallflower detection, energy trend
- `agent_wandering` -- Track unmatched attendees
- `agent_exited` -- Update room size, recalculate CrowdEnergy, check for death spiral

### Events Emitted

- `satisfaction_updated` -- Per-agent satisfaction score with components breakdown: `{agent_id, old_score, new_score, components}`
- `anomaly_detected` -- Anomaly with type, severity, and affected agents: `{anomaly_type, severity, affected_agents}`
- `vibe_shift` -- Vibe state change with weight adjustments: `{old_vibe, new_vibe, trigger, weight_adjustments}`

---

## Vibe State Machine

The vibe states form a loose state machine. Not all transitions are valid:

```
Opening Energy --> Finding Groove --> Peak Engagement
                                  --> Energy Dip --> Peak Engagement (recovery)
                                                 --> Room Dead Zone (if unchecked)
                                  --> Fragmented Room --> Peak Engagement (if bridged)
                                                      --> Energy Dip (if not)

Topic Shift Buzz can occur from any state (triggered by DJ topic change)
VIP Arrival can occur from any state (triggered by high-influence entry)
Late Event Wind-Down occurs after tick 16 regardless of other state

All states can transition to Room Dead Zone if satisfaction drops below 0.3
```

The vibe state persists until a new shift is detected. The Monitor does not force transitions -- it observes patterns and reports when the vibe has shifted.

---

## Metrics Computation Details

### Overall Satisfaction

```python
overall = sum(influence_rank[i] * satisfaction[i] for i in agents) / sum(influence_rank[i] for i in agents)
```

This is an influence-weighted average. A high-influence person's low satisfaction matters more than a low-influence person's low satisfaction. Influence rank comes from the event config.

### Energy Trend

```python
deltas = [satisfaction[t] - satisfaction[t-1] for t in range(tick-4, tick+1)]
energy_trend = sum(deltas) / len(deltas)
```

Positive = room energy rising. Negative = room energy declining. Near zero = stable. The magnitude indicates how quickly things are changing.

### Topic Adherence

```python
recent_turns = get_conversation_turns(last_n=20)
on_topic = count(turn for turn in recent_turns if mentions_topic(turn, current_dj_topic))
adherence = on_topic / len(recent_turns)
```

High adherence (>0.7) = people are engaged with the DJ's topic. Low adherence (<0.3) = the room has drifted. The DJ uses this signal independently.
