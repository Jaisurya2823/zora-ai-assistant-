"""
Zora Notes Tool
===============
SQLite-backed quick notes. Persistent across sessions.

Operations:
  note_add     — add a note with an optional tag
  note_list    — list recent notes (optionally filtered by tag)
  note_read    — read a specific note by id
  note_delete  — delete a note by id
  note_search  — full-text search over note contents
"""

import logging
import time
from typing import Optional

from zora.tools.base_tool import BaseTool

logger = logging.getLogger(__name__)


# ── DB schema (called once from db/manager.py) ────────────────────────────────

NOTES_SCHEMA = """
CREATE TABLE IF NOT EXISTS notes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT,
    content     TEXT NOT NULL,
    tag         TEXT DEFAULT '',
    created_at  REAL NOT NULL,
    updated_at  REAL NOT NULL
);

CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5(
    title, content, tag,
    content='notes', content_rowid='id',
    tokenize='porter unicode61'
);

CREATE TRIGGER IF NOT EXISTS notes_ai AFTER INSERT ON notes BEGIN
    INSERT INTO notes_fts(rowid, title, content, tag)
    VALUES (new.id, new.title, new.content, new.tag);
END;

CREATE TRIGGER IF NOT EXISTS notes_ad AFTER DELETE ON notes BEGIN
    INSERT INTO notes_fts(notes_fts, rowid, title, content, tag)
    VALUES ('delete', old.id, old.title, old.content, old.tag);
END;

CREATE TRIGGER IF NOT EXISTS notes_au AFTER UPDATE ON notes BEGIN
    INSERT INTO notes_fts(notes_fts, rowid, title, content, tag)
    VALUES ('delete', old.id, old.title, old.content, old.tag);
    INSERT INTO notes_fts(rowid, title, content, tag)
    VALUES (new.id, new.title, new.content, new.tag);
END;
"""


# ── Tools ─────────────────────────────────────────────────────────────────────

class NoteAddTool(BaseTool):
    name        = "note_add"
    description = "Save a quick note with optional title and tag."
    scope       = "general"
    parameters  = {
        "type": "object",
        "properties": {
            "content": {
                "type": "string",
                "description": "Note body",
            },
            "title": {
                "type": "string",
                "description": "Optional short title",
            },
            "tag": {
                "type": "string",
                "description": "Optional tag for grouping (e.g. 'work', 'ideas')",
            },
        },
        "required": ["content"],
    }

    def __init__(self, db) -> None:
        self._db = db

    async def run(self, content: str, title: str = "", tag: str = "") -> str:
        try:
            now = time.time()
            conn = self._db.get_connection()
            cur = conn.execute(
                "INSERT INTO notes (title, content, tag, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (title.strip(), content.strip(), tag.strip().lower(), now, now),
            )
            conn.commit()
            note_id = cur.lastrowid
            tag_str = f" [#{tag}]" if tag else ""
            title_str = f" '{title}'" if title else ""
            return f"[note_add] Note #{note_id}{title_str}{tag_str} saved."
        except Exception as exc:
            logger.error("note_add error: %s", exc)
            return f"[note_add error] {exc}"


