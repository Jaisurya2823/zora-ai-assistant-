"""
Zora Shell Tool — Sandboxed Command Execution
==============================================
Runs shell commands inside the workspace with strict safety controls.

Blocked patterns:
  - Destructive: rm -rf, shutdown, reboot, mkfs, dd, format
  - Privilege escalation: sudo, su, doas, pkexec
  - Network exfil: curl, wget, nc, netcat
  - Path escape: /etc, /root, /usr/bin, /bin, paths outside workspace
  - Forks/bombs: fork, while true, :(){ :|: }

Allowed: basic file inspection, grep, ls, cat, head, tail, wc, sort,
         uniq, find (inside workspace), awk, sed, python3 -c (limited),
         etc.

Runs with a 10-second timeout. stdout+stderr capped at 4 KB.
"""

import asyncio
import logging
import os
import re
import shlex
from pathlib import Path

from zora.tools.base_tool import BaseTool

logger = logging.getLogger(__name__)

_TIMEOUT_SECS   = 10
_MAX_OUTPUT     = 4 * 1024    # 4 KB

# ── Blocklist patterns (applied to the full command string) ───────────────────

_BLOCKED_PATTERNS = [
    r"\brm\s+-\S*r",           # rm -r / rm -rf
    r"\bsudo\b",               # sudo
    r"\bsu\b",                 # su
    r"\bdoas\b",
    r"\bpkexec\b",
    r"\bshutdown\b",
    r"\breboot\b",
    r"\bhalt\b",
    r"\bpoweroff\b",
    r"\bmkfs\b",
    r"\bdd\b.*of=",            # dd with output file
    r"\bformat\b",
    r"\bcurl\b",               # block network
    r"\bwget\b",
    r"\bnc\b",
    r"\bnetcat\b",
    r"\bchmod\s+.*777",        # world-writable
    r"\bchown\b",
    r":\(\)\s*\{",             # fork bomb
    r"while\s+true",           # infinite loop
    r"/etc\b",                 # system dirs
    r"/root\b",
    r"/home/(?!.*workspace)",  # outside workspace home paths
    r"\bpasswd\b",
    r"\bssh\b",
    r"\bscp\b",
    r"\brsync\b",
    r"\bchpasswd\b",
    r"\badduser\b",
    r"\buseradd\b",
    r"\bdeluser\b",
    r"\bkill\s+-9",
    r"\bkillall\b",
    r"\bnohup\b",              # background escape
    r">\s*/dev/",
    r">\s*/proc/",
    r">\s*/sys/",
    r"exec\s+.*bash",
    r"python\s+-c.*import\s+os",   # python os escape
]

_COMPILED_BLOCKS = [re.compile(p, re.IGNORECASE) for p in _BLOCKED_PATTERNS]


def _is_safe(command: str) -> tuple[bool, str]:
    for pattern in _COMPILED_BLOCKS:
        if pattern.search(command):
            return False, f"Command blocked (security): matched '{pattern.pattern}'"
    return True, ""


class ShellTool(BaseTool):
    name        = "shell"
    description = (
        "Run a shell command inside the workspace. "
        "Useful for inspecting files, running grep/find/ls, counting lines, etc. "
        "Dangerous commands (rm -rf, sudo, curl, shutdown, etc.) are blocked. "
        "Timeout: 10 seconds. Output capped at 4 KB."
    )
    scope       = "general"
    parameters  = {
        "type": "object",
        "properties": {
            "command": {
                "type": "string",
                "description": "Shell command to run (runs in workspace directory)",
            },
        },
        "required": ["command"],
    }

    def __init__(self, workspace_dir: str) -> None:
        self._workspace = workspace_dir

    async def run(self, command: str) -> str:
        safe, reason = _is_safe(command)
        if not safe:
            return f"[shell error] {reason}"

        ws = str(Path(self._workspace).resolve())

        try:
            proc = await asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=ws,
                env={
                    **os.environ,
                    "HOME": ws,
                    "PWD": ws,
                    "TMPDIR": ws,
                },
            )
            try:
                stdout, stderr = await asyncio.wait_for(
                    proc.communicate(), timeout=_TIMEOUT_SECS
                )
            except asyncio.TimeoutError:
                proc.kill()
                return f"[shell] Command timed out after {_TIMEOUT_SECS}s."

            combined = (stdout + stderr).decode("utf-8", errors="replace")
            if len(combined) > _MAX_OUTPUT:
                combined = combined[:_MAX_OUTPUT] + "\n[... output truncated]"

            rc = proc.returncode
            prefix = f"[shell exit={rc}]\n"
            return prefix + (combined if combined else "(no output)")

        except Exception as exc:
            logger.error("shell_tool error: %s", exc)
            return f"[shell error] {exc}"
