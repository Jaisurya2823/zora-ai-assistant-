import asyncio
import json
import logging
from typing import List, Dict, Any, Optional, Tuple

from zora.llm.base import LLMProvider

logger = logging.getLogger(__name__)

_GROQ_BASE_URL = "https://api.groq.com/openai/v1"

# Non-chat model substrings to skip when auto-discovering
_SKIP_KEYWORDS = (
    "whisper", "guard", "tts", "orpheus", "safeguard",
    "prompt-guard", "vision", "embed",
)

# Preferred model substrings — larger / newer ranked higher
_PREFER_ORDER = (
    "120b", "70b", "72b", "32b", "27b", "20b", "17b",
    "13b", "8b", "7b",
)


def _rank_model(model_id: str) -> int:
    s = model_id.lower()
    for i, kw in enumerate(_PREFER_ORDER):
        if kw in s:
            return i
    return len(_PREFER_ORDER)


def _is_chat_model(model_id: str) -> bool:
    s = model_id.lower()
    return not any(kw in s for kw in _SKIP_KEYWORDS)



class GroqProvider(LLMProvider):
    """
    Groq API provider using the OpenAI-compatible endpoint.

    Model selection strategy (in order):
      1. Try the model from .env / config.
      2. If that fails, query Groq /v1/models to get the account's real list.
      3. Sort by size preference, skip non-chat models.
      4. Try each until one succeeds — lock on it for the session.
    """

    def __init__(self, api_key: str, model: str = "openai/gpt-oss-120b") -> None:
        if not api_key:
            raise ValueError("Groq API key must not be empty.")
        self._api_key  = api_key.strip()
        self._model    = model.strip() or "openai/gpt-oss-120b"
        self._resolved = False

    @property
    def name(self) -> str:
        return f"groq/{self._model}"

    @property
    def is_available(self) -> bool:
        return bool(self._api_key)

    # ── Public API ──────────────────────────────────────────────────────────

    async def generate(
        self,
        messages: List[Dict[str, Any]],
        *,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        timeout: float = 60.0,
    ) -> str:
        text, _ = await self.generate_with_tools(
            messages,
            tools=None,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=timeout,
        )
        return text

    async def generate_with_tools(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        *,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        timeout: float = 60.0,
    ) -> Tuple[str, Optional[List[Dict[str, Any]]]]:
        """
        Returns (text, tool_calls).
        tool_calls is a list of {"id", "name", "arguments"} dicts, or None.
        Uses OpenAI native function calling when tools are provided.
        """
        from openai import AsyncOpenAI
        client = AsyncOpenAI(api_key=self._api_key, base_url=_GROQ_BASE_URL)

        # tools are already in OpenAI format from agent._openai_tools() — don't re-wrap
        if self._resolved:
            return await self._call(client, self._model, messages,
                                    tools, temperature, max_tokens, timeout)

        # Try configured model first
        try:
            result = await self._call(client, self._model, messages,
                                      tools, temperature, max_tokens, timeout)
            self._resolved = True
            return result
        except Exception as exc:
            if not _is_model_error(exc):
                raise
            logger.debug("Configured model '%s' unavailable: %s", self._model, exc)

        # Discover what this account actually has access to
        discovered = await self._discover_models(client)
        if not discovered:
            raise RuntimeError(
                "Could not reach Groq or no chat models found on this account.\n"
                "Check your API key at https://console.groq.com"
            )

        last_exc: Optional[Exception] = None
        for model_id in discovered:
            try:
                result = await self._call(client, model_id, messages,
                                          tools, temperature, max_tokens, timeout)
                old = self._model
                self._model    = model_id
                self._resolved = True
                print(
                    f"\n[Zora] Auto-selected model: {model_id}\n"
                    f"       ('{old}' was not available on your Groq plan)\n"
                    f"       Add  GROQ_MODEL={model_id}  to your .env to silence this.\n"
                )
                return result
            except Exception as exc:
                logger.debug("Model '%s' failed: %s", model_id, exc)
                last_exc = exc
                continue

        raise RuntimeError(
            f"No working Groq model found.\nTried: {discovered}\n"
            f"Last error: {last_exc}\n"
            "Visit https://console.groq.com to see your account's available models."
        ) from last_exc

    # ── Internals ───────────────────────────────────────────────────────────

    async def _discover_models(self, client) -> List[str]:
        try:
            response = await asyncio.wait_for(client.models.list(), timeout=10.0)
            ids = [m.id for m in response.data if _is_chat_model(m.id)]
            ids.sort(key=_rank_model)
            logger.info("Groq model discovery: %s", ids)
            return ids
        except Exception as exc:
            logger.warning("Model discovery failed: %s", exc)
            return []

    async def _call(
        self,
        client,
        model: str,
        messages: List[Dict[str, Any]],
        openai_tools: Optional[List[Dict[str, Any]]],
        temperature: float,
        max_tokens: Optional[int],
        timeout: float,
    ) -> Tuple[str, Optional[List[Dict[str, Any]]]]:
        kwargs: Dict[str, Any] = {
            "model":       model,
            "messages":    messages,
            "temperature": temperature,
        }
        if max_tokens is not None:
            kwargs["max_tokens"] = max_tokens
        if openai_tools:
            kwargs["tools"]       = openai_tools
            kwargs["tool_choice"] = "auto"

        try:
            response = await asyncio.wait_for(
                client.chat.completions.create(**kwargs),
                timeout=timeout,
            )
        except Exception as exc:
            # Some models don't support function calling — retry without tools
            if openai_tools and _is_tools_error(exc):
                logger.warning(
                    "Model '%s' rejected tools param (%s) — retrying without function calling",
                    model, exc,
                )
                kwargs.pop("tools", None)
                kwargs.pop("tool_choice", None)
                response = await asyncio.wait_for(
                    client.chat.completions.create(**kwargs),
                    timeout=timeout,
                )
            else:
                raise

        choice = response.choices[0]
        msg    = choice.message

        # ── Native function-calling response ──────────────────────────────
        if msg.tool_calls:
            tool_calls = []
            for tc in msg.tool_calls:
                try:
                    args = json.loads(tc.function.arguments) if tc.function.arguments else {}
                except json.JSONDecodeError:
                    args = {}
                tool_calls.append({
                    "id":        tc.id,
                    "name":      tc.function.name,
                    "arguments": args,
                })
            return "", tool_calls

        # ── Regular text response (or fallback when tools not supported) ──
        content = msg.content or ""
        return content, None


def _is_model_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(k in msg for k in (
        "model_not_found", "does not exist", "decommissioned",
        "not found", "404", "model_decommissioned",
    ))


def _is_tools_error(exc: Exception) -> bool:
    """True when the error is about function calling not being supported."""
    msg = str(exc).lower()
    return any(k in msg for k in (
        "tool", "function call", "function_call", "not support",
        "unsupported", "invalid parameter", "tools",
        "400", "unprocessable",
    ))
