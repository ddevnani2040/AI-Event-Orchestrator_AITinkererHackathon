"""Bouncer flow coordinator -- runs the complete admission sequence for one attendee.

The flow:
    1. Display attendee profile on the bouncer screen
    2. Show perceived addition to the room
    3. Start camera capture (configurable delay)
    4. Analyze facial reaction
    5. Compute admission score
    6. Show recommendation
    7. Wait for user decision (Admit / Reject)
    8. Return the decision

This module coordinates the webcam, reaction analyzer, and scoring engine
into a single coherent sequence.
"""

from __future__ import annotations

import asyncio
import logging
import os
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional

from src.bouncer.reaction_analyzer import ReactionAnalyzer, ReactionResult
from src.bouncer.scoring_engine import AdmissionScoringEngine
from src.bouncer.webcam import WebcamCapture
from src.models.attendee import AttendeeProfile
from src.models.event import EventConfig
from src.models.scoring import AdmissionScore

logger = logging.getLogger(__name__)


@dataclass
class BouncerDecision:
    """The result of a bouncer decision on one attendee."""

    attendee_id: str
    attendee_name: str
    decision: str  # "ADMIT" or "REJECT"
    admission_score: AdmissionScore
    reaction: ReactionResult
    perceived_addition: str
    timestamp: datetime = field(default_factory=datetime.now)
    tick: int = 0

    def to_dict(self) -> dict[str, Any]:
        """Serialize for persistence."""
        return {
            "attendee_id": self.attendee_id,
            "attendee_name": self.attendee_name,
            "decision": self.decision,
            "admission_score": self.admission_score.to_dict(),
            "reaction": {
                "vibe_score": self.reaction.vibe_score,
                "expression": self.reaction.expression,
                "confidence": self.reaction.confidence,
            },
            "perceived_addition": self.perceived_addition,
            "timestamp": self.timestamp.isoformat(),
            "tick": self.tick,
        }


