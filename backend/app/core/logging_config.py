from __future__ import annotations

import logging
import re
from typing import Any


_SECRET_PATTERNS = [
    re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE),
    re.compile(r"\b(sk-[A-Za-z0-9_\-]{8,})\b"),
    re.compile(r"\b(nvapi-[A-Za-z0-9_\-]{8,})\b"),
    re.compile(r"\b(AIza[A-Za-z0-9_\-]{20,})\b"),
    re.compile(r"\b(AQ\.[A-Za-z0-9_\-]{20,})\b"),
    re.compile(r"([\"']?api_key[\"']?\s*[:=]\s*[\"'])([^\"']+)([\"'])", re.IGNORECASE),
]


class SecretRedactingFilter(logging.Filter):
    """Prevents API keys and bearer tokens from leaking into logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        redacted = redact_secrets(message)
        if redacted != message:
            record.msg = redacted
            record.args = ()
        return True


def redact_secrets(text: str) -> str:
    result = _SECRET_PATTERNS[0].sub(r"\1[REDACTED]", text)
    result = _SECRET_PATTERNS[1].sub("[REDACTED_KEY]", result)
    result = _SECRET_PATTERNS[2].sub("[REDACTED_KEY]", result)
    result = _SECRET_PATTERNS[3].sub("[REDACTED_KEY]", result)
    result = _SECRET_PATTERNS[4].sub("[REDACTED_KEY]", result)
    result = _SECRET_PATTERNS[5].sub(r"\1[REDACTED]\3", result)
    return result


def configure_logging(level: str = "INFO") -> None:
    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    if not root.handlers:
        handler = logging.StreamHandler()
        formatter = logging.Formatter(
            "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
            datefmt="%H:%M:%S",
        )
        handler.setFormatter(formatter)
        root.addHandler(handler)
    redactor = SecretRedactingFilter()
    for handler in root.handlers:
        if not any(isinstance(f, SecretRedactingFilter) for f in handler.filters):
            handler.addFilter(redactor)
    # Keep noisy HTTP client debug logs quiet so headers never print.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def mask_api_key(api_key: str | None) -> str | None:
    if not api_key:
        return None
    clean = api_key.strip()
    if len(clean) <= 8:
        return "•" * len(clean)
    return f"{clean[:4]}…{clean[-4:]}"


def safe_log_dict(data: dict[str, Any]) -> dict[str, Any]:
    sensitive = {"api_key", "encrypted_api_key", "authorization", "secret", "password"}
    return {
        k: ("[REDACTED]" if k.lower() in sensitive else v)
        for k, v in data.items()
    }
