"""
Zora Terminal Interface — with Full Voice Support
=================================================
Text mode: type messages as normal.
Voice (push-to-talk): press Enter to start, Enter to stop.
Voice (always-on):    say "Zora <command>" anytime — wake word activates.

Commands (any mode):
  exit / quit    — End session
  clear          — Reset conversation history
  voice on/off   — Toggle voice I/O (push-to-talk mode)
  voice in       — Voice input only (Zora replies in text)
  voice out      — Text input, Zora speaks replies
  voice always   — Always-on wake-word mode ("Zora, ...")
  profile        — Show user profile
  facts          — Show stored facts
  status         — System info
  reminders      — List upcoming reminders
  notes          — List recent notes
  help           — Show commands
"""

import asyncio
import logging
import os
import sys
import threading

from zora.config.settings import ZoraConfig
from zora.db.manager import ZoraDB
from zora.llm import build_provider
from zora.memory.embeddings import EmbeddingManager
from zora.memory.hybrid_search import HybridSearcher
from zora.memory.facts import FactStore
from zora.memory.profile import UserProfile
from zora.agents.session import SessionManager
from zora.agents.agent import AgentLoop
from zora.background.scheduler import BackgroundScheduler
from zora.background.knowledge_extractor import KnowledgeExtractor
from zora.tools.general.web_search import WebSearchTool
from zora.tools.general.calculator import CalculatorTool
from zora.tools.general.datetime_tool import DateTimeTool
from zora.tools.general.rag import RAGTool, DocumentIndexTool
from zora.tools.general.file_manager import (
    FileReadTool, FileWriteTool, FileListTool, FileDeleteTool, FileSearchTool,
)
from zora.tools.general.shell_tool import ShellTool
from zora.tools.general.notes import (
    NoteAddTool, NoteListTool, NoteReadTool, NoteDeleteTool, NoteSearchTool,
)
from zora.tools.general.reminders import (
    ReminderAddTool, ReminderListTool, ReminderDeleteTool,
)
from zora.tools.general.system_info import SystemInfoTool
from zora.tools.general.weather import WeatherTool
from zora.tools.general.extra_tools import (
    FolderCreateTool, FolderDeleteTool,
    FileCopyTool, FileRenameTool,
    UrlFetchTool,
    PythonRunTool,
    TodoAddTool, TodoListTool, TodoDoneTool, TodoDeleteTool,
    TextFormatTool,
    ClipboardReadTool, ClipboardWriteTool,
)
from zora.tools.general.pc_control import (
    ScreenshotTool,
    MouseClickTool, MouseMoveTool,
    TypeTextTool, KeyPressTool,
    OpenAppTool, ScrollTool,
    GetScreenTextTool, FindOnScreenTool, WaitForScreenTool,
)
from zora.tools.general.browser_tools import (
    BrowserOpenTool, BrowserScreenshotTool,
    BrowserClickTool, BrowserTypeTool,
    BrowserReadTool, BrowserWaitTool,
    BrowserScrollTool, BrowserExecuteJSTool, BrowserCloseTool,
)
from zora.tools.general.doc_tools import (
    DocReadTool, DocSummarizeTool,
    DataAnalyzeTool, DataQueryTool, ImageDescribeTool,
)
from zora.utils.logger import setup_logger

logger = logging.getLogger(__name__)

SESSION_ID = "terminal_default"

_BANNER = """
╔══════════════════════════════════════════════════╗
║          Z O R A  — AI Assistant  v4             ║
╠══════════════════════════════════════════════════╣
║  Commands:                                       ║
║    voice on/off   — Push-to-talk voice           ║
║    voice in       — Mic input only               ║
║    voice out      — Spoken replies               ║
║    voice always   — Always-on wake word          ║
║    clear          — Reset session                ║
║    profile        — User profile                 ║
║    facts          — Stored facts                 ║
║    notes          — Recent notes                 ║
║    reminders      — Upcoming reminders           ║
║    status         — System info                  ║
║    tools          — List available tools         ║
║    exit / quit    — Exit                         ║
╠══════════════════════════════════════════════════╣
║  Tools (58):  files · folders · notes · todos    ║
║               reminders · web · calc · weather   ║
║               python · shell · clipboard         ║
║               screenshot · click · type · ocr    ║
║               browser · docs · data · images     ║
╚══════════════════════════════════════════════════╝
"""


