import importlib
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from zora.tools.base_tool import BaseTool

logger = logging.getLogger(__name__)


class ToolRegistry:
    """
    Auto-discovers all BaseTool subclasses from zora/tools/general/.
    Safe: discovery errors are non-fatal.
    """

    def __init__(self) -> None:
        self._tools: Dict[str, BaseTool] = {}

    def discover(self) -> int:
        """Scan tools/general/ and register all BaseTool subclasses."""
        tools_path = Path(__file__).parent
        skip = {"__init__.py", "base_tool.py", "registry.py"}
        count = 0

        for py_file in tools_path.rglob("*.py"):
            if py_file.name in skip or py_file.name.startswith("_"):
                continue
            rel = py_file.relative_to(tools_path.parent.parent)  # relative to package root
            module_name = str(rel).replace("\\", ".").replace("/", ".")[:-3]
            try:
                module = importlib.import_module(module_name)
                for attr_name in dir(module):
                    attr = getattr(module, attr_name)
                    try:
                        if (
                            isinstance(attr, type)
                            and issubclass(attr, BaseTool)
                            and attr is not BaseTool
                            and attr.name
                        ):
                            instance = attr()
                            self._tools[instance.name] = instance
                            logger.debug("ToolRegistry: registered '%s'", instance.name)
                            count += 1
                    except Exception:
                        pass
            except Exception as exc:
                logger.debug("ToolRegistry: could not load %s: %s", py_file.name, exc)

        return count

    def get(self, name: str) -> Optional[BaseTool]:
        return self._tools.get(name)

    def list_all(self) -> List[str]:
        return list(self._tools.keys())

    def all_schemas(self) -> List[Dict[str, Any]]:
        return [t.to_schema() for t in self._tools.values()]
