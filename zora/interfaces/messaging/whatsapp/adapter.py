"""
Zora WhatsApp Adapter (Meta Cloud API)
=======================================
Implements a FastAPI webhook for the Meta WhatsApp Business Cloud API.

Required env vars:
  WHATSAPP_TOKEN            — Meta user access token
  WHATSAPP_PHONE_NUMBER_ID  — Sender phone number ID
  WHATSAPP_VERIFY_TOKEN     — Your chosen verification token for webhook setup

Webhook URL: POST /whatsapp/webhook
Verification: GET /whatsapp/webhook
"""

import hashlib
import hmac
import logging
import os
from typing import Any, Dict, Optional

import httpx
from fastapi import FastAPI, Request, Response, HTTPException
from fastapi.responses import PlainTextResponse

from zora.config.settings import ZoraConfig
from zora.db.manager import ZoraDB
from zora.llm import build_provider
from zora.memory.embeddings import EmbeddingManager
from zora.memory.hybrid_search import HybridSearcher
from zora.memory.facts import FactStore
from zora.memory.profile import UserProfile
from zora.agents.session import SessionManager
from zora.agents.agent import AgentLoop
from zora.tools.general.web_search import WebSearchTool
from zora.tools.general.calculator import CalculatorTool
from zora.tools.general.datetime_tool import DateTimeTool
from zora.tools.general.rag import RAGTool
from zora.utils.logger import setup_logger

logger = logging.getLogger(__name__)

_WA_API_URL = "https://graph.facebook.com/v19.0/{phone_number_id}/messages"


class ZoraWhatsAppAdapter:
    def __init__(self, config: ZoraConfig, db: ZoraDB) -> None:
        self._config = config
        self._db = db
        self._session_mgr = SessionManager(db)
        self._fact_store = FactStore(db)
        self._profile = UserProfile(db)
        embedder = EmbeddingManager(db)
        self._searcher = HybridSearcher(db, embedder)
        self._agents: Dict[str, AgentLoop] = {}

    def _get_agent(self, phone: str) -> AgentLoop:
        if phone not in self._agents:
            session_id = f"whatsapp_{phone}"
            agent = AgentLoop(
                workspace_dir=self._config.workspace_dir,
                llm_provider=build_provider(self._config),
                session_manager=self._session_mgr,
                session_id=session_id,
                db=self._db,
                fact_store=self._fact_store,
                user_profile=self._profile,
                searcher=self._searcher,
            )
            for t in [
                WebSearchTool(),
                CalculatorTool(),
                DateTimeTool(),
                RAGTool(searcher=self._searcher),
            ]:
                agent.register_tool(t.name, t.run, t.to_schema())
            self._agents[phone] = agent
        return self._agents[phone]

    async def send_message(self, to: str, text: str) -> None:
        """Send a WhatsApp text message via Meta Cloud API."""
        url = _WA_API_URL.format(phone_number_id=self._config.whatsapp_phone_number_id)
        headers = {
            "Authorization": f"Bearer {self._config.whatsapp_token}",
            "Content-Type": "application/json",
        }
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to,
            "type": "text",
            "text": {"body": text[:4096]},
        }
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(url, json=payload, headers=headers)
            if resp.status_code >= 400:
                logger.error(
                    "WhatsApp send failed: %s %s", resp.status_code, resp.text
                )

    async def handle_webhook(self, body: Dict[str, Any]) -> None:
        """Process incoming WhatsApp webhook payload."""
        try:
            entry = body.get("entry", [{}])[0]
            changes = entry.get("changes", [{}])[0]
            value = changes.get("value", {})
            messages = value.get("messages", [])
            if not messages:
                return

            msg = messages[0]
            if msg.get("type") != "text":
                return  # Ignore non-text messages

            from_phone = msg.get("from", "")
            text = msg.get("text", {}).get("body", "").strip()
            if not from_phone or not text:
                return

            agent = self._get_agent(from_phone)
            reply = await agent.run(text)
            await self.send_message(from_phone, reply)

        except Exception as exc:
            logger.exception("WhatsApp webhook processing error")


def build_whatsapp_app(config: ZoraConfig, db: ZoraDB) -> FastAPI:
    """Build and return a FastAPI app with WhatsApp webhook routes."""
    wa = ZoraWhatsAppAdapter(config, db)
    app = FastAPI(title="Zora WhatsApp", docs_url=None)

    @app.get("/whatsapp/webhook")
    async def verify(request: Request):
        """Meta webhook verification handshake."""
        params = dict(request.query_params)
        mode = params.get("hub.mode")
        token = params.get("hub.verify_token")
        challenge = params.get("hub.challenge")
        if mode == "subscribe" and token == config.whatsapp_verify_token:
            return PlainTextResponse(challenge or "")
        raise HTTPException(status_code=403, detail="Verification failed")

    @app.post("/whatsapp/webhook")
    async def webhook(request: Request):
        body = await request.json()
        await wa.handle_webhook(body)
        return Response(content="OK", status_code=200)

    return app


def run_whatsapp() -> None:
    import uvicorn

    config = ZoraConfig.load()
    setup_logger("zora.whatsapp", config.workspace_dir)
    db_path = os.path.join(config.workspace_dir, "zora.db")
    db = ZoraDB(db_path)
    db.ensure_schema()
    app = build_whatsapp_app(config, db)
    uvicorn.run(app, host=config.api_host, port=config.api_port + 1)
