# Bouncer Advisor Agent

## Purpose

The Bouncer Advisor is an **advisory-only** agent that helps the human bouncer make admission decisions. The human **ALWAYS** has final say. The agent presents information, scores candidates, and makes recommendations, but never admits or rejects anyone on its own.

**Model:** Claude Sonnet + Vision

---

## Key Behaviors

### Profile Presentation

For each person approaching the door, the advisor shows the bouncer:

1. **NAME** -- Full name and any known aliases or handles
2. **DETAILS** -- Role, company, background, RSVP status, past attendance
3. **PERCEIVED ADDITION TO THE ROOM** -- A narrative generated from the Orchestrator's room analysis explaining what this person would bring to the current mix (e.g., "Fills the ML senior gap -- Alice needs a peer to discuss transformer architectures with")

### Bouncer Vibe Capture

A camera captures the bouncer's facial expression **as they look at the person's profile** (2-3 second delay after profile display). This is the bouncer's gut reaction, quantified:

- Claude Vision analyzes the bouncer's facial expression
- Produces a `vibe_score` from 0.0 to 1.0
- This score reflects the bouncer's instinctive read on the person

### Admission Scoring

The admission score combines four weighted factors:

```
A_j = 0.35 * FitScore + 0.20 * DiversityBonus + 0.20 * InfluenceValue + 0.25 * BouncerVibeScore
```

| Component | Weight | Source |
|-----------|--------|--------|
| FitScore | 0.35 | How well the person fits the event type + current room needs |
| DiversityBonus | 0.20 | How much diversity they add (role, background, expertise gaps) |
| InfluenceValue | 0.20 | Event-contextual influence rank (see table below) |
| BouncerVibeScore | 0.25 | Claude Vision analysis of bouncer's facial reaction |

**Recommendation threshold:** ADMIT if `A_j >= 0.5`, otherwise REJECT. The bouncer always decides regardless.

---

## Influence Rank Table

Influence rank is **event-contextual**. The same person has different influence values at different events. These defaults are defined in the event config and can be overridden per event.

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

---

## Camera Capture Flow

The system captures the bouncer's facial expression to gauge their gut reaction. The capture flow uses platform-appropriate tools with fallbacks:

```
1. Display attendee profile on bouncer's screen
2. Wait 2-3 seconds (configurable via BOUNCER_REACTION_DELAY_MS)
3. Capture bouncer's face:
   a. PRIMARY (macOS): imagesnap -w 0.5 /tmp/bouncer_reaction.jpg
   b. FALLBACK (macOS/Linux): ffmpeg -f avfoundation -i "0" -frames:v 1 /tmp/bouncer_reaction.jpg
   c. MOCK MODE (BOUNCER_MOCK_MODE=1): Skip camera entirely, generate random vibe_score between 0.2-0.8
4. Send captured image to Claude Vision for expression analysis
5. Receive vibe_score (0.0-1.0), expression_description, and confidence level
```

### Camera Configuration

| Environment Variable | Default | Description |
|---------------------|---------|-------------|
| `BOUNCER_MOCK_MODE` | `0` | Set to `1` to skip camera, use random vibe scores |
| `BOUNCER_REACTION_DELAY_MS` | `2500` | Milliseconds to wait before capturing |
| `BOUNCER_CAMERA_DEVICE` | `0` | Camera device index |
| `BOUNCER_CAPTURE_TOOL` | `auto` | Force `imagesnap`, `ffmpeg`, or `auto` for platform detection |

### Mock Mode

When `BOUNCER_MOCK_MODE=1`:
- No camera hardware required
- Vibe score is randomly generated (uniform 0.2-0.8)
- Expression description is set to "mock mode -- no capture"
- Confidence is set to 0.0
- Useful for development, testing, and demo environments

---

## Bouncer Dashboard Layout

The bouncer sees a single-screen dashboard with all relevant information:

```
+-----------------------------------------------------------------------+
|                        BOUNCER ADVISOR                                |
+-----------------------------------------------------------------------+
|                                                                       |
|  NAME:  Dr. Sarah Chen                                                |
|  ROLE:  ML Researcher @ DeepMind                                      |
|                                                                       |
|  DETAILS:                                                             |
|    - 8 years ML experience, specializing in reinforcement learning    |
|    - Published 12 papers at NeurIPS/ICML                              |
|    - Previous attendee (2 events)                                     |
|    - RSVP: Confirmed                                                  |
|                                                                       |
+-----------------------------------------------------------------------+
|                                                                       |
|  PERCEIVED ADDITION TO THE ROOM:                                      |
|    "Fills the senior ML researcher gap. Currently 3 junior devs      |
|     discussing transformers with no senior perspective. Alice (ML     |
|     lead, Anthropic) has been looking for a peer to discuss RLHF      |
|     approaches. Sarah's reinforcement learning depth complements      |
|     the room's current supervised-learning skew."                     |
|                                                                       |
+-----------------------------------------------------------------------+
|                                                                       |
|  SCORES:                                                              |
|    Fit Score:        0.82  (strong event-type match)                  |
|    Diversity Bonus:  0.65  (fills RL expertise gap)                   |
|    Influence Value:  0.85  (ML Researcher @ AI Meetup)                |
|    Bouncer Vibe:     0.70  (expression: mild smile, curious)          |
|                                                                       |
|  ADMISSION SCORE:    0.77                                             |
|                                                                       |
|  RECOMMENDATION:     >>> ADMIT <<<                                    |
|                                                                       |
+-----------------------------------------------------------------------+
|                                                                       |
|  [ADMIT]                    [REJECT]                    [HOLD]        |
|                                                                       |
+-----------------------------------------------------------------------+
```

The bouncer taps ADMIT, REJECT, or HOLD. Their decision is final and logged alongside the agent's recommendation for calibration tracking.
