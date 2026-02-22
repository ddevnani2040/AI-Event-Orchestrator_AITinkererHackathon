"""Prompt loader — reads Markdown templates from per-agent prompt directories.

Each agent type has a prompts/ directory under src/agents/{agent_type}/prompts/
containing .md files that serve as system prompt templates. This loader reads
those files and fills {{template_vars}} using simple string replacement.

Example:
    loader = PromptLoader()
    prompt = loader.load("attendee", "perceive", {
        "agent_name": "Sarah Chen",
        "interests": "LLMs, AI Safety",
        "room_state": "...",
    })
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# Base directory for all agent prompt templates
_AGENTS_DIR = Path(__file__).parent.parent / "agents"


class PromptLoader:
    """Loads and fills prompt templates from the agents/ directory tree.

    Prompt files are cached after first read for performance. Cache can
    be cleared manually if templates are edited during development.
    """

    def __init__(self, agents_dir: Optional[Path] = None) -> None:
        """Initialize the loader.

        Args:
            agents_dir: Override the default agents directory. Useful for testing.
        """
        self._agents_dir = agents_dir or _AGENTS_DIR
        self._cache: dict[str, str] = {}

    def load(
        self,
        agent_type: str,
        prompt_name: str,
        variables: Optional[dict[str, str]] = None,
    ) -> str:
        """Load a prompt template and fill in variables.

        Args:
            agent_type: The agent type directory name (e.g. "attendee", "dj").
            prompt_name: The prompt file name without extension (e.g. "perceive").
            variables: Dictionary of {{key}} -> value replacements.

        Returns:
            The filled prompt string.

        Raises:
            FileNotFoundError: If the prompt template file does not exist.
        """
        cache_key = f"{agent_type}/{prompt_name}"

        if cache_key not in self._cache:
            template_path = (
                self._agents_dir / agent_type / "prompts" / f"{prompt_name}.md"
            )
            if not template_path.exists():
                raise FileNotFoundError(
                    f"Prompt template not found: {template_path}"
                )
            self._cache[cache_key] = template_path.read_text(encoding="utf-8")
            logger.debug("Loaded prompt template: %s", template_path)

        template = self._cache[cache_key]

        if variables:
            for key, value in variables.items():
                placeholder = "{{" + key + "}}"
                template = template.replace(placeholder, str(value))

        return template

    def load_raw(self, agent_type: str, prompt_name: str) -> str:
        """Load a prompt template without filling any variables.

        Args:
            agent_type: The agent type directory name.
            prompt_name: The prompt file name without extension.

        Returns:
            The raw template string with {{placeholders}} intact.
        """
        return self.load(agent_type, prompt_name, variables=None)

    def clear_cache(self) -> None:
        """Clear the template cache. Useful during development when editing templates."""
        self._cache.clear()
        logger.debug("Prompt template cache cleared")

    def list_templates(self, agent_type: str) -> list[str]:
        """List available prompt templates for an agent type.

        Args:
            agent_type: The agent type directory name.

        Returns:
            List of template names (without .md extension).
        """
        prompts_dir = self._agents_dir / agent_type / "prompts"
        if not prompts_dir.exists():
            return []
        return sorted(p.stem for p in prompts_dir.glob("*.md"))
