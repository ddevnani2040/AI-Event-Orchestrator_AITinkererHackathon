"""Tests for individual satisfaction, CrowdEnergy, aggregate, and adaptive weights.

Verifies:
- EMA smoothing formula: S_i(t) = 0.7 * S_i(t-1) + 0.3 * R_i(t)
- CrowdEnergy = min(1.0, room_size / ideal_room_size)
- Influence-rank-weighted overall satisfaction
- Adaptive weights shift correctly for each VibeState and sum to 1.0
- Exit conditions
"""

import pytest

from src.models.scoring import WeightProfile
from src.scoring.individual import (
    compute_crowd_energy,
    compute_satisfaction,
    should_exit,
    update_low_satisfaction_counter,
)
from src.scoring.aggregate import (
    compute_overall_satisfaction,
    compute_satisfaction_distribution,
)
from src.scoring.context_weights import (
    VibeState,
    adjust_weights,
    get_base_profile,
    BASE_WEIGHT_PROFILES,
)


# ---------------------------------------------------------------------------
# CrowdEnergy tests
# ---------------------------------------------------------------------------

class TestCrowdEnergy:
    """Tests for compute_crowd_energy."""

    def test_crowd_energy_small_room(self):
        """At 3 people in a room designed for 20: CrowdEnergy = 0.15."""
        result = compute_crowd_energy(3, 20)
        assert result == pytest.approx(0.15)

    def test_crowd_energy_full_room(self):
        """At ideal capacity: CrowdEnergy = 1.0."""
        result = compute_crowd_energy(20, 20)
        assert result == pytest.approx(1.0)

    def test_crowd_energy_over_capacity(self):
        """Above ideal size: CrowdEnergy is capped at 1.0."""
        result = compute_crowd_energy(30, 20)
        assert result == pytest.approx(1.0)

    def test_crowd_energy_empty_room(self):
        result = compute_crowd_energy(0, 20)
        assert result == pytest.approx(0.0)

    def test_crowd_energy_half_full(self):
        result = compute_crowd_energy(10, 20)
        assert result == pytest.approx(0.5)

    def test_crowd_energy_zero_ideal(self):
        """Edge case: degenerate config with ideal_room_size=0."""
        result = compute_crowd_energy(5, 0)
        assert result == pytest.approx(0.0)

    def test_crowd_energy_negative_ideal(self):
        result = compute_crowd_energy(5, -10)
        assert result == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# Individual satisfaction tests
# ---------------------------------------------------------------------------

class TestIndividualSatisfaction:
    """Tests for compute_satisfaction."""

    @pytest.fixture
    def default_weights(self):
        return WeightProfile(w_topic=0.25, w_interaction=0.35, w_goal=0.25, w_crowd=0.15)

    def test_ema_smoothing(self, default_weights):
        """S_i(t) = 0.7 * S_i(t-1) + 0.3 * R_i(t)."""
        result = compute_satisfaction(
            agent_id="test",
            tick=1,
            previous_satisfaction=0.5,
            topic_relevance=1.0,
            interaction_quality=1.0,
            goal_alignment=1.0,
            crowd_energy=1.0,
            weights=default_weights,
        )
        # R_i = 0.25*1.0 + 0.35*1.0 + 0.25*1.0 + 0.15*1.0 = 1.0
        # S_i = 0.7*0.5 + 0.3*1.0 = 0.35 + 0.30 = 0.65
        assert result.raw_score == pytest.approx(1.0)
        assert result.smoothed_score == pytest.approx(0.65)

    def test_all_zeros(self, default_weights):
        """All zero inputs should produce low satisfaction."""
        result = compute_satisfaction(
            agent_id="test",
            tick=1,
            previous_satisfaction=0.5,
            topic_relevance=0.0,
            interaction_quality=0.0,
            goal_alignment=0.0,
            crowd_energy=0.0,
            weights=default_weights,
        )
        # R_i = 0.0
        # S_i = 0.7*0.5 + 0.3*0.0 = 0.35
        assert result.raw_score == pytest.approx(0.0)
        assert result.smoothed_score == pytest.approx(0.35)

    def test_ema_with_custom_alpha(self, default_weights):
        result = compute_satisfaction(
            agent_id="test",
            tick=1,
            previous_satisfaction=0.8,
            topic_relevance=0.0,
            interaction_quality=0.0,
            goal_alignment=0.0,
            crowd_energy=0.0,
            weights=default_weights,
            alpha=0.9,
        )
        # S_i = 0.9*0.8 + 0.1*0.0 = 0.72
        assert result.smoothed_score == pytest.approx(0.72)

    def test_low_crowd_energy_drags_satisfaction(self, default_weights):
        """Even with perfect conversations, low crowd energy reduces satisfaction."""
        result_full = compute_satisfaction(
            agent_id="test",
            tick=1,
            previous_satisfaction=0.5,
            topic_relevance=0.8,
            interaction_quality=0.9,
            goal_alignment=0.7,
            crowd_energy=1.0,
            weights=default_weights,
        )
        result_empty = compute_satisfaction(
            agent_id="test",
            tick=1,
            previous_satisfaction=0.5,
            topic_relevance=0.8,
            interaction_quality=0.9,
            goal_alignment=0.7,
            crowd_energy=0.15,
            weights=default_weights,
        )
        assert result_full.smoothed_score > result_empty.smoothed_score

    def test_satisfaction_score_components(self, default_weights):
        result = compute_satisfaction(
            agent_id="alice",
            tick=7,
            previous_satisfaction=0.5,
            topic_relevance=0.6,
            interaction_quality=0.8,
            goal_alignment=0.7,
            crowd_energy=0.5,
            weights=default_weights,
        )
        assert result.agent_id == "alice"
        assert result.tick == 7
        assert "topic_relevance" in result.components
        assert "interaction_quality" in result.components
        assert "goal_alignment" in result.components
        assert "crowd_energy" in result.components
        assert result.components["topic_relevance"] == pytest.approx(0.6)

    def test_inputs_clamped_to_0_1(self, default_weights):
        """Inputs outside [0, 1] should be clamped."""
        result = compute_satisfaction(
            agent_id="test",
            tick=1,
            previous_satisfaction=0.5,
            topic_relevance=1.5,  # above 1
            interaction_quality=-0.2,  # below 0
            goal_alignment=0.5,
            crowd_energy=2.0,  # above 1
            weights=default_weights,
        )
        assert result.components["topic_relevance"] == pytest.approx(1.0)
        assert result.components["interaction_quality"] == pytest.approx(0.0)
        assert result.components["crowd_energy"] == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# Exit condition tests
