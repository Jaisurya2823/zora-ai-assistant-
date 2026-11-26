import uuid
import logging
from typing import List, Dict, Any, Optional

from zora.db.manager import ZoraDB

logger = logging.getLogger(__name__)


class FactStore:
    """Persistent semantic fact storage backed by SQLite."""

    def __init__(self, db: ZoraDB) -> None:
        self._db = db

    def add(
        self,
        subject: str,
        predicate: str,
        obj: str,
        confidence: float = 0.7,
        source: str = "stated",
    ) -> str:
        fact_id = str(uuid.uuid4())
        conn = self._db.get_connection()
        conn.execute(
            """INSERT INTO facts(id, subject, predicate, object, confidence, source)
               VALUES (?,?,?,?,?,?)""",
            (fact_id, subject, predicate, obj, confidence, source),
        )
        conn.commit()
        return fact_id

    def update(self, fact_id: str, new_obj: str, confidence: float = 0.85) -> bool:
        conn = self._db.get_connection()
        cur = conn.execute(
            """UPDATE facts
               SET object=?, confidence=?,
                   updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
               WHERE id=? AND status='active'""",
            (new_obj, confidence, fact_id),
        )
        conn.commit()
        return cur.rowcount > 0

    def delete(self, fact_id: str) -> bool:
        conn = self._db.get_connection()
        cur = conn.execute(
            "UPDATE facts SET status='deleted' WHERE id=?", (fact_id,)
        )
        conn.commit()
        return cur.rowcount > 0

    def get_all_active(self, limit: int = 30) -> List[Dict[str, Any]]:
        conn = self._db.get_connection()
        rows = conn.execute(
            """SELECT id, subject, predicate, object, confidence, source
               FROM facts WHERE status='active'
               ORDER BY confidence DESC LIMIT ?""",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    def search(self, query: str, limit: int = 10) -> List[Dict[str, Any]]:
        conn = self._db.get_connection()
        pattern = f"%{query}%"
        rows = conn.execute(
            """SELECT id, subject, predicate, object, confidence
               FROM facts
               WHERE status='active'
                 AND (subject LIKE ? OR predicate LIKE ? OR object LIKE ?)
               ORDER BY confidence DESC LIMIT ?""",
            (pattern, pattern, pattern, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    def as_context_string(self, limit: int = 20) -> str:
        facts = self.get_all_active(limit)
        if not facts:
            return ""
        lines = [
            f"- {f['subject']} {f['predicate']} {f['object']}"
            for f in facts
        ]
        return "Known facts about the user:\n" + "\n".join(lines)
