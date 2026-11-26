"""
Zora Weather Tool
=================
Fetches current weather via wttr.in — no API key required.
Returns concise plain-text weather for any city.
"""

import logging

import httpx

from zora.tools.base_tool import BaseTool

logger = logging.getLogger(__name__)

_TIMEOUT = 8  # seconds


class WeatherTool(BaseTool):
    name        = "weather"
    description = (
        "Get current weather for a city or location. "
        "No API key required. "
        "Examples: 'London', 'New York', 'Mumbai', 'lat,lon'."
    )
    scope       = "general"
    parameters  = {
        "type": "object",
        "properties": {
            "location": {
                "type": "string",
                "description": "City name or 'latitude,longitude'",
            },
            "units": {
                "type": "string",
                "enum": ["metric", "imperial"],
                "default": "metric",
                "description": "Temperature units (metric=°C, imperial=°F)",
            },
        },
        "required": ["location"],
    }

    async def run(self, location: str, units: str = "metric") -> str:
        unit_flag = "m" if units == "metric" else "u"
        # wttr.in format=4 gives one-line summary
        # format=j1 gives full JSON; we use format=3 for compact readable text
        url = f"https://wttr.in/{location}?format=3&{unit_flag}"

        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
                resp = await client.get(url, follow_redirects=True)
                if resp.status_code == 200:
                    text = resp.text.strip()
                    if text and "Unknown location" not in text:
                        # Also fetch a 1-line forecast
                        url2 = f"https://wttr.in/{location}?format=%l:+%C+%t+(feels+%f)+Humidity:%h+Wind:%w&{unit_flag}"
                        resp2 = await client.get(url2, follow_redirects=True)
                        detail = resp2.text.strip() if resp2.status_code == 200 else ""
                        return f"[weather]\n  {text}\n  {detail}" if detail else f"[weather] {text}"
                    return f"[weather] No data for '{location}'."
                return f"[weather] Service unavailable (HTTP {resp.status_code})."
        except httpx.TimeoutException:
            return "[weather] Request timed out. Try again later."
        except Exception as exc:
            logger.error("weather error: %s", exc)
            return f"[weather error] {exc}"
