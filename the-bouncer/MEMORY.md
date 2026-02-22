# Memory — The Bouncer System

## Purpose
Persistent decisions, patterns, and learnings across sessions.

---

## Architecture Decisions

### Decision 1: Tick-Based Simulation with Play/Pause
**Why:** Event runs continuously when you hit Play. Already has an initial group of people inside. Ticks advance automatically. You hit Pause to stop and inspect. Each tick = ~5 min simulated event time.

### Decision 2: Fully Autonomous Agents — No Nudges
**Why (v1):** Orchestrator controlled agents (puppets). **Rejected.**
**Why (v2):** Orchestrator sent nudges (suggestions). **Rejected — event organizers don't have that level of detail.**
**Why (final):** Agents are fully autonomous. Social dynamics emerge from personality. Extroverts naturally pull in introverts, make introductions, bridge clusters. No system-level intervention. The Orchestrator is a pure observer — it feeds analysis to the bouncer and dashboard but never touches agents.

### Decision 3: Event Bus for All Communication
**Why:** With autonomous agents, you need observability without control. Every agent action emits a typed event. Monitor, Orchestrator, DJ, and Dashboard subscribe. No agent reads another agent's internal state directly.

### Decision 4: Monitor Agent with Vibe Detection
**Why:** Monitor computes metrics AND detects vibe shifts. Vibe shifts adjust the satisfaction formula weights dynamically. This makes the scoring system responsive to what's actually happening.

### Decision 5: Agents Can Leave the Event
**Why:** Real events — people leave if they're not having a good time. If satisfaction stays below threshold for too long, the agent exits. This creates real stakes for the bouncer's decisions and the event dynamics.

### Decision 6: Satisfaction Includes Crowd Size
**Why:** Individual conversation quality isn't enough. Being at a great event with only 3 people doesn't feel like an event. Satisfaction is individual interaction quality PLUS a crowd energy factor. Small room = vibes drop even if conversations are good.

### Decision 7: Group Conversations (3+ Agents)
**Why:** When two agents approach the same person, it becomes a group. Agents can join ongoing conversations. Max size ~5 before splitting. This is how real events work.

### Decision 8: Live Camera Capture of Bouncer's Reaction
**Why (v1):** User provides a photo. **Revised** — actually, a camera captures the bouncer's face AS they look at the profile. This is their gut reaction to seeing the person's details. OpenCV captures a single frame after a 2-3 second delay, Claude Vision analyzes the expression. Mock mode skips the camera.

### Decision 9: Event-Contextual Influence Rank
**Why:** Same person has different influence at different events. ML researcher = high influence at AI meetup, low at startup mixer. Defined in event config, not on the person.

### Decision 10: Adaptive Satisfaction Weights
**Why:** Formula weights shift based on event vibe. Energy dip → topic matters more. Peak engagement → goal alignment matters more. This makes the scoring responsive to real-time dynamics.

### Decision 11: Orchestrator Influences Admission, Not Interaction
**Why:** The Orchestrator's analysis feeds the bouncer's scoring. "Room needs diversity, next person adds fintech." This is how real event organizers work — curate the guest list, don't micromanage the party.

### Decision 12: Configurable Starting Room + Minimum Size
**Why:** Event can start from 0 people or pre-seeded (configurable). Scoring doesn't activate until `min_meaningful_size` is reached (default: 5). At 3 people, metrics are meaningless — show "N/A" until threshold crossed. Prevents bogus early metrics.

### Decision 13: Bouncer Sees Perceived Addition to Room
**Why:** The bouncer dashboard doesn't just show the person's details — it shows what they'd ADD to the room. "Fills ML senior gap. Alice needs a peer who does production ML." This comes from the Orchestrator's analysis of current room composition + this person's profile. Makes the bouncer's decision more informed.

### Decision 14: Camera Captures Bouncer Looking at Profile
**Why:** The camera takes a photo of the bouncer's face AS they're reading the person's details. Not a pre-provided photo — it's their live, unfiltered gut reaction. Claude Vision analyzes the expression for a vibe score. This creates a human-in-the-loop signal that can't be gamed.

