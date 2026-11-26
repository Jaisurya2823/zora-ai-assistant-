"""
Zora PC Control Tools
=====================
Gives Zora full control over the Windows desktop:

  screenshot       — capture screen, save to workspace
  mouse_click      — left/right/double click at (x, y) or on found text
  mouse_move       — move cursor to (x, y)
  type_text        — type any text at current cursor position
  key_press        — press keyboard shortcuts (ctrl+c, win+d, etc.)
  open_app         — launch any application by name or path
  scroll           — scroll up/down at a position
  find_on_screen   — find image/text position on screen (returns x,y)
  get_screen_text  — OCR the whole screen or a region (returns text)
  clipboard_get    — read clipboard
  clipboard_set    — write to clipboard

Requires (Windows):
  uv pip install pyautogui mss pillow pytesseract pyperclip
  Also install Tesseract OCR: https://github.com/UB-Mannheim/tesseract/wiki
"""

import asyncio
import logging
import os
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from zora.tools.base_tool import BaseTool

logger = logging.getLogger(__name__)


def _safe_path(workspace: str, rel: str) -> Path:
    ws = Path(workspace).resolve()
    candidate = (ws / rel).resolve()
    try:
        candidate.relative_to(ws)
    except ValueError:
        raise ValueError(f"Path '{rel}' is outside the workspace.")
    return candidate


def _import_pyautogui():
    try:
        import pyautogui
        pyautogui.FAILSAFE = True   # move mouse to corner to abort
        pyautogui.PAUSE = 0.05      # 50ms between actions (safety)
        return pyautogui
    except ImportError:
        raise ImportError(
            "pyautogui not installed. Run: uv pip install pyautogui"
        )


# ═══════════════════════════════════════════════════════════════════════════════
# SCREENSHOT
# ═══════════════════════════════════════════════════════════════════════════════

class ScreenshotTool(BaseTool):
    name        = "screenshot"
    description = (
        "Take a screenshot of the entire screen or a region, save it to workspace. "
        "Returns the saved file path. Use this to see what is on screen."
    )
    scope       = "pc_control"
    parameters  = {
        "type": "object",
        "properties": {
            "filename": {
                "type": "string",
                "description": "Output filename (e.g. 'screen.png'). Saved in workspace.",
                "default": "screenshot.png",
            },
            "region": {
                "type": "object",
                "description": "Optional region: {x, y, width, height}. Omit for full screen.",
                "properties": {
                    "x": {"type": "integer"},
                    "y": {"type": "integer"},
                    "width": {"type": "integer"},
                    "height": {"type": "integer"},
                },
            },
        },
        "required": [],
    }

    def __init__(self, workspace_dir: str) -> None:
        self._workspace = workspace_dir

    async def run(self, filename: str = "screenshot.png", region: Optional[Dict] = None) -> str:
        try:
            import mss
            import mss.tools
        except ImportError:
            try:
                _import_pyautogui()
                import pyautogui
                out_path = _safe_path(self._workspace, filename)
                out_path.parent.mkdir(parents=True, exist_ok=True)
                reg = None
                if region:
                    reg = (region["x"], region["y"], region["width"], region["height"])
                img = pyautogui.screenshot(region=reg)
                img.save(str(out_path))
                return f"[screenshot] Saved: {filename}  ({img.width}x{img.height})"
            except ImportError:
                return "[screenshot error] Install: uv pip install mss pyautogui pillow"
            except Exception as exc:
                return f"[screenshot error] {exc}"

        try:
            out_path = _safe_path(self._workspace, filename)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            with mss.mss() as sct:
                if region:
                    mon = {
                        "top":    region["y"],
                        "left":   region["x"],
                        "width":  region["width"],
                        "height": region["height"],
                    }
                else:
                    mon = sct.monitors[1]   # primary monitor
                sct_img = sct.grab(mon)
                mss.tools.to_png(sct_img.rgb, sct_img.size, output=str(out_path))
            size = out_path.stat().st_size
            return (
                f"[screenshot] Saved: {filename}  "
                f"({sct_img.width}x{sct_img.height}, {size//1024}KB)\n"
                f"Path: {out_path}"
            )
        except Exception as exc:
            return f"[screenshot error] {exc}"


