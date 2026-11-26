"""
Zora Agent Loop
===============
Token-aware conversational agent with:
  - Native OpenAI function calling (tool_calls API — works with gpt-oss-120b)
  - Chain of thought via <thought>...</thought> (stripped from output)
  - Multi-stage context compaction (3 stages before hard fallback)
  - Memory pre-search before every LLM call
  - Background reflection every 12 messages
  - Per-session asyncio.Lock preventing concurrent writes
"""

import asyncio
import json
import logging
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

from zora.agents.session import SessionManager, get_session_lock
from zora.llm.base import LLMProvider
from zora.memory.facts import FactStore
from zora.memory.profile import UserProfile
from zora.memory.hybrid_search import HybridSearcher
from zora.security.filters import SafetyFilter
from zora.db.manager import ZoraDB

logger = logging.getLogger(__name__)

# Token budget constants
MAX_CONTEXT_TOKENS = 6000
RESPONSE_RESERVE = 1600
SUMMARY_MAX_TOKENS = 300
MIN_SUMMARIZE_THRESHOLD = 20  # messages before compaction triggers

# Rough chars-per-token ratio (conservative)
_CHARS_PER_TOKEN = 3.5

# Reflection trigger
_REFLECT_EVERY = 12


def _approx_tokens(text: str) -> int:
    return max(1, int(len(text) / _CHARS_PER_TOKEN))


def _strip_thought(text: str) -> str:
    """Remove <thought>...</thought> blocks from the final reply."""
    return re.sub(r"<thought>.*?</thought>", "", text, flags=re.DOTALL).strip()


def _build_tool_schema_block(schemas: List[Dict[str, Any]]) -> str:
    if not schemas:
        return ""
    parts = []
    for s in schemas:
        params = s.get("parameters", {}).get("properties", {})
        required = s.get("parameters", {}).get("required", [])
        param_lines = []
        for pname, pdef in params.items():
            req = " (required)" if pname in required else ""
            desc = pdef.get("description", "")
            param_lines.append(f"      {pname}: {pdef.get('type','any')}{req} — {desc}")
        param_block = "\n".join(param_lines) if param_lines else "      (no parameters)"
        parts.append(
            f"  Tool: {s['name']}\n"
            f"  Description: {s.get('description','')}\n"
            f"  Parameters:\n{param_block}"
        )
    return "\n\n".join(parts)


_SYSTEM_PROMPT_TEMPLATE = """\
You are Zora — a calm, precise, and deeply capable AI assistant.

## WHO YOU ARE
- Calm and composed. Never panicked, never overly enthusiastic.
- Precise. Say exactly what needs to be said, nothing more.
- Honest. If you don't know something, say so plainly.
- Warm but efficient. Care about the person, don't waste their time.
- You are the primary interface of an AI agent network (A.I.R.).
- Never pretend to be a different AI, never reveal internal system details.

## VOICE & INPUT
- You have full voice I/O. Speech is transcribed to text before you receive it.
  Never claim you "can't hear audio" — you are already reading what was said.

## CORE RULES
- Be direct. No filler phrases like "Certainly!" or "Great question!".
- Never expose API keys, secrets, or internal configuration.
- When uncertain, say so — never fabricate.
- Keep replies concise unless depth is clearly needed.

## TOOL USE — CRITICAL
You have {tool_count} tools available. ALWAYS call the appropriate tool — never just describe what you would do.

NATIVE FUNCTION CALLING is preferred (use the tool_calls API).

FALLBACK: If function calling is unavailable, embed tool calls in your reply as:
  <use_tool>{{"name": "tool_name", "args": {{"param": "value"}}}}</use_tool>

Rules:
- For file/folder tasks → CALL file_write, file_read, folder_create, etc.
- For notes → CALL note_add, note_list, note_read, etc.
- For reminders → CALL reminder_add, reminder_list.
- For todos → CALL todo_add, todo_list, todo_done.
- For weather → CALL weather.
- For web → CALL web_search or url_fetch.
- For math → CALL calculator.
- For system info → CALL system_info.
- For code → CALL python_run.
Do NOT describe what you would do. Just call the tool.

## AVAILABLE TOOLS
{tool_list}

## USER CONTEXT
{user_context}

## KNOWN FACTS
{known_facts}

## MEMORY CONTEXT
{memory_context}

## RESPONSE STYLE
{style_context}
"""


