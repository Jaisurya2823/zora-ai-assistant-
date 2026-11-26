import logging
from typing import Dict, Any, Optional

from zora.db.manager import ZoraDB

logger = logging.getLogger(__name__)


class UserProfile:
    """
    Persistent user preferences and facts backed by SQLite user_profile table.
    """

    def __init__(self, db: ZoraDB) -> None:
        self._db = db
        self._cache: Dict[str, str] = {}
        self._loaded = False

    def _load(self) -> None:
        if self._loaded:
            return
        conn = self._db.get_connection()
        rows = conn.execute("SELECT key, value FROM user_profile").fetchall()
        self._cache = {r["key"]: r["value"] for r in rows}
        self._loaded = True

    def get(self, key: str, default: str = "") -> str:
        self._load()
        return self._cache.get(key, default)

    def set(self, key: str, value: str) -> None:
        self._load()
        conn = self._db.get_connection()
        conn.execute(
            """INSERT INTO user_profile(key, value)
               VALUES (?,?)
               ON CONFLICT(key) DO UPDATE SET
                   value=excluded.value,
                   updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')""",
            (key, value),
        )
        conn.commit()
        self._cache[key] = value

    def all(self) -> Dict[str, str]:
        self._load()
        return dict(self._cache)

    def as_context_string(self) -> str:
        data = self.all()
        if not data:
            return ""
        lines = [f"- {k}: {v}" for k, v in data.items() if v]
        if not lines:
            return ""
        return "User preferences:\n" + "\n".join(lines)
