import re
from typing import Optional


_SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_CC = re.compile(
    r"\b(?:4[0-9]{12}(?:[0-9]{3})?|"
    r"5[1-5][0-9]{14}|"
    r"3[47][0-9]{13}|"
    r"6(?:011|5[0-9]{2})[0-9]{12})\b"
)
_EMAIL = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")


class SafetyFilter:
    """Redacts PII from text before logging or storing."""

    def sanitize_content(self, content: Optional[str]) -> str:
        if not content:
            return ""
        text = _SSN.sub("[REDACTED-SSN]", content)
        text = _CC.sub("[REDACTED-CC]", text)
        text = _EMAIL.sub("[REDACTED-EMAIL]", text)
        return text

    def is_safe_to_log(self, content: str) -> bool:
        """Returns False if content contains obvious PII."""
        return not (
            _SSN.search(content)
            or _CC.search(content)
        )
