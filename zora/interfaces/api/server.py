"""
Zora REST API Server (FastAPI)
==============================
Endpoints:
  POST /chat           — Send a message, get a reply
  POST /clear/{sid}    — Clear a session
  GET  /sessions/{sid} — Get session history
  GET  /health         — Health check
"""

import asyncio
import logging
import os
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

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
from zora.tools.general.rag import RAGTool, DocumentIndexTool
from zora.utils.logger import setup_logger

logger = logging.getLogger(__name__)

app = FastAPI(title="Zora AI", version="1.0.0", docs_url="/docs")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Global singletons (initialized on startup)
_config: Optional[ZoraConfig] = None
_db: Optional[ZoraDB] = None
_agents: dict[str, AgentLoop] = {}
_session_mgr: Optional[SessionManager] = None
_fact_store: Optional[FactStore] = None
_profile: Optional[UserProfile] = None
_searcher: Optional[HybridSearcher] = None


def _get_or_create_agent(session_id: str) -> AgentLoop:
    if session_id not in _agents:
        agent = AgentLoop(
            workspace_dir=_config.workspace_dir,
            llm_provider=build_provider(_config),
            session_manager=_session_mgr,
            session_id=session_id,
            db=_db,
            fact_store=_fact_store,
            user_profile=_profile,
            searcher=_searcher,
        )
        # Register standard tools
        for t in [
            WebSearchTool(),
            CalculatorTool(),
            DateTimeTool(),
            RAGTool(searcher=_searcher),
            DocumentIndexTool(searcher=_searcher, workspace_dir=_config.workspace_dir),
        ]:
            agent.register_tool(t.name, t.run, t.to_schema())

        _agents[session_id] = agent
    return _agents[session_id]


@app.on_event("startup")
async def startup() -> None:
    global _config, _db, _session_mgr, _fact_store, _profile, _searcher

    _config = ZoraConfig.load()
    setup_logger("zora.api", _config.workspace_dir,
                 level=logging.getLevelName(_config.log_level))

    db_path = os.path.join(_config.workspace_dir, "zora.db")
    _db = ZoraDB(db_path)
    _db.ensure_schema()

    embedder = EmbeddingManager(_db)
    _searcher = HybridSearcher(_db, embedder)
    _fact_store = FactStore(_db)
    _profile = UserProfile(_db)
    _session_mgr = SessionManager(_db)

    logger.info("Zora API started — model: %s", _config.groq_model)


@app.on_event("shutdown")
async def shutdown() -> None:
    if _db:
        _db.close()


# ── Models ─────────────────────────────────────────────────────────────

class ChatRequest(BaseModel):
    message: str
    session_id: str = "api_default"


class ChatResponse(BaseModel):
    reply: str
    session_id: str


# ── Endpoints ──────────────────────────────────────────────────────────

@app.get("/health")
async def health():
    return {"status": "ok", "model": _config.groq_model if _config else "uninitialized"}


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest):
    if not req.message.strip():
        raise HTTPException(status_code=400, detail="message must not be empty")

    agent = _get_or_create_agent(req.session_id)
    try:
        reply = await agent.run(req.message)
    except asyncio.TimeoutError:
        raise HTTPException(status_code=504, detail="LLM request timed out")
    except Exception as exc:
        logger.exception("Chat error for session %s", req.session_id)
        raise HTTPException(status_code=500, detail=str(exc))

    return ChatResponse(reply=reply, session_id=req.session_id)


@app.post("/clear/{session_id}")
async def clear_session(session_id: str):
    if _session_mgr:
        _session_mgr.clear_session(session_id)
    if session_id in _agents:
        agent = _agents[session_id]
        agent._history = []
        agent._summary_cache = ""
        agent._history_loaded = False
    return {"cleared": session_id}


@app.get("/sessions/{session_id}")
async def get_session(session_id: str):
    if not _session_mgr:
        raise HTTPException(status_code=503, detail="Not initialized")
    messages = _session_mgr.load_session(session_id)
    return {"session_id": session_id, "messages": messages, "count": len(messages)}


def run_server() -> None:
    import uvicorn

    cfg = ZoraConfig.load()
    uvicorn.run(
        "zora.interfaces.api.server:app",
        host=cfg.api_host,
        port=cfg.api_port,
        reload=False,
    )
