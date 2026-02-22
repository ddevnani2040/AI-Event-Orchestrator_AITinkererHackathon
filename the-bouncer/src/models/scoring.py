"""Scoring data models for satisfaction and admission decisions."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class WeightProfile:
    """Scoring weight distribution for satisfaction calculation.

    Weights must sum to 1.0 (or close to it). They shift dynamically based
    on the Monitor's vibe detection.

    R_i(t) = w_topic * TopicRelevance
           + w_interaction * InteractionQuality
           + w_goal * GoalAlignment
           + w_crowd * CrowdEnergy
    """

    w_topic: float
    w_interaction: float
    w_goal: float
    w_crowd: float

    def validate(self) -> bool:
        """Check that all weights are non-negative and sum roughly to 1.0."""
        total = self.w_topic + self.w_interaction + self.w_goal + self.w_crowd
        all_positive = all(
            w >= 0.0
            for w in [self.w_topic, self.w_interaction, self.w_goal, self.w_crowd]
        )
        return all_positive and abs(total - 1.0) < 0.01

    def to_dict(self) -> dict[str, float]:
        """Serialize to a plain dictionary."""
        return {
            "w_topic": self.w_topic,
            "w_interaction": self.w_interaction,
            "w_goal": self.w_goal,
            "w_crowd": self.w_crowd,
        }

    @classmethod
    def from_dict(cls, data: dict[str, float]) -> WeightProfile:
        """Deserialize from a plain dictionary."""
        return cls(
            w_topic=data["w_topic"],
            w_interaction=data["w_interaction"],
            w_goal=data["w_goal"],
            w_crowd=data["w_crowd"],
        )


@dataclass
class SatisfactionScore:
    """Individual agent satisfaction at a given tick.

    S_i(t) = 0.7 * S_i(t-1) + 0.3 * R_i(t)

    The smoothed_score is the EMA value used for exit threshold checks.
    The raw_score is the per-tick computed value before smoothing.
    """

    agent_id: str
    tick: int
    raw_score: float  # R_i(t) — per-tick computed satisfaction
    smoothed_score: float  # S_i(t) — after exponential moving average
    components: dict[str, float] = field(
        default_factory=dict
    )  # breakdown: topic, interaction, goal, crowd

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a plain dictionary."""
        return {
            "agent_id": self.agent_id,
            "tick": self.tick,
            "raw_score": self.raw_score,
            "smoothed_score": self.smoothed_score,
            "components": self.components,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SatisfactionScore:
        """Deserialize from a plain dictionary."""
        return cls(
            agent_id=data["agent_id"],
            tick=data["tick"],
            raw_score=data["raw_score"],
            smoothed_score=data["smoothed_score"],
            components=data.get("components", {}),
        )


@dataclass
class AdmissionScore:
    """Admission scoring for a candidate attendee.

    A_j = 0.35*FitScore + 0.20*DiversityBonus + 0.20*InfluenceValue + 0.25*BouncerVibeScore

    The bouncer sees this score alongside the attendee profile to make
    their admit/reject decision.
    """

    attendee_id: str
    fit_score: float  # How well they fit the current room composition
    diversity_bonus: float  # Bonus for adding underrepresented skills/interests
    influence_value: float  # Influence rank from event config
    bouncer_vibe_score: float  # From photo analysis of bouncer's reaction
    total: float  # Weighted combination
    recommendation: str  # "ADMIT" or "REJECT"

    @staticmethod
    def compute_total(
        fit_score: float,
        diversity_bonus: float,
        influence_value: float,
        bouncer_vibe_score: float,
    ) -> float:
        """Compute the weighted admission total.

        A_j = 0.35*FitScore + 0.20*DiversityBonus + 0.20*InfluenceValue + 0.25*BouncerVibeScore
        """
        return (
            0.35 * fit_score
            + 0.20 * diversity_bonus
            + 0.20 * influence_value
            + 0.25 * bouncer_vibe_score
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a plain dictionary."""
        return {
            "attendee_id": self.attendee_id,
            "fit_score": self.fit_score,
            "diversity_bonus": self.diversity_bonus,
            "influence_value": self.influence_value,
            "bouncer_vibe_score": self.bouncer_vibe_score,
            "total": self.total,
            "recommendation": self.recommendation,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AdmissionScore:
        """Deserialize from a plain dictionary."""
        return cls(
            attendee_id=data["attendee_id"],
            fit_score=data["fit_score"],
            diversity_bonus=data["diversity_bonus"],
            influence_value=data["influence_value"],
            bouncer_vibe_score=data["bouncer_vibe_score"],
            total=data["total"],
            recommendation=data["recommendation"],
        )
