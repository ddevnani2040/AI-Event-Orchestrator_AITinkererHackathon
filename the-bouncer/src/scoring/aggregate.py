"""Influence-rank-weighted overall event satisfaction.

Formula from MEMORY.md / CLAUDE.md:

    S_overall = SUM(influence_rank_i * S_i) / SUM(influence_rank_i)

Influence rank is event-contextual: the same person has different influence
at different events (e.g., ML researcher = 0.85 at AI Meetup, 0.3 at Startup
Mixer). Defined in the event config, not on the person.
"""

from __future__ import annotations

from typing import Any


def compute_overall_satisfaction(
    agent_satisfactions: dict[str, float],
    influence_ranks: dict[str, float],
    default_rank: float = 0.3,
) -> float:
    """Compute the influence-rank-weighted overall event satisfaction.

    Higher-influence agents contribute more to the overall score. This
    reflects that keeping key people happy matters more for the event's
    success.

    Args:
        agent_satisfactions: Mapping of agent_id to their current smoothed
            satisfaction score S_i.
        influence_ranks: Mapping of agent_id to their influence rank for this
            event type (0.0 to 1.0).
        default_rank: Rank to use for agents not found in influence_ranks.
            Default 0.3 (low-influence newcomer).

    Returns:
        The weighted average satisfaction. Returns 0.0 if there are no agents.
    """
    if not agent_satisfactions:
        return 0.0

    numerator = 0.0
    denominator = 0.0

    for agent_id, satisfaction in agent_satisfactions.items():
        rank = influence_ranks.get(agent_id, default_rank)
        numerator += rank * satisfaction
        denominator += rank

    if denominator <= 0.0:
        return 0.0

    return numerator / denominator


def compute_satisfaction_distribution(
    agent_satisfactions: dict[str, float],
) -> dict[str, Any]:
    """Compute summary statistics for the satisfaction distribution.

    Used by the Monitor and Dashboard to show the spread of satisfaction
    across all agents.

    Args:
        agent_satisfactions: Mapping of agent_id to satisfaction score.

    Returns:
        Dictionary with min, max, mean, median, and count.
    """
    if not agent_satisfactions:
        return {
            "min": 0.0,
            "max": 0.0,
            "mean": 0.0,
            "median": 0.0,
            "count": 0,
        }

    scores = sorted(agent_satisfactions.values())
    n = len(scores)

    if n % 2 == 0:
        median = (scores[n // 2 - 1] + scores[n // 2]) / 2.0
    else:
        median = scores[n // 2]

    return {
        "min": scores[0],
        "max": scores[-1],
        "mean": sum(scores) / n,
        "median": median,
        "count": n,
    }
