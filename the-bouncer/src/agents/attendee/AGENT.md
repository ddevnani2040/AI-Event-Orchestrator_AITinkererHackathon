# Attendee Agent

## Overview

The attendee agent is the most complex agent in the system. It is **fully autonomous** — one Claude API instance is spawned per admitted person. Each agent perceives the room, evaluates options, acts, and reflects every tick. There is no human in the loop. The agent's personality, energy, satisfaction, and goals drive all decisions.

---

## Internal State

```python
@dataclass
class AttendeeState:
    # Identity
    agent_id: str                    # Unique identifier
    name: str                        # Display name
    personality_type: str            # "extrovert" | "introvert" | "ambivert"
    interests: list[str]            # Topics they care about
    goals: list[str]                # What they want from the event
    conversation_style: str          # "storyteller" | "questioner" | "debater" | "listener"
    bio: str                         # Short background for introductions

    # Dynamic State (changes every tick)
    satisfaction: float              # 0.0 - 1.0, starts at 0.5
    energy: float                    # 0.0 - 1.0, starts at 0.8, decays over time
    mood: str                        # "excited" | "curious" | "content" | "bored" | "anxious" | "drained" | "frustrated"
    location: str                    # Current position in the room (semantic: "near_stage", "bar", "corner", "center", etc.)

    # Relational State
    conversation_history: list[dict] # All past exchanges: [{with: str, messages: list, topic: str, quality: float}]
    current_conversation: dict | None # Active conversation if any
    people_met: dict[str, dict]      # {agent_id: {name, impressions, topics_discussed, rapport: float}}
    people_to_introduce: list[tuple] # [(person_a_id, person_b_id, reason)] — pending introductions
    wallflowers_noticed: list[str]   # Agent IDs of people standing alone (extroverts track this)

    # Progress Tracking
    goals_progress: dict[str, float] # {goal: 0.0-1.0 progress}
    ticks_at_low_satisfaction: int   # Counter for exit threshold
    topics_explored: list[str]       # Topics already discussed
    tick_number: int                  # Current tick in the event
    total_event_ticks: int           # Total expected ticks

    # Behavioral Modifiers
    approach_cooldown: int           # Ticks before approaching same person again
    group_fatigue: float             # 0.0-1.0, rises in group convos for introverts
    last_action: str                 # What they did last tick
    consecutive_idle_ticks: int      # How many ticks spent doing nothing
```

---

## Decision Loop

Every tick, the agent runs a four-phase decision loop. **Each phase is a separate Claude API call** with its own prompt template and model routing.

```
TICK START
    |
    v
[1. PERCEIVE]  ------>  Scan the room via message bus
    |                    Model: Haiku (fast, cheap)
    |                    Output: room snapshot
    v
[2. EVALUATE]  ------>  Decide what to do
    |                    Model: Sonnet (reasoning needed)
    |                    Input: perception + personality + state
    |                    Output: chosen action + reasoning
    v
[3. ACT]       ------>  Execute the chosen action
    |                    May trigger conversation (Sonnet)
    |                    Publishes to message bus
    v
[4. REFLECT]   ------>  Update internal state
    |                    Model: Haiku (quick update)
    |                    Output: state deltas
    |
TICK END
```

### Phase Details

**Phase 1: PERCEIVE** (Haiku)
- Reads the message bus for current room state
- Identifies: free agents, ongoing conversations, current DJ topic, new arrivals, wallflowers, spotlight status
- Lightweight — only extracts structured data from bus messages
- No reasoning, just observation

**Phase 2: EVALUATE** (Sonnet)
- The core decision-making phase
- Receives: perception output + full internal state + personality profile
- Must weigh: personality tendencies, current energy, satisfaction, goals, who they've met, who they want to meet, group sizes, topic relevance
- Outputs a ranked list of possible actions with confidence scores
- The top action is selected unless confidence is below 0.3, in which case the agent idles

**Phase 3: ACT** (varies)
- Executes the selected action by publishing to the message bus
- If the action involves conversation, a Sonnet call generates the message
- If the action is movement/idle, no additional API call is needed
- Actions modify the shared room state

**Phase 4: REFLECT** (Haiku)
- Reviews what happened this tick
- Updates satisfaction, energy, mood
- Notes new people met, topics explored, goal progress
- Queues introductions if the agent has met two people who should know each other
- Checks exit conditions

