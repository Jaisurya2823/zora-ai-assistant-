import json
import re
import logging
from typing import List, Dict, Any

logger = logging.getLogger(__name__)

_TOOL_CALL_PATTERN = re.compile(
    r'<tool_call>(.*?)</tool_call>',
    re.DOTALL,
)
_TOOL_RESULT_PREFIX = re.compile(r"^Result:\s", re.IGNORECASE)


def _has_tool_call(msg: Dict[str, Any]) -> bool:
    content = msg.get("content", "") or ""
    return bool(_TOOL_CALL_PATTERN.search(content))


def _is_tool_result(msg: Dict[str, Any]) -> bool:
    content = msg.get("content", "") or ""
    return bool(_TOOL_RESULT_PREFIX.match(content))


def repair_tool_use_result_pairing(
    messages: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Repair a session transcript so tool calls and results are properly paired.
    - Drops orphaned tool results (result without preceding tool call)
    - Patches orphaned tool calls (call without following result) with a synthetic failure
    - Merges consecutive same-role messages
    """
    if not messages:
        return {"messages": [], "repairs": [], "repaired": False}

    repairs: List[str] = []

    # Pass 1: fix orphaned results and calls
    repaired: List[Dict[str, Any]] = []
    i = 0
    while i < len(messages):
        msg = messages[i]
        role = msg.get("role", "")

        if role == "user" and _is_tool_result(msg):
            # Drop if no preceding tool call
            if repaired and repaired[-1].get("role") == "assistant" and _has_tool_call(repaired[-1]):
                repaired.append(msg)
            else:
                repairs.append(f"Dropped orphaned tool result: {msg.get('content','')[:60]}")
                i += 1
                continue

        elif role == "assistant" and _has_tool_call(msg):
            repaired.append(msg)
            # Check for following result
            if i + 1 < len(messages):
                next_msg = messages[i + 1]
                if not (next_msg.get("role") == "user" and _is_tool_result(next_msg)):
                    repaired.append({
                        "role": "user",
                        "content": "Result: Tool execution was interrupted (session recovery). No result available.",
                    })
                    repairs.append("Injected synthetic tool failure for orphaned tool call")
            else:
                repaired.append({
                    "role": "user",
                    "content": "Result: Tool execution was interrupted (session recovery). No result available.",
                })
                repairs.append("Injected synthetic tool failure at end of transcript")
        else:
            repaired.append(msg)

        i += 1

    # Pass 2: merge consecutive same-role messages (not system)
    merged: List[Dict[str, Any]] = []
    for msg in repaired:
        if (
            merged
            and msg.get("role") == merged[-1].get("role")
            and msg.get("role") != "system"
        ):
            merged[-1]["content"] = merged[-1].get("content", "") + "\n" + msg.get("content", "")
            repairs.append(f"Merged consecutive {msg['role']} messages")
        else:
            merged.append(msg)

    is_repaired = bool(repairs)
    if is_repaired:
        logger.info("Transcript repair: %d repairs on %d messages", len(repairs), len(messages))

    return {"messages": merged, "repairs": repairs, "repaired": is_repaired}
