"""
Zora File Manager Tool
======================
Workspace-scoped file operations: read, write, list, delete, search.

Security:
  - All paths are resolved against ZORA_WORKSPACE and must stay inside it.
  - Symlink traversal to outside the workspace is blocked.
  - Dangerous file extensions (.sh, .py, .exe, etc.) blocked from write by default.
  - File size cap: 10 MB read, 5 MB write.

Tools exposed:
  file_read   — read a file
  file_write  — write / create a file
  file_list   — list files in a directory
  file_delete — delete a file
  file_search — search files by name or content
"""

import logging
import os
import re
from pathlib import Path
from typing import Any, Dict, List

from zora.tools.base_tool import BaseTool

logger = logging.getLogger(__name__)

_MAX_READ_BYTES  = 10 * 1024 * 1024   # 10 MB
_MAX_WRITE_BYTES =  5 * 1024 * 1024   #  5 MB
_BLOCKED_EXT = {".sh", ".bash", ".zsh", ".exe", ".bat", ".cmd", ".ps1",
                ".py", ".pyc", ".so", ".dll", ".bin"}


def _safe_path(workspace: str, rel: str) -> Path:
    """
    Resolve *rel* inside *workspace*, raise ValueError if it escapes.
    """
    ws = Path(workspace).resolve()
    candidate = (ws / rel).resolve()
    # Must be inside workspace
    try:
        candidate.relative_to(ws)
    except ValueError:
        raise ValueError(f"Path '{rel}' is outside the workspace.")
    return candidate


# ── file_read ─────────────────────────────────────────────────────────────────

class FileReadTool(BaseTool):
    name        = "file_read"
    description = (
        "Read the contents of a file inside the workspace. "
        "Path is relative to the workspace root."
    )
    scope       = "general"
    parameters  = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Relative path to the file (e.g. 'notes/ideas.txt')",
            },
            "encoding": {
                "type": "string",
                "default": "utf-8",
                "description": "File encoding, default utf-8",
            },
        },
        "required": ["path"],
    }

    def __init__(self, workspace_dir: str) -> None:
        self._workspace = workspace_dir

    async def run(self, path: str, encoding: str = "utf-8") -> str:
        try:
            fp = _safe_path(self._workspace, path)
        except ValueError as exc:
            return f"[file_read error] {exc}"

        if not fp.exists():
            return f"[file_read] File not found: {path}"
        if not fp.is_file():
            return f"[file_read] Not a file: {path}"

        size = fp.stat().st_size
        if size > _MAX_READ_BYTES:
            return (f"[file_read] File too large ({size/1024/1024:.1f} MB). "
                    f"Max {_MAX_READ_BYTES//1024//1024} MB.")
        try:
            content = fp.read_text(encoding=encoding, errors="replace")
            lines   = content.count("\n")
            return f"[file: {path}] ({lines} lines)\n{content}"
        except Exception as exc:
            logger.error("file_read failed: %s", exc)
            return f"[file_read error] {exc}"


# ── file_write ────────────────────────────────────────────────────────────────

class FileWriteTool(BaseTool):
    name        = "file_write"
    description = (
        "Write or create a file inside the workspace. "
        "Creates parent directories if needed. "
        "Overwrites if the file already exists."
    )
    scope       = "general"
    parameters  = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Relative path (e.g. 'reports/summary.txt')",
            },
            "content": {
                "type": "string",
                "description": "Text content to write",
            },
            "encoding": {
                "type": "string",
                "default": "utf-8",
            },
        },
        "required": ["path", "content"],
    }

    def __init__(self, workspace_dir: str) -> None:
        self._workspace = workspace_dir

    async def run(self, path: str, content: str, encoding: str = "utf-8") -> str:
        try:
            fp = _safe_path(self._workspace, path)
        except ValueError as exc:
            return f"[file_write error] {exc}"

        # Block dangerous extensions
        if fp.suffix.lower() in _BLOCKED_EXT:
            return (f"[file_write error] Writing '{fp.suffix}' files is not allowed "
                    f"for security reasons.")

        if len(content.encode(encoding, errors="replace")) > _MAX_WRITE_BYTES:
            return (f"[file_write error] Content too large. "
                    f"Max {_MAX_WRITE_BYTES//1024//1024} MB.")

        try:
            fp.parent.mkdir(parents=True, exist_ok=True)
            fp.write_text(content, encoding=encoding)
            size = fp.stat().st_size
            return f"[file_write] Written {size:,} bytes → {path}"
        except Exception as exc:
            logger.error("file_write failed: %s", exc)
            return f"[file_write error] {exc}"


# ── file_list ─────────────────────────────────────────────────────────────────

