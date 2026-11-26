"""
Zora Extra Tools
================
Additional tools beyond the core set:

  Folder ops:    folder_create, folder_delete
  File ops:      file_copy, file_rename
  Web:           url_fetch
  Code:          python_run
  Todo:          todo_add, todo_list, todo_done, todo_delete
  Utility:       text_format, clipboard_read, clipboard_write
"""

import asyncio
import io
import json
import logging
import os
import re
import shutil
import sys
import textwrap
import time
from pathlib import Path
from typing import Any, Dict, Optional
from contextlib import redirect_stdout, redirect_stderr

from zora.tools.base_tool import BaseTool

logger = logging.getLogger(__name__)

# ── Shared workspace helper (same as file_manager.py) ─────────────────────────

def _safe_path(workspace: str, rel: str) -> Path:
    ws = Path(workspace).resolve()
    candidate = (ws / rel).resolve()
    try:
        candidate.relative_to(ws)
    except ValueError:
        raise ValueError(f"Path '{rel}' is outside the workspace.")
    return candidate


# ═══════════════════════════════════════════════════════════════════════════════
# FOLDER OPS
# ═══════════════════════════════════════════════════════════════════════════════

class FolderCreateTool(BaseTool):
    name        = "folder_create"
    description = (
        "Create a new folder (directory) inside the workspace. "
        "Creates all intermediate parent folders as needed."
    )
    scope       = "general"
    parameters  = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Relative folder path to create (e.g. 'projects/my_project')",
            },
        },
        "required": ["path"],
    }

    def __init__(self, workspace_dir: str) -> None:
        self._workspace = workspace_dir

    async def run(self, path: str) -> str:
        try:
            dp = _safe_path(self._workspace, path)
        except ValueError as exc:
            return f"[folder_create error] {exc}"
        try:
            dp.mkdir(parents=True, exist_ok=True)
            return f"[folder_create] Created: {path}"
        except Exception as exc:
            return f"[folder_create error] {exc}"


class FolderDeleteTool(BaseTool):
    name        = "folder_delete"
    description = (
        "Delete a folder inside the workspace. "
        "If the folder is not empty, set force=true to delete recursively."
    )
    scope       = "general"
    parameters  = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Relative folder path to delete",
            },
            "force": {
                "type": "boolean",
                "default": False,
                "description": "If true, delete non-empty folders recursively (dangerous)",
            },
        },
        "required": ["path"],
    }

    def __init__(self, workspace_dir: str) -> None:
        self._workspace = workspace_dir

    async def run(self, path: str, force: bool = False) -> str:
        try:
            dp = _safe_path(self._workspace, path)
        except ValueError as exc:
            return f"[folder_delete error] {exc}"

        if not dp.exists():
            return f"[folder_delete] Folder not found: {path}"
        if not dp.is_dir():
            return f"[folder_delete] Not a folder: {path}"

        try:
            if force:
                shutil.rmtree(dp)
                return f"[folder_delete] Deleted (recursive): {path}"
            else:
                dp.rmdir()   # fails if not empty
                return f"[folder_delete] Deleted: {path}"
        except OSError as exc:
            if "not empty" in str(exc).lower() or "Directory not empty" in str(exc):
                return (f"[folder_delete] Folder is not empty. "
                        f"Use force=true to delete recursively.")
            return f"[folder_delete error] {exc}"
        except Exception as exc:
            return f"[folder_delete error] {exc}"


# ═══════════════════════════════════════════════════════════════════════════════
# FILE OPS
# ═══════════════════════════════════════════════════════════════════════════════

