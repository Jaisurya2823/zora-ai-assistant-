import asyncio
import logging

logger = logging.getLogger(__name__)

_running = False


async def _run_compact(agent_loop) -> None:
    global _running
    try:
        _running = True
        await agent_loop._maybe_compact()
    except Exception as exc:
        logger.debug("Background compaction failed silently: %s", exc)
    finally:
        _running = False


def trigger_background_compact(agent_loop) -> None:
    """
    Fire-and-forget context compaction after each agent response.
    Skips if a compaction is already running.
    """
    global _running
    if _running:
        return
    try:
        loop = asyncio.get_event_loop()
        loop.create_task(_run_compact(agent_loop))
    except RuntimeError:
        pass