class FileListTool(BaseTool):
    name        = "file_list"
    description = (
        "List files and directories inside the workspace. "
        "Returns names, sizes, and modification times."
    )
    scope       = "general"
    parameters  = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "default": ".",
                "description": "Directory path relative to workspace root (default: root)",
            },
            "recursive": {
                "type": "boolean",
                "default": False,
                "description": "If true, list files recursively",
            },
        },
        "required": [],
    }

    def __init__(self, workspace_dir: str) -> None:
        self._workspace = workspace_dir

    async def run(self, path: str = ".", recursive: bool = False) -> str:
        try:
            dp = _safe_path(self._workspace, path)
        except ValueError as exc:
            return f"[file_list error] {exc}"

        if not dp.exists():
            return f"[file_list] Directory not found: {path}"
        if not dp.is_dir():
            return f"[file_list] Not a directory: {path}"

        try:
            entries: List[str] = []
            if recursive:
                items = sorted(dp.rglob("*"))
            else:
                items = sorted(dp.iterdir())

            for item in items[:200]:   # cap at 200 entries
                rel = item.relative_to(Path(self._workspace).resolve())
                if item.is_dir():
                    entries.append(f"  📁  {rel}/")
                else:
                    sz = item.stat().st_size
                    entries.append(f"  📄  {rel}  ({_human(sz)})")

            if not entries:
                return f"[file_list] Empty directory: {path}"
            header = f"[file_list] {path}  ({len(entries)} entries)\n"
            return header + "\n".join(entries)
        except Exception as exc:
            logger.error("file_list failed: %s", exc)
            return f"[file_list error] {exc}"


def _human(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 ** 2:
        return f"{n/1024:.1f} KB"
    return f"{n/1024/1024:.1f} MB"


# ── file_delete ───────────────────────────────────────────────────────────────

class FileDeleteTool(BaseTool):
    name        = "file_delete"
    description = "Delete a file inside the workspace (irreversible)."
    scope       = "general"
    parameters  = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Relative path to file to delete",
            },
        },
        "required": ["path"],
    }

    def __init__(self, workspace_dir: str) -> None:
        self._workspace = workspace_dir

    async def run(self, path: str) -> str:
        try:
            fp = _safe_path(self._workspace, path)
        except ValueError as exc:
            return f"[file_delete error] {exc}"

        if not fp.exists():
            return f"[file_delete] File not found: {path}"
        if fp.is_dir():
            return f"[file_delete] Cannot delete a directory; use file_list first."

        try:
            fp.unlink()
            return f"[file_delete] Deleted: {path}"
        except Exception as exc:
            logger.error("file_delete failed: %s", exc)
            return f"[file_delete error] {exc}"


# ── file_search ───────────────────────────────────────────────────────────────

class FileSearchTool(BaseTool):
    name        = "file_search"
    description = (
        "Search for files by name pattern or content substring inside the workspace. "
        "Returns matching file paths."
    )
    scope       = "general"
    parameters  = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Search term — matched against file names and content",
            },
            "content_search": {
                "type": "boolean",
                "default": True,
                "description": "If true, also search inside file contents (text files only)",
            },
            "max_results": {
                "type": "integer",
                "default": 20,
                "description": "Maximum number of results to return",
            },
        },
        "required": ["query"],
    }

    def __init__(self, workspace_dir: str) -> None:
        self._workspace = workspace_dir

    async def run(self, query: str, content_search: bool = True,
                  max_results: int = 20) -> str:
        ws = Path(self._workspace).resolve()
        pattern = query.lower()
        matches: List[str] = []

        try:
            for fp in ws.rglob("*"):
                if not fp.is_file():
                    continue
                rel = str(fp.relative_to(ws))

                # Name match
                if pattern in fp.name.lower():
                    matches.append(f"  📄  {rel}  [name match]")
                    continue

                # Content match (text files, skip large ones)
                if content_search and fp.stat().st_size < 500_000:
                    try:
                        text = fp.read_text(encoding="utf-8", errors="ignore").lower()
                        if pattern in text:
                            # Find first match line
                            for i, line in enumerate(text.splitlines(), 1):
                                if pattern in line:
                                    snippet = line.strip()[:60]
                                    matches.append(
                                        f"  📄  {rel}  [line {i}]  …{snippet}…"
                                    )
                                    break
                    except Exception:
                        pass

                if len(matches) >= max_results:
                    break

            if not matches:
                return f"[file_search] No results for '{query}'"
            return (f"[file_search] '{query}'  ({len(matches)} results)\n"
                    + "\n".join(matches))
        except Exception as exc:
            logger.error("file_search failed: %s", exc)
            return f"[file_search error] {exc}"