class FileCopyTool(BaseTool):
    name        = "file_copy"
    description = "Copy a file to a new location within the workspace."
    scope       = "general"
    parameters  = {
        "type": "object",
        "properties": {
            "src": {
                "type": "string",
                "description": "Source file path (relative to workspace)",
            },
            "dst": {
                "type": "string",
                "description": "Destination path (relative to workspace). Parent dirs created if needed.",
            },
        },
        "required": ["src", "dst"],
    }

    def __init__(self, workspace_dir: str) -> None:
        self._workspace = workspace_dir

    async def run(self, src: str, dst: str) -> str:
        try:
            sp = _safe_path(self._workspace, src)
            dp = _safe_path(self._workspace, dst)
        except ValueError as exc:
            return f"[file_copy error] {exc}"

        if not sp.exists():
            return f"[file_copy] Source not found: {src}"
        if not sp.is_file():
            return f"[file_copy] Source is not a file: {src}"

        try:
            dp.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(sp, dp)
            size = dp.stat().st_size
            return f"[file_copy] Copied {src} → {dst}  ({size:,} bytes)"
        except Exception as exc:
            return f"[file_copy error] {exc}"


class FileRenameTool(BaseTool):
    name        = "file_rename"
    description = (
        "Rename or move a file or folder within the workspace. "
        "Works for both files and directories."
    )
    scope       = "general"
    parameters  = {
        "type": "object",
        "properties": {
            "src": {
                "type": "string",
                "description": "Current path (relative to workspace)",
            },
            "dst": {
                "type": "string",
                "description": "New path (relative to workspace). Parent dirs created if needed.",
            },
        },
        "required": ["src", "dst"],
    }

    def __init__(self, workspace_dir: str) -> None:
        self._workspace = workspace_dir

    async def run(self, src: str, dst: str) -> str:
        try:
            sp = _safe_path(self._workspace, src)
            dp = _safe_path(self._workspace, dst)
        except ValueError as exc:
            return f"[file_rename error] {exc}"

        if not sp.exists():
            return f"[file_rename] Source not found: {src}"

        try:
            dp.parent.mkdir(parents=True, exist_ok=True)
            sp.rename(dp)
            return f"[file_rename] Renamed/moved: {src} → {dst}"
        except Exception as exc:
            return f"[file_rename error] {exc}"


# ═══════════════════════════════════════════════════════════════════════════════
# WEB
# ═══════════════════════════════════════════════════════════════════════════════

