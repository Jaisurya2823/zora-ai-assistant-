"""
Zora Browser Automation Tools (Playwright)
===========================================
Gives Zora full control of a real browser — login sessions, clicking,
filling forms, reading page content. Use this to access any website
Zora can't reach via API, including:

  • ChatGPT web UI (upload images, use GPT-4V without an API key)
  • Any site that needs a real login session
  • Dynamic pages that require JavaScript

Tools:
  browser_open        — open a URL in a new page (or reuse existing)
  browser_screenshot  — take a screenshot of current page
  browser_click       — click an element (CSS selector or text)
  browser_type        — type into an input field
  browser_read        — read page text / extract content
  browser_wait        — wait for element or text to appear
  browser_scroll      — scroll the page
  browser_execute_js  — run JavaScript on the current page
  browser_close       — close the browser session

Requires:
  uv pip install playwright
  playwright install chromium
"""

import asyncio
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from zora.tools.base_tool import BaseTool

logger = logging.getLogger(__name__)

# Global playwright state — one browser session shared across all tool calls
_pw_instance   = None   # Playwright context manager
_pw_browser    = None   # Browser instance
_pw_context    = None   # Browser context (cookies / session)
_pw_page       = None   # Active page


def _safe_path(workspace: str, rel: str) -> Path:
    ws = Path(workspace).resolve()
    candidate = (ws / rel).resolve()
    try:
        candidate.relative_to(ws)
    except ValueError:
        raise ValueError(f"Path '{rel}' is outside the workspace.")
    return candidate


async def _ensure_browser(headless: bool = False, workspace: str = ".") -> Any:
    """Start Playwright + Chromium if not already running."""
    global _pw_instance, _pw_browser, _pw_context, _pw_page

    if _pw_browser is not None and _pw_browser.is_connected():
        return _pw_page

    try:
        from playwright.async_api import async_playwright
    except ImportError:
        raise ImportError(
            "playwright not installed. Run:\n"
            "  uv pip install playwright\n"
            "  playwright install chromium"
        )

    _pw_instance = async_playwright()
    pw = await _pw_instance.__aenter__()

    _pw_browser = await pw.chromium.launch(
        headless=headless,
        args=[
            "--disable-blink-features=AutomationControlled",
            "--no-sandbox",
            "--disable-dev-shm-usage",
        ],
    )

    # Persist session in workspace so logins survive restarts
    session_dir = str(Path(workspace) / ".browser_session")
    _pw_context = await _pw_browser.new_context(
        storage_state=session_dir if Path(session_dir).exists() else None,
        viewport={"width": 1280, "height": 800},
        user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        ),
        locale="en-US",
    )

    _pw_page = await _pw_context.new_page()
    return _pw_page


async def _save_session(workspace: str) -> None:
    """Save cookies/session so logins persist."""
    if _pw_context is None:
        return
    session_dir = str(Path(workspace) / ".browser_session")
    try:
        await _pw_context.storage_state(path=session_dir)
    except Exception:
        pass


# ═══════════════════════════════════════════════════════════════════════════════
# BROWSER OPEN
# ═══════════════════════════════════════════════════════════════════════════════

class BrowserOpenTool(BaseTool):
    name        = "browser_open"
    description = (
        "Open a URL in a real Chromium browser. "
        "Use this to access websites, including ChatGPT (chat.openai.com), "
        "Gmail, any page that needs login. "
        "headless=false shows the browser window on screen (useful for logins)."
    )
    scope       = "browser"
    parameters  = {
        "type": "object",
        "properties": {
            "url": {
                "type": "string",
                "description": "Full URL to open (https://...)",
            },
            "headless": {
                "type": "boolean",
                "default": True,
                "description": "If false, shows browser window (needed for first-time login)",
            },
            "wait_ms": {
                "type": "integer",
                "default": 2000,
                "description": "Milliseconds to wait after page loads",
            },
        },
        "required": ["url"],
    }

    def __init__(self, workspace_dir: str) -> None:
        self._workspace = workspace_dir

    async def run(self, url: str, headless: bool = True, wait_ms: int = 2000) -> str:
        try:
            page = await _ensure_browser(headless=headless, workspace=self._workspace)
            await page.goto(url, timeout=30000)
            await page.wait_for_load_state("domcontentloaded")
            await asyncio.sleep(wait_ms / 1000)
            title = await page.title()
            current_url = page.url
            return (
                f"[browser_open] ✓ Opened: {url}\n"
                f"Title: {title}\n"
                f"URL: {current_url}"
            )
        except ImportError as exc:
            return f"[browser_open error] {exc}"
        except Exception as exc:
            return f"[browser_open error] {exc}"


