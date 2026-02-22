# Monitor Skills

The Monitor has four skills. Three run every tick. One runs every 5 ticks (and at event end). The first skill is pure computation (no LLM). The remaining three use Claude Haiku for pattern interpretation.

---

## `compute_metrics`

**Model:** None (pure computation)
**Trigger:** Every tick
**Input:** All events from the Event Bus, current room roster, event config (influence ranks, ideal room size)
**Output:** Complete metrics snapshot for the dashboard

### What It Does

Pure math. No LLM involved. Reads all bus events and computes:

1. **Overall Satisfaction** -- Influence-weighted average of all agent satisfaction scores
2. **Satisfaction Distribution** -- Histogram bins of satisfaction scores across all agents
3. **Active Conversations** -- Count with group size breakdown
4. **Idle Agents** -- Count and list with idle duration
5. **Conversation Quality** -- Mean of recent quality scores from agent reflections
6. **Topic Adherence** -- Percentage of conversations mentioning the DJ's current topic
7. **Social Network Graph** -- Adjacency data: who talked to whom, edge weights (quality), edge thickness (frequency)
8. **Extrovert Bridge Count** -- Cumulative count of `introduction_made` events
9. **Group Conversation Ratio** -- Percentage of conversations with 3+ participants
10. **Energy Trend** -- Rolling average of satisfaction deltas over last 5 ticks
11. **CrowdEnergy** -- `min(1.0, room_size / ideal_room_size)`

### Output

```json
{
  "tick": 7,
  "overall_satisfaction": 0.58,
  "satisfaction_distribution": {
    "0.0-0.2": 0,
    "0.2-0.4": 2,
    "0.4-0.6": 5,
    "0.6-0.8": 4,
    "0.8-1.0": 2
  },
  "active_conversations": 3,
  "conversation_breakdown": {"one_on_one": 1, "group_3": 2, "group_4": 0, "group_5": 0},
  "idle_agents": [{"id": "hank", "idle_ticks": 1}, {"id": "kim", "idle_ticks": 2}],
  "idle_count": 5,
  "conversation_quality_mean": 0.72,
  "topic_adherence": 0.45,
  "social_network": {
    "edges": [
      {"from": "alice", "to": "raj", "quality": 0.8, "frequency": 1},
      {"from": "eve", "to": "carol", "quality": 0.7, "frequency": 2}
    ]
  },
  "extrovert_bridge_count": 3,
  "group_conversation_ratio": 0.66,
  "energy_trend": 0.04,
  "crowd_energy": 0.65,
  "room_size": 13,
  "ideal_room_size": 20
}
```

---

## `detect_vibe_shift`

**Model:** Claude Haiku
**Trigger:** Every tick
**Input:** Current metrics, previous vibe state, recent event patterns, tick number
**Prompt:** `prompts/detect_vibe.md`

### What It Does

Analyzes the pattern of events and metrics to detect when the room's vibe has shifted. Pure thresholds cannot capture emergent mood changes -- Haiku interprets the gestalt of multiple signals.

The Monitor maintains the current vibe state and only emits a `vibe_shift` event when it detects a transition. If the vibe has not changed, no event is emitted.

### Vibe States

| Vibe State | Typical Trigger |
|------------|----------------|
| Opening Energy | Ticks 1-3, people arriving |
| Finding Groove | Ticks 4-8, conversations forming |
| Peak Engagement | Satisfaction rising, many active conversations |
| Energy Dip | Satisfaction declining, idle count rising |
| Topic Shift Buzz | DJ just changed topic |
| Late Event Wind-Down | Tick 16+, wrapping up |
| VIP Arrival | High-influence person entered |
| Fragmented Room | Isolated clusters, low bridging |

### Output

```json
{
  "previous_vibe": "Finding Groove",
  "current_vibe": "Peak Engagement",
  "trigger": "3 high-quality conversations this tick, satisfaction rising 3 ticks straight, idle count at session low",
  "weight_adjustment": {
    "w_topic": 0.25,
    "w_interaction": 0.35,
    "w_goal": 0.40,
    "w_crowd": 0.15
  },
  "reasoning": "People are getting what they came for. Goal alignment matters most now -- the conversations are productive and targeted."
}
```

When a shift is detected, the Monitor emits a `vibe_shift` event. The scoring system reads this and applies the new weights to satisfaction computation.

---

## `detect_anomalies`

**Model:** Claude Haiku
**Trigger:** Every tick
**Input:** Current metrics, agent states, conversation history, social graph
**Prompt:** `prompts/detect_anomalies.md`

### What It Does

Scans for anomaly patterns that indicate something is going wrong (or unusually right) in the event. Simple threshold checks are done computationally first, then Haiku interprets ambiguous cases.

### Anomaly Types

| Anomaly Type | Detection Rule | Severity |
|-------------|---------------|----------|
| `wallflower` | Agent idle 3+ consecutive ticks | Medium |
| `satisfaction_crash` | Agent satisfaction dropped > 0.3 in one tick | High |
| `clique_formation` | Same 3+ agents grouped together 3+ times, no outside interaction | Medium |
| `conversation_dominator` | One agent in 4+ consecutive conversations | Low |
| `topic_fatigue` | Topic active 10+ ticks AND satisfaction declining | Medium |
| `room_dead_zone` | Overall satisfaction < 0.3 | Critical |
| `ghost_agent` | No events from agent for 5+ ticks | High |
| `social_imbalance` | All extroverts talking only to each other for 5+ ticks | Medium |

### Output

```json
{
  "anomalies": [
    {
      "type": "wallflower",
      "severity": "medium",
      "affected_agents": ["dave", "kim"],
      "details": "Dave has been idle for 4 ticks, Kim for 3 ticks. Both are introverts with no extrovert approaching them.",
      "tick_detected": 7
    },
    {
      "type": "topic_fatigue",
      "severity": "medium",
      "affected_agents": [],
      "details": "Current topic 'LLMs in Production' has been active for 12 ticks. Satisfaction declining for last 3 ticks. Room may need a topic refresh.",
      "tick_detected": 7
    }
  ]
}
```

Each anomaly is emitted as an `anomaly_detected` event on the bus. If no anomalies are detected, no events are emitted.

---

## `generate_event_summary`

**Model:** Claude Haiku
**Trigger:** Every 5 ticks + end of event
**Input:** Metrics history for the period, notable events, anomalies detected, vibe shifts, agent arrivals/departures
**Prompt:** `prompts/summarize.md`

### What It Does

Produces a human-readable summary of the last 5 ticks (or the full event at the end). Turns raw metrics and events into a narrative the human operator can quickly scan.

### Output

```json
{
  "summary_type": "periodic",
  "tick_range": [6, 10],
  "headline": "Room hit Peak Engagement as Eve's introductions paid off",
  "highlights": [
    "Eve introduced Carol to Dave -- Dave's satisfaction jumped from 0.28 to 0.42",
    "Raj's arrival filled the senior ML gap, immediately connected with Alice",
    "Group conversation ratio hit 66% -- people are forming organic clusters"
  ],
  "concerns": [
    "3 introverts still idle after 5+ ticks",
    "No product/design representation in the room"
  ],
  "metrics_snapshot": {
    "overall_satisfaction": 0.58,
    "trend": "rising",
    "room_size": 13,
    "active_conversations": 3,
    "departures": 0
  },
  "vibe_state": "Peak Engagement"
}
```

The end-of-event summary is more comprehensive and includes overall statistics, best/worst satisfaction scores, total introductions, departure count, and a narrative arc of the full event.
