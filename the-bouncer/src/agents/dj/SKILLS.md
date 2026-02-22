# DJ Agent Skills

---

## `read_room_signals`

**Model:** None (pure computation)
**Cadence:** Every 5 ticks
**Input:** Raw Event Bus events since last cycle
**Output:** `DJWorldView` dataclass

Reads the Event Bus and aggregates raw events into the DJ's world view. No LLM call -- this is deterministic data processing.

### Process
1. Pull all `conversation_turn` events since last cycle. Extract topic tags and content summaries.
2. Pull `satisfaction_change` events. Compute per-attendee and aggregate satisfaction trend (rising/falling/stable).
3. Pull `attendee_arrived` events. Collect new arrival profiles and interests.
4. Pull `idle_report` data. Identify attendees idle for 10+ ticks. Cross-reference with their declared interests to build the `wallflower_interests` map.
5. Pull `group_formed` / `group_dissolved` events. Build snapshot of active group conversations.
6. Increment `ticks_on_topic` by 5 (one cycle).
7. Compare `conversation_topics_actual` against `current_topic` to compute drift percentage.

### Output Schema
```python
DJWorldView(
    current_topic="RAG and retrieval systems",
    ticks_on_topic=10,
    room_interests={"agents": 0.7, "RAG": 0.5, "fine-tuning": 0.3},
    conversation_topics_actual=["agent frameworks", "CrewAI", "tool use"],
    energy_signals={"overall": 0.6, "trend": "declining"},
    new_arrivals=["alice", "bob"],
    wallflower_interests={"charlie": ["vector databases", "embeddings"]},
    group_conversations=[
        {"participants": ["dave", "eve"], "topic": "agent frameworks"},
        {"participants": ["frank", "grace"], "topic": "RAG pipelines"}
    ]
)
```

---

## `decide_topic_action`

**Model:** Claude Haiku
**Cadence:** Every 5 ticks (after `read_room_signals`)
**Input:** `DJWorldView`, event type, topic categories
**Output:** `TopicDecision`

The core decision skill. Given the current state of the room, the DJ chooses one of three actions.

### Actions

| Action | When | Effect |
|--------|------|--------|
| **keep** | Room energy is good, conversation matches topic, no wallflower opportunity | No announcement. Log `topic_keep` event. |
| **shift** | Drift detected, energy decaying, or stale topic | Emit `topic_announcement` with transition. |
| **spotlight** | Wallflower has expertise relevant to active conversation | Emit `spotlight_event`. May or may not also shift topic. |

### Output Schema
```python
@dataclass
class TopicDecision:
    action: str                      # "keep" | "shift" | "spotlight"
    new_topic: str | None            # Only set if action is "shift"
    reason: str                      # Why this decision was made (logged, not public)
    transition_announcement: str | None  # Public message for topic shifts
    spotlight: SpotlightTarget | None    # Only set if action is "spotlight"

@dataclass
class SpotlightTarget:
    attendee_id: str
    expertise: str
    framing: str                     # How to introduce them naturally
```

### Prompt Template
Uses `prompts/decide_topic.md`

---

## `generate_transition`

**Model:** Claude Haiku
**Cadence:** On topic change (triggered by `decide_topic_action` returning "shift")
**Input:** Previous topic, new topic, reason for change, recent conversation context
**Output:** Natural transition announcement string

Generates a smooth, natural-sounding transition announcement that connects the old topic to the new one. The transition should feel like a conversation, not a command.

### Examples
- Ratifying drift: "I'm hearing a lot of great conversation about agent frameworks -- let's lean into that. What agent tools is everyone using?"
- Course correcting: "Love the tangent on hiring, but let's swing back to the technical side. Anyone building something cool with RAG right now?"
- Energy injection: "We've been deep on fine-tuning for a while -- let's mix it up. Who here has a hot take on open source vs. closed source models?"

### Prompt Template
Uses `prompts/transition.md`

---

## `spotlight_attendee`

**Model:** Claude Haiku
**Cadence:** When a wallflower has expertise relevant to an active conversation thread
**Input:** Wallflower profile, relevant conversation context, current topic
**Output:** `SpotlightEvent`

Generates a public spotlight event that naturally introduces a quiet attendee to the room. The goal is to make extroverts approach them, not to put the wallflower on the spot.

### Output Schema
```python
@dataclass
class SpotlightEvent:
    attendee_id: str
    announcement: str          # Public message read by all attendees
    relevant_conversation: str # Which conversation thread triggered this
    suggested_connection: str  # Who should approach them (usually nearby extroverts)
```

### Design Principles
- Frame as discovery, not assignment: "I just realized {name} actually builds these systems" not "Hey {name}, tell us about your work"
- Connect to existing conversation: always reference what people are already discussing
- Give the wallflower an easy entry point: reference something specific they could share
- Never spotlight the same person twice in one event

### Prompt Template
Uses `prompts/spotlight.md`
