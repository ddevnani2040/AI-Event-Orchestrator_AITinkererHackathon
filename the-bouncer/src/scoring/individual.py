"""Per-attendee satisfaction scoring with EMA smoothing and CrowdEnergy.

Formulas from MEMORY.md / CLAUDE.md:

    S_i(t) = alpha * S_i(t-1) + (1 - alpha) * R_i(t)

    R_i(t) = w_topic * TopicRelevance
           + w_interaction * InteractionQuality
           + w_goal * GoalAlignment
           + w_crowd * CrowdEnergy

    CrowdEnergy = min(1.0, room_size / ideal_room_size)

Exit conditions:
    S_i(t) < 0.2 for 5 consecutive ticks  ->  agent leaves
    S_i(t) < 0.1 at any point             ->  agent leaves immediately
"""

from __future__ import annotations

from src.models.scoring import SatisfactionScore, WeightProfile


def compute_crowd_energy(room_size: int, ideal_room_size: int) -> float:
    """Compute the CrowdEnergy factor.

    At 3 people in a room designed for 20, CrowdEnergy = 0.15. Even great
    conversations can't fully compensate for a nearly empty room.

    Args:
        room_size: Current number of agents inside the event.
        ideal_room_size: The event config's ideal room capacity.

    Returns:
        A float in [0.0, 1.0]. Returns 0.0 if ideal_room_size is zero or
        negative (degenerate config).
    """
    if ideal_room_size <= 0:
        return 0.0
    return min(1.0, room_size / ideal_room_size)


def compute_satisfaction(
    agent_id: str,
    tick: int,
    previous_satisfaction: float,
    topic_relevance: float,
    interaction_quality: float,
    goal_alignment: float,
    crowd_energy: float,
    weights: WeightProfile,
    alpha: float = 0.7,
) -> SatisfactionScore:
    """Compute an agent's satisfaction for this tick using EMA smoothing.

    The raw score R_i(t) is a weighted combination of the four scoring
    components. The smoothed score S_i(t) applies exponential moving average
    to damp out single-tick noise.

    Args:
        agent_id: The agent's unique identifier.
        tick: Current simulation tick.
        previous_satisfaction: S_i(t-1), the smoothed satisfaction from the
            previous tick.
        topic_relevance: How relevant the current topic is to this agent (0-1).
        interaction_quality: Quality of conversations this tick (0-1).
        goal_alignment: How well interactions served this agent's goals (0-1).
        crowd_energy: The CrowdEnergy factor from compute_crowd_energy().
        weights: Current weight profile (may be vibe-adjusted).
        alpha: EMA smoothing factor. Default 0.7 means 70% weight on history.

    Returns:
        A SatisfactionScore with raw, smoothed, and component breakdown.
    """
    # Clamp inputs to [0, 1]
    topic_relevance = max(0.0, min(1.0, topic_relevance))
    interaction_quality = max(0.0, min(1.0, interaction_quality))
    goal_alignment = max(0.0, min(1.0, goal_alignment))
    crowd_energy = max(0.0, min(1.0, crowd_energy))

    # R_i(t) = weighted combination
    raw = (
        weights.w_topic * topic_relevance
        + weights.w_interaction * interaction_quality
        + weights.w_goal * goal_alignment
        + weights.w_crowd * crowd_energy
    )

    # S_i(t) = alpha * S_i(t-1) + (1 - alpha) * R_i(t)
    smoothed = alpha * previous_satisfaction + (1.0 - alpha) * raw

    # Clamp smoothed to [0, 1]
    smoothed = max(0.0, min(1.0, smoothed))

    return SatisfactionScore(
        agent_id=agent_id,
        tick=tick,
        raw_score=raw,
        smoothed_score=smoothed,
        components={
            "topic_relevance": topic_relevance,
            "interaction_quality": interaction_quality,
            "goal_alignment": goal_alignment,
            "crowd_energy": crowd_energy,
            "w_topic": weights.w_topic,
            "w_interaction": weights.w_interaction,
            "w_goal": weights.w_goal,
            "w_crowd": weights.w_crowd,
        },
    )


def should_exit(
    current_satisfaction: float,
    ticks_at_low: int,
    exit_threshold_sustained: float = 0.2,
    exit_threshold_immediate: float = 0.1,
    exit_patience_ticks: int = 5,
) -> tuple[bool, str]:
    """Check whether an agent should leave the event.

    Two exit conditions from MEMORY.md:
    1. Sustained low satisfaction: S_i < threshold for N consecutive ticks.
    2. Immediate crash: S_i < immediate threshold at any point.

    Args:
        current_satisfaction: The agent's current smoothed satisfaction.
        ticks_at_low: Number of consecutive ticks below the sustained threshold.
        exit_threshold_sustained: Sustained low threshold (default 0.2).
        exit_threshold_immediate: Immediate exit threshold (default 0.1).
        exit_patience_ticks: How many consecutive low ticks before exit (default 5).

    Returns:
        A tuple of (should_exit: bool, reason: str). If should_exit is False,
        reason is empty.
    """
    if current_satisfaction < exit_threshold_immediate:
        return True, (
            f"Satisfaction critically low ({current_satisfaction:.3f} < "
            f"{exit_threshold_immediate}). Leaving immediately."
        )

    if (
        current_satisfaction < exit_threshold_sustained
        and ticks_at_low >= exit_patience_ticks
    ):
        return True, (
            f"Satisfaction below {exit_threshold_sustained} for "
            f"{ticks_at_low} consecutive ticks. Had enough."
        )

    return False, ""


def update_low_satisfaction_counter(
    current_satisfaction: float,
    ticks_at_low: int,
    threshold: float = 0.2,
) -> int:
    """Update the consecutive low-satisfaction tick counter.

    If satisfaction is below the threshold, increment. Otherwise, reset to 0.

    Args:
        current_satisfaction: The agent's current smoothed satisfaction.
        ticks_at_low: Current count of consecutive low ticks.
        threshold: The sustained-exit threshold.

    Returns:
        Updated counter value.
    """
    if current_satisfaction < threshold:
        return ticks_at_low + 1
    return 0
