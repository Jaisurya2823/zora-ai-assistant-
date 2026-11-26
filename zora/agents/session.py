import asyncio
import json
import logging
from typing import List, Dict, Any, Optional

from zora.db.manager import ZoraDB
from zora.agents.session_repair import repair_tool_use_result_pairing

logger = logging.getLogger(__name__)

_LOCKS: Dict[str, asyncio.Lock] = {}


def get_session_lock(session_id: str) -> asyncio.Lock:
    """One asyncio.Lock per session — prevents concurrent writes to the same session."""
    if session_id not in _LOCKS:
        _LOCKS[session_id] = asyncio.Lock()
    return _LOCKS[session_id]


class SessionManager:
    """Manages conversation history in SQLite."""

    def __init__(self, db: ZoraDB) -> None:
        self._db = db

    def load_session(self, session_id: str) -> List[Dict[str, Any]]:
        conn = self._db.get_connection()
        rows = conn.execute(
            "SELECT role, content FROM sessions WHERE session_id=? ORDER BY rowid",
            (session_id,),
        ).fetchall()
        messages = [{"role": r["role"], "content": r["content"]} for r in rows]
        if messages:
            report = repair_tool_use_result_pairing(messages)
            if report["repaired"]:
                self.overwrite_session(session_id, report["messages"])
            return report["messages"]
        return messages

    def append_message(self, session_id: str, role: str, content: str) -> None:
        conn = self._db.get_connection()
        conn.execute(
            "INSERT INTO sessions(session_id, role, content) VALUES (?,?,?)",
            (session_id, role, content),
        )
        conn.commit()

    def overwrite_session(
        self, session_id: str, messages: List[Dict[str, Any]]
    ) -> None:
        conn = self._db.get_connection()
        conn.execute("DELETE FROM sessions WHERE session_id=?", (session_id,))
        for m in messages:
            conn.execute(
                "INSERT INTO sessions(session_id, role, content) VALUES (?,?,?)",
                (session_id, m["role"], m.get("content", "")),
            )
        conn.commit()

    def clear_session(self, session_id: str) -> None:
        conn = self._db.get_connection()
        conn.execute("DELETE FROM sessions WHERE session_id=?", (session_id,))
        conn.commit()

    def get_meta(self, key: str) -> Optional[str]:
        conn = self._db.get_connection()
        row = conn.execute(
            "SELECT value FROM meta WHERE key=?", (key,)
        ).fetchone()
        return row["value"] if row else None

    def set_meta(self, key: str, value: str) -> None:
        conn = self._db.get_connection()
        conn.execute(
            """INSERT INTO meta(key, value)
               VALUES (?,?)
               ON CONFLICT(key) DO UPDATE SET
                   value=excluded.value,
                   updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')""",
            (key, value),
        )
        conn.commit()

    def delete_meta(self, key: str) -> None:
        conn = self._db.get_connection()
        conn.execute("DELETE FROM meta WHERE key=?", (key,))
        conn.commit()
