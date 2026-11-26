import logging
from typing import List

logger = logging.getLogger(__name__)

_PRIVATE_PREFIXES = ["private_", "secret_", "incognito_"]


class PrivacyManager:
    """Controls session visibility and log path redaction."""

    def __init__(self, private_prefixes: List[str] = None) -> None:
        self._prefixes = private_prefixes or _PRIVATE_PREFIXES

    def is_session_visible(self, session_id: str) -> bool:
        """Private sessions are not listed in public APIs."""
        return not any(session_id.startswith(p) for p in self._prefixes)

    def redact_log_path(self, path: str) -> str:
        """Replace private session ids in log paths with [PRIVATE]."""
        for prefix in self._prefixes:
            if prefix in path:
                start = path.index(prefix)
                end = path.find("/", start)
                segment = path[start:end] if end != -1 else path[start:]
                path = path.replace(segment, "[PRIVATE]")
        return path
