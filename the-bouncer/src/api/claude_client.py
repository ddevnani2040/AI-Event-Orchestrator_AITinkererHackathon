"""Thin async wrapper around the Anthropic SDK.

Model routing (Sonnet for reasoning, Haiku for everything else):
  - REASONING (Sonnet): Agent evaluate+act, conversations, orchestrator analysis
  - FAST (Haiku): Agent perceive+reflect, DJ, Monitor
  - VISION (Haiku): Photo analysis (not used without camera)
"""

from __future__ import annotations

import logging
import os
from enum import Enum
from typing import Any, Optional

import anthropic

logger = logging.getLogger(__name__)


class ModelTier(Enum):
    """Model routing tiers. Each task type maps to a specific model."""

    REASONING = "claude-sonnet-4-6"
    FAST = "claude-haiku-4-5-20251001"
    VISION = "claude-haiku-4-5-20251001"


# Default max tokens per tier
_DEFAULT_MAX_TOKENS = {
    ModelTier.REASONING: 4096,
    ModelTier.FAST: 2048,
    ModelTier.VISION: 4096,
}


class ClaudeClient:
    """Async Claude API client with model-tier routing.

    Usage:
        client = ClaudeClient()
        response = await client.complete(
            tier=ModelTier.FAST,
            system="You are a helpful assistant.",
            messages=[{"role": "user", "content": "Hello!"}],
        )
    """

    def __init__(self, api_key: Optional[str] = None) -> None:
        """Initialize the client.

        Args:
            api_key: Anthropic API key. Falls back to ANTHROPIC_API_KEY env var.
        """
        self._api_key = api_key or os.environ.get("ANTHROPIC_API_KEY", "")
        if not self._api_key:
            logger.warning(
                "No ANTHROPIC_API_KEY found. API calls will fail unless "
                "BOUNCER_MOCK_MODE is enabled."
            )
        self._client = anthropic.AsyncAnthropic(api_key=self._api_key)
        self._mock_mode = os.environ.get("BOUNCER_MOCK_MODE", "0") == "1"
        self._call_count = 0

    @property
    def mock_mode(self) -> bool:
        """Whether the client is operating in mock mode (no real API calls)."""
        return self._mock_mode

    @property
    def call_count(self) -> int:
        """Total number of API calls made by this client."""
        return self._call_count

    async def complete(
        self,
        tier: ModelTier,
        system: str,
        messages: list[dict[str, Any]],
        max_tokens: Optional[int] = None,
        temperature: float = 0.7,
    ) -> str:
        """Send a completion request to Claude.

        Args:
            tier: Which model tier to use (determines the model ID).
            system: System prompt.
            messages: Conversation messages in Anthropic API format.
            max_tokens: Max tokens in response. Uses tier default if not set.
            temperature: Sampling temperature (0.0 - 1.0).

        Returns:
            The text content of Claude's response.
        """
        if self._mock_mode:
            return self._mock_response(tier, system, messages)

        model = tier.value
        tokens = max_tokens or _DEFAULT_MAX_TOKENS[tier]

        logger.debug(
            "Claude API call: model=%s, system_len=%d, messages=%d, max_tokens=%d",
            model,
            len(system),
            len(messages),
            tokens,
        )

        response = await self._client.messages.create(
            model=model,
            max_tokens=tokens,
            system=system,
            messages=messages,
            temperature=temperature,
        )

        self._call_count += 1

        # Extract text from the response content blocks
        text_parts = []
        for block in response.content:
            if block.type == "text":
                text_parts.append(block.text)

        result = "\n".join(text_parts)
        logger.debug(
            "Claude API response: model=%s, tokens_used=%d/%d",
            model,
            response.usage.output_tokens,
            tokens,
        )
        return result

    async def complete_with_vision(
        self,
        system: str,
        messages: list[dict[str, Any]],
        max_tokens: Optional[int] = None,
        temperature: float = 0.7,
    ) -> str:
        """Send a vision request to Claude (Sonnet) for photo analysis.

        This is a convenience wrapper that always uses ModelTier.VISION.

        Args:
            system: System prompt.
            messages: Messages including image content blocks.
            max_tokens: Max tokens in response.
            temperature: Sampling temperature.

        Returns:
            The text content of Claude's response.
        """
        return await self.complete(
            tier=ModelTier.VISION,
            system=system,
            messages=messages,
            max_tokens=max_tokens,
            temperature=temperature,
        )

    def _mock_response(
        self,
        tier: ModelTier,
        system: str,
        messages: list[dict[str, Any]],
    ) -> str:
        """Generate a mock response for testing without API calls."""
        self._call_count += 1
        last_msg = ""
        if messages:
            last = messages[-1]
            if isinstance(last.get("content"), str):
                last_msg = last["content"][:100]
            elif isinstance(last.get("content"), list):
                for block in last["content"]:
                    if isinstance(block, dict) and block.get("type") == "text":
                        last_msg = block["text"][:100]
                        break

        return (
            f"[MOCK {tier.name}] Responding to: {last_msg}... "
            f"(system prompt length: {len(system)})"
        )

    async def close(self) -> None:
        """Clean up the underlying HTTP client."""
        await self._client.close()
