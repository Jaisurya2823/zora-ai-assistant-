from abc import ABC, abstractmethod
from typing import List, Dict, Any, Optional, Tuple


class LLMProvider(ABC):

    @abstractmethod
    async def generate(
        self,
        messages: List[Dict[str, Any]],
        *,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        timeout: float = 60.0,
    ) -> str: ...

    async def generate_with_tools(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        *,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        timeout: float = 60.0,
    ) -> Tuple[str, Optional[List[Dict[str, Any]]]]:
        """
        Returns (text, tool_calls) where tool_calls is a list like:
          [{"id": "...", "name": "tool_name", "arguments": {...}}, ...]
        or None if no tool calls were made.

        Default implementation falls back to plain generate() (no tools).
        Override in subclasses that support native function calling.
        """
        text = await self.generate(
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=timeout,
        )
        return text, None

    @property
    @abstractmethod
    def name(self) -> str: ...

    @property
    def is_available(self) -> bool:
        return True
