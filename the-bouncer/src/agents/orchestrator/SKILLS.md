# Orchestrator Skills

## Single Skill: `observe_and_analyze`

The Orchestrator has one skill. It runs every tick. It reads the entire Event Bus and produces a comprehensive analysis that feeds the Bouncer Advisor and Dashboard.

---

### `observe_and_analyze`

**Model:** Claude Sonnet
**Trigger:** Every tick (after all agents have acted)
**Input:** All events from the Event Bus since last analysis, current room roster, current vibe state, historical trends
**Prompt:** `prompts/analyze.md`

#### What It Does

1. Reads all new events from the bus since the last tick
2. Builds a picture of the room -- who is here, who is talking to whom, who is idle, who just arrived, who just left
3. Assesses satisfaction trends across the room
4. Evaluates the social network -- are people well-connected or fragmented? Are extroverts bridging clusters?
5. Identifies diversity gaps in the current room composition
6. Produces bouncer context with specific guidance on what the next admission should prioritize
7. Writes an event narrative -- the human-readable story of what is happening

#### Output

```json
{
  "room_assessment": "ML-heavy but extroverts are bridging clusters effectively. Eve connected Carol and Dave this tick.",
  "satisfaction_trend": "rising",
  "social_health": "well-connected, 3 extroverts acting as bridges between ML and product clusters",
  "concerns": [
    "3 introverts idle 5+ ticks",
    "No one from product/design yet",
    "Topic has been stale for 8 ticks"
  ],
  "bouncer_context": {
    "room_needs": "product/design perspective, more extroverts",
    "diversity_gap": "business/strategy roles underrepresented, no one from fintech or healthcare",
    "admission_bias": "favor gregarious personalities to activate idle introverts"
  },
  "event_narrative": "Eve's introduction of Carol to Dave was the highlight of this tick. Dave's satisfaction jumped from 0.28 to 0.42 -- the extrovert bridging dynamic is working. The ML cluster is well-served but the room needs fresh perspectives from outside ML to prevent echo chamber formation."
}
```

#### Output Field Details

| Field | Type | Description |
|-------|------|-------------|
| `room_assessment` | `str` | One-line summary of room state and dynamics |
| `satisfaction_trend` | `str` | `"rising"`, `"stable"`, or `"declining"` |
| `social_health` | `str` | Assessment of conversation graph connectivity and bridging |
| `concerns` | `list[str]` | Issues the bouncer should be aware of for admission decisions |
| `bouncer_context.room_needs` | `str` | What roles/backgrounds/personality types the room is missing |
| `bouncer_context.diversity_gap` | `str` | Which diversity dimensions are underrepresented |
| `bouncer_context.admission_bias` | `str` | Suggested emphasis for the next admission decision |
| `event_narrative` | `str` | Human-readable story of this tick and the event arc |

#### Key Constraints

- The output is **analysis only** -- it never contains instructions for agents
- The `bouncer_context` feeds the Bouncer Advisor's scoring, not any agent
- The `event_narrative` is displayed on the Dashboard for the human operator
- The Orchestrator does not act on its own concerns -- it reports them so the bouncer can act via admission decisions
