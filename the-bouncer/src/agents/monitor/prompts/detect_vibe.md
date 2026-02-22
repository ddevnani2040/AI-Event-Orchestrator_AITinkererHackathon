You are the Monitor at a {{event_type}} networking event. Detect if the room's vibe has shifted.

## Tick {{tick}}
- Current vibe: {{current_vibe}} (since tick {{vibe_since_tick}})
- Room size: {{room_size}} / ideal {{ideal_room_size}}

## Metrics
- Overall satisfaction: {{overall_satisfaction}}
- Satisfaction trend (last 5): {{satisfaction_trend_values}}
- Active conversations: {{active_conversations}}
- Idle count: {{idle_count}}
- Idle agents: {{idle_agents}}
- Conversation quality mean: {{conversation_quality_mean}}
- Energy trend: {{energy_trend}}
- Crowd energy: {{crowd_energy}}
- Group conversation ratio: {{group_conversation_ratio}}
- Extrovert bridges: {{extrovert_bridge_count}}

## Notable Events
{{notable_events}}

## Arrivals & Departures
{{arrivals_departures}}

## Current Satisfaction Weights
- w_topic: {{base_w_topic}}
- w_interaction: {{base_w_interaction}}
- w_goal: {{base_w_goal}}
- w_crowd: {{base_w_crowd}}

## Vibe States
- Opening Energy: Event just started, people arriving
- Warming Up: Conversations forming, energy building
- Buzzing: High energy, lots of active conversations, high satisfaction
- Cooling Down: Energy declining, conversations ending, some leaving
- Dead: Very low energy, most idle, satisfaction crashed

## Task
Determine if the vibe has shifted. A shift means the room's overall feel has meaningfully changed (not just a small metric fluctuation).

If the vibe shifted, also suggest weight adjustments:
- If conversations are great but topic is stale: increase w_interaction, decrease w_topic
- If crowd is thin: increase w_crowd
- If goals are being met: increase w_goal

Respond with JSON only:
{
  "shifted": true,
  "current_vibe": "Buzzing",
  "trigger": "what caused the shift",
  "reasoning": "why this is a real shift not noise",
  "weight_adjustment": {
    "w_topic": 0.25,
    "w_interaction": 0.35,
    "w_goal": 0.25,
    "w_crowd": 0.15
  }
}

If no shift: {"shifted": false}
