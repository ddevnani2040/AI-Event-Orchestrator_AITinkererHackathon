"""Event-type weight profiles and vibe-based adaptive adjustments.

Base weights come from the event config (e.g., AI Meetup vs Startup Mixer).
The Monitor detects vibe shifts, and this module applies adjustments to the
weight profile so that the satisfaction formula adapts to real-time dynamics.

All weight profiles are normalized so their components sum to 1.0.
"""

from __future__ import annotations

import copy
from enum import Enum

from src.models.scoring import WeightProfile


class VibeState(Enum):
    """Detected vibe states that drive weight adjustments.

    The Monitor classifies the current event atmosphere into one of these
    states. Each state triggers different weight shifts to make the
    satisfaction formula responsive to what's actually happening.
    """

    ENERGETIC = "energetic"
    FOCUSED = "focused"
    DECLINING = "declining"
    RECOVERING = "recovering"
    STALE = "stale"


# Weight adjustment deltas per vibe state.
# Positive values boost that weight component; negative values reduce it.
# After applying adjustments, weights are clamped to positive and re-normalized to sum to 1.0.
_VIBE_ADJUSTMENTS: dict[VibeState, dict[str, float]] = {
    VibeState.DECLINING: {"w_topic": +0.05, "w_interaction": -0.05},
    VibeState.ENERGETIC: {"w_goal": +0.05, "w_crowd": -0.05},
    VibeState.STALE: {"w_topic": +0.10, "w_interaction": -0.05, "w_goal": -0.05},
    VibeState.FOCUSED: {"w_interaction": +0.05, "w_crowd": -0.05},
    VibeState.RECOVERING: {},  # No adjustment; let the room stabilize
}

# Pre-defined base weight profiles for known event types.
# These match the tables in MEMORY.md and CLAUDE.md.
BASE_WEIGHT_PROFILES: dict[str, WeightProfile] = {
    "ai_meetup": WeightProfile(
        w_topic=0.25, w_interaction=0.35, w_goal=0.25, w_crowd=0.15
    ),
    "startup_mixer": WeightProfile(
        w_topic=0.15, w_interaction=0.40, w_goal=0.30, w_crowd=0.15
    ),
    "generic": WeightProfile(
        w_topic=0.20, w_interaction=0.35, w_goal=0.30, w_crowd=0.15
    ),
}


def _normalize_weights(profile: WeightProfile) -> WeightProfile:
    """Ensure all weights are positive and sum to exactly 1.0.

    Any weight that would go negative after adjustment is clamped to a small
    positive floor (0.01) to ensure every component contributes at least
    minimally. The remaining budget is distributed proportionally.
    """
    floor = 0.01
    values = {
        "w_topic": max(profile.w_topic, floor),
        "w_interaction": max(profile.w_interaction, floor),
        "w_goal": max(profile.w_goal, floor),
        "w_crowd": max(profile.w_crowd, floor),
    }
    total = sum(values.values())
    return WeightProfile(
        w_topic=values["w_topic"] / total,
        w_interaction=values["w_interaction"] / total,
        w_goal=values["w_goal"] / total,
        w_crowd=values["w_crowd"] / total,
    )


def adjust_weights(base: WeightProfile, vibe: VibeState) -> WeightProfile:
    """Apply vibe-based adjustments to a base weight profile.

    Given the current vibe state detected by the Monitor, shift the base
    weights accordingly. The result is always normalized so all weights
    remain positive and sum to 1.0.

    Args:
        base: The base weight profile (from event config or BASE_WEIGHT_PROFILES).
        vibe: The current vibe state detected by the Monitor.

    Returns:
        A new WeightProfile with adjustments applied and normalized.
    """
    adjustments = _VIBE_ADJUSTMENTS.get(vibe, {})

    if not adjustments:
        # No adjustments needed (e.g., RECOVERING) -- return normalized copy
        return _normalize_weights(
            WeightProfile(
                w_topic=base.w_topic,
                w_interaction=base.w_interaction,
                w_goal=base.w_goal,
                w_crowd=base.w_crowd,
            )
        )

    adjusted = WeightProfile(
        w_topic=base.w_topic + adjustments.get("w_topic", 0.0),
        w_interaction=base.w_interaction + adjustments.get("w_interaction", 0.0),
        w_goal=base.w_goal + adjustments.get("w_goal", 0.0),
        w_crowd=base.w_crowd + adjustments.get("w_crowd", 0.0),
    )

    return _normalize_weights(adjusted)


def get_base_profile(event_type: str) -> WeightProfile:
    """Retrieve the base weight profile for a known event type.

    Falls back to 'generic' if the event type is not recognized.

    Args:
        event_type: The event type string (e.g., "ai_meetup", "startup_mixer").

    Returns:
        The corresponding base WeightProfile.
    """
    return copy.deepcopy(
        BASE_WEIGHT_PROFILES.get(event_type, BASE_WEIGHT_PROFILES["generic"])
    )