class NoteListTool(BaseTool):
    name        = "note_list"
    description = "List recent notes, optionally filtered by tag."
    scope       = "general"
    parameters  = {
        "type": "object",
        "properties": {
            "tag": {
                "type": "string",
                "description": "Filter by tag (optional)",
            },
            "limit": {
                "type": "integer",
                "default": 10,
                "description": "Max notes to return",
            },
        },
        "required": [],
    }

    def __init__(self, db) -> None:
        self._db = db

    async def run(self, tag: str = "", limit: int = 10) -> str:
        try:
            conn = self._db.get_connection()
            if tag:
                rows = conn.execute(
                    "SELECT id, title, content, tag, created_at "
                    "FROM notes WHERE tag = ? ORDER BY created_at DESC LIMIT ?",
                    (tag.lower(), limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, title, content, tag, created_at "
                    "FROM notes ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()

            if not rows:
                return "[note_list] No notes found."

            lines = []
            for r in rows:
                ts = time.strftime("%Y-%m-%d %H:%M", time.localtime(r["created_at"]))
                title = r["title"] or "(untitled)"
                snippet = r["content"][:60].replace("\n", " ")
                tag_str = f" [#{r['tag']}]" if r["tag"] else ""
                lines.append(f"  #{r['id']}  {ts}{tag_str}  {title}: {snippet}…")

            return f"[note_list] {len(rows)} note(s):\n" + "\n".join(lines)
        except Exception as exc:
            logger.error("note_list error: %s", exc)
            return f"[note_list error] {exc}"


class NoteReadTool(BaseTool):
    name        = "note_read"
    description = "Read the full content of a note by its ID."
    scope       = "general"
    parameters  = {
        "type": "object",
        "properties": {
            "note_id": {
                "type": "integer",
                "description": "Note ID (from note_list)",
            },
        },
        "required": ["note_id"],
    }

    def __init__(self, db) -> None:
        self._db = db

    async def run(self, note_id: int) -> str:
        try:
            conn = self._db.get_connection()
            row = conn.execute(
                "SELECT id, title, content, tag, created_at, updated_at "
                "FROM notes WHERE id = ?",
                (note_id,),
            ).fetchone()
            if not row:
                return f"[note_read] Note #{note_id} not found."
            created = time.strftime("%Y-%m-%d %H:%M", time.localtime(row["created_at"]))
            title   = row["title"] or "(untitled)"
            tag_str = f"  Tag: #{row['tag']}\n" if row["tag"] else ""
            return (
                f"[Note #{row['id']}] {title}\n"
                f"  Created: {created}\n"
                f"{tag_str}"
                f"\n{row['content']}"
            )
        except Exception as exc:
            logger.error("note_read error: %s", exc)
            return f"[note_read error] {exc}"


class NoteDeleteTool(BaseTool):
    name        = "note_delete"
    description = "Delete a note by ID."
    scope       = "general"
    parameters  = {
        "type": "object",
        "properties": {
            "note_id": {
                "type": "integer",
                "description": "Note ID to delete",
            },
        },
        "required": ["note_id"],
    }

    def __init__(self, db) -> None:
        self._db = db

    async def run(self, note_id: int) -> str:
        try:
            conn = self._db.get_connection()
            cur = conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))
            conn.commit()
            if cur.rowcount == 0:
                return f"[note_delete] Note #{note_id} not found."
            return f"[note_delete] Note #{note_id} deleted."
        except Exception as exc:
            logger.error("note_delete error: %s", exc)
            return f"[note_delete error] {exc}"


class NoteSearchTool(BaseTool):
    name        = "note_search"
    description = "Full-text search across all notes."
    scope       = "general"
    parameters  = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Search terms",
            },
            "limit": {
                "type": "integer",
                "default": 10,
            },
        },
        "required": ["query"],
    }

    def __init__(self, db) -> None:
        self._db = db

    async def run(self, query: str, limit: int = 10) -> str:
        try:
            query = query.strip()
            if not query:
                return "[note_search] Please provide a search query."
            conn = self._db.get_connection()
            # FTS5 search
            rows = conn.execute(
                "SELECT n.id, n.title, n.content, n.tag, n.created_at "
                "FROM notes_fts f JOIN notes n ON f.rowid = n.id "
                "WHERE notes_fts MATCH ? ORDER BY rank LIMIT ?",
                (query, limit),
            ).fetchall()

            if not rows:
                return f"[note_search] No notes matching '{query}'."

            lines = []
            for r in rows:
                ts = time.strftime("%Y-%m-%d", time.localtime(r["created_at"]))
                title   = r["title"] or "(untitled)"
                snippet = r["content"][:80].replace("\n", " ")
                tag_str = f" [#{r['tag']}]" if r["tag"] else ""
                lines.append(f"  #{r['id']}  {ts}{tag_str}  {title}: {snippet}…")

            return f"[note_search] '{query}'  ({len(rows)} results):\n" + "\n".join(lines)
        except Exception as exc:
            logger.error("note_search error: %s", exc)
            return f"[note_search error] {exc}"