# ── Voice availability check ─────────────────────────────────────────────────

def _check_voice_deps() -> dict:
    """Return which voice dependencies are available."""
    result = {
        "sounddevice": False, "soundfile": False,
        "edge_tts": False, "numpy": False, "webrtcvad": False,
    }
    try:
        import sounddevice  # noqa
        result["sounddevice"] = True
    except ImportError:
        pass
    try:
        import soundfile  # noqa
        result["soundfile"] = True
    except ImportError:
        pass
    try:
        import edge_tts  # noqa
        result["edge_tts"] = True
    except ImportError:
        pass
    try:
        import numpy  # noqa
        result["numpy"] = True
    except ImportError:
        pass
    try:
        try:
            import webrtcvad  # noqa
        except ImportError:
            import webrtcvad_wheels  # noqa  # type: ignore
        result["webrtcvad"] = True
    except ImportError:
        pass
    return result


# ── Stack builder ─────────────────────────────────────────────────────────────

async def _build_stack(config: ZoraConfig):
    db_path = os.path.join(config.workspace_dir, "zora.db")
    db = ZoraDB(db_path)
    db.ensure_schema()

    llm = build_provider(config)
    embedder = EmbeddingManager(db)
    searcher = HybridSearcher(db, embedder)
    fact_store = FactStore(db)
    profile = UserProfile(db)
    session_mgr = SessionManager(db)

    agent = AgentLoop(
        workspace_dir=config.workspace_dir,
        llm_provider=llm,
        session_manager=session_mgr,
        session_id=SESSION_ID,
        db=db,
        fact_store=fact_store,
        user_profile=profile,
        searcher=searcher,
    )

    ws = config.workspace_dir
    for t in [
        # Search & utility
        WebSearchTool(),
        CalculatorTool(),
        DateTimeTool(),
        # RAG / document memory
        RAGTool(searcher=searcher),
        DocumentIndexTool(searcher=searcher, workspace_dir=ws),
        # File manager (read/write/list/delete/search)
        FileReadTool(ws), FileWriteTool(ws), FileListTool(ws),
        FileDeleteTool(ws), FileSearchTool(ws),
        # Folder manager
        FolderCreateTool(ws), FolderDeleteTool(ws),
        # File operations (copy / rename-move)
        FileCopyTool(ws), FileRenameTool(ws),
        # Shell (sandboxed)
        ShellTool(ws),
        # Web content
        UrlFetchTool(),
        # Code execution
        PythonRunTool(),
        # Notes
        NoteAddTool(db), NoteListTool(db), NoteReadTool(db),
        NoteDeleteTool(db), NoteSearchTool(db),
        # Reminders
        ReminderAddTool(db), ReminderListTool(db), ReminderDeleteTool(db),
        # Todo list
        TodoAddTool(db), TodoListTool(db), TodoDoneTool(db), TodoDeleteTool(db),
        # Text formatting utility
        TextFormatTool(),
        # Clipboard (requires pyperclip)
        ClipboardReadTool(), ClipboardWriteTool(),
        # System info & weather
        SystemInfoTool(),
        WeatherTool(),
        # ── Phase 1: PC Control (pyautogui + mss) ──────────────────
        ScreenshotTool(ws),
        MouseClickTool(), MouseMoveTool(),
        TypeTextTool(), KeyPressTool(),
        OpenAppTool(),
        ScrollTool(),
        GetScreenTextTool(), FindOnScreenTool(), WaitForScreenTool(),
        # ── Phase 1: Browser Automation (Playwright) ───────────────
        BrowserOpenTool(ws), BrowserScreenshotTool(ws),
        BrowserClickTool(), BrowserTypeTool(),
        BrowserReadTool(), BrowserWaitTool(),
        BrowserScrollTool(), BrowserExecuteJSTool(), BrowserCloseTool(ws),
        # ── Phase 1: Document + Data Tools ────────────────────────
        DocReadTool(ws), DocSummarizeTool(ws),
        DataAnalyzeTool(ws), DataQueryTool(ws), ImageDescribeTool(ws),
    ]:
        agent.register_tool(t.name, t.run, t.to_schema())

    scheduler = BackgroundScheduler(db)
    extractor = KnowledgeExtractor(llm, fact_store, profile)

    return agent, scheduler, extractor, fact_store, profile, db, session_mgr