# ═══════════════════════════════════════════════════════════════════════════════
# BROWSER SCREENSHOT
# ═══════════════════════════════════════════════════════════════════════════════

class BrowserScreenshotTool(BaseTool):
    name        = "browser_screenshot"
    description = (
        "Take a screenshot of the current browser page. "
        "Use after browser_open to see what's on screen. "
        "Returns the saved file path."
    )
    scope       = "browser"
    parameters  = {
        "type": "object",
        "properties": {
            "filename": {
                "type": "string",
                "default": "browser_screenshot.png",
                "description": "Output filename",
            },
            "full_page": {
                "type": "boolean",
                "default": False,
                "description": "If true, captures entire scrollable page",
            },
        },
        "required": [],
    }

    def __init__(self, workspace_dir: str) -> None:
        self._workspace = workspace_dir

    async def run(self, filename: str = "browser_screenshot.png", full_page: bool = False) -> str:
        global _pw_page
        if _pw_page is None:
            return "[browser_screenshot error] No browser open. Use browser_open first."
        try:
            out_path = _safe_path(self._workspace, filename)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            await _pw_page.screenshot(path=str(out_path), full_page=full_page)
            size = out_path.stat().st_size
            return (
                f"[browser_screenshot] Saved: {filename} ({size//1024}KB)\n"
                f"Path: {out_path}"
            )
        except Exception as exc:
            return f"[browser_screenshot error] {exc}"


# ═══════════════════════════════════════════════════════════════════════════════
# BROWSER CLICK
# ═══════════════════════════════════════════════════════════════════════════════

class BrowserClickTool(BaseTool):
    name        = "browser_click"
    description = (
        "Click an element on the current browser page. "
        "Can click by CSS selector, text content, or element role. "
        "Examples: selector='#submit-btn', text='Sign in', role='button' with name='Send'."
    )
    scope       = "browser"
    parameters  = {
        "type": "object",
        "properties": {
            "selector": {
                "type": "string",
                "description": "CSS selector to click (e.g. '#submit', '.btn-primary', 'textarea')",
            },
            "text": {
                "type": "string",
                "description": "Click element that contains this text (alternative to selector)",
            },
            "role": {
                "type": "string",
                "description": "ARIA role (e.g. 'button', 'link', 'textbox')",
            },
            "name": {
                "type": "string",
                "description": "Accessible name when using role (e.g. 'Send', 'Submit')",
            },
            "wait_ms": {
                "type": "integer",
                "default": 500,
                "description": "Wait after click (ms)",
            },
        },
        "required": [],
    }

    async def run(
        self,
        selector: Optional[str] = None,
        text: Optional[str] = None,
        role: Optional[str] = None,
        name: Optional[str] = None,
        wait_ms: int = 500,
    ) -> str:
        global _pw_page
        if _pw_page is None:
            return "[browser_click error] No browser open. Use browser_open first."
        try:
            if role:
                locator = _pw_page.get_by_role(role, name=name) if name else _pw_page.get_by_role(role)
            elif text:
                locator = _pw_page.get_by_text(text, exact=False)
            elif selector:
                locator = _pw_page.locator(selector)
            else:
                return "[browser_click error] Provide selector, text, or role."

            await locator.first.click(timeout=10000)
            await asyncio.sleep(wait_ms / 1000)
            return f"[browser_click] ✓ Clicked: {selector or text or f'{role}:{name}'}"
        except Exception as exc:
            return f"[browser_click error] {exc}"


# ═══════════════════════════════════════════════════════════════════════════════
# BROWSER TYPE
# ═══════════════════════════════════════════════════════════════════════════════