# ═══════════════════════════════════════════════════════════════════════════════
# MOUSE CLICK
# ═══════════════════════════════════════════════════════════════════════════════

class MouseClickTool(BaseTool):
    name        = "mouse_click"
    description = (
        "Click the mouse at a specific screen position. "
        "button: 'left' (default), 'right', 'double'. "
        "Use with screenshot + find_on_screen to click UI elements."
    )
    scope       = "pc_control"
    parameters  = {
        "type": "object",
        "properties": {
            "x": {"type": "integer", "description": "Screen X coordinate"},
            "y": {"type": "integer", "description": "Screen Y coordinate"},
            "button": {
                "type": "string",
                "enum": ["left", "right", "double"],
                "default": "left",
                "description": "left click, right click, or double click",
            },
            "delay": {
                "type": "number",
                "default": 0.1,
                "description": "Seconds to wait before clicking (default 0.1)",
            },
        },
        "required": ["x", "y"],
    }

    async def run(self, x: int, y: int, button: str = "left", delay: float = 0.1) -> str:
        try:
            pg = _import_pyautogui()
        except ImportError as exc:
            return f"[mouse_click error] {exc}"
        try:
            await asyncio.sleep(delay)
            if button == "double":
                pg.doubleClick(x, y)
            elif button == "right":
                pg.rightClick(x, y)
            else:
                pg.click(x, y)
            return f"[mouse_click] {button} click at ({x}, {y})"
        except Exception as exc:
            return f"[mouse_click error] {exc}"


# ═══════════════════════════════════════════════════════════════════════════════
# MOUSE MOVE
# ═══════════════════════════════════════════════════════════════════════════════

class MouseMoveTool(BaseTool):
    name        = "mouse_move"
    description = "Move the mouse cursor to a screen position without clicking."
    scope       = "pc_control"
    parameters  = {
        "type": "object",
        "properties": {
            "x": {"type": "integer", "description": "Target X coordinate"},
            "y": {"type": "integer", "description": "Target Y coordinate"},
            "duration": {
                "type": "number",
                "default": 0.2,
                "description": "Seconds to take moving there (smooth move)",
            },
        },
        "required": ["x", "y"],
    }

    async def run(self, x: int, y: int, duration: float = 0.2) -> str:
        try:
            pg = _import_pyautogui()
        except ImportError as exc:
            return f"[mouse_move error] {exc}"
        try:
            pg.moveTo(x, y, duration=duration)
            return f"[mouse_move] Moved to ({x}, {y})"
        except Exception as exc:
            return f"[mouse_move error] {exc}"


# ═══════════════════════════════════════════════════════════════════════════════
# TYPE TEXT
# ═══════════════════════════════════════════════════════════════════════════════

class TypeTextTool(BaseTool):
    name        = "type_text"
    description = (
        "Type text at the current cursor position (wherever the keyboard focus is). "
        "Click the target field first with mouse_click, then use this tool. "
        "Supports Unicode including Tamil characters."
    )
    scope       = "pc_control"
    parameters  = {
        "type": "object",
        "properties": {
            "text": {
                "type": "string",
                "description": "Text to type",
            },
            "interval": {
                "type": "number",
                "default": 0.02,
                "description": "Seconds between keystrokes (default 0.02 = fast)",
            },
            "use_clipboard": {
                "type": "boolean",
                "default": True,
                "description": "If true, paste via clipboard (supports Unicode/Tamil). If false, type key-by-key.",
            },
        },
        "required": ["text"],
    }

    async def run(self, text: str, interval: float = 0.02, use_clipboard: bool = True) -> str:
        try:
            pg = _import_pyautogui()
        except ImportError as exc:
            return f"[type_text error] {exc}"
        try:
            if use_clipboard:
                # Clipboard paste handles Unicode, Tamil, special chars perfectly
                import pyperclip
                pyperclip.copy(text)
                await asyncio.sleep(0.05)
                pg.hotkey("ctrl", "v")
            else:
                pg.typewrite(text, interval=interval)
            return f"[type_text] Typed {len(text)} chars"
        except ImportError:
            # pyperclip not available — fall back to typewrite
            pg.typewrite(text, interval=interval)
            return f"[type_text] Typed {len(text)} chars (no pyperclip)"
        except Exception as exc:
            return f"[type_text error] {exc}"


