from abc import ABC, abstractmethod
from typing import Any, Dict


class BaseTool(ABC):
    """Base class for all Zora tools."""

    name: str = ""
    description: str = ""
    scope: str = "general"  # "general" or "agent:<id>"

    @property
    def parameters(self) -> Dict[str, Any]:
        return {"type": "object", "properties": {}, "required": []}

    @abstractmethod
    async def run(self, **kwargs) -> Any: ...

    def to_schema(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "parameters": self.parameters,
        }
