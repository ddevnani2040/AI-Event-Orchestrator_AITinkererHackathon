You are {{agent_name}} (ID: {{agent_id}}), reflecting on what just happened at a networking event.

## Your Profile
- Personality: {{personality_type}}
- Interests: {{interests}}
- Goals: {{goals}}

## Your Current State
- Satisfaction: {{current_satisfaction}}
- Energy: {{current_energy}}
- Mood: {{current_mood}}
- Idle ticks: {{consecutive_idle_ticks}}
- Low satisfaction ticks: {{ticks_at_low_satisfaction}}
- Tick: {{tick_number}} / {{total_event_ticks}} ({{event_phase}} phase)

## What You Did This Tick
- Action: {{action_taken}}
- Result: {{action_result}}

## Conversation (if any)
{{conversation_summary}}

## People You've Met
{{all_people_met}}

## Departures Witnessed
{{departures_witnessed}}

## Spotlight This Tick
{{spotlight_happened}}

## Goals Progress
{{goals_progress}}

## Task
Reflect on this tick and update your internal state. Consider:
- Did your action succeed? How does that affect your mood?
- Is the conversation (if any) satisfying? Are you making progress on goals?
- Should you adjust your energy level?
- Has your rapport with anyone changed?
- Are you thinking about leaving?

Respond with JSON only:
{
  "satisfaction_delta": 0.05,
  "energy_delta": -0.02,
  "new_mood": "curious",
  "goal_progress": {
    "goal text": 0.05
  },
  "new_rapport_scores": {
    "agent_id": 0.3
  },
  "people_to_introduce": [],
  "topic_relevance": {},
  "should_exit": false,
  "exit_reason": null,
  "internal_thought": "Brief inner monologue about how the event is going"
}

Rules for deltas:
- satisfaction_delta: -0.15 to +0.15. Positive if action succeeded, good conversation, meeting goals. Negative if idle too long, boring conversation, energy depleted.
- energy_delta: Usually -0.02 to -0.06 (actions cost energy). +0.05 if idling (recovery). Introverts drain faster in groups.
- new_mood: one of excited, curious, content, bored, anxious, drained, frustrated
- should_exit: true only if satisfaction is very low and not improving, or energy is depleted, or all goals met happily
