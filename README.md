# Zora AI Assistant

Zora is a modular AI assistant created by **JAI SURYA P**. It provides terminal chat, a FastAPI REST API, a Telegram bot, a WhatsApp webhook, voice support, persistent memory, and extensible tools.

## Features

- Terminal chat interface
- REST API with session, chat, and health endpoints
- Telegram and WhatsApp integrations
- Groq-hosted chat and Whisper speech-to-text
- SQLite-backed conversations, facts, profiles, and document memory
- Web search, calculations, reminders, file and document tools
- Optional PC control, browser automation, OCR, and voice output

## Requirements

- Python 3.10 or newer
- A Groq API key
- Windows PowerShell or a Linux systemd host
- Internet access for Groq, Telegram, WhatsApp, and web tools

Optional system tools:

- Tesseract OCR for screen/image text extraction
- Playwright Chromium for browser automation
- A microphone and supported audio devices for voice input

## Quick Start

### Windows

```powershell
.\setup.ps1
copy .env.example .env
notepad .env
```

Set at least `GROQ_API_KEY`, then start Zora:

```bat
start.bat
```

Or select an interface directly:

```powershell
uv run python main.py terminal
uv run python main.py api
uv run python main.py telegram
uv run python main.py whatsapp
```

### Linux

Create a virtual environment and install dependencies:

```bash
python3 -m venv venv
source venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
cp .env.example .env
nano .env
python main.py terminal
```

## Configuration

Configuration is loaded from environment variables and the `.env` file in the project directory or one of its parent directories.

| Variable | Required | Default | Purpose |
|---|---:|---|---|
| `GROQ_API_KEY` | Yes | None | Groq API credential |
| `GROQ_MODEL` | No | `openai/gpt-oss-120b` | Groq chat model |
| `GROQ_BASE_URL` | No | `https://api.groq.com/openai/v1` | Groq OpenAI-compatible endpoint |
| `ZORA_WORKSPACE` | No | `~/.zora/workspace` | SQLite database, logs, and workspace data |
| `API_HOST` | No | `0.0.0.0` | REST API bind address |
| `API_PORT` | No | `8000` | REST API port |
| `TELEGRAM_BOT_TOKEN` | For Telegram | None | Telegram bot token |
| `WHATSAPP_TOKEN` | For WhatsApp | None | Meta WhatsApp access token |
| `WHATSAPP_PHONE_NUMBER_ID` | For WhatsApp | None | Meta sender phone number ID |
| `WHATSAPP_VERIFY_TOKEN` | For WhatsApp | None | Webhook verification token |
| `ZORA_TTS_VOICE` | No | `en-US-AriaNeural` | Microsoft Edge TTS voice |
| `LOG_LEVEL` | No | `INFO` | Python log level |

Never commit `.env`, API keys, bot tokens, database files, or workspace data.

## REST API

Start the API on port `8000`:

```bash
python main.py api
```

| Method | Route | Purpose |
|---|---|---|
| `GET` | `/health` | Service and model status |
| `POST` | `/chat` | Send `{ "message": "...", "session_id": "optional" }` |
| `POST` | `/clear/{session_id}` | Clear a conversation |
| `GET` | `/sessions/{session_id}` | Retrieve session history |
| `GET` | `/docs` | Interactive OpenAPI documentation |

Example:

```bash
curl -X POST http://127.0.0.1:8000/chat \
  -H "Content-Type: application/json" \
  -d '{"message":"What is 12 * 8?","session_id":"demo"}'
```

## Linux Deployment

The included installer creates `/opt/zora`, a virtual environment, and an optional systemd unit.

```bash
chmod +x deploy/install.sh
./deploy/install.sh
sudo nano /opt/zora/.env
sudo systemctl start zora
sudo systemctl status zora
journalctl -u zora -f
```

The default unit starts Zora in API mode. See [DEPLOYMENT.md](DEPLOYMENT.md) for reverse proxy, backup, security, and production operations guidance.

## Project Structure

- `main.py` — interface entry point
- `zora/agents/` — agent loop and session handling
- `zora/config/` — environment configuration
- `zora/db/` — SQLite persistence
- `zora/interfaces/` — terminal, REST API, Telegram, and WhatsApp
- `zora/llm/` — LLM provider abstraction
- `zora/memory/` — embeddings, facts, profiles, and hybrid search
- `zora/security/` — content and privacy filters
- `zora/tools/` — built-in tools
- `zora/voice/` — speech input and output
- `deploy/` — Linux systemd deployment assets

## Safety and Production Status

Zora can execute local tools and interact with external services. Use it with least-privilege operating-system credentials and review tool behavior before enabling it on sensitive machines.

The REST API is not currently protected by authentication or authorization, and CORS allows all origins. Do not expose it directly to the public internet without an authenticated reverse proxy, firewall rules, and appropriate network controls.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## Security

Report vulnerabilities privately as described in [SECURITY.md](SECURITY.md).

## License

Zora is licensed under the [MIT License](LICENSE).

Copyright (c) 2026 JAI SURYA P
