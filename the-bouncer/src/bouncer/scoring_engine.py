"""Admission scoring engine.

Computes the admission score for each candidate using:
    A_j = 0.35 * FitScore + 0.20 * DiversityBonus + 0.20 * InfluenceValue + 0.25 * BouncerVibeScore

Runs analyze_fit and analyze_diversity in parallel via Claude, then combines
with the influence rank from the event config and the bouncer's vibe score.
"""

from __future__ import annotations

import asyncio
import logging
import os
import random
import re
from pathlib import Path
from typing import Any

from src.models.attendee import AttendeeProfile
from src.models.event import EventConfig
from src.models.scoring import AdmissionScore

logger = logging.getLogger(__name__)


def _load_prompt(template_name: str, variables: dict[str, str]) -> str:
    """Load and fill a prompt template from the bouncer_advisor prompts directory."""
    prompts_dir = (
        Path(__file__).parent.parent / "agents" / "bouncer_advisor" / "prompts"
    )
    template_path = prompts_dir / f"{template_name}.md"

    if not template_path.exists():
        logger.warning("Prompt template not found: %s", template_path)
        return ""

    content = template_path.read_text(encoding="utf-8")
    for key, value in variables.items():
        content = content.replace(f"{{{{{key}}}}}", str(value))
    return content


def _parse_fit_response(text: str) -> tuple[float, str]:
    """Parse fit score and reasoning from Claude's response."""
    score = 0.5
    reasoning = ""
    for line in text.strip().split("\n"):
        line = line.strip()
        if line.upper().startswith("FIT_SCORE:"):
            try:
                score = float(line.split(":", 1)[1].strip())
                score = max(0.0, min(1.0, score))
            except (ValueError, IndexError):
                pass
        elif line.upper().startswith("REASONING:"):
            reasoning = line.split(":", 1)[1].strip()
    return score, reasoning


def _parse_diversity_response(text: str) -> tuple[float, str]:
    """Parse diversity score and reasoning from Claude's response."""
    score = 0.5
    reasoning = ""
    for line in text.strip().split("\n"):
        line = line.strip()
        if line.upper().startswith("DIVERSITY_SCORE:"):
            try:
                score = float(line.split(":", 1)[1].strip())
                score = max(0.0, min(1.0, score))
            except (ValueError, IndexError):
                pass
        elif line.upper().startswith("REASONING:"):
            reasoning = line.split(":", 1)[1].strip()
    return score, reasoning


def _parse_perceived_addition(text: str) -> str:
    """Parse the perceived addition narrative from Claude's response."""
    for line in text.strip().split("\n"):
        line = line.strip()
        if line.upper().startswith("PERCEIVED_ADDITION:"):
            return line.split(":", 1)[1].strip()
    # If no prefix found, return the full text as the narrative
    return text.strip()


def _format_room_composition(room_agents: list[dict]) -> str:
    """Format the current room composition for prompt templates."""
    if not room_agents:
        return "Room is currently empty."
    lines = []
    for agent in room_agents:
        name = agent.get("name", "Unknown")
        title = agent.get("title", "")
        company = agent.get("company", "")
        satisfaction = agent.get("satisfaction", 0.5)
        lines.append(f"- {name} ({title} @ {company}) -- satisfaction: {satisfaction:.2f}")
    return "\n".join(lines)


def _format_influence_ranks(ranks: dict[str, float]) -> str:
    """Format influence ranks for prompt templates."""
    if not ranks:
        return "No influence ranks defined."
    lines = []
    for role, value in sorted(ranks.items(), key=lambda x: -x[1]):
        lines.append(f"- {role}: {value:.2f}")
    return "\n".join(lines)


