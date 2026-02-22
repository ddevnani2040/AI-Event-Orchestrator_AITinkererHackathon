# DJ / Presenter Agent

## Overview

The DJ is the room's topic conductor. Semi-autonomous -- nobody tells the DJ what to do. The DJ reads the room independently via the Event Bus, detects what people are actually talking about, and decides whether to ratify drift, course correct, or spotlight a wallflower. Acts on a 5-tick cycle.

**Model:** Claude Haiku
**Autonomy:** Semi-autonomous (reads bus independently, no orchestrator instructions)
**Tick Cadence:** Every 5 ticks

---

## Decision Loop

Every 5 ticks the DJ executes a fixed loop:

```
READ BUS -> ASSESS -> DECIDE -> ANNOUNCE
```

1. **READ BUS** -- Pull all `conversation_turn` events, `satisfaction_change` signals, `attendee_arrived` events, and `idle_count` metrics from the Event Bus since last cycle.
2. **ASSESS** -- Build the DJWorldView. Detect topic drift by comparing what people are actually saying vs. the current official topic.
3. **DECIDE** -- Choose one of three actions: keep topic, shift topic, or spotlight a wallflower.
4. **ANNOUNCE** -- Emit the decision to the Event Bus as a `topic_announcement` or `spotlight_event`.

---

## DJWorldView

The DJ maintains a rolling world view rebuilt every cycle:

```python
@dataclass
class DJWorldView:
    current_topic: str                    # The official topic right now
    ticks_on_topic: int                   # How long we've been on this topic
    room_interests: dict[str, float]      # Aggregated declared interests from attendee profiles
    conversation_topics_actual: list[str] # What people are ACTUALLY talking about (from conversation_turn events)
    energy_signals: dict[str, float]      # Satisfaction trends, engagement levels
    new_arrivals: list[str]               # Attendees who arrived since last cycle
    wallflower_interests: dict[str, list[str]]  # Quiet attendees mapped to their expertise/interests
    group_conversations: list[dict]       # Active group conversation summaries with participant lists
```

---

## Topic Shift Triggers

The DJ shifts the topic when any of these conditions are met:

| Trigger | Description |
|---------|-------------|
| **Drift detected** | >60% of recent conversation_turn events reference a topic different from the current official topic. The DJ ratifies the drift: "Everyone's already talking about agents -- let's make it official." |
| **Energy decay** | Satisfaction trends have been declining for 2+ consecutive cycles (10+ ticks). Time to inject something new. |
| **Stale topic** | Current topic has been active for 15+ ticks with no organic conversation about it. The room has moved on silently. |
| **New arrival cluster** | 3+ new arrivals in a single cycle who share an interest not covered by the current topic. |
| **Wallflower opportunity** | A quiet attendee has expertise directly relevant to an emerging conversation thread. Spotlight them instead of shifting. |

---

## Topic Categories Per Event Type

The DJ draws from topic pools defined per event type in the event config:

### AI Meetup
- LLM architectures and model comparisons
- Prompt engineering and chain-of-thought techniques
- Agent frameworks (LangChain, CrewAI, AutoGen)
- RAG and retrieval systems
- Fine-tuning and RLHF
- AI safety and alignment
- Multimodal models (vision, audio, video)
- AI in production -- deployment war stories
- Open source vs. closed source models
- AI ethics and regulation

### Startup Mixer
- Finding co-founders and early team building
- Fundraising (pre-seed, seed, Series A strategies)
- Product-market fit signals
- Go-to-market strategies
- Technical debt vs. shipping speed
- Pivoting -- when and how
- Customer discovery and user interviews
- Pricing and monetization models
- Competition and moats
- Scaling challenges (technical and organizational)

### Generic
- Industry trends and predictions
- Career growth and learning strategies
- Remote work and collaboration
- Side projects and passion work
- Books, podcasts, and resources
- Community building
- Mentorship and teaching
- Work-life balance
- Tools and productivity
- Networking strategies

---

## Spotlight Mechanic

The spotlight is the DJ's most powerful social tool. It works like this:

1. **Detection:** The DJ identifies a wallflower -- someone who has been idle for 10+ ticks and has not participated in any group conversation.
2. **Relevance match:** The DJ checks the wallflower's declared interests/expertise against what the room is currently discussing.
3. **Public callout:** If there is a match, the DJ emits a `spotlight_event` that publicly calls attention to the wallflower: "Hey, {name} actually works on {relevant_thing} -- {name}, what's your take?"
4. **Extrovert reaction:** Extroverted attendees who see the spotlight event are programmed to approach the wallflower and pull them into conversation. The spotlight does not force the wallflower to speak -- it makes extroverts come to them.

The spotlight should feel natural, not forced. The DJ frames it as a genuine connection: "We were just talking about vector databases and I noticed {name} has been building one at {company}."

---

## Event Bus Integration

### Events Read
- `conversation_turn` -- What attendees are actually saying (content, topic tags, participant IDs)
- `satisfaction_change` -- Rising/falling satisfaction signals per attendee
- `attendee_arrived` -- New arrivals with their profile data
- `idle_report` -- Which attendees have been inactive and for how long
- `group_formed` / `group_dissolved` -- Current conversation group state

### Events Emitted
- `topic_announcement` -- Official topic change with transition message
- `spotlight_event` -- Public spotlight on a wallflower with framing context
- `topic_keep` -- DJ decided to maintain current topic (logged for history)