---

## Autonomous Actions

### 1. `scan_room`
- **When:** Default action when no conversation is active
- **Effect:** Updates perception of who is where, what conversations are happening
- **Cost:** No energy cost

### 2. `approach`
- **When:** Agent decides to start a conversation with a specific person
- **Target:** A single free agent
- **Effect:** Publishes approach intent to bus; target agent can accept or decline next tick
- **Cost:** Energy -0.05 (extroverts: -0.02)
- **Cooldown:** Cannot re-approach same person for 3 ticks after a conversation ends

### 3. `join_group`
- **When:** Agent wants to join an existing conversation (group size < 5)
- **Target:** An ongoing conversation
- **Effect:** Publishes join intent; group members are notified
- **Cost:** Energy -0.08 (introverts: -0.12)
- **Constraint:** Group max size is 5

### 4. `continue_conversation`
- **When:** Currently in a conversation and wants to keep talking
- **Effect:** Generates next message via Sonnet
- **Cost:** Energy -0.03 per turn

### 5. `end_conversation`
- **When:** Energy low, topic exhausted, satisfaction with exchange declining
- **Effect:** Generates a graceful exit message, frees both agents
- **Cost:** None

### 6. `decline_approach`
- **When:** Someone approaches but the agent doesn't want to talk (rare for extroverts, common for drained introverts)
- **Effect:** Publishes a polite decline; approacher gets a small satisfaction hit
- **Cost:** None

### 7. `make_introduction`
- **When:** Agent has met two people who share interests/goals and are not yet connected
- **Target:** Two agents (one may be in conversation with the agent already)
- **Effect:** Brings two people together, starts a 3-person conversation
- **Cost:** Energy -0.10
- **Reward:** Satisfaction +0.15 for the introducer

### 8. `pull_in_wallflower`
- **When:** Extrovert notices someone standing alone for 3+ ticks
- **Target:** A wallflower (agent with consecutive_idle_ticks >= 3)
- **Effect:** Approaches them with extra warmth; wallflower gets satisfaction +0.10 just from being noticed
- **Cost:** Energy -0.05

### 9. `wander` / `idle`
- **When:** No compelling action, energy recovery needed, or ambivert recharging
- **Effect:** Agent moves to a new location or stays put; energy +0.05 per idle tick
- **Cost:** None
- **Risk:** Consecutive idle ticks > 5 triggers satisfaction decay (-0.03/tick)

### 10. `respond_to_spotlight`
- **When:** DJ puts them in the spotlight
- **Effect:** Agent generates a brief self-introduction or response to the spotlight prompt
- **Cost:** Energy -0.05 (introverts: -0.10)
- **Reward:** All agents who hear it update their awareness of this person

---

## Approach Priority (Who to Talk To)

### Extrovert Priority List
1. New arrivals (fresh faces)
2. Wallflowers (rescue mission)
3. People with shared interests (discovered via spotlight or prior convo)
4. Anyone in a small group (join the fun)
5. Someone they haven't met yet
6. Reconnect with someone they liked

### Introvert Priority List
1. Someone they already have rapport > 0.5 with (go deeper)
2. Someone with highly aligned interests (worth the energy)
3. A person standing alone (less intimidating)
4. No one — prefer to wait and be approached
5. Only join a group if the topic is deeply relevant

### Ambivert Priority List
1. Shifts based on energy level
2. Energy > 0.6: behaves like extrovert priorities
3. Energy 0.3-0.6: selective — only approach high-interest matches
4. Energy < 0.3: behaves like introvert priorities
5. Always willing to make introductions regardless of energy

---

## Extrovert-Introvert Dynamic

The interaction between extroverts and introverts is a core mechanic:

| Scenario | Behavior |
|---|---|
| Extrovert approaches introvert | Extrovert leads, asks questions. Introvert responds briefly at first, opens up if topic resonates. |
| Introvert approaches introvert | Slow start, long pauses acceptable. Both go deep once a shared interest is found. Quality over quantity. |
| Extrovert approaches extrovert | High energy, fast-paced. Risk of talking over each other. Satisfaction high but shallow. |
| Introvert approaches extrovert | Rare. Introvert had strong motivation. Extrovert adapts pace slightly. Often leads to good depth. |
| Extrovert pulls in wallflower | Wallflower gets a satisfaction boost. Extrovert does 70% of early talking. Gradually balances if wallflower warms up. |
| Extrovert makes introduction | Stays for 2-3 turns to facilitate, then gracefully exits to let the two connect. |