# ---------------------------------------------------------------------------

class TestExitConditions:
    """Tests for should_exit and update_low_satisfaction_counter."""

    def test_immediate_exit_below_0_1(self):
        exit_now, reason = should_exit(0.05, ticks_at_low=0)
        assert exit_now is True
        assert "immediately" in reason.lower()

    def test_no_exit_at_0_1(self):
        exit_now, _ = should_exit(0.1, ticks_at_low=0)
        assert exit_now is False

    def test_sustained_exit_after_5_ticks(self):
        exit_now, reason = should_exit(0.15, ticks_at_low=5)
        assert exit_now is True
        assert "5" in reason

    def test_no_sustained_exit_at_4_ticks(self):
        exit_now, _ = should_exit(0.15, ticks_at_low=4)
        assert exit_now is False

    def test_no_exit_above_threshold(self):
        exit_now, _ = should_exit(0.5, ticks_at_low=10)
        assert exit_now is False

    def test_custom_thresholds(self):
        exit_now, _ = should_exit(
            0.25,
            ticks_at_low=3,
            exit_threshold_sustained=0.3,
            exit_patience_ticks=3,
        )
        assert exit_now is True

    def test_counter_increments_below_threshold(self):
        assert update_low_satisfaction_counter(0.15, 3) == 4

    def test_counter_resets_above_threshold(self):
        assert update_low_satisfaction_counter(0.5, 3) == 0

    def test_counter_at_threshold(self):
        # At exactly 0.2 is not below 0.2
        assert update_low_satisfaction_counter(0.2, 3) == 0


# ---------------------------------------------------------------------------
# Aggregate satisfaction tests
# ---------------------------------------------------------------------------

class TestAggregateSatisfaction:
    """Tests for compute_overall_satisfaction."""

    def test_basic_weighted_average(self):
        satisfactions = {"alice": 0.8, "bob": 0.4}
        ranks = {"alice": 0.9, "bob": 0.3}
        # = (0.9*0.8 + 0.3*0.4) / (0.9 + 0.3) = (0.72 + 0.12) / 1.2 = 0.7
        result = compute_overall_satisfaction(satisfactions, ranks)
        assert result == pytest.approx(0.7)

    def test_equal_ranks(self):
        satisfactions = {"a": 0.6, "b": 0.8}
        ranks = {"a": 0.5, "b": 0.5}
        # = (0.5*0.6 + 0.5*0.8) / (0.5 + 0.5) = 0.7
        result = compute_overall_satisfaction(satisfactions, ranks)
        assert result == pytest.approx(0.7)

    def test_default_rank_for_unknown_agent(self):
        satisfactions = {"alice": 1.0}
        ranks = {}  # alice not in ranks
        # default_rank = 0.3
        # = (0.3*1.0) / 0.3 = 1.0
        result = compute_overall_satisfaction(satisfactions, ranks)
        assert result == pytest.approx(1.0)

    def test_empty_agents(self):
        result = compute_overall_satisfaction({}, {})
        assert result == pytest.approx(0.0)

    def test_single_agent(self):
        satisfactions = {"alice": 0.6}
        ranks = {"alice": 0.85}
        # = 0.85*0.6 / 0.85 = 0.6
        result = compute_overall_satisfaction(satisfactions, ranks)
        assert result == pytest.approx(0.6)


