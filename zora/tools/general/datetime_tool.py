from datetime import datetime, timezone, timedelta
from typing import Any, Dict, Optional
import zoneinfo

from zora.tools.base_tool import BaseTool


class DateTimeTool(BaseTool):
    name = "get_datetime"
    description = (
        "Get the current date and time. "
        "Optionally specify a timezone (e.g. 'Asia/Kolkata', 'US/Eastern', 'UTC'). "
        "Returns formatted date, time, weekday, and Unix timestamp."
    )
    scope = "general"

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "timezone": {
                    "type": "string",
                    "description": "Timezone name (default: UTC). E.g. 'Asia/Kolkata'",
                }
            },
            "required": [],
        }

    async def run(self, timezone: str = "UTC") -> str:
        try:
            tz = zoneinfo.ZoneInfo(timezone)
        except Exception:
            tz = zoneinfo.ZoneInfo("UTC")
            timezone = "UTC (invalid tz provided)"

        now = datetime.now(tz)
        return (
            f"Date: {now.strftime('%A, %d %B %Y')}\n"
            f"Time: {now.strftime('%H:%M:%S %Z')}\n"
            f"Timezone: {timezone}\n"
            f"Unix timestamp: {int(now.timestamp())}"
        )