# ── Voice recording helper ────────────────────────────────────────────────────

_PUSH_EXIT = "__EXIT__"   # sentinel returned when user wants to quit during PTT

def _record_push_to_talk(listener) -> str:
    """
    Blocking push-to-talk (runs in a thread via run_in_executor).
    - Prints prompt; if user types 'exit'/'quit' → returns _PUSH_EXIT sentinel.
    - Otherwise waits for Enter → starts recording → waits for Enter → stops.
    Returns transcribed text, "" on silence, or _PUSH_EXIT to quit.
    """
    try:
        resp = input("  [🎙  Press Enter to record | type 'exit' to quit] ").strip()
    except (EOFError, KeyboardInterrupt):
        return _PUSH_EXIT
    if resp.lower() in ("exit", "quit", "q"):
        return _PUSH_EXIT

    try:
        listener.start_recording()
        print("  [🔴 Recording... Press Enter to stop]", flush=True)
        input()
    except (EOFError, KeyboardInterrupt):
        try:
            listener._recorder.stop()
        except Exception:
            pass
        return _PUSH_EXIT

    text = listener.stop_and_transcribe()
    if text:
        print(f"  [You said]: {text}")
    else:
        print("  [No speech detected]")
    return text


# ── Main loop ─────────────────────────────────────────────────────────────────

