# Attendee Agent Skills

Each skill is a discrete Claude API call within the agent's decision loop. Skills are defined by their model routing, trigger condition, and input/output schemas.

---

## Skill: `perceive_room`

**Model:** Haiku
**Trigger:** Every tick start (Phase 1 of decision loop)
**Purpose:** Scan the message bus for current room state. Extract structured observations. No reasoning, just perception.

### Input Schema

```json
{
  "agent_id": "string",
  "bus_messages": [
    {
      "type": "string",
      "source": "string",
      "payload": "object",
      "timestamp": "number"
    }
  ],
  "last_known_state": {
    "free_agents": ["string"],
    "ongoing_conversations": ["object"],
    "current_topic": "string",
    "wallflowers": ["string"]
  },
  "tick_number": "number"
}
```

### Output Schema

```json
{
  "free_agents": [
    {
      "agent_id": "string",
      "name": "string",
      "location": "string",
      "idle_ticks": "number",
      "known_interests": ["string"]
    }
  ],
  "ongoing_conversations": [
    {
      "conversation_id": "string",
      "participants": ["string"],
      "topic": "string",
      "group_size": "number",
      "energy_level": "string",
      "open_to_joining": "boolean"
    }
  ],
  "current_topic": "string | null",
  "new_arrivals": [
    {
      "agent_id": "string",
      "name": "string",
      "bio_snippet": "string"
    }
  ],
  "wallflowers": [
    {
      "agent_id": "string",
      "name": "string",
      "idle_ticks": "number",
      "location": "string"
    }
  ],
  "people_to_introduce": [
    {
      "person_a_id": "string",
      "person_b_id": "string",
      "shared_interest": "string"
    }
  ],
  "spotlight_active": "boolean",
  "spotlight_target": "string | null",
  "recent_departures": ["string"],
  "event_phase": "string"
}
```

---

## Skill: `evaluate_options`

**Model:** Sonnet
**Trigger:** After `perceive_room` completes (Phase 2 of decision loop)
**Purpose:** Decide what action to take based on personality, goals, energy, and perception. This is where the agent's autonomy lives.

### Input Schema

```json
{
  "agent_id": "string",
  "personality_type": "string",
  "conversation_style": "string",
  "interests": ["string"],
  "goals": ["string"],
  "satisfaction": "number",
  "energy": "number",
  "mood": "string",
  "location": "string",
  "people_met": {
    "<agent_id>": {
      "name": "string",
      "rapport": "number",
      "topics_discussed": ["string"],
      "last_spoke_tick": "number"
    }
  },
  "goals_progress": {
    "<goal>": "number"
  },
  "approach_cooldown_list": {
    "<agent_id>": "number"
  },
  "current_conversation": "object | null",
  "group_fatigue": "number",
  "consecutive_idle_ticks": "number",
  "tick_number": "number",
  "total_event_ticks": "number",
  "perception": "<output of perceive_room>"
}
```

### Output Schema

```json
{
  "action": "string",
  "target": "string | [string] | null",
  "reason": "string",
  "confidence": "number",
  "personality_driver": "string",
  "alternatives": [
    {
      "action": "string",
      "target": "string | null",
      "confidence": "number",
      "reason": "string"
    }
  ]
}
```

### Valid Actions

| Action | Target Type | Description |
|---|---|---|
| `scan_room` | `null` | Observe, no interaction |
| `approach` | `string` (agent_id) | Start 1-on-1 with a free agent |
| `join_group` | `string` (conversation_id) | Join existing group conversation |
| `continue_conversation` | `null` | Stay in current conversation |
| `end_conversation` | `null` | Gracefully exit current conversation |
| `decline_approach` | `string` (agent_id) | Decline incoming approach |
| `make_introduction` | `[string, string]` (two agent_ids) | Introduce two people |
| `pull_in_wallflower` | `string` (agent_id) | Approach someone standing alone |
| `wander` | `string` (location) | Move to a new location |
| `idle` | `null` | Stay put, recover energy |
| `respond_to_spotlight` | `null` | Respond to DJ spotlight |
| `exit_event` | `null` | Leave the event entirely |

---

## Skill: `generate_conversation_message`

**Model:** Sonnet
**Trigger:** Each conversation turn during Phase 3 (ACT) when the agent's action involves speaking
**Purpose:** Generate natural dialog. Must handle both 1-on-1 and group conversations. The agent speaks in character with their personality and conversation style.

### Input Schema

```json
{
  "agent_id": "string",
  "name": "string",
  "personality_type": "string",
  "conversation_style": "string",
  "interests": ["string"],
  "bio": "string",
  "mood": "string",
  "energy": "number",
  "satisfaction": "number",
  "conversation_context": {
    "conversation_id": "string",
    "is_group": "boolean",
    "participants": [
      {
        "agent_id": "string",
        "name": "string",
        "personality_type": "string",
        "known_interests": ["string"],
        "rapport": "number"
      }
    ],
    "topic": "string | null",
    "message_history": [
      {
        "speaker_id": "string",
        "speaker_name": "string",
        "message": "string",
        "addressing": "string",
        "turn_number": "number"
      }
    ],
    "turn_number": "number",
    "is_opening": "boolean",
    "is_introduction": "boolean",
    "introducer_id": "string | null"
  },
  "goals": ["string"],
  "goals_progress": {
    "<goal>": "number"
  }
}
```

