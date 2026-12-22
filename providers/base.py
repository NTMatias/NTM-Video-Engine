from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from typing import Any


def extract_json_object(raw_text: str) -> dict[str, Any] | None:
    """Extract and parse the first valid JSON object from an LLM response."""
    if not raw_text:
        return None
    text = raw_text.strip()

    # Strip ```json ... ``` or ``` ... ``` fences if present
    fence_match = re.search(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL | re.IGNORECASE)
    if fence_match:
        text = fence_match.group(1).strip()

    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        pass

    # Fallback: locate outermost braces
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            parsed = json.loads(text[start : end + 1])
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            return None
    return None


class AIProvider(ABC):
    """Abstract contract for structured JSON generation providers."""

    name: str = "base"

    @abstractmethod
    def is_available(self) -> bool:
        """Return True when this provider is configured and ready to serve."""

    @abstractmethod
    def generate_json(
        self,
        prompt: str,
        schema_hint: str,
        system_prompt: str = "",
    ) -> dict[str, Any] | None:
        """Generate a JSON object matching schema_hint, or return None on failure."""