class BrowserTypeTool(BaseTool):
    name        = "browser_type"
    description = (
        "Type text into an input field on the browser page. "
        "Clears the field first by default. "
        "Use selector to target the right input (e.g. 'textarea', '#message-input')."
    )
    scope       = "browser"
    parameters  = {
        "type": "object",
        "properties": {
            "text": {
                "type": "string",
                "description": "Text to type",
            },
            "selector": {
                "type": "string",
                "default": "textarea",
                "description": "CSS selector of the input field",
            },
            "clear_first": {
                "type": "boolean",
                "default": True,
                "description": "Clear existing content before typing",
            },
            "press_enter": {
                "type": "boolean",
                "default": False,
                "description": "Press Enter after typing",
            },
        },
        "required": ["text"],
    }

    async def run(
        self,
        text: str,
        selector: str = "textarea",
        clear_first: bool = True,
        press_enter: bool = False,
    ) -> str:
        global _pw_page
        if _pw_page is None:
            return "[browser_type error] No browser open. Use browser_open first."
        try:
            locator = _pw_page.locator(selector).first
            await locator.wait_for(state="visible", timeout=10000)
            if clear_first:
                await locator.clear()
            await locator.type(text, delay=20)
            if press_enter:
                await locator.press("Enter")
            return f"[browser_type] ✓ Typed {len(text)} chars into '{selector}'"
        except Exception as exc:
            return f"[browser_type error] {exc}"


# ═══════════════════════════════════════════════════════════════════════════════
# BROWSER READ (extract text / content)
# ═══════════════════════════════════════════════════════════════════════════════

class BrowserReadTool(BaseTool):
    name        = "browser_read"
    description = (
        "Read text content from the current browser page. "
        "Returns all visible text, or text from a specific element. "
        "Use after browser_open to extract information from web pages."
    )
    scope       = "browser"
    parameters  = {
        "type": "object",
        "properties": {
            "selector": {
                "type": "string",
                "description": "CSS selector to read from (e.g. 'main', '#content', '.result'). Omit for whole page.",
            },
            "max_chars": {
                "type": "integer",
                "default": 5000,
                "description": "Maximum characters to return (default 5000)",
            },
        },
        "required": [],
    }

    async def run(self, selector: Optional[str] = None, max_chars: int = 5000) -> str:
        global _pw_page
        if _pw_page is None:
            return "[browser_read error] No browser open. Use browser_open first."
        try:
            if selector:
                element = _pw_page.locator(selector).first
                text = await element.inner_text(timeout=10000)
            else:
                # Get all visible text from page body
                text = await _pw_page.evaluate(
                    """() => {
                        const body = document.body;
                        const clone = body.cloneNode(true);
                        // Remove script/style elements
                        clone.querySelectorAll('script,style,nav,footer').forEach(e => e.remove());
                        return clone.innerText || clone.textContent || '';
                    }"""
                )

            text = text.strip()
            if not text:
                return "[browser_read] No text content found on page."
            if len(text) > max_chars:
                text = text[:max_chars] + f"\n[... truncated — {len(text)} total chars]"
            title = await _pw_page.title()
            return f"[browser_read] Page: {title}\n\n{text}"
        except Exception as exc:
            return f"[browser_read error] {exc}"


# ═══════════════════════════════════════════════════════════════════════════════
# BROWSER WAIT
# ═══════════════════════════════════════════════════════════════════════════════