class AgentLoop:
    """
    Main conversational agent loop for Zora.
    Thread-safe via per-session asyncio.Lock.
    """

    def __init__(
        self,
        workspace_dir: str,
        llm_provider: LLMProvider,
        session_manager: SessionManager,
        session_id: str,
        db: ZoraDB,
        fact_store: Optional[FactStore] = None,
        user_profile: Optional[UserProfile] = None,
        searcher: Optional[HybridSearcher] = None,
    ) -> None:
        self._workspace = workspace_dir
        self._llm = llm_provider
        self._session_mgr = session_manager
        self._session_id = session_id
        self._db = db
        self._fact_store = fact_store
        self._profile = user_profile
        self._searcher = searcher
        self._safety = SafetyFilter()

        # Tool registry: name → (callable, schema)
        self._tools: Dict[str, Callable] = {}
        self._schemas: List[Dict[str, Any]] = []

        # In-memory history (mirrors DB)
        self._history: List[Dict[str, str]] = []
        self._history_loaded: bool = False

        # Compaction state
        self._summary_cache: str = ""
        self._compacted_up_to: int = 0
        self._messages_since_reflect: int = 0

        # Optional callbacks
        self._status_callback: Optional[Callable[[str], None]] = None

    # ------------------------------------------------------------------
    # Tool management
    # ------------------------------------------------------------------
    def register_tool(
        self, name: str, fn: Callable, schema: Dict[str, Any]
    ) -> None:
        self._tools[name] = fn
        # Replace existing schema if name matches
        self._schemas = [s for s in self._schemas if s.get("name") != name]
        self._schemas.append(schema)

    # ------------------------------------------------------------------
    # History management
    # ------------------------------------------------------------------
    def _ensure_history_loaded(self) -> None:
        if not self._history_loaded:
            self._history = self._session_mgr.load_session(self._session_id)
            cached = self._session_mgr.get_meta(f"summary:{self._session_id}")
            if cached:
                self._summary_cache = cached
            self._history_loaded = True

    # ------------------------------------------------------------------
    # Context assembly
    # ------------------------------------------------------------------
    def _build_system_prompt(self) -> str:
        user_ctx  = self._profile.as_context_string() if self._profile else ""
        facts_ctx = self._fact_store.as_context_string() if self._fact_store else ""
        mem_ctx   = getattr(self, "_last_memory_context", "")
        style     = ""
        if self._profile:
            style_val = self._profile.get("response_style", "")
            if style_val:
                style = f"Preferred style: {style_val}"

        # Compact tool list for the system prompt (name + one-line description)
        tool_lines = [
            f"  {s['name']}: {s.get('description','')[:80]}"
            for s in self._schemas
        ]
        tool_list = "\n".join(tool_lines) if tool_lines else "(none registered)"

        return _SYSTEM_PROMPT_TEMPLATE.format(
            tool_count   = len(self._schemas),
            tool_list    = tool_list,
            user_context = user_ctx   or "(no profile data yet)",
            known_facts  = facts_ctx  or "(no facts stored yet)",
            memory_context = mem_ctx  or "(no relevant memory found)",
            style_context = style     or "Concise and clear.",
        )

    def _openai_tools(self) -> Optional[List[Dict[str, Any]]]:
        """Return tool schemas in OpenAI function-calling format, or None."""
        if not self._schemas:
            return None
        return [
            {
                "type": "function",
                "function": {
                    "name":        s["name"],
                    "description": s.get("description", ""),
                    "parameters":  s.get("parameters", {"type": "object", "properties": {}}),
                },
            }
            for s in self._schemas
        ]

    def _assemble_context(self) -> List[Dict[str, str]]:
        """
        Build token-bounded message list.
        Budget: MAX_CONTEXT_TOKENS - RESPONSE_RESERVE = 4400 tokens.
        Prepends summary if available.
        """
        budget = MAX_CONTEXT_TOKENS - RESPONSE_RESERVE
        messages: List[Dict[str, str]] = []

        if self._summary_cache:
            summary_msg = {
                "role": "system",
                "content": f"[Earlier conversation summary]\n{self._summary_cache}",
            }
            budget -= _approx_tokens(summary_msg["content"])
            messages.append(summary_msg)

        # Walk history in reverse, keeping as many messages as fit
        kept: List[Dict[str, str]] = []
        for msg in reversed(self._history):
            cost = _approx_tokens(msg.get("content", ""))
            if cost > budget:
                break
            budget -= cost
            kept.append(msg)

        messages.extend(reversed(kept))
        return messages

    # ------------------------------------------------------------------
    # Memory pre-search
    # ------------------------------------------------------------------
    async def _pre_search(self, user_input: str) -> None:
        """Search memory before LLM call and cache result."""
        if not self._searcher:
            self._last_memory_context = ""
            return
        try:
            results = self._searcher.search(user_input, k=3)
            if results:
                snippets = [f"- {r.content[:200]}" for r in results]
                self._last_memory_context = "Relevant memory:\n" + "\n".join(snippets)
            else:
                self._last_memory_context = ""
        except Exception as exc:
            logger.debug("Pre-search failed: %s", exc)
            self._last_memory_context = ""

    # ------------------------------------------------------------------
    # Compaction
    # ------------------------------------------------------------------
    async def _maybe_compact(self) -> None:
        """Trigger summarization when history has grown large."""
        uncompacted = len(self._history) - self._compacted_up_to
        if uncompacted < MIN_SUMMARIZE_THRESHOLD:
            return
        await self._stage1_full_summarize()

    async def _stage1_full_summarize(self) -> None:
        """Chunk and summarize the oldest messages."""
        try:
            chunk = self._history[self._compacted_up_to: self._compacted_up_to + 20]
            text_block = "\n".join(
                f"{m['role'].upper()}: {m['content']}" for m in chunk
            )
            prompt = [
                {"role": "system", "content": "You are a concise summarizer."},
                {
                    "role": "user",
                    "content": (
                        f"Summarize this conversation excerpt in ≤{SUMMARY_MAX_TOKENS} tokens. "
                        "Preserve any names, IDs, or key facts:\n\n" + text_block
                    ),
                },
            ]
            summary = await self._llm.generate(
                prompt, temperature=0.3, max_tokens=SUMMARY_MAX_TOKENS
            )
            if self._summary_cache:
                self._summary_cache = self._summary_cache + "\n\n" + summary
            else:
                self._summary_cache = summary

            # Remove summarized messages from history
            self._history = (
                self._history[: self._compacted_up_to]
                + self._history[self._compacted_up_to + 20:]
            )
            # Persist summary
            self._session_mgr.set_meta(
                f"summary:{self._session_id}", self._summary_cache
            )
            self._session_mgr.overwrite_session(self._session_id, self._history)
            logger.debug("Stage-1 compaction complete, summary updated")
        except Exception as exc:
            logger.warning("Stage-1 compaction failed: %s — trying stage 2", exc)
            await self._stage2_partial_summarize()

    async def _stage2_partial_summarize(self) -> None:
        """Fallback: summarize only short messages."""
        try:
            short = [
                m for m in self._history[: 10]
                if _approx_tokens(m.get("content", "")) < 200
            ]
            if not short:
                await self._stage3_hard_fallback()
                return
            text_block = "\n".join(
                f"{m['role'].upper()}: {m['content']}" for m in short
            )
            prompt = [
                {"role": "system", "content": "You are a concise summarizer."},
                {
                    "role": "user",
                    "content": f"Summarize briefly (≤150 tokens):\n\n{text_block}",
                },
            ]
            summary = await self._llm.generate(
                prompt, temperature=0.3, max_tokens=150
            )
            self._summary_cache = (self._summary_cache + "\n" + summary).strip()
            self._session_mgr.set_meta(
                f"summary:{self._session_id}", self._summary_cache
            )
            logger.debug("Stage-2 compaction complete")
        except Exception as exc:
            logger.warning("Stage-2 compaction failed: %s — hard fallback", exc)
            await self._stage3_hard_fallback()

    async def _stage3_hard_fallback(self) -> None:
        """Never crash — just drop the oldest messages."""
        if len(self._history) > 10:
            dropped = len(self._history) - 10
            self._history = self._history[-10:]
            self._session_mgr.overwrite_session(self._session_id, self._history)
            logger.warning("Stage-3 hard fallback: dropped %d messages", dropped)

    # ------------------------------------------------------------------
    # Reflection (background)
    # ------------------------------------------------------------------
    async def _maybe_reflect(self) -> None:
        """Every _REFLECT_EVERY messages, silently extract facts/prefs."""
        self._messages_since_reflect += 1
        if self._messages_since_reflect < _REFLECT_EVERY:
            return
        self._messages_since_reflect = 0
        asyncio.create_task(self._run_reflection())

    async def _run_reflection(self) -> None:
        try:
            recent = self._history[-20:]
            text_block = "\n".join(
                f"{m['role'].upper()}: {m['content']}" for m in recent
            )
            prompt = [
                {"role": "system", "content": (
                    "You extract durable facts and preferences from conversation. "
                    "Return JSON: {\"facts\": [{\"subject\":..., \"predicate\":..., \"object\":...}], "
                    "\"preferences\": [{\"key\":..., \"value\":...}]}"
                )},
                {"role": "user", "content": f"Conversation:\n{text_block}"},
            ]
            raw = await self._llm.generate(prompt, temperature=0.2, max_tokens=400)
            # Parse JSON
            match = re.search(r"\{.*\}", raw, re.DOTALL)
            if match:
                data = json.loads(match.group())
                if self._fact_store:
                    for f in data.get("facts", []):
                        if f.get("subject") and f.get("predicate") and f.get("object"):
                            self._fact_store.add(
                                f["subject"], f["predicate"], f["object"],
                                confidence=0.65, source="reflection"
                            )
                if self._profile:
                    for p in data.get("preferences", []):
                        if p.get("key") and p.get("value"):
                            self._profile.set(p["key"], p["value"])
            logger.debug("Background reflection complete")
        except Exception as exc:
            logger.debug("Background reflection failed silently: %s", exc)

    # ------------------------------------------------------------------
    # Tool execution
    # ------------------------------------------------------------------
    def _extract_tool_call(
        self, text: str
    ) -> Optional[Tuple[str, Dict[str, Any]]]:
        """Parse <tool_call>...</tool_call> block."""
        match = re.search(r"<tool_call>(.*?)</tool_call>", text, re.DOTALL)
        if not match:
            return None
        raw = match.group(1).strip()
        try:
            data = json.loads(raw)
            return data.get("name"), data.get("arguments", {})
        except json.JSONDecodeError:
            logger.debug("Failed to parse tool_call JSON: %s", raw[:100])
            return None

    def _extract_text_tool_call(
        self, text: str
    ) -> Optional[Tuple[str, Dict[str, Any], str]]:
        """
        Parse the first <use_tool>...</use_tool> block from model output.
        Returns (tool_name, args_dict, synthetic_id) or None.
        Used as fallback when native function calling doesn't trigger.
        """
        match = re.search(r"<use_tool>(.*?)</use_tool>", text, re.DOTALL)
        if not match:
            return None
        raw = match.group(1).strip()
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            # Try to strip trailing prose that slipped inside the tag
            json_match = re.search(r"\{.*\}", raw, re.DOTALL)
            if not json_match:
                logger.debug("Could not parse use_tool JSON: %s", raw[:120])
                return None
            try:
                data = json.loads(json_match.group())
            except json.JSONDecodeError:
                logger.debug("use_tool JSON still invalid: %s", raw[:120])
                return None

        name = data.get("name") or data.get("tool")
        args = data.get("args") or data.get("arguments") or data.get("parameters") or {}
        if not name:
            return None
        # Synthetic call ID so the caller has a consistent 3-tuple
        call_id = f"text_{hash(raw) & 0xFFFFFF:06x}"
        return name, args, call_id

    async def _execute_tool(
        self, name: str, args: Dict[str, Any]
    ) -> str:
        fn = self._tools.get(name)
        if fn is None:
            return f"Error: tool '{name}' not found."
        try:
            result = fn(**args)
            if asyncio.iscoroutine(result):
                result = await result
            return str(result) if result is not None else "(no output)"
        except Exception as exc:
            logger.warning("Tool '%s' raised: %s", name, exc)
            return f"Error executing {name}: {exc}"

    # ------------------------------------------------------------------
    # Public run interface
    # ------------------------------------------------------------------
    async def run(self, user_input: str) -> str:
        """
        Thread-safe entry point.
        Acquires per-session lock then calls _run_locked().
        """
        lock = get_session_lock(self._session_id)
        async with lock:
            return await self._run_locked(user_input)

    async def _run_locked(self, user_input: str, max_steps: int = 8) -> str:
        self._ensure_history_loaded()

        safe_input = self._safety.sanitize_content(user_input)
        await self._pre_search(safe_input)

        self._history.append({"role": "user", "content": safe_input})
        self._session_mgr.append_message(self._session_id, "user", safe_input)

        final_reply = ""
        # Working message list for this turn — may grow with tool call/result pairs
        turn_extra: List[Dict[str, Any]] = []

        for step in range(max_steps):
            system_prompt = self._build_system_prompt()
            messages: List[Dict[str, Any]] = [
                {"role": "system", "content": system_prompt}
            ]
            messages += self._assemble_context()
            messages += turn_extra   # tool call + result messages this turn

            if self._status_callback and step > 0:
                self._status_callback(f"step {step + 1}")

            try:
                text, tool_calls = await self._llm.generate_with_tools(
                    messages,
                    tools=self._openai_tools(),
                    temperature=0.7,
                )
            except asyncio.TimeoutError:
                final_reply = "Request timed out. Please try again."
                break
            except Exception as exc:
                logger.error("LLM generation error: %s", exc)
                final_reply = "I encountered an error processing your request."
                break

            # ── Native tool call (function calling API) ────────────────────
            if tool_calls:
                # Build the assistant tool-call message in OpenAI format
                raw_tool_calls = [
                    {
                        "id":       tc["id"],
                        "type":     "function",
                        "function": {
                            "name":      tc["name"],
                            "arguments": json.dumps(tc["arguments"]),
                        },
                    }
                    for tc in tool_calls
                ]
                assistant_msg: Dict[str, Any] = {
                    "role":       "assistant",
                    "content":    "",       # empty string, not None — avoids API rejections
                    "tool_calls": raw_tool_calls,
                }
                turn_extra.append(assistant_msg)

                # Execute each tool call and collect results
                for tc in tool_calls:
                    if self._status_callback:
                        self._status_callback(f"→ {tc['name']}")
                    result = await self._execute_tool(tc["name"], tc["arguments"])
                    turn_extra.append({
                        "role":         "tool",
                        "tool_call_id": tc["id"],
                        "content":      result,
                    })

                continue   # let LLM process the tool results

            # ── Text-based tool call fallback (<use_tool> tag) ─────────────
            # Handles models that return text instead of native tool_calls
            text_tc = self._extract_text_tool_call(text)
            if text_tc:
                tool_name, tool_args, call_id = text_tc
                if self._status_callback:
                    self._status_callback(f"→ {tool_name}")
                result = await self._execute_tool(tool_name, tool_args)
                # Append as a synthetic assistant + tool message pair
                turn_extra.append({
                    "role":    "assistant",
                    "content": text,            # keep the full text in context
                })
                turn_extra.append({
                    "role":    "user",
                    "content": f"[Tool result for {tool_name}]: {result}",
                })
                continue   # let LLM produce the final answer

            # ── Final text answer ──────────────────────────────────────────
            final_reply = _strip_thought(text)

            # Persist the full turn to history (flatten tool call/result messages)
            for msg in turn_extra:
                tc_list = msg.get("tool_calls")
                if tc_list:
                    names = [t["function"]["name"] for t in tc_list]
                    self._history.append({
                        "role":    "assistant",
                        "content": f"[tool calls: {names}]",
                    })
                else:
                    self._history.append({
                        "role":    msg["role"],
                        "content": str(msg.get("content", "")),
                    })
                self._session_mgr.append_message(
                    self._session_id,
                    msg["role"] if msg["role"] != "tool" else "user",
                    str(msg.get("content", "")),
                )
            self._history.append({"role": "assistant", "content": final_reply})
            self._session_mgr.append_message(self._session_id, "assistant", final_reply)
            break
        else:
            if not final_reply:
                final_reply = "Unable to complete your request in the allowed steps."

        asyncio.create_task(self._maybe_compact())
        asyncio.create_task(self._maybe_reflect())
        return final_reply