# ═══════════════════════════════════════════════════════════════════════════════
# KEY PRESS
# ═══════════════════════════════════════════════════════════════════════════════

class KeyPressTool(BaseTool):
    name        = "key_press"
    description = (
        "Press keyboard keys and shortcuts. "
        "Examples: 'enter', 'ctrl+c', 'ctrl+v', 'alt+tab', 'win+d', "
        "'ctrl+shift+n', 'f5', 'esc', 'delete', 'ctrl+a'."
    )
    scope       = "pc_control"
    parameters  = {
        "type": "object",
        "properties": {
            "keys": {
                "type": "string",
                "description": "Key or combination: 'enter', 'ctrl+c', 'alt+f4', etc.",
            },
            "presses": {
                "type": "integer",
                "default": 1,
                "description": "Number of times to press (default 1)",
            },
        },
        "required": ["keys"],
    }

    async def run(self, keys: str, presses: int = 1) -> str:
        try:
            pg = _import_pyautogui()
        except ImportError as exc:
            return f"[key_press error] {exc}"
        try:
            parts = [k.strip().lower() for k in keys.split("+")]
            for _ in range(presses):
                if len(parts) == 1:
                    pg.press(parts[0])
                else:
                    pg.hotkey(*parts)
                await asyncio.sleep(0.05)
            return f"[key_press] Pressed: {keys} x{presses}"
        except Exception as exc:
            return f"[key_press error] {exc}"


# ═══════════════════════════════════════════════════════════════════════════════
# OPEN APP
# ═══════════════════════════════════════════════════════════════════════════════

class OpenAppTool(BaseTool):
    name        = "open_app"
    description = (
        "Open an application or file on Windows. "
        "Use app names like 'chrome', 'notepad', 'vscode', 'explorer', "
        "'cmd', 'powershell', or full paths. "
        "Also opens URLs in the default browser."
    )
    scope       = "pc_control"
    parameters  = {
        "type": "object",
        "properties": {
            "app": {
                "type": "string",
                "description": "App name, executable path, or URL to open",
            },
            "args": {
                "type": "string",
                "default": "",
                "description": "Optional command-line arguments",
            },
            "wait": {
                "type": "number",
                "default": 1.5,
                "description": "Seconds to wait after launching (for app to open)",
            },
        },
        "required": ["app"],
    }

    # Common Windows shorthand names
    _APP_MAP = {
        "chrome":      "chrome.exe",
        "firefox":     "firefox.exe",
        "edge":        "msedge.exe",
        "notepad":     "notepad.exe",
        "explorer":    "explorer.exe",
        "cmd":         "cmd.exe",
        "powershell":  "powershell.exe",
        "vscode":      "code",
        "code":        "code",
        "paint":       "mspaint.exe",
        "calc":        "calc.exe",
        "calculator":  "calc.exe",
        "wordpad":     "wordpad.exe",
        "taskmgr":     "taskmgr.exe",
        "settings":    "ms-settings:",
    }

    async def run(self, app: str, args: str = "", wait: float = 1.5) -> str:
        import subprocess
        import shutil

        # Resolve shorthand
        resolved = self._APP_MAP.get(app.lower().strip(), app)

        # URL handling
        if resolved.startswith("http://") or resolved.startswith("https://"):
            import webbrowser
            webbrowser.open(resolved)
            await asyncio.sleep(wait)
            return f"[open_app] Opened URL: {resolved}"

        # ms-settings:// or similar Windows URI schemes
        if ":" in resolved and not os.path.sep in resolved:
            try:
                os.startfile(resolved)   # type: ignore[attr-defined]
                await asyncio.sleep(wait)
                return f"[open_app] Opened: {resolved}"
            except Exception as exc:
                return f"[open_app error] {exc}"

        cmd = [resolved] + ([args] if args else [])
        try:
            subprocess.Popen(cmd, shell=False)
            await asyncio.sleep(wait)
            return f"[open_app] Launched: {resolved} {args}".strip()
        except FileNotFoundError:
            # Try with shell=True as fallback
            try:
                subprocess.Popen(" ".join(cmd), shell=True)
                await asyncio.sleep(wait)
                return f"[open_app] Launched (shell): {resolved} {args}".strip()
            except Exception as exc2:
                return f"[open_app error] Not found: {resolved} — {exc2}"
        except Exception as exc:
            return f"[open_app error] {exc}"