class BrowserWaitTool(BaseTool):
    name        = "browser_wait"
    description = (
        "Wait for an element or text to appear on the browser page. "
        "Use after clicking to wait for a response or page change. "
        "Returns when found or times out."
    )
    scope       = "browser"
    parameters  = {
        "type": "object",
        "properties": {
            "selector": {
                "type": "string",
                "description": "CSS selector to wait for",
            },
            "text": {
                "type": "string",
                "description": "Text to wait for (alternative to selector)",
            },
            "timeout_ms": {
                "type": "integer",
                "default": 15000,
                "description": "Max wait in milliseconds (default 15s)",
            },
        },
        "required": [],
    }

    async def run(
        self,
        selector: Optional[str] = None,
        text: Optional[str] = None,
        timeout_ms: int = 15000,
    ) -> str:
        global _pw_page
        if _pw_page is None:
            return "[browser_wait error] No browser open. Use browser_open first."
        try:
            if text:
                await _pw_page.get_by_text(text, exact=False).first.wait_for(
                    state="visible", timeout=timeout_ms
                )
                return f"[browser_wait] ✓ Found text: '{text}'"
            elif selector:
                await _pw_page.locator(selector).first.wait_for(
                    state="visible", timeout=timeout_ms
                )
                return f"[browser_wait] ✓ Found element: '{selector}'"
            else:
                await asyncio.sleep(timeout_ms / 1000)
                return f"[browser_wait] Waited {timeout_ms}ms"
        except Exception as exc:
            return f"[browser_wait error] Timeout or not found: {exc}"


# ═══════════════════════════════════════════════════════════════════════════════
# BROWSER SCROLL
# ═══════════════════════════════════════════════════════════════════════════════

class BrowserScrollTool(BaseTool):
    name        = "browser_scroll"
    description = "Scroll the browser page up or down."
    scope       = "browser"
    parameters  = {
        "type": "object",
        "properties": {
            "direction": {
                "type": "string",
                "enum": ["up", "down", "top", "bottom"],
                "default": "down",
            },
            "amount": {
                "type": "integer",
                "default": 500,
                "description": "Pixels to scroll (ignored for top/bottom)",
            },
        },
        "required": [],
    }

    async def run(self, direction: str = "down", amount: int = 500) -> str:
        global _pw_page
        if _pw_page is None:
            return "[browser_scroll error] No browser open. Use browser_open first."
        try:
            if direction == "top":
                await _pw_page.evaluate("window.scrollTo(0, 0)")
            elif direction == "bottom":
                await _pw_page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            elif direction == "up":
                await _pw_page.evaluate(f"window.scrollBy(0, -{amount})")
            else:
                await _pw_page.evaluate(f"window.scrollBy(0, {amount})")
            return f"[browser_scroll] ✓ Scrolled {direction}"
        except Exception as exc:
            return f"[browser_scroll error] {exc}"


# ═══════════════════════════════════════════════════════════════════════════════
# BROWSER EXECUTE JS
# ═══════════════════════════════════════════════════════════════════════════════

class BrowserExecuteJSTool(BaseTool):
    name        = "browser_execute_js"
    description = (
        "Execute JavaScript on the current browser page. "
        "Returns the result. Useful for interacting with complex UIs, "
        "extracting data, or triggering hidden actions."
    )
    scope       = "browser"
    parameters  = {
        "type": "object",
        "properties": {
            "script": {
                "type": "string",
                "description": "JavaScript code to execute. Use 'return ...' to get a value.",
            },
        },
        "required": ["script"],
    }

    async def run(self, script: str) -> str:
        global _pw_page
        if _pw_page is None:
            return "[browser_execute_js error] No browser open. Use browser_open first."
        try:
            result = await _pw_page.evaluate(script)
            if result is None:
                return "[browser_execute_js] ✓ Executed (no return value)"
            return f"[browser_execute_js] Result: {result}"
        except Exception as exc:
            return f"[browser_execute_js error] {exc}"


# ═══════════════════════════════════════════════════════════════════════════════
# BROWSER CLOSE
# ═══════════════════════════════════════════════════════════════════════════════

class BrowserCloseTool(BaseTool):
    name        = "browser_close"
    description = "Close the browser session. Saves login session for next time."
    scope       = "browser"
    parameters  = {
        "type": "object",
        "properties": {},
        "required": [],
    }

    def __init__(self, workspace_dir: str) -> None:
        self._workspace = workspace_dir

    async def run(self) -> str:
        global _pw_instance, _pw_browser, _pw_context, _pw_page
        try:
            await _save_session(self._workspace)
            if _pw_browser:
                await _pw_browser.close()
            if _pw_instance:
                await _pw_instance.__aexit__(None, None, None)
        except Exception:
            pass
        finally:
            _pw_instance = _pw_browser = _pw_context = _pw_page = None
        return "[browser_close] ✓ Browser closed. Session saved."