class UrlFetchTool(BaseTool):
    name        = "url_fetch"
    description = (
        "Fetch a URL and return its text content. "
        "Good for reading articles, documentation, or any public webpage. "
        "Returns plain text (HTML stripped). Max 10KB returned."
    )
    scope       = "general"
    parameters  = {
        "type": "object",
        "properties": {
            "url": {
                "type": "string",
                "description": "Full URL to fetch (e.g. 'https://example.com/page')",
            },
            "max_chars": {
                "type": "integer",
                "default": 8000,
                "description": "Max characters to return (default 8000)",
            },
        },
        "required": ["url"],
    }

    async def run(self, url: str, max_chars: int = 8000) -> str:
        try:
            import urllib.request
            import html
            import re as _re

            req = urllib.request.Request(
                url,
                headers={"User-Agent": "Zora/3.0 (AI assistant; text fetch)"},
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw = resp.read(200_000).decode("utf-8", errors="replace")

            # Strip HTML tags
            text = _re.sub(r"<style[^>]*>.*?</style>", " ", raw, flags=_re.DOTALL | _re.IGNORECASE)
            text = _re.sub(r"<script[^>]*>.*?</script>", " ", text, flags=_re.DOTALL | _re.IGNORECASE)
            text = _re.sub(r"<[^>]+>", " ", text)
            text = html.unescape(text)
            text = _re.sub(r"\s{3,}", "\n\n", text).strip()

            if len(text) > max_chars:
                text = text[:max_chars] + f"\n\n[... truncated at {max_chars} chars]"

            return f"[url_fetch] {url}\n\n{text}"

        except Exception as exc:
            return f"[url_fetch error] {exc}"


# ═══════════════════════════════════════════════════════════════════════════════
# CODE EXECUTION
# ═══════════════════════════════════════════════════════════════════════════════

def _python_worker(q, src: str) -> None:
    """
    Top-level worker for PythonRunTool's subprocess.
    Must be at module level so multiprocessing 'spawn' can pickle it.
    """
    import io
    from contextlib import redirect_stdout, redirect_stderr
    buf_out = io.StringIO()
    buf_err = io.StringIO()
    try:
        with redirect_stdout(buf_out), redirect_stderr(buf_err):
            exec(src, {"__builtins__": __builtins__})  # noqa: S102
    except Exception as exc:
        buf_err.write(f"{type(exc).__name__}: {exc}\n")
    q.put((buf_out.getvalue(), buf_err.getvalue()))


class PythonRunTool(BaseTool):
    name        = "python_run"
    description = (
        "Run a Python code snippet and return its output. "
        "Good for calculations, data processing, quick scripts. "
        "No network access. Timeout: 10 seconds. Output capped at 4 KB. "
        "Use print() to output results."
    )
    scope       = "general"
    parameters  = {
        "type": "object",
        "properties": {
            "code": {
                "type": "string",
                "description": "Python code to execute. Use print() for output.",
            },
        },
        "required": ["code"],
    }

    _BLOCKED = [
        r"\bimport\s+subprocess\b",
        r"\bimport\s+socket\b",
        r"\bimport\s+urllib\b",
        r"\bimport\s+requests\b",
        r"\bimport\s+http\b",
        r"\b__import__\b",
        r"\bexec\s*\(",
        r"\beval\s*\(",
        r"\bopen\s*\(.*['\"][wa]",   # file writes
        r"\bos\.system\b",
        r"\bos\.popen\b",
        r"\bshutil\b",
    ]
    _COMPILED = [re.compile(p, re.IGNORECASE) for p in _BLOCKED]

    async def run(self, code: str) -> str:
        # Safety check
        for pat in self._COMPILED:
            if pat.search(code):
                return f"[python_run error] Blocked pattern: {pat.pattern}"

        # Run in a subprocess so we can kill it on timeout.
        # Using multiprocessing avoids the "thread can't be killed" problem.
        return await asyncio.get_event_loop().run_in_executor(
            None, self._run_in_process, textwrap.dedent(code)
        )

    @staticmethod
    def _run_in_process(code: str, timeout: float = 10.0) -> str:
        """
        Execute code in a child process with a hard timeout.
        Works on Windows (spawn) and Linux (fork/spawn).
        """
        import multiprocessing

        ctx = multiprocessing.get_context("spawn")
        q: multiprocessing.Queue = ctx.Queue()
        p = ctx.Process(target=_python_worker, args=(q, code), daemon=True)
        p.start()
        p.join(timeout)

        if p.is_alive():
            p.terminate()
            p.join(2)
            if p.is_alive():
                p.kill()
            return "[python_run] Execution timed out (10s limit)."

        try:
            out, err = q.get_nowait()
        except Exception:
            out, err = "", "Process ended without output."

        combined = ""
        if out:
            combined += out
        if err:
            combined += f"\n[stderr]\n{err}"
        combined = combined.strip()

        if not combined:
            return "[python_run] Code ran with no output."
        if len(combined) > 4096:
            combined = combined[:4096] + "\n[... truncated]"
        return f"[python_run]\n{combined}"


# ═══════════════════════════════════════════════════════════════════════════════
# TODO LIST
# ═══════════════════════════════════════════════════════════════════════════════

_TODO_SCHEMA = """
CREATE TABLE IF NOT EXISTS todos (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    task        TEXT NOT NULL,
    done        INTEGER DEFAULT 0,
    priority    TEXT DEFAULT 'normal',
    created_at  REAL NOT NULL,
    updated_at  REAL NOT NULL
);
"""


def _ensure_todo_table(db) -> None:
    conn = db.get_connection()
    conn.executescript(_TODO_SCHEMA)
    conn.commit()


class TodoAddTool(BaseTool):
    name        = "todo_add"
    description = "Add a new task to the todo list."
    scope       = "general"
    parameters  = {
        "type": "object",
        "properties": {
            "task": {
                "type": "string",
                "description": "Task description",
            },
            "priority": {
                "type": "string",
                "enum": ["low", "normal", "high"],
                "default": "normal",
                "description": "Priority level: low, normal, or high",
            },
        },
        "required": ["task"],
    }

    def __init__(self, db) -> None:
        self._db = db

    async def run(self, task: str, priority: str = "normal") -> str:
        try:
            _ensure_todo_table(self._db)
            now = time.time()
            conn = self._db.get_connection()
            cur = conn.execute(
                "INSERT INTO todos (task, priority, done, created_at, updated_at) VALUES (?,?,0,?,?)",
                (task, priority, now, now),
            )
            conn.commit()
            return f"[todo_add] ✅ Added (#{cur.lastrowid}): {task}  [{priority}]"
        except Exception as exc:
            return f"[todo_add error] {exc}"


class TodoListTool(BaseTool):
    name        = "todo_list"
    description = "List all todo items. Shows pending and completed tasks."
    scope       = "general"
    parameters  = {
        "type": "object",
        "properties": {
            "show_done": {
                "type": "boolean",
                "default": False,
                "description": "If true, also show completed tasks",
            },
        },
        "required": [],
    }

    def __init__(self, db) -> None:
        self._db = db

    async def run(self, show_done: bool = False) -> str:
        try:
            _ensure_todo_table(self._db)
            conn = self._db.get_connection()
            if show_done:
                rows = conn.execute(
                    "SELECT id, task, done, priority FROM todos ORDER BY done ASC, priority DESC, created_at ASC"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, task, done, priority FROM todos WHERE done=0 ORDER BY priority DESC, created_at ASC"
                ).fetchall()

            if not rows:
                return "[todo_list] No tasks found."

            lines = []
            for r in rows:
                check = "✓" if r["done"] else "○"
                pri   = f"[{r['priority']}]" if r["priority"] != "normal" else ""
                lines.append(f"  {check} #{r['id']}  {r['task']}  {pri}".rstrip())
            return f"[todo_list] ({len(rows)} tasks)\n" + "\n".join(lines)
        except Exception as exc:
            return f"[todo_list error] {exc}"


class TodoDoneTool(BaseTool):
    name        = "todo_done"
    description = "Mark a todo item as completed by its ID."
    scope       = "general"
    parameters  = {
        "type": "object",
        "properties": {
            "id": {
                "type": "integer",
                "description": "Todo item ID (from todo_list)",
            },
        },
        "required": ["id"],
    }

    def __init__(self, db) -> None:
        self._db = db

    async def run(self, id: int) -> str:
        try:
            _ensure_todo_table(self._db)
            conn = self._db.get_connection()
            conn.execute(
                "UPDATE todos SET done=1, updated_at=? WHERE id=?",
                (time.time(), id),
            )
            conn.commit()
            if conn.execute("SELECT changes()").fetchone()[0] == 0:
                return f"[todo_done] No task with ID #{id}."
            return f"[todo_done] ✓ Marked done: #{id}"
        except Exception as exc:
            return f"[todo_done error] {exc}"


class TodoDeleteTool(BaseTool):
    name        = "todo_delete"
    description = "Permanently delete a todo item by its ID."
    scope       = "general"
    parameters  = {
        "type": "object",
        "properties": {
            "id": {
                "type": "integer",
                "description": "Todo item ID to delete",
            },
        },
        "required": ["id"],
    }

    def __init__(self, db) -> None:
        self._db = db

    async def run(self, id: int) -> str:
        try:
            _ensure_todo_table(self._db)
            conn = self._db.get_connection()
            conn.execute("DELETE FROM todos WHERE id=?", (id,))
            conn.commit()
            if conn.execute("SELECT changes()").fetchone()[0] == 0:
                return f"[todo_delete] No task with ID #{id}."
            return f"[todo_delete] Deleted: #{id}"
        except Exception as exc:
            return f"[todo_delete error] {exc}"


# ═══════════════════════════════════════════════════════════════════════════════
# TEXT FORMAT UTILITY
# ═══════════════════════════════════════════════════════════════════════════════

class TextFormatTool(BaseTool):
    name        = "text_format"
    description = (
        "Format or analyze text. Operations: "
        "json_pretty (prettify JSON), "
        "word_count (count words/chars/lines), "
        "uppercase, lowercase, titlecase, "
        "reverse, "
        "strip (remove leading/trailing whitespace), "
        "wrap (wrap to 80 chars)."
    )
    scope       = "general"
    parameters  = {
        "type": "object",
        "properties": {
            "text": {
                "type": "string",
                "description": "Input text",
            },
            "operation": {
                "type": "string",
                "enum": ["json_pretty", "word_count", "uppercase", "lowercase",
                         "titlecase", "reverse", "strip", "wrap"],
                "description": "Operation to perform",
            },
        },
        "required": ["text", "operation"],
    }

    async def run(self, text: str, operation: str) -> str:
        try:
            if operation == "json_pretty":
                data = json.loads(text)
                return json.dumps(data, indent=2, ensure_ascii=False)

            elif operation == "word_count":
                words = len(text.split())
                chars = len(text)
                chars_no_space = len(text.replace(" ", "").replace("\n", ""))
                lines = text.count("\n") + 1
                return (f"Words: {words}\n"
                        f"Characters (with spaces): {chars}\n"
                        f"Characters (no spaces): {chars_no_space}\n"
                        f"Lines: {lines}")

            elif operation == "uppercase":
                return text.upper()

            elif operation == "lowercase":
                return text.lower()

            elif operation == "titlecase":
                return text.title()

            elif operation == "reverse":
                return text[::-1]

            elif operation == "strip":
                return text.strip()

            elif operation == "wrap":
                return textwrap.fill(text, width=80)

            else:
                return f"[text_format error] Unknown operation: {operation}"

        except json.JSONDecodeError as exc:
            return f"[text_format error] Invalid JSON: {exc}"
        except Exception as exc:
            return f"[text_format error] {exc}"


# ═══════════════════════════════════════════════════════════════════════════════
# CLIPBOARD
# ═══════════════════════════════════════════════════════════════════════════════

class ClipboardReadTool(BaseTool):
    name        = "clipboard_read"
    description = "Read the current contents of the system clipboard."
    scope       = "general"
    parameters  = {
        "type": "object",
        "properties": {},
        "required": [],
    }

    async def run(self) -> str:
        try:
            import pyperclip  # type: ignore
            text = pyperclip.paste()
            if not text:
                return "[clipboard_read] Clipboard is empty."
            preview = text[:200] + ("..." if len(text) > 200 else "")
            return f"[clipboard_read] ({len(text)} chars)\n{preview}"
        except ImportError:
            return (
                "[clipboard_read] pyperclip not installed.\n"
                "Run: uv pip install pyperclip"
            )
        except Exception as exc:
            return f"[clipboard_read error] {exc}"


class ClipboardWriteTool(BaseTool):
    name        = "clipboard_write"
    description = "Write text to the system clipboard."
    scope       = "general"
    parameters  = {
        "type": "object",
        "properties": {
            "text": {
                "type": "string",
                "description": "Text to copy to clipboard",
            },
        },
        "required": ["text"],
    }

    async def run(self, text: str) -> str:
        try:
            import pyperclip  # type: ignore
            pyperclip.copy(text)
            return f"[clipboard_write] Copied {len(text)} chars to clipboard."
        except ImportError:
            return (
                "[clipboard_write] pyperclip not installed.\n"
                "Run: uv pip install pyperclip"
            )
        except Exception as exc:
            return f"[clipboard_write error] {exc}"
