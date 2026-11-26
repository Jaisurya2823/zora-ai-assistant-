import logging
from typing import Any, Dict, List

from zora.tools.base_tool import BaseTool

logger = logging.getLogger(__name__)


class WebSearchTool(BaseTool):
    name = "web_search"
    description = (
        "Search the web for current information using DuckDuckGo. "
        "Use for recent events, facts, prices, or anything that may have changed. "
        "Returns top results with title, URL, and snippet."
    )
    scope = "general"

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Search query",
                },
                "max_results": {
                    "type": "integer",
                    "description": "Number of results to return (default 5, max 10)",
                },
            },
            "required": ["query"],
        }

    async def run(self, query: str, max_results: int = 5) -> str:
        # Package was renamed from duckduckgo_search → ddgs
        DDGS = None
        try:
            from ddgs import DDGS  # type: ignore[no-redef]
        except ImportError:
            try:
                from duckduckgo_search import DDGS  # type: ignore[no-redef]
            except ImportError:
                return (
                    "Web search unavailable — install with:\n"
                    "  uv pip install ddgs"
                )

        max_results = min(int(max_results), 10)
        try:
            with DDGS() as ddgs:
                results: List[Dict] = list(
                    ddgs.text(query, max_results=max_results)
                )
        except Exception as exc:
            logger.warning("DuckDuckGo search failed: %s", exc)
            return f"Search failed: {exc}"

        if not results:
            return f"No results found for: {query}"

        lines = []
        for i, r in enumerate(results, 1):
            title = r.get("title", "")
            url = r.get("href", r.get("url", ""))
            body = r.get("body", r.get("snippet", ""))[:300]
            lines.append(f"{i}. **{title}**\n   {url}\n   {body}")

        return "\n\n".join(lines)
