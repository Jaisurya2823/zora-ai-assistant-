"""
Zora — AI Assistant
====================
Entry point. Choose an interface via command-line argument.

Usage:
  python main.py              # Default: terminal chat
  python main.py terminal     # Terminal CLI
  python main.py api          # REST API server (FastAPI)
  python main.py telegram     # Telegram bot
  python main.py whatsapp     # WhatsApp webhook server
"""

import sys


def main() -> None:
    mode = sys.argv[1].lower() if len(sys.argv) > 1 else "terminal"

    if mode == "terminal":
        from zora.interfaces.terminal.chat import run
        run()

    elif mode == "api":
        from zora.interfaces.api.server import run_server
        run_server()

    elif mode == "telegram":
        from zora.interfaces.messaging.telegram.adapter import run_telegram
        run_telegram()

    elif mode == "whatsapp":
        from zora.interfaces.messaging.whatsapp.adapter import run_whatsapp
        run_whatsapp()

    else:
        print(f"Unknown mode: {mode}")
        print("Available modes: terminal, api, telegram, whatsapp")
        sys.exit(1)


if __name__ == "__main__":
    main()
