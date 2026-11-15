"""Provider adapter interface."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class ProviderError(Exception):
    """Typed provider failure."""
    def __init__(self, message: str, *, status_code: int | None = None, provider: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.provider = provider


class ProviderAdapter(ABC):
    @abstractmethod
    def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]], **kwargs) -> dict[str, Any]:
        """Return dict with either content or tool_calls.

        Expected return keys:
        - role: assistant
        - content: str | None
        - tool_calls: list[{id, name, arguments: dict}]
        """
        raise NotImplementedError