def _match_influence_rank(
    attendee: AttendeeProfile, influence_ranks: dict[str, float]
) -> float:
    """Match an attendee to the best influence rank from the event config.

    Tries to match expertise areas and title keywords against the rank table keys.
    Falls back to 0.3 (default) if no match is found.
    """
    if not influence_ranks:
        return 0.3

    # Build a normalized lookup: "ml_researcher" -> 0.85
    normalized_ranks = {}
    for key, value in influence_ranks.items():
        normalized_ranks[key.lower().replace(" ", "_").replace("-", "_")] = value

    # Try matching from title keywords
    title_lower = attendee.title.lower()
    best_match = 0.3

    title_role_map = {
        "researcher": "ml_researcher",
        "research": "ml_researcher",
        "scientist": "ml_researcher",
        "founder": "founder_ceo",
        "ceo": "founder_ceo",
        "cto": "founder_ceo",
        "vc": "vc_investor",
        "investor": "vc_investor",
        "partner": "vc_investor",
        "angel": "vc_investor",
        "senior": "senior_engineer",
        "staff": "senior_engineer",
        "principal": "senior_engineer",
        "lead": "senior_engineer",
        "product": "product_manager",
        "junior": "junior_developer",
        "intern": "junior_developer",
        "safety": "ai_safety_researcher",
        "community": "community_organizer",
        "organizer": "community_organizer",
        "journalist": "tech_journalist",
        "writer": "tech_journalist",
        "reporter": "tech_journalist",
        "podcaster": "tech_journalist",
    }

    for keyword, role_key in title_role_map.items():
        if keyword in title_lower:
            rank_value = normalized_ranks.get(role_key, 0.3)
            if rank_value > best_match:
                best_match = rank_value

    # Also try matching expertise areas against rank keys
    for area in attendee.expertise_areas:
        area_normalized = area.lower().replace(" ", "_").replace("-", "_")
        for rank_key, rank_value in normalized_ranks.items():
            if area_normalized in rank_key or rank_key in area_normalized:
                if rank_value > best_match:
                    best_match = rank_value

    return best_match


