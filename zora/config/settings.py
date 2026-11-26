import os
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


logger = logging.getLogger(__name__)


def _find_dotenv() -> Optional[str]:
    """Walk up from cwd to find a .env file."""
    here = Path.cwd()
    for parent in [here] + list(here.parents):
        candidate = parent / ".env"
        if candidate.is_file():
            return str(candidate)
    return None


def _load_dotenv(path: Optional[str] = None) -> None:
    """Minimal dotenv loader — no external dependency required."""
    target = path or _find_dotenv()
    if not target:
        return
    try:
        with open(target, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, val = line.partition("=")
                key = key.strip()
                val = val.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = val
    except OSError:
        pass


@dataclass
class ZoraConfig:
    # LLM
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    groq_base_url: str = "https://api.groq.com/openai/v1"

    # Workspace
    workspace_dir: str = ""

    # Telegram
    telegram_token: str = ""

    # WhatsApp (Meta Cloud API)
    whatsapp_token: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_verify_token: str = ""

    # API server
    api_host: str = "0.0.0.0"
    api_port: int = 8000

    # Logging
    log_level: str = "INFO"

    @classmethod
    def load(cls) -> "ZoraConfig":
        _load_dotenv()

        workspace = os.getenv("ZORA_WORKSPACE", "").strip()
        if not workspace:
            workspace = str(Path.home() / ".zora" / "workspace")

        cfg = cls(
            groq_api_key=os.getenv("GROQ_API_KEY", "").strip(),
            groq_model=os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip(),
            groq_base_url=os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1").strip(),
            workspace_dir=workspace,
            telegram_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
            whatsapp_token=os.getenv("WHATSAPP_TOKEN", "").strip(),
            whatsapp_phone_number_id=os.getenv("WHATSAPP_PHONE_NUMBER_ID", "").strip(),
            whatsapp_verify_token=os.getenv("WHATSAPP_VERIFY_TOKEN", "").strip(),
            api_host=os.getenv("API_HOST", "0.0.0.0").strip(),
            api_port=int(os.getenv("API_PORT", "8000")),
            log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper(),
        )

        if not cfg.groq_api_key:
            raise ValueError(
                "GROQ_API_KEY is not set. "
                "Add it to your .env file: GROQ_API_KEY=gsk_..."
            )

        os.makedirs(cfg.workspace_dir, exist_ok=True)
        return cfg
