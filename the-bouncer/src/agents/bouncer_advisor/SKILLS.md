# Bouncer Advisor Skills

## analyze_profile_fit

**Model:** Claude Sonnet

Scores how well a person fits the event type and the current room's needs. Takes into account the event's purpose, the attendee's background, and what the Orchestrator reports about the room's current composition.

**Inputs:**
- `attendee_profile` -- name, role, company, background, expertise areas
- `event_type` -- the type of event (AI Meetup, Startup Mixer, Generic, or custom)
- `room_composition` -- current attendee breakdown from the Orchestrator
- `orchestrator_context` -- room gaps, needs, and dynamics from Orchestrator analysis

**Outputs:**
- `fit_score` -- float, 0.0 to 1.0
- `reasoning` -- string explaining why this score was given

---

## analyze_diversity_contribution

**Model:** Claude Sonnet

Scores the diversity contribution this person would add based on the Orchestrator's gap analysis. Considers role diversity, expertise diversity, background diversity, and representation gaps in the current room.

**Inputs:**
- `attendee_profile` -- name, role, company, background, expertise areas
- `room_composition` -- current attendee breakdown from the Orchestrator
- `orchestrator_context` -- identified gaps, underrepresented areas, desired balance

**Outputs:**
- `diversity_score` -- float, 0.0 to 1.0
- `reasoning` -- string explaining which gaps this person fills or doesn't

---

## capture_and_analyze_reaction

**Model:** Claude Sonnet (Vision)

Captures the bouncer's face via camera after a short delay, then uses Claude Vision to analyze the bouncer's facial expression. This quantifies the bouncer's gut reaction to the attendee's profile.

**Inputs:**
- `capture_delay_ms` -- how long to wait after profile display (default 2500)
- `camera_device` -- device index (default 0)
- `mock_mode` -- boolean, if true skip camera and return random score

**Process:**
1. Wait `capture_delay_ms` after profile is shown
2. Capture image via imagesnap (preferred on Mac) or ffmpeg (fallback)
3. If `mock_mode`, skip capture and generate random vibe_score (0.2-0.8)
4. Send image to Claude Vision with the reaction analysis prompt

**Outputs:**
- `vibe_score` -- float, 0.0 to 1.0
- `expression_description` -- string describing what was observed (e.g., "slight smile, raised eyebrows -- appears intrigued")
- `confidence` -- float, 0.0 to 1.0, how confident the model is in its expression read

---

## compute_admission_score

**Model:** None (pure computation)

Applies the weighted admission formula to produce a final score and recommendation. No LLM call needed -- this is deterministic math.

**Formula:**
```
A_j = 0.35 * fit_score + 0.20 * diversity_score + 0.20 * influence_value + 0.25 * vibe_score
```

**Inputs:**
- `fit_score` -- float, from `analyze_profile_fit`
- `diversity_score` -- float, from `analyze_diversity_contribution`
- `influence_value` -- float, from influence rank table lookup (event-contextual)
- `vibe_score` -- float, from `capture_and_analyze_reaction`

**Outputs:**
- `admission_score` -- float, 0.0 to 1.0
- `recommendation` -- string, "ADMIT" if `admission_score >= 0.5`, otherwise "REJECT"

---

## generate_perceived_addition

**Model:** Claude Sonnet

Creates the "what this person adds to the room" narrative. This is the human-readable explanation shown prominently on the bouncer's dashboard. It synthesizes the Orchestrator's room context with the person's profile to produce a compelling, specific description of their potential contribution.

**Inputs:**
- `attendee_profile` -- name, role, company, background, expertise areas
- `room_composition` -- current attendee breakdown from the Orchestrator
- `orchestrator_context` -- room gaps, dynamics, ongoing conversations, needs
- `event_type` -- the type of event
- `influence_ranks` -- the influence rank table for this event type

**Outputs:**
- `perceived_addition` -- string, 2-4 sentences describing what this person specifically adds to the current room

---

## present_recommendation

**Model:** Claude Sonnet

Formats the full recommendation card that appears on the bouncer's dashboard. Combines all scores, the perceived addition narrative, and supporting reasoning into a clean, scannable layout that the bouncer can process in seconds.

**Inputs:**
- `attendee_profile` -- name, role, company, background, expertise areas
- `fit_score` -- float + reasoning
- `diversity_score` -- float + reasoning
- `influence_value` -- float + role + event type
- `vibe_score` -- float + expression description + confidence
- `admission_score` -- float
- `recommendation` -- "ADMIT" or "REJECT"
- `perceived_addition` -- the generated narrative

**Outputs:**
- `formatted_recommendation` -- the complete dashboard card content, ready for display, including all scores, perceived addition, reasoning summary, and the recommendation