### Output Schema

```json
{
  "message": "string",
  "intent": "string",
  "addressing": "string",
  "satisfaction_with_exchange": "number",
  "pass_turn": "boolean",
  "suggest_topic": "string | null"
}
```

### Intent Values

| Intent | Description |
|---|---|
| `greeting` | Opening line when starting a conversation |
| `question` | Asking something to learn more |
| `share` | Sharing an experience, opinion, or story |
| `respond` | Direct response to something said |
| `joke` | Light humor or wit |
| `agree` | Affirming or building on what someone said |
| `challenge` | Respectfully pushing back or debating |
| `introduce` | Facilitating an introduction between others |
| `farewell` | Graceful exit from conversation |
| `listen` | Acknowledging without adding much (nod, "mmm", "interesting") |

### Addressing Values

| Value | Usage |
|---|---|
| `"group"` | Speaking to everyone in the conversation |
| `"specific:<agent_id>"` | Directing comment to one person |
| `"responding_to:<agent_id>"` | Replying to something a specific person said |

### Turn Passing (Groups)

When `pass_turn` is `true`, the agent is choosing to listen rather than speak. The `message` field should contain a minimal acknowledgment or be empty. Probability of passing increases for introverts in larger groups.

---

## Skill: `decide_conversation_continuation`

**Model:** Haiku
**Trigger:** After each conversation turn completes (end of Phase 3)
**Purpose:** Quick decision on whether to continue the current conversation, suggest a topic shift, invite someone else, or leave gracefully. Runs after every exchange to keep conversations dynamic.

### Input Schema

```json
{
  "agent_id": "string",
  "personality_type": "string",
  "energy": "number",
  "satisfaction": "number",
  "satisfaction_with_exchange": "number",
  "mood": "string",
  "conversation_length": "number",
  "topic": "string",
  "topics_explored_in_convo": ["string"],
  "partner_engagement": "string",
  "group_size": "number",
  "group_fatigue": "number",
  "people_to_introduce": ["object"],
  "wallflowers_visible": ["string"],
  "goals_progress": {
    "<goal>": "number"
  },
  "tick_number": "number",
  "total_event_ticks": "number"
}
```

### Output Schema

```json
{
  "decision": "string",
  "reason": "string",
  "energy_cost": "number",
  "suggest_topic": "string | null",
  "invite_target": "string | null"
}
```

### Decision Values

| Decision | Description |
|---|---|
| `continue` | Keep talking on current topic |
| `suggest_topic` | Propose a new topic (populate `suggest_topic` field) |
| `invite_someone` | Bring another person into the conversation (populate `invite_target`) |
| `leave_graceful` | End the conversation politely |
| `end_abrupt` | Energy depleted or frustrated — shorter exit |

---

## Skill: `reflect_and_update`

**Model:** Haiku
**Trigger:** End of tick (Phase 4 of decision loop)
**Purpose:** Process what happened this tick and update the agent's internal state. This is how the agent learns and adapts over the course of the event.

### Input Schema

```json
{
  "agent_id": "string",
  "personality_type": "string",
  "current_satisfaction": "number",
  "current_energy": "number",
  "current_mood": "string",
  "action_taken": "string",
  "action_result": "string",
  "conversation_summary": {
    "partner_names": ["string"],
    "topic": "string",
    "messages_exchanged": "number",
    "satisfaction_with_exchange": "number",
    "was_group": "boolean"
  } | null,
  "goals": ["string"],
  "goals_progress": {
    "<goal>": "number"
  },
  "people_met_this_tick": [
    {
      "agent_id": "string",
      "name": "string",
      "interests": ["string"],
      "impression": "string"
    }
  ],
  "all_people_met": {
    "<agent_id>": {
      "name": "string",
      "interests": ["string"],
      "rapport": "number"
    }
  },
  "departures_witnessed": ["string"],
  "spotlight_happened": "boolean",
  "tick_number": "number",
  "total_event_ticks": "number",
  "consecutive_idle_ticks": "number",
  "ticks_at_low_satisfaction": "number"
}
```

### Output Schema

```json
{
  "satisfaction_delta": "number",
  "new_mood": "string",
  "energy_delta": "number",
  "goal_progress": {
    "<goal>": "number"
  },
  "internal_thought": "string",
  "people_to_introduce": [
    {
      "person_a_id": "string",
      "person_b_id": "string",
      "reason": "string"
    }
  ],
  "topic_relevance": {
    "<topic>": "number"
  },
  "interaction_quality": "number",
  "goal_alignment": "number",
  "new_rapport_scores": {
    "<agent_id>": "number"
  },
  "should_exit": "boolean",
  "exit_reason": "string | null"
}
```

### Reflection Rules

- `satisfaction_delta` is bounded to [-0.15, +0.15] per tick to prevent wild swings
- `energy_delta` is typically negative (decay) unless the agent idled (recovery) or had a highly energizing interaction
- Base energy decay per tick: -0.02 (extroverts in groups: -0.01, introverts in groups: -0.04)
- `internal_thought` is a 1-2 sentence stream-of-consciousness the agent "thinks" — useful for debugging and narrative
- `people_to_introduce` is populated when the agent notices two people they've met who share interests but haven't met each other
- `should_exit` is set to true only when exit threshold conditions are met (see AGENT.md exit behavior)
