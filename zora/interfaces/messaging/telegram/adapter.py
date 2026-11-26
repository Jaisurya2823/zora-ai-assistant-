"""
Zora Telegram Bot Adapter
=========================
Requires: python-telegram-bot>=20.0
Each Telegram chat_id gets its own Zora session and AgentLoop instance.
"""

import logging
import os
from typing import Dict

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


class ZoraTelegramBot:
    """
    Wraps python-telegram-bot Application.
    Each chat_id → separate AgentLoop with its own session.
    """

    def __init__(self, config: ZoraConfig, db: ZoraDB) -> None:
        self._config = config
        self._db = db
        self._session_mgr = SessionManager(db)
        self._fact_store = FactStore(db)
        self._profile = UserProfile(db)
        embedder = EmbeddingManager(db)
        self._searcher = HybridSearcher(db, embedder)
        self._agents: Dict[str, AgentLoop] = {}

    def _get_agent(self, chat_id: str) -> AgentLoop:
        if chat_id not in self._agents:
            session_id = f"telegram_{chat_id}"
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
                DocumentIndexTool(
                    searcher=self._searcher,
                    workspace_dir=self._config.workspace_dir,
                ),
            ]:
                agent.register_tool(t.name, t.run, t.to_schema())
            self._agents[chat_id] = agent
        return self._agents[chat_id]

    async def _handle_message(self, update, context) -> None:
        """Handler for incoming Telegram messages."""
        if not update.message or not update.message.text:
            return

        chat_id = str(update.message.chat_id)
        user_text = update.message.text.strip()

        if user_text.lower() in ("/start", "/help"):
            await update.message.reply_text(
                "Hi! I'm Zora, your AI assistant.\n"
                "Send me any message and I'll respond.\n\n"
                "Commands:\n"
                "/clear — Reset our conversation\n"
                "/help  — Show this help"
            )
            return

        if user_text.lower() == "/clear":
            self._session_mgr.clear_session(f"telegram_{chat_id}")
            if chat_id in self._agents:
                a = self._agents[chat_id]
                a._history = []
                a._summary_cache = ""
                a._history_loaded = False
            await update.message.reply_text("Conversation cleared.")
            return

        # Show typing indicator
        await context.bot.send_chat_action(chat_id=chat_id, action="typing")

        agent = self._get_agent(chat_id)
        try:
            reply = await agent.run(user_text)
        except Exception as exc:
            logger.exception("Telegram agent error for chat %s", chat_id)
            reply = "Sorry, I encountered an error. Please try again."

        # Telegram has a 4096-char limit; split if needed
        if len(reply) <= 4096:
            await update.message.reply_text(reply)
        else:
            for i in range(0, len(reply), 4096):
                await update.message.reply_text(reply[i:i + 4096])

    def run(self) -> None:
        """Start the Telegram bot (blocking)."""
        try:
            from telegram.ext import Application, MessageHandler, filters
        except ImportError:
            raise RuntimeError(
                "python-telegram-bot is not installed. "
                "Run: pip install 'python-telegram-bot>=20.0'"
            )

        if not self._config.telegram_token:
            raise ValueError(
                "TELEGRAM_BOT_TOKEN is not set in your .env file."
            )

        app = (
            Application.builder()
            .token(self._config.telegram_token)
            .build()
        )
        app.add_handler(
            MessageHandler(filters.TEXT & ~filters.COMMAND, self._handle_message)
        )
        app.add_handler(
            MessageHandler(filters.COMMAND, self._handle_message)
        )

        logger.info("Telegram bot starting...")
        app.run_polling(drop_pending_updates=True)


def run_telegram() -> None:
    config = ZoraConfig.load()
    setup_logger("zora.telegram", config.workspace_dir)
    db_path = os.path.join(config.workspace_dir, "zora.db")
    db = ZoraDB(db_path)
    db.ensure_schema()
    bot = ZoraTelegramBot(config, db)
    bot.run()
