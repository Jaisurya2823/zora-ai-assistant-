"""
Zora Reminders Tool
===================
SQLite-backed reminders with natural language time parsing.

Operations:
  reminder_add    — set a reminder ("in 30 minutes", "tomorrow at 9am")
  reminder_list   — list upcoming / all reminders
  reminder_delete — cancel a reminder by id

Background scheduler checks every minute and fires due reminders.
"""

import logging
import time
from typing import Optional

from zora.tools.base_tool import BaseTool

logger = logging.getLogger(__name__)


# ── DB schema (called once from db/manager.py) ────────────────────────────────

REMINDERS_SCHEMA = """
CREATE TABLE IF NOT EXISTS reminders (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    message     TEXT NOT NULL,
    due_at      REAL NOT NULL,
    fired       INTEGER DEFAULT 0,
    created_at  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reminders_due ON reminders(due_at, fired);
"""


# ── Helpers ───────────────────────────────────────────────────────────────────

def _parse_time(when: str) -> Optional[float]:
    """Parse natural-language time to Unix timestamp. Returns None on failure."""
    try:
        import dateparser
        dt = dateparser.parse(
            when,
            settings={
                "PREFER_DATES_FROM": "future",
                "RETURN_AS_TIMEZONE_AWARE": False,
            },
        )
        if dt is None:
            return None
        return dt.timestamp()
    except ImportError:
        # dateparser not installed — try simple offsets
        return _parse_simple(when)


def _parse_simple(when: str) -> Optional[float]:
    """
    Minimal parser when dateparser is unavailable.
    Handles: "in N minutes", "in N hours", "in N days",
             "tomorrow", "in N seconds".
    """
    import re
    now = time.time()
    w = when.lower().strip()

    m = re.match(r"in\s+(\d+)\s+(second|minute|hour|day)s?", w)
    if m:
        n = int(m.group(1))
        unit = m.group(2)
        multiplier = {"second": 1, "minute": 60, "hour": 3600, "day": 86400}[unit]
        return now + n * multiplier

    if w in ("tomorrow", "tomorrow morning"):
        import datetime
        tomorrow = datetime.date.today() + datetime.timedelta(days=1)
        dt = datetime.datetime.combine(tomorrow, datetime.time(9, 0))
        return dt.timestamp()

    return None


def _fmt_ts(ts: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))


# ── Tools ─────────────────────────────────────────────────────────────────────

class ReminderAddTool(BaseTool):
    name        = "reminder_add"
    description = (
        "Set a reminder. 'when' accepts natural language like "
        "'in 30 minutes', 'tomorrow at 9am', 'next Monday at 3pm'."
    )
    scope       = "general"
    parameters  = {
        "type": "object",
        "properties": {
            "message": {
                "type": "string",
                "description": "What to remind about",
            },
            "when": {
                "type": "string",
                "description": "When to trigger (e.g. 'in 1 hour', 'tomorrow at 9am')",
            },
        },
        "required": ["message", "when"],
    }

    def __init__(self, db) -> None:
        self._db = db

    async def run(self, message: str, when: str) -> str:
        due_ts = _parse_time(when)
        if due_ts is None:
            return (
                f"[reminder_add] Could not parse time '{when}'. "
                "Try 'in 30 minutes', 'tomorrow at 9am', etc."
            )

        if due_ts <= time.time():
            return "[reminder_add] That time is in the past. Use a future time."

        try:
            conn = self._db.get_connection()
            cur = conn.execute(
                "INSERT INTO reminders (message, due_at, created_at) VALUES (?, ?, ?)",
                (message.strip(), due_ts, time.time()),
            )
            conn.commit()
            rid = cur.lastrowid
            return (
                f"[reminder_add] Reminder #{rid} set for {_fmt_ts(due_ts)}: "
                f"\"{message}\""
            )
        except Exception as exc:
            logger.error("reminder_add error: %s", exc)
            return f"[reminder_add error] {exc}"


class ReminderListTool(BaseTool):
    name        = "reminder_list"
    description = "List upcoming (and optionally all past) reminders."
    scope       = "general"
    parameters  = {
        "type": "object",
        "properties": {
            "include_fired": {
                "type": "boolean",
                "default": False,
                "description": "If true, also show already-fired reminders",
            },
            "limit": {
                "type": "integer",
                "default": 10,
            },
        },
        "required": [],
    }

    def __init__(self, db) -> None:
        self._db = db

    async def run(self, include_fired: bool = False, limit: int = 10) -> str:
        try:
            conn = self._db.get_connection()
            if include_fired:
                rows = conn.execute(
                    "SELECT id, message, due_at, fired FROM reminders "
                    "ORDER BY due_at ASC LIMIT ?",
                    (limit,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, message, due_at, fired FROM reminders "
                    "WHERE fired = 0 ORDER BY due_at ASC LIMIT ?",
                    (limit,),
                ).fetchall()

            if not rows:
                return "[reminder_list] No upcoming reminders."

            lines = []
            now = time.time()
            for r in rows:
                status = "✓ fired" if r["fired"] else (
                    "⚠ overdue" if r["due_at"] < now else "⏰ pending"
                )
                lines.append(
                    f"  #{r['id']}  [{status}]  {_fmt_ts(r['due_at'])}  "
                    f"\"{r['message']}\""
                )

            return f"[reminder_list] {len(rows)} reminder(s):\n" + "\n".join(lines)
        except Exception as exc:
            logger.error("reminder_list error: %s", exc)
            return f"[reminder_list error] {exc}"


class ReminderDeleteTool(BaseTool):
    name        = "reminder_delete"
    description = "Cancel / delete a reminder by ID."
    scope       = "general"
    parameters  = {
        "type": "object",
        "properties": {
            "reminder_id": {
                "type": "integer",
                "description": "Reminder ID (from reminder_list)",
            },
        },
        "required": ["reminder_id"],
    }

    def __init__(self, db) -> None:
        self._db = db

    async def run(self, reminder_id: int) -> str:
        try:
            conn = self._db.get_connection()
            cur = conn.execute(
                "DELETE FROM reminders WHERE id = ?", (reminder_id,)
            )
            conn.commit()
            if cur.rowcount == 0:
                return f"[reminder_delete] Reminder #{reminder_id} not found."
            return f"[reminder_delete] Reminder #{reminder_id} cancelled."
        except Exception as exc:
            logger.error("reminder_delete error: %s", exc)
            return f"[reminder_delete error] {exc}"


# ── Checker (called by BackgroundScheduler) ───────────────────────────────────

async def check_due_reminders(db, notify_fn=None) -> list[dict]:
    """
    Mark due reminders as fired and return them.
    notify_fn(reminder_dict) is called for each one if provided.
    """
    fired = []
    try:
        conn = db.get_connection()
        now = time.time()
        rows = conn.execute(
            "SELECT id, message, due_at FROM reminders "
            "WHERE fired = 0 AND due_at <= ?",
            (now,),
        ).fetchall()
        for r in rows:
            conn.execute(
                "UPDATE reminders SET fired = 1 WHERE id = ?", (r["id"],)
            )
            fired.append(dict(r))
        if fired:
            conn.commit()
            for r in fired:
                logger.info("Reminder fired: #%d %s", r["id"], r["message"])
                if notify_fn:
                    await notify_fn(r)
    except Exception as exc:
        logger.error("check_due_reminders error: %s", exc)
    return fired