async def main() -> None:
    try:
        config = ZoraConfig.load()
    except ValueError as exc:
        print(f"[ERROR] {exc}")
        sys.exit(1)

    setup_logger("zora", config.workspace_dir,
                 level=logging.getLevelName(config.log_level))

    print("Starting Zora...")
    (agent, scheduler, extractor, fact_store,
     profile, db, session_mgr) = await _build_stack(config)

    # Voice state
    voice_in     = False   # microphone → Whisper (push-to-talk)
    voice_out    = False   # Zora speaks replies
    voice_always = False   # always-on wake word mode
    listener     = None    # push-to-talk VoiceListener
    vad_listener = None    # always-on VADListener
    speaker      = None

    # Check voice dependencies
    deps = _check_voice_deps()
    voice_ready  = deps["sounddevice"] and deps["soundfile"] and deps["numpy"]
    tts_ready    = deps["edge_tts"]
    vad_ready    = voice_ready and deps["webrtcvad"]

    # Reminder notification — prints to terminal when a reminder fires
    def _reminder_fired(r: dict) -> None:
        print(f"\n\n  ⏰  REMINDER: {r['message']}\n")
        if voice_out and speaker:
            loop.run_in_executor(None, speaker.speak, f"Reminder: {r['message']}")

    scheduler.set_reminder_notify(_reminder_fired)
    asyncio.create_task(scheduler.run())

    prior = session_mgr.load_session(SESSION_ID)
    msg = f"Restored {len(prior)} messages." if prior else "Fresh session."
    print(f"[OK] {msg}")
    print(_BANNER)

    loop = asyncio.get_event_loop()

    while True:
        try:
            # ── Input ──────────────────────────────────────────────
            if voice_always and vad_listener:
                # Always-on wake word mode
                print("  [👂 Listening... say 'Zora <command>']", flush=True)
                raw_input = await vad_listener.listen_for_command_async()
                if raw_input is None:
                    continue
                if raw_input == "":
                    # Wake word only — prompt for command via mic
                    print("  [🟢 Zora heard — speak your command]", flush=True)
                    raw_input = await vad_listener.listen_for_command_async()
                    if not raw_input:
                        continue
                user_input = raw_input
                print(f"You [wake]: {user_input}")

            elif voice_in and listener:
                # Push-to-talk voice input
                try:
                    raw_input = await loop.run_in_executor(
                        None, _record_push_to_talk, listener
                    )
                except asyncio.CancelledError:
                    print("\nGoodbye.")
                    break
                if raw_input == _PUSH_EXIT:
                    if voice_out and speaker:
                        await loop.run_in_executor(None, speaker.speak, "Goodbye.")
                    print("Goodbye.")
                    break
                if not raw_input:
                    continue
                user_input = raw_input
            else:
                # Text input
                mode_tag = ""
                if voice_always:
                    mode_tag = " [wake]"
                elif voice_in and voice_out:
                    mode_tag = " [voice]"
                elif voice_in:
                    mode_tag = " [mic]"
                elif voice_out:
                    mode_tag = " [speaker]"
                print(f"You{mode_tag}: ", end="", flush=True)
                user_input = (
                    await loop.run_in_executor(None, sys.stdin.readline)
                ).strip()

            if not user_input:
                continue

            cmd = user_input.lower().strip()

            # ── Commands ───────────────────────────────────────────
            if cmd in ("exit", "quit"):
                if voice_out and speaker:
                    await loop.run_in_executor(None, speaker.speak, "Goodbye.")
                print("Goodbye.")
                break

            if cmd == "clear":
                session_mgr.clear_session(SESSION_ID)
                agent._history = []
                agent._summary_cache = ""
                agent._compacted_up_to = 0
                agent._history_loaded = False
                session_mgr.delete_meta(f"summary:{SESSION_ID}")
                print("[OK] Session cleared.\n")
                continue

            if cmd == "profile":
                ctx = profile.as_context_string()
                print(f"\n{ctx}\n" if ctx else "\n[No profile data yet.]\n")
                continue

            if cmd == "facts":
                items = fact_store.get_all_active(limit=20)
                if items:
                    print()
                    for f in items:
                        print(f"  [{f['id'][:8]}] {f['subject']} {f['predicate']} "
                              f"{f['object']}  (conf={f['confidence']:.2f})")
                    print()
                else:
                    print("\n[No facts stored yet.]\n")
                continue

            if cmd == "notes":
                conn = db.get_connection()
                rows = conn.execute(
                    "SELECT id, title, content, tag, created_at FROM notes "
                    "ORDER BY created_at DESC LIMIT 10"
                ).fetchall()
                if rows:
                    import time as _t
                    print()
                    for r in rows:
                        ts = _t.strftime("%m-%d %H:%M", _t.localtime(r["created_at"]))
                        title = r["title"] or "(untitled)"
                        snippet = r["content"][:50].replace("\n", " ")
                        tag_str = f" [#{r['tag']}]" if r["tag"] else ""
                        print(f"  #{r['id']}  {ts}{tag_str}  {title}: {snippet}…")
                    print()
                else:
                    print("\n[No notes yet.]\n")
                continue

            if cmd == "reminders":
                import time as _t
                conn = db.get_connection()
                rows = conn.execute(
                    "SELECT id, message, due_at, fired FROM reminders "
                    "WHERE fired = 0 ORDER BY due_at ASC LIMIT 10"
                ).fetchall()
                if rows:
                    print()
                    now = _t.time()
                    for r in rows:
                        ts = _t.strftime("%m-%d %H:%M", _t.localtime(r["due_at"]))
                        status = "⚠ overdue" if r["due_at"] < now else "⏰"
                        print(f"  #{r['id']}  [{status}]  {ts}  \"{r['message']}\"")
                    print()
                else:
                    print("\n[No upcoming reminders.]\n")
                continue

            if cmd == "status":
                conn = db.get_connection()
                chunks_n = conn.execute("SELECT COUNT(*) as c FROM chunks").fetchone()["c"]
                facts_n  = conn.execute(
                    "SELECT COUNT(*) as c FROM facts WHERE status='active'"
                ).fetchone()["c"]
                notes_n  = conn.execute("SELECT COUNT(*) as c FROM notes").fetchone()["c"]
                remind_n = conn.execute(
                    "SELECT COUNT(*) as c FROM reminders WHERE fired=0"
                ).fetchone()["c"]
                msgs_n   = len(agent._history)
                vmode    = "always-on" if voice_always else ("on" if voice_in else "off")
                print(f"\n  LLM        : {config.groq_model}")
                print(f"  Memory     : {chunks_n} chunks, {facts_n} active facts")
                print(f"  Notes      : {notes_n}")
                print(f"  Reminders  : {remind_n} pending")
                print(f"  Session    : {msgs_n} messages")
                print(f"  Voice in   : {vmode}")
                print(f"  Voice out  : {'ON' if voice_out else 'off'}\n")
                continue

            if cmd == "help":
                print(_BANNER)
                continue

            if cmd == "tools":
                print(f"\n  Available tools ({len(agent._schemas)}):\n")
                for s in sorted(agent._schemas, key=lambda x: x["name"]):
                    desc = s.get("description", "")[:60]
                    print(f"  • {s['name']:<22}  {desc}")
                print()
                continue

            # ── Voice toggle commands ──────────────────────────────
            if cmd in ("voice on", "voice"):
                if not voice_ready:
                    print("[!] Voice input requires: pip install sounddevice soundfile numpy\n")
                    continue
                if not tts_ready:
                    print("[!] Voice output requires: pip install edge-tts\n")
                    continue
                voice_in     = True
                voice_out    = True
                voice_always = False
                if listener is None:
                    from zora.voice.listener import VoiceListener
                    listener = VoiceListener(config.groq_api_key)
                if speaker is None:
                    from zora.voice.speaker import VoiceSpeaker
                    speaker = VoiceSpeaker()
                print("[OK] Voice I/O enabled — push-to-talk mode.\n")
                continue

            if cmd == "voice always":
                if not vad_ready:
                    missing = []
                    if not voice_ready:
                        missing.append("sounddevice soundfile numpy")
                    if not deps["webrtcvad"]:
                        missing.append("webrtcvad")
                    print(f"[!] Always-on voice requires: pip install {' '.join(missing)}\n")
                    continue
                if not tts_ready:
                    print("[!] Voice output requires: pip install edge-tts\n")
                    continue
                voice_always = True
                voice_out    = True
                voice_in     = False
                if vad_listener is None:
                    from zora.voice.vad_listener import VADListener
                    def _on_wake():
                        print("  [🟢 Wake word detected]", flush=True)
                    vad_listener = VADListener(config.groq_api_key, on_wake=_on_wake)
                if speaker is None:
                    from zora.voice.speaker import VoiceSpeaker
                    speaker = VoiceSpeaker()
                print("[OK] Always-on mode — say 'Zora <command>' anytime.\n")
                continue

            if cmd == "voice off":
                voice_in     = False
                voice_out    = False
                voice_always = False
                print("[OK] Voice disabled — text mode.\n")
                continue

            if cmd == "voice in":
                if not voice_ready:
                    print("[!] Voice input requires: pip install sounddevice soundfile numpy\n")
                    continue
                voice_in     = True
                voice_always = False
                if listener is None:
                    from zora.voice.listener import VoiceListener
                    listener = VoiceListener(config.groq_api_key)
                print("[OK] Voice input ON — push-to-talk. Zora replies in text.\n")
                continue

            if cmd == "voice out":
                if not tts_ready:
                    print("[!] Voice output requires: pip install edge-tts\n")
                    continue
                voice_out = True
                if speaker is None:
                    from zora.voice.speaker import VoiceSpeaker
                    speaker = VoiceSpeaker()
                print("[OK] Voice output ON — Zora speaks replies.\n")
                continue

            if cmd.startswith("voice"):
                print("  Usage: voice on | voice off | voice in | voice out | voice always\n")
                continue

            # ── Agent call ─────────────────────────────────────────
            print("Zora: ...", end="\r", flush=True)
            try:
                reply = await agent.run(user_input)
                extractor.on_message(agent._history)
                print(f"Zora: {reply}\n")

                if voice_out and speaker and reply:
                    await loop.run_in_executor(None, speaker.speak, reply)

            except asyncio.TimeoutError:
                print("\n[Zora] Request timed out. Please try again.\n")
            except Exception as exc:
                logger.exception("Agent error")
                print(f"\n[ERROR] {exc}\n")

        except asyncio.CancelledError:
            print("\nGoodbye.")
            break
        except KeyboardInterrupt:
            print("\nGoodbye.")
            break
        except EOFError:
            break

    db.close()


def run() -> None:
    asyncio.run(main())