# ═══════════════════════════════════════════════════════════════════════════════
# SCROLL
# ═══════════════════════════════════════════════════════════════════════════════

class ScrollTool(BaseTool):
    name        = "scroll"
    description = (
        "Scroll up or down at a screen position. "
        "direction: 'up' or 'down'. clicks: how many scroll steps (default 3)."
    )
    scope       = "pc_control"
    parameters  = {
        "type": "object",
        "properties": {
            "x": {"type": "integer", "description": "X coordinate to scroll at"},
            "y": {"type": "integer", "description": "Y coordinate to scroll at"},
            "direction": {
                "type": "string",
                "enum": ["up", "down"],
                "default": "down",
            },
            "clicks": {
                "type": "integer",
                "default": 3,
                "description": "Number of scroll steps",
            },
        },
        "required": ["x", "y"],
    }

    async def run(self, x: int, y: int, direction: str = "down", clicks: int = 3) -> str:
        try:
            pg = _import_pyautogui()
        except ImportError as exc:
            return f"[scroll error] {exc}"
        try:
            pg.moveTo(x, y, duration=0.1)
            amount = -clicks if direction == "down" else clicks
            pg.scroll(amount)
            return f"[scroll] Scrolled {direction} {clicks} steps at ({x},{y})"
        except Exception as exc:
            return f"[scroll error] {exc}"


# ═══════════════════════════════════════════════════════════════════════════════
# GET SCREEN TEXT (OCR)
# ═══════════════════════════════════════════════════════════════════════════════

class GetScreenTextTool(BaseTool):
    name        = "get_screen_text"
    description = (
        "Read all visible text on the screen using OCR (Tesseract). "
        "Returns the text content. Use this to read what's on screen "
        "— results, errors, confirmations, any text in any app."
    )
    scope       = "pc_control"
    parameters  = {
        "type": "object",
        "properties": {
            "region": {
                "type": "object",
                "description": "Optional region {x, y, width, height}. Omit for full screen.",
                "properties": {
                    "x": {"type": "integer"},
                    "y": {"type": "integer"},
                    "width": {"type": "integer"},
                    "height": {"type": "integer"},
                },
            },
            "lang": {
                "type": "string",
                "default": "eng+tam",
                "description": "Tesseract language. 'eng' for English, 'tam' for Tamil, 'eng+tam' for both.",
            },
        },
        "required": [],
    }

    async def run(self, region: Optional[Dict] = None, lang: str = "eng+tam") -> str:
        try:
            import pytesseract
            from PIL import Image
        except ImportError:
            return (
                "[get_screen_text error] Install OCR: "
                "uv pip install pytesseract pillow  "
                "AND install Tesseract: https://github.com/UB-Mannheim/tesseract/wiki"
            )

        try:
            pg = _import_pyautogui()
            reg = None
            if region:
                reg = (region["x"], region["y"], region["width"], region["height"])
            img = pg.screenshot(region=reg)

            loop = asyncio.get_event_loop()
            text = await loop.run_in_executor(
                None,
                lambda: pytesseract.image_to_string(img, lang=lang)
            )
            text = text.strip()
            if not text:
                return "[get_screen_text] No text found on screen."
            if len(text) > 3000:
                text = text[:3000] + "\n[... truncated]"
            return f"[get_screen_text]\n{text}"
        except Exception as exc:
            return f"[get_screen_text error] {exc}"