class BouncerFlow:
    """Runs the complete bouncer admission flow for one attendee.

    Coordinates webcam capture, reaction analysis, scoring, and presentation
    to the user. The flow emits events to the UI via callbacks, allowing the
    Textual app to update the screen as each phase completes.
    """

    def __init__(
        self,
        webcam: WebcamCapture,
        reaction_analyzer: ReactionAnalyzer,
        scoring_engine: AdmissionScoringEngine,
        event_config: EventConfig,
        mock_mode: bool = False,
    ) -> None:
        self.webcam = webcam
        self.reaction_analyzer = reaction_analyzer
        self.scoring_engine = scoring_engine
        self.event_config = event_config
        self.mock_mode = mock_mode or os.getenv("BOUNCER_MOCK_MODE") == "1"

        # Callbacks for UI updates -- set by the app
        self.on_profile_displayed: Optional[Any] = None
        self.on_addition_ready: Optional[Any] = None
        self.on_capturing: Optional[Any] = None
        self.on_reaction_ready: Optional[Any] = None
        self.on_score_ready: Optional[Any] = None

        # State for current evaluation
        self._current_attendee: Optional[AttendeeProfile] = None
        self._current_score: Optional[AdmissionScore] = None
        self._current_reaction: Optional[ReactionResult] = None
        self._current_addition: str = ""
        self._decision_event: asyncio.Event = asyncio.Event()
        self._decision: str = ""

        # Decision history
        self.decisions: list[BouncerDecision] = []

    @property
    def current_attendee(self) -> Optional[AttendeeProfile]:
        """The attendee currently being evaluated, or None."""
        return self._current_attendee

    @property
    def current_score(self) -> Optional[AdmissionScore]:
        """The current admission score, or None if not yet computed."""
        return self._current_score

    @property
    def current_reaction(self) -> Optional[ReactionResult]:
        """The current reaction result, or None if not yet analyzed."""
        return self._current_reaction

    @property
    def current_addition(self) -> str:
        """The perceived addition narrative for the current attendee."""
        return self._current_addition

    @property
    def is_waiting_for_decision(self) -> bool:
        """Whether the flow is waiting for the user to press Admit or Reject."""
        return (
            self._current_attendee is not None
            and self._current_score is not None
            and not self._decision_event.is_set()
        )

    async def present_attendee(
        self,
        attendee: AttendeeProfile,
        room_state: list[dict],
        orchestrator_context: str,
        tick: int = 0,
    ) -> BouncerDecision:
        """Run the complete bouncer admission flow for one attendee.

        This is the main entry point. It presents the attendee, captures the
        bouncer's reaction, computes the score, and waits for the user's
        decision.

        Args:
            attendee: The candidate to evaluate.
            room_state: Current agents in the room (list of info dicts).
            orchestrator_context: Analysis text from the Orchestrator.
            tick: Current simulation tick.

        Returns:
            BouncerDecision with the user's final decision and all scores.
        """
        # Reset state
        self._current_attendee = attendee
        self._current_score = None
        self._current_reaction = None
        self._current_addition = ""
        self._decision_event.clear()
        self._decision = ""

        logger.info("Presenting attendee: %s (%s @ %s)", attendee.name, attendee.title, attendee.company)

        # Phase 1: Display profile
        if self.on_profile_displayed:
            self.on_profile_displayed(attendee)

        # Phase 2: Start camera capture in parallel with perceived addition generation
        capture_task = asyncio.create_task(self.webcam.capture())

        # Notify that camera is capturing
        if self.on_capturing:
            self.on_capturing()

        # Compute perceived addition (async for real mode, sync for mock)
        if self.mock_mode:
            photo_bytes = await capture_task
            self._current_addition = self.scoring_engine._generate_mock_addition(attendee)
        else:
            addition_task = asyncio.create_task(
                self.scoring_engine._compute_perceived_addition(
                    attendee, room_state, orchestrator_context, self.event_config,
                )
            )
            photo_bytes, perceived_addition = await asyncio.gather(
                capture_task, addition_task,
            )
            self._current_addition = perceived_addition

        # Phase 3: Display the perceived addition narrative
        if self.on_addition_ready:
            self.on_addition_ready(self._current_addition)

        # Phase 4: Analyze bouncer's facial reaction from camera capture
        reaction = await self.reaction_analyzer.analyze(
            photo_bytes=photo_bytes,
            attendee_name=attendee.name,
            attendee_role=attendee.title,
            attendee_company=attendee.company,
        )
        self._current_reaction = reaction

        if self.on_reaction_ready:
            self.on_reaction_ready(reaction)

        # Phase 5: Compute admission score with actual vibe from reaction
        final_score = await self.scoring_engine.score(
            attendee=attendee,
            room_state=room_state,
            orchestrator_context=orchestrator_context,
            bouncer_vibe=reaction.vibe_score,
            event_config=self.event_config,
        )
        self._current_score = final_score

        if self.on_score_ready:
            self.on_score_ready(final_score)

        logger.info(
            "Score for %s: %.2f -> %s (waiting for user decision)",
            attendee.name,
            final_score.total,
            final_score.recommendation,
        )

        # Phase 6: Wait for user decision
        await self._decision_event.wait()

        # Build the decision record
        decision = BouncerDecision(
            attendee_id=attendee.id,
            attendee_name=attendee.name,
            decision=self._decision,
            admission_score=final_score,
            reaction=reaction,
            perceived_addition=self._current_addition,
            tick=tick,
        )
        self.decisions.append(decision)

        logger.info("Decision for %s: %s", attendee.name, self._decision)

        # Reset state
        self._current_attendee = None
        self._current_score = None
        self._current_reaction = None
        self._current_addition = ""

        return decision

    def submit_decision(self, decision: str) -> None:
        """Submit the bouncer's decision (called from the UI).

        Args:
            decision: "ADMIT" or "REJECT"
        """
        if decision not in ("ADMIT", "REJECT"):
            logger.warning("Invalid decision: %s (must be ADMIT or REJECT)", decision)
            return

        if not self.is_waiting_for_decision:
            logger.warning("No attendee waiting for decision")
            return

        self._decision = decision
        self._decision_event.set()

    def clear_current(self) -> None:
        """Clear the current evaluation state without making a decision.

        Used when the flow needs to be interrupted (e.g., app shutdown).
        """
        self._current_attendee = None
        self._current_score = None
        self._current_reaction = None
        self._current_addition = ""
        self._decision = "REJECT"  # default to reject on interrupt
        self._decision_event.set()