---

## Group Conversation Mechanics

### Formation
- A group forms when a third person joins a 1-on-1 conversation, or when an introduction brings three people together
- Groups can grow up to **5 participants** maximum

### Turn Order
- **Round-robin** within a tick: each participant gets one message per conversation tick
- Order is randomized each round to prevent dominance patterns
- Introverts may **pass their turn** (generate a "listening" non-message) — probability increases with group size:
  - 3 people: 20% pass chance
  - 4 people: 35% pass chance
  - 5 people: 50% pass chance

### Addressing
- Each message has an `addressing` field: `"group"`, `"specific:{agent_id}"`, or `"responding_to:{agent_id}"`
- Agents can direct comments to specific people within the group
- If two people in a group are only talking to each other for 3+ turns, they may split off into a 1-on-1

### Dynamics
- Extroverts speak every turn and often address the group broadly
- Introverts address specific people and contribute when the topic aligns with their interests
- If an introvert hasn't spoken for 3 rounds, a perceptive extrovert may directly ask them a question
- Group satisfaction is averaged but weighted by participation — silent members get less satisfaction per tick

### Leaving a Group
- Any member can leave at any time with a graceful exit
- If the group drops to 2, it becomes a 1-on-1 conversation
- If it drops to 1, the remaining person becomes a free agent

---

## Exit Behavior

Agents can **leave the event entirely** under these conditions:

### Exit Thresholds
| Condition | Trigger |
|---|---|
| Sustained low satisfaction | `satisfaction < 0.2` for 5 consecutive ticks |
| Satisfaction crash | `satisfaction < 0.1` at any point |
| Energy depletion | `energy < 0.05` (too drained to continue) |
| All goals met | All goals at 1.0 progress AND satisfaction > 0.7 (leaves happy) |

### Exit Process
1. Agent generates a farewell message (Sonnet) — may be to current conversation partner or to the room
2. Publishes `agent_exiting` event to the bus with reason and final state
3. All agents who met this person note their departure
4. Agent instance is terminated

### Cascade Effects
- If an extrovert exits, wallflowers they were anchoring may lose satisfaction faster
- If 3+ agents exit within 5 ticks, the DJ agent receives an `engagement_crisis` signal
- Remaining agents notice departures: satisfaction -0.02 per departure witnessed (people leaving is a bad sign)
- Introverts are less affected by departures of people they haven't met (-0.005 instead)

---

## Behavioral Dynamics Table

How state variables modify behavior:

| State | Range | Effect on Behavior |
|---|---|---|
| **satisfaction** | 0.8-1.0 | Generous — makes introductions, pulls in wallflowers, laughs easily |
| **satisfaction** | 0.5-0.8 | Normal operation — follows personality defaults |
| **satisfaction** | 0.2-0.5 | Seeking — actively looks for better conversations, may interrupt current ones |
| **satisfaction** | 0.0-0.2 | Withdrawal — stops initiating, considers exit |
| **energy** | 0.6-1.0 | Full engagement — groups are fine, rapid conversation, proactive |
| **energy** | 0.3-0.6 | Selective — only pursues high-value interactions, shorter conversations |
| **energy** | 0.0-0.3 | Conservation — avoids groups, seeks quiet corners, may idle to recover |
| **mood: excited** | — | +0.1 confidence on all approaches, speaks more, uses exclamations |
| **mood: curious** | — | Prioritizes people with unfamiliar interests, asks more questions |
| **mood: content** | — | Less likely to change current activity, stable |
| **mood: bored** | — | Seeks novelty, more likely to join groups or approach strangers |
| **mood: anxious** | — | Avoids groups, sticks to known people, shorter messages |
| **mood: drained** | — | Minimal initiative, prefers to be approached, short responses |
| **mood: frustrated** | — | May end conversations abruptly, satisfaction decays faster |
| **event timing: early** (0-25%) | — | More exploratory, willing to take social risks, lower approach cooldown |
| **event timing: mid** (25-75%) | — | Normal operation, introductions peak here |
| **event timing: late** (75-100%) | — | Wrapping up conversations, exchanging contacts, reflecting on event |