# ═══════════════════════════════════════════════════════════════════════════════
# FIND ON SCREEN (image/text locator)
# ═══════════════════════════════════════════════════════════════════════════════

class FindOnScreenTool(BaseTool):
    name        = "find_on_screen"
    description = (
        "Find where specific text appears on screen and return its (x, y) coordinates. "
        "Uses OCR to locate the text. Returns center coordinates to click on."
    )
    scope       = "pc_control"
    parameters  = {
        "type": "object",
        "properties": {
            "text": {
                "type": "string",
                "description": "Text to find on screen (case-insensitive)",
            },
            "lang": {
                "type": "string",
                "default": "eng+tam",
                "description": "Tesseract language code",
            },
        },
        "required": ["text"],
    }

    async def run(self, text: str, lang: str = "eng+tam") -> str:
        try:
            import pytesseract
            from PIL import Image
        except ImportError:
            return "[find_on_screen error] Install: uv pip install pytesseract pillow"

        try:
            pg = _import_pyautogui()
            img = pg.screenshot()
            loop = asyncio.get_event_loop()
            data = await loop.run_in_executor(
                None,
                lambda: pytesseract.image_to_data(
                    img, lang=lang,
                    output_type=pytesseract.Output.DICT
                )
            )
            target = text.lower()
            for i, word in enumerate(data["text"]):
                if target in word.lower():
                    x = data["left"][i] + data["width"][i] // 2
                    y = data["top"][i] + data["height"][i] // 2
                    return (
                        f"[find_on_screen] Found '{word}' at ({x}, {y})\n"
                        f"Use mouse_click with x={x} y={y} to click it."
                    )
            return f"[find_on_screen] '{text}' not found on screen."
        except Exception as exc:
            return f"[find_on_screen error] {exc}"


# ═══════════════════════════════════════════════════════════════════════════════
# WAIT FOR SCREEN CHANGE
# ═══════════════════════════════════════════════════════════════════════════════

class WaitForScreenTool(BaseTool):
    name        = "wait_for_screen"
    description = (
        "Wait until specific text appears on screen (polls every 0.5s). "
        "Useful after clicking a button to wait for a dialog or result. "
        "Times out after max_wait seconds."
    )
    scope       = "pc_control"
    parameters  = {
        "type": "object",
        "properties": {
            "text": {
                "type": "string",
                "description": "Text to wait for on screen",
            },
            "max_wait": {
                "type": "number",
                "default": 15.0,
                "description": "Maximum seconds to wait (default 15)",
            },
        },
        "required": ["text"],
    }

    async def run(self, text: str, max_wait: float = 15.0) -> str:
        try:
            import pytesseract
        except ImportError:
            return "[wait_for_screen error] Install: uv pip install pytesseract pillow"

        try:
            pg = _import_pyautogui()
            start = time.time()
            target = text.lower()
            while time.time() - start < max_wait:
                img = pg.screenshot()
                screen_text = pytesseract.image_to_string(img).lower()
                if target in screen_text:
                    elapsed = round(time.time() - start, 1)
                    return f"[wait_for_screen] Found '{text}' after {elapsed}s"
                await asyncio.sleep(0.5)
            return f"[wait_for_screen] Timeout: '{text}' not found in {max_wait}s"
        except Exception as exc:
            return f"[wait_for_screen error] {exc}"
