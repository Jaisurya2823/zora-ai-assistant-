"""
KnowledgeExtractor — Background worker that extracts facts and preferences
from recent conversation history every 20 messages.
Runs as asyncio.create_task() — zero latency impact on user responses.
"""

import asyncio
import json
import logging
import re
from typing import List, Dict, Any, Optional

from zora.llm.base import LLMProvider
from zora.memory.facts import FactStore
from zora.memory.profile import UserProfile

logger = logging.getLogger(__name__)

_EXTRACTOR_SYSTEM = """You are a knowledge extraction subsystem.
Analyze the conversation and extract two types of durable knowledge about the user.

TYPE 1 — FACTS: Stable, timeless truths.
  Good: "studies Computer Science", "lives in Hyderabad", "uses Python"
  Bad: one-time events, emotional states, temporary tasks

TYPE 2 — PREFERENCES: How the user wants things done.
  Good: "prefers bullet points", "wants concise answers", "likes code examples"
  Bad: one-off requests, explicit commands about a single thing

Return ONLY valid JSON, nothing else:
{
  "facts": [
    {"subject": "user", "predicate": "is studying", "object": "Computer Science", "confidence": 0.8}
  ],
  "preferences": [
    {"key": "response_style", "value": "bullet points, concise"}
  ]
}

If nothing meaningful is found, return {"facts": [], "preferences": []}.
"""


class KnowledgeExtractor:
    def __init__(
        self,
        llm: LLMProvider,
        fact_store: FactStore,
        profile: UserProfile,
    ) -> None:
        self._llm = llm
        self._facts = fact_store
        self._profile = profile
        self._msg_count = 0
        self._extract_every = 20

    def on_message(self, history: List[Dict[str, str]]) -> None:
        """Call after each user message. Triggers extraction every N messages."""
        self._msg_count += 1
        if self._msg_count >= self._extract_every:
            self._msg_count = 0
            asyncio.create_task(self._extract(history[-30:]))

    async def _extract(self, recent: List[Dict[str, str]]) -> None:
        try:
            text = "\n".join(
                f"{m['role'].upper()}: {m['content']}" for m in recent
            )
            prompt = [
                {"role": "system", "content": _EXTRACTOR_SYSTEM},
                {"role": "user", "content": f"Conversation:\n{text}"},
            ]
            raw = await self._llm.generate(prompt, temperature=0.2, max_tokens=500)
            match = re.search(r"\{.*\}", raw, re.DOTALL)
            if not match:
                return
            data = json.loads(match.group())

            for f in data.get("facts", []):
                subj = f.get("subject", "").strip()
                pred = f.get("predicate", "").strip()
                obj = f.get("object", "").strip()
                conf = float(f.get("confidence", 0.7))
                if subj and pred and obj and conf >= 0.6:
                    self._facts.add(subj, pred, obj, confidence=conf, source="extractor")

            for p in data.get("preferences", []):
                key = p.get("key", "").strip()
                val = p.get("value", "").strip()
                if key and val:
                    self._profile.set(key, val)

            logger.debug("KnowledgeExtractor: extracted %d facts, %d prefs",
                         len(data.get("facts", [])), len(data.get("preferences", [])))
        except Exception as exc:
            logger.debug("KnowledgeExtractor failed silently: %s", exc)
