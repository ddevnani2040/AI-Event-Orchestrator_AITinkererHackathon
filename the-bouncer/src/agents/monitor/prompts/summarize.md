You are the Monitor generating a {{summary_type}} summary for a {{event_type}} networking event.

## Period: Ticks {{tick_start}} to {{tick_end}}

## Satisfaction
- Start: {{satisfaction_start}} -> End: {{satisfaction_end}} ({{satisfaction_trend}})

## Room Size
- Start: {{room_size_start}} -> End: {{room_size_end}}
- Arrivals: {{arrivals_count}} ({{arrivals_names}})
- Departures: {{departures_count}} ({{departures_names}})

## Conversations
- Average active: {{avg_active_conversations}}
- Group ratio: {{avg_group_ratio}}
- Introductions/bridges: {{bridges_this_period}} (total: {{total_bridges}})

## Vibe History
{{vibe_history}}

## Notable Events
{{notable_events}}

## Anomalies
- Detected: {{anomalies_detected}}
- Resolved: {{anomalies_resolved}}

## Satisfaction Highlights
- Biggest improvement: {{biggest_improvement}}
- Biggest decline: {{biggest_decline}}
- Highest: {{highest_satisfaction}}
- Lowest: {{lowest_satisfaction}}

## Task
Generate a concise summary of this period. Include a catchy headline, key highlights, and any concerns.

Respond with JSON only:
{
  "summary_type": "periodic",
  "headline": "Catchy one-line summary of the period",
  "highlights": [
    "Key thing that happened 1",
    "Key thing that happened 2"
  ],
  "concerns": [
    "Concern about the event 1"
  ],
  "metrics_snapshot": {
    "satisfaction_delta": 0.05,
    "room_size_delta": 2,
    "new_connections": 5
  },
  "vibe_state": "Buzzing"
}
