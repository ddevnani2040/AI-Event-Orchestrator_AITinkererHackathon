"""Reaction analyzer -- Claude Vision analysis of the bouncer's facial expression.

When mock mode is active (or no photo bytes are provided), returns a random
vibe score between 0.3 and 0.8 for demo purposes.
"""

from __future__ import annotations

import logging
import os
import random
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class ReactionResult:
    """Result of analyzing the bouncer's facial expression."""

    vibe_score: float  # 0.0 to 1.0
    expression: str  # description of what was observed
    confidence: float  # 0.0 to 1.0, how confident the model is


def _load_prompt_template(template_name: str, variables: dict[str, str]) -> str:
    """Load a prompt template from the bouncer_advisor prompts directory.

    Reads the .md file and replaces {{variable}} placeholders with provided values.
    """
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


def _parse_reaction_response(text: str) -> ReactionResult:
    """Parse the structured response from Claude Vision.

    Expected format:
        VIBE_SCORE: 0.72
        EXPRESSION_DESCRIPTION: Raised eyebrows, slight lean forward...
        CONFIDENCE: 0.80
    """
    vibe_score = 0.5
    expression = "Unable to parse expression"
    confidence = 0.5

    for line in text.strip().split("\n"):
        line = line.strip()
        if line.upper().startswith("VIBE_SCORE:"):
            try:
                vibe_score = float(line.split(":", 1)[1].strip())
                vibe_score = max(0.0, min(1.0, vibe_score))
            except (ValueError, IndexError):
                pass
        elif line.upper().startswith("EXPRESSION_DESCRIPTION:"):
            expression = line.split(":", 1)[1].strip()
        elif line.upper().startswith("CONFIDENCE:"):
            try:
                confidence = float(line.split(":", 1)[1].strip())
                confidence = max(0.0, min(1.0, confidence))
            except (ValueError, IndexError):
                pass

    return ReactionResult(
        vibe_score=vibe_score,
        expression=expression,
        confidence=confidence,
    )


class ReactionAnalyzer:
    """Analyzes the bouncer's facial expression using Claude Vision.

    In mock mode or when no photo is available, returns a random vibe score
    between 0.3 and 0.8 to simulate gut reaction without camera hardware.
    """

    def __init__(self, claude_client: Any = None, mock_mode: bool = False) -> None:
        """Initialize the reaction analyzer.

        Args:
            claude_client: An instance with an analyze_image() async method.
                Expected signature:
                    async def analyze_image(image_bytes, prompt, model) -> str
                Can be None if always running in mock mode.
            mock_mode: If True, skip camera analysis entirely.
        """
        self.claude = claude_client
        self.mock_mode = mock_mode or os.getenv("BOUNCER_MOCK_MODE") == "1"

    async def analyze(
        self,
        photo_bytes: bytes | None,
        attendee_name: str,
        attendee_role: str = "",
        attendee_company: str = "",
    ) -> ReactionResult:
        """Analyze the bouncer's facial expression from a captured photo.

        Args:
            photo_bytes: JPEG bytes of the bouncer's face, or None.
            attendee_name: Name of the attendee being evaluated (for prompt context).
            attendee_role: Role/title of the attendee.
            attendee_company: Company of the attendee.

        Returns:
            ReactionResult with vibe_score, expression description, and confidence.
        """
        if self.mock_mode or photo_bytes is None:
            vibe = random.uniform(0.3, 0.8)
            logger.info(
                "Mock reaction for %s: vibe_score=%.2f", attendee_name, vibe
            )
            return ReactionResult(
                vibe_score=round(vibe, 2),
                expression="(mock mode -- no camera capture)",
                confidence=0.0,
            )

        if self.claude is None:
            logger.warning(
                "No Claude client available for vision analysis -- falling back to mock"
            )
            vibe = random.uniform(0.3, 0.8)
            return ReactionResult(
                vibe_score=round(vibe, 2),
                expression="(no Claude client -- mock fallback)",
                confidence=0.0,
            )

        # Build the prompt from the template
        prompt = _load_prompt_template(
            "analyze_reaction",
            {
                "attendee_name": attendee_name,
                "attendee_role": attendee_role or "Unknown",
                "attendee_company": attendee_company or "Unknown",
            },
        )

        try:
            # Call Claude Vision with the photo
            response_text = await self.claude.analyze_image(
                image_bytes=photo_bytes,
                prompt=prompt,
                model="claude-sonnet-4-6",
            )
            result = _parse_reaction_response(response_text)
            logger.info(
                "Reaction analysis for %s: vibe=%.2f, expression='%s', confidence=%.2f",
                attendee_name,
                result.vibe_score,
                result.expression,
                result.confidence,
            )
            return result

        except Exception:
            logger.exception("Claude Vision analysis failed -- falling back to mock")
            vibe = random.uniform(0.3, 0.8)
            return ReactionResult(
                vibe_score=round(vibe, 2),
                expression="(vision analysis failed -- mock fallback)",
                confidence=0.0,
            )