---

## Scoring Formulas

### Individual Satisfaction (Revised — includes crowd factor)
```
S_i(t) = 0.7 * S_i(t-1) + 0.3 * R_i(t)

R_i(t) = w_topic(t) * TopicRelevance
       + w_interaction(t) * InteractionQuality
       + w_goal(t) * GoalAlignment
       + w_crowd(t) * CrowdEnergy

CrowdEnergy = min(1.0, room_size / ideal_room_size)
```

When the room is smaller than the ideal size (from event config), CrowdEnergy < 1.0 and drags down everyone's satisfaction. At 3 people in a room designed for 20, CrowdEnergy = 0.15. Even great conversations can't fully compensate.

### Weight Profiles (base — before vibe adjustments)
| Weight | AI Meetup | Startup Mixer | Generic |
|--------|-----------|---------------|---------|
| w_topic | 0.25 | 0.15 | 0.20 |
| w_interaction | 0.35 | 0.40 | 0.35 |
| w_goal | 0.25 | 0.30 | 0.30 |
| w_crowd | 0.15 | 0.15 | 0.15 |

### Overall Event Satisfaction
```
S_overall = SUM(influence_rank_i * S_i) / SUM(influence_rank_i)
```
influence_rank is event-contextual (see AGENTS.md).

### Admission Score
```
A_j = 0.35*FitScore + 0.20*DiversityBonus + 0.20*InfluenceValue + 0.25*BouncerVibeScore
```

### Agent Exit Threshold
```
IF S_i(t) < 0.2 for 5 consecutive ticks → agent leaves the event
IF S_i(t) < 0.1 at any point → agent leaves immediately
```
When an agent leaves, it emits an `agent_exited` event. Other agents perceive the departure. If a popular person leaves, it can cascade — satisfaction drops for their conversation partners.

---

## Context-Switching Patterns (Agent-Driven)

### Signal: New High-Influence Person Enters
Agents naturally perceive the new arrival. Goal-aligned agents approach. Extroverts gravitate to new faces. No system intervention needed.

### Signal: Satisfaction Dropping
Low-satisfaction agents become less active. They may leave if it persists. Monitor detects the trend. DJ reads energy drop and considers topic shift. Orchestrator flags it to the bouncer: "Morale is dropping, consider admitting high-energy people."

### Signal: Room Getting Small
As agents leave, CrowdEnergy drops → everyone's satisfaction dips → more agents leave. Death spiral risk. Bouncer needs to admit people faster. Monitor raises alarm.

### Signal: Room Becoming Homogeneous
Agents gravitate to similar people (realistic). Monitor detects clustering. Orchestrator tells bouncer: "Room needs diversity." DJ picks cross-domain topic.

### Signal: Wallflowers
Extroverts naturally approach idle people. DJ may spotlight a wallflower. If no extroverts are in the room, wallflowers may leave (realistic consequence of bad admission decisions).

---

## Session Log

### Session 1 (2026-02-21)
- Initial architecture: orchestrator-controlled → rejected
- Revision 1: nudge-based orchestrator → rejected ("event organizers don't nudge at that level")
- Revision 2: fully autonomous agents, extrovert-driven social dynamics
- Added: event bus, monitor, vibe detection, adaptive weights
- Added: event-contextual influence rank, photo-based bouncer
- Added: play/pause model with pre-seeded room
- Added: agents can leave, satisfaction includes crowd size factor
- Added: group conversations (3+ agents)
- Key insight: orchestrator influences WHO GETS IN, not what happens inside
- Revision 3: camera captures bouncer's live reaction (not pre-provided photo)
- Added: configurable starting room (0 to N seed attendees)
- Added: min_meaningful_size threshold — scoring disabled until enough people
- Added: bouncer dashboard shows perceived addition to room
- Added: CrowdEnergy in satisfaction formula — small room drags everyone down
- Added: agent exit behavior — satisfaction too low → they leave → death spiral risk