class TestSatisfactionDistribution:
    """Tests for compute_satisfaction_distribution."""

    def test_basic_distribution(self):
        scores = {"a": 0.3, "b": 0.5, "c": 0.7}
        dist = compute_satisfaction_distribution(scores)
        assert dist["min"] == pytest.approx(0.3)
        assert dist["max"] == pytest.approx(0.7)
        assert dist["mean"] == pytest.approx(0.5)
        assert dist["median"] == pytest.approx(0.5)
        assert dist["count"] == 3

    def test_empty_distribution(self):
        dist = compute_satisfaction_distribution({})
        assert dist["count"] == 0

    def test_even_count_median(self):
        scores = {"a": 0.2, "b": 0.4, "c": 0.6, "d": 0.8}
        dist = compute_satisfaction_distribution(scores)
        assert dist["median"] == pytest.approx(0.5)


# ---------------------------------------------------------------------------
# Adaptive weights tests
# ---------------------------------------------------------------------------

class TestAdaptiveWeights:
    """Tests for adjust_weights and VibeState."""

    @pytest.fixture
    def ai_meetup_weights(self):
        return WeightProfile(w_topic=0.25, w_interaction=0.35, w_goal=0.25, w_crowd=0.15)

    def test_weights_always_sum_to_one(self, ai_meetup_weights):
        """After any adjustment, weights must sum to 1.0."""
        for vibe in VibeState:
            adjusted = adjust_weights(ai_meetup_weights, vibe)
            total = adjusted.w_topic + adjusted.w_interaction + adjusted.w_goal + adjusted.w_crowd
            assert total == pytest.approx(1.0, abs=0.001), (
                f"Weights do not sum to 1.0 for vibe {vibe.value}: {total}"
            )

    def test_weights_all_positive(self, ai_meetup_weights):
        """All weights must remain positive after adjustment."""
        for vibe in VibeState:
            adjusted = adjust_weights(ai_meetup_weights, vibe)
            assert adjusted.w_topic > 0
            assert adjusted.w_interaction > 0
            assert adjusted.w_goal > 0
            assert adjusted.w_crowd > 0

    def test_declining_boosts_topic(self, ai_meetup_weights):
        """DECLINING vibe: w_topic increases, w_interaction decreases."""
        adjusted = adjust_weights(ai_meetup_weights, VibeState.DECLINING)
        assert adjusted.w_topic > ai_meetup_weights.w_topic
        assert adjusted.w_interaction < ai_meetup_weights.w_interaction

    def test_energetic_boosts_goal(self, ai_meetup_weights):
        """ENERGETIC vibe: w_goal increases, w_crowd decreases."""
        adjusted = adjust_weights(ai_meetup_weights, VibeState.ENERGETIC)
        assert adjusted.w_goal > ai_meetup_weights.w_goal
        assert adjusted.w_crowd < ai_meetup_weights.w_crowd

    def test_stale_boosts_topic_most(self, ai_meetup_weights):
        """STALE vibe: w_topic gets the biggest boost (+0.10)."""
        adjusted = adjust_weights(ai_meetup_weights, VibeState.STALE)
        assert adjusted.w_topic > ai_meetup_weights.w_topic

    def test_focused_boosts_interaction(self, ai_meetup_weights):
        """FOCUSED vibe: w_interaction increases."""
        adjusted = adjust_weights(ai_meetup_weights, VibeState.FOCUSED)
        assert adjusted.w_interaction > ai_meetup_weights.w_interaction

    def test_recovering_no_change(self, ai_meetup_weights):
        """RECOVERING vibe: no adjustment, let room stabilize."""
        adjusted = adjust_weights(ai_meetup_weights, VibeState.RECOVERING)
        total = adjusted.w_topic + adjusted.w_interaction + adjusted.w_goal + adjusted.w_crowd
        assert total == pytest.approx(1.0)
        # Should be normalized but essentially unchanged
        assert adjusted.w_topic == pytest.approx(ai_meetup_weights.w_topic, abs=0.01)
        assert adjusted.w_interaction == pytest.approx(ai_meetup_weights.w_interaction, abs=0.01)

    def test_get_base_profile_known_type(self):
        profile = get_base_profile("ai_meetup")
        assert profile.w_topic == pytest.approx(0.25)
        assert profile.w_interaction == pytest.approx(0.35)

    def test_get_base_profile_unknown_type(self):
        profile = get_base_profile("wedding_reception")
        # Falls back to generic
        assert profile.w_topic == pytest.approx(0.20)

    def test_base_profiles_defined(self):
        assert "ai_meetup" in BASE_WEIGHT_PROFILES
        assert "startup_mixer" in BASE_WEIGHT_PROFILES
        assert "generic" in BASE_WEIGHT_PROFILES

    def test_all_base_profiles_sum_to_one(self):
        for name, profile in BASE_WEIGHT_PROFILES.items():
            total = profile.w_topic + profile.w_interaction + profile.w_goal + profile.w_crowd
            assert total == pytest.approx(1.0), (
                f"Base profile '{name}' weights don't sum to 1.0"
            )