class AdmissionScoringEngine:
    """Computes the full admission score for a candidate.

    Uses Claude to analyze fit and diversity in parallel, then combines
    all components into the weighted admission formula. In mock mode,
    generates plausible random scores without API calls.
    """

    def __init__(self, claude_client: Any = None, mock_mode: bool = False) -> None:
        self.claude = claude_client
        self.mock_mode = mock_mode or os.getenv("BOUNCER_MOCK_MODE") == "1"

    async def score(
        self,
        attendee: AttendeeProfile,
        room_state: list[dict],
        orchestrator_context: str,
        bouncer_vibe: float,
        event_config: EventConfig,
    ) -> AdmissionScore:
        """Run all scoring components and combine into final score.

        Args:
            attendee: The candidate's static profile.
            room_state: List of dicts with current agent info (name, title, etc).
            orchestrator_context: String analysis from the Orchestrator.
            bouncer_vibe: Vibe score from the reaction analyzer (0.0-1.0).
            event_config: The active event configuration.

        Returns:
            AdmissionScore with all component scores and recommendation.
        """
        if self.mock_mode:
            return await self._mock_score(attendee, bouncer_vibe, event_config)

        # Run fit and diversity analysis in parallel
        fit_result, diversity_result = await asyncio.gather(
            self._compute_fit(attendee, room_state, orchestrator_context, event_config),
            self._compute_diversity(attendee, room_state, orchestrator_context, event_config),
        )
        fit_score, fit_reasoning = fit_result
        diversity_bonus, diversity_reasoning = diversity_result

        # Compute influence value from event config
        influence_value = _match_influence_rank(
            attendee, event_config.influence_ranks
        )

        # Note: perceived addition is computed separately by the bouncer flow,
        # not as part of the score() call, to allow proper UI sequencing.

        # Weighted combination
        total = AdmissionScore.compute_total(
            fit_score, diversity_bonus, influence_value, bouncer_vibe
        )

        recommendation = "ADMIT" if total >= 0.5 else "REJECT"

        score = AdmissionScore(
            attendee_id=attendee.id,
            fit_score=round(fit_score, 2),
            diversity_bonus=round(diversity_bonus, 2),
            influence_value=round(influence_value, 2),
            bouncer_vibe_score=round(bouncer_vibe, 2),
            total=round(total, 2),
            recommendation=recommendation,
        )

        logger.info(
            "Admission score for %s: fit=%.2f, diversity=%.2f, influence=%.2f, "
            "vibe=%.2f, total=%.2f -> %s",
            attendee.name,
            fit_score,
            diversity_bonus,
            influence_value,
            bouncer_vibe,
            total,
            recommendation,
        )

        return score

    async def _mock_score(
        self,
        attendee: AttendeeProfile,
        bouncer_vibe: float,
        event_config: EventConfig,
    ) -> AdmissionScore:
        """Generate plausible mock scores without API calls."""
        fit_score = round(random.uniform(0.4, 0.9), 2)
        diversity_bonus = round(random.uniform(0.3, 0.85), 2)
        influence_value = _match_influence_rank(attendee, event_config.influence_ranks)

        total = AdmissionScore.compute_total(
            fit_score, diversity_bonus, influence_value, bouncer_vibe
        )
        recommendation = "ADMIT" if total >= 0.5 else "REJECT"

        return AdmissionScore(
            attendee_id=attendee.id,
            fit_score=fit_score,
            diversity_bonus=diversity_bonus,
            influence_value=round(influence_value, 2),
            bouncer_vibe_score=round(bouncer_vibe, 2),
            total=round(total, 2),
            recommendation=recommendation,
        )

    async def _compute_fit(
        self,
        attendee: AttendeeProfile,
        room_state: list[dict],
        orchestrator_context: str,
        event_config: EventConfig,
    ) -> tuple[float, str]:
        """Run analyze_fit prompt through Claude."""
        prompt = _load_prompt(
            "analyze_fit",
            {
                "event_type": event_config.event_type,
                "event_description": getattr(event_config, "event_description", event_config.event_type),
                "room_composition": _format_room_composition(room_state),
                "orchestrator_context": orchestrator_context or "No orchestrator analysis available yet.",
                "attendee_name": attendee.name,
                "attendee_role": attendee.title,
                "attendee_company": attendee.company,
                "attendee_background": attendee.bio,
                "attendee_expertise": ", ".join(attendee.expertise_areas),
                "attendee_history": "First attendance",
                "attendee_rsvp_status": "Confirmed",
                "influence_ranks": _format_influence_ranks(event_config.influence_ranks),
            },
        )

        if not prompt or self.claude is None:
            return random.uniform(0.4, 0.9), "No analysis available"

        try:
            response = await self.claude.complete(prompt=prompt, model="claude-sonnet-4-6")
            return _parse_fit_response(response)
        except Exception:
            logger.exception("Fit analysis failed")
            return random.uniform(0.4, 0.9), "Analysis failed -- using estimate"

    async def _compute_diversity(
        self,
        attendee: AttendeeProfile,
        room_state: list[dict],
        orchestrator_context: str,
        event_config: EventConfig,
    ) -> tuple[float, str]:
        """Run analyze_diversity prompt through Claude."""
        prompt = _load_prompt(
            "analyze_diversity",
            {
                "event_type": event_config.event_type,
                "room_composition": _format_room_composition(room_state),
                "orchestrator_context": orchestrator_context or "No orchestrator analysis available yet.",
                "attendee_name": attendee.name,
                "attendee_role": attendee.title,
                "attendee_company": attendee.company,
                "attendee_background": attendee.bio,
                "attendee_expertise": ", ".join(attendee.expertise_areas),
            },
        )

        if not prompt or self.claude is None:
            return random.uniform(0.3, 0.85), "No analysis available"

        try:
            response = await self.claude.complete(prompt=prompt, model="claude-sonnet-4-6")
            return _parse_diversity_response(response)
        except Exception:
            logger.exception("Diversity analysis failed")
            return random.uniform(0.3, 0.85), "Analysis failed -- using estimate"

    async def _compute_perceived_addition(
        self,
        attendee: AttendeeProfile,
        room_state: list[dict],
        orchestrator_context: str,
        event_config: EventConfig,
    ) -> str:
        """Generate the perceived addition narrative via Claude."""
        prompt = _load_prompt(
            "perceived_addition",
            {
                "event_type": event_config.event_type,
                "event_description": getattr(event_config, "event_description", event_config.event_type),
                "room_composition": _format_room_composition(room_state),
                "orchestrator_context": orchestrator_context or "No orchestrator analysis available yet.",
                "attendee_name": attendee.name,
                "attendee_role": attendee.title,
                "attendee_company": attendee.company,
                "attendee_background": attendee.bio,
                "attendee_expertise": ", ".join(attendee.expertise_areas),
                "influence_ranks": _format_influence_ranks(event_config.influence_ranks),
            },
        )

        if not prompt or self.claude is None:
            return self._generate_mock_addition(attendee)

        try:
            response = await self.claude.complete(prompt=prompt, model="claude-sonnet-4-6")
            return _parse_perceived_addition(response)
        except Exception:
            logger.exception("Perceived addition generation failed")
            return self._generate_mock_addition(attendee)

    def _generate_mock_addition(self, attendee: AttendeeProfile) -> str:
        """Generate a plausible mock perceived addition narrative."""
        expertise_str = ", ".join(attendee.expertise_areas[:3])
        goals_str = attendee.goals[0] if attendee.goals else "networking"
        return (
            f"Brings {expertise_str} expertise from {attendee.company}. "
            f"Looking to {goals_str.lower()}. "
            f"Could add {attendee.personality_type.value} energy to the room."
        )
