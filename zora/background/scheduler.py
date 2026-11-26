"""
Background task scheduler for Zora.
Runs periodic maintenance: memory cleanup, reminder checker.
Uses asyncio — no APScheduler dependency.
"""

import asyncio
import logging
import time
from typing import Callable, List, Optional

from zora.db.manager import ZoraDB

logger = logging.getLogger(__name__)


class ScheduledTask:
    def __init__(self, name: str, coro_fn: Callable, interval_seconds: int) -> None:
        self.name = name
        self.coro_fn = coro_fn
        self.interval = interval_seconds

    async def maybe_run(self, tick: int) -> None:
        if tick % self.interval == 0:
            try:
                await self.coro_fn()
                logger.debug("ScheduledTask '%s' ran at tick %d", self.name, tick)
            except Exception as exc:
                logger.warning("ScheduledTask '%s' failed: %s", self.name, exc)


class BackgroundScheduler:
    """
    Lightweight asyncio-based background scheduler.
    Tasks run every N seconds (multiples of the base interval).
    """

    _BASE_INTERVAL = 60  # seconds between ticks

    def __init__(self, db: ZoraDB,
                 reminder_notify_fn: Optional[Callable] = None) -> None:
        self._db = db
        self._tasks: List[ScheduledTask] = []
        self._tick = 0
        self._reminder_notify_fn = reminder_notify_fn
        self._register_defaults()

    def _register_defaults(self) -> None:
        # Embedding cleanup every 6 hours
        self.add_task("memory_cleanup", self._cleanup_old_embeddings, 6 * 3600)
        # Reminder check every 60 seconds
        self.add_task("reminder_check", self._check_reminders, 60)

    def add_task(self, name: str, coro_fn: Callable, interval_seconds: int) -> None:
        self._tasks.append(ScheduledTask(name, coro_fn, interval_seconds))

    def set_reminder_notify(self, fn: Callable) -> None:
        """Set a callback for fired reminders. Called with reminder dict."""
        self._reminder_notify_fn = fn

    async def run(self) -> None:
        """Main scheduler loop. Runs until cancelled."""
        await asyncio.sleep(5)  # Let the system settle at startup
        while True:
            self._tick += self._BASE_INTERVAL
            for task in self._tasks:
                await task.maybe_run(self._tick)
            await asyncio.sleep(self._BASE_INTERVAL)

    async def _cleanup_old_embeddings(self) -> None:
        """Remove embedding cache entries older than 30 days."""
        conn = self._db.get_connection()
        cur = conn.execute(
            """DELETE FROM embedding_cache
               WHERE created_at < strftime('%Y-%m-%dT%H:%M:%fZ', 'now', '-30 days')"""
        )
        conn.commit()
        if cur.rowcount:
            logger.info("Cleaned up %d stale embedding cache entries", cur.rowcount)

    async def _check_reminders(self) -> None:
        """Fire any due reminders."""
        try:
            from zora.tools.general.reminders import check_due_reminders
            fired = await check_due_reminders(self._db, self._reminder_notify_fn)
            if fired:
                logger.info("Fired %d reminder(s)", len(fired))
        except Exception as exc:
            logger.warning("Reminder check failed: %s", exc)
