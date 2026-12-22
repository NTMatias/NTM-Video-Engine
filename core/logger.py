from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path

_SECRET_PATTERNS = [
    re.compile(r"AIza[0-9A-Za-z\-_]{20,}"),
    re.compile(r"sk_[0-9A-Za-z]{20,}"),
    re.compile(r"((?:GEMINI|ELEVENLABS|FISH_AUDIO)_API_KEY\s*=\s*)(\S+)", re.IGNORECASE),
    re.compile(r"(Bearer\s+)([0-9A-Za-z\-_.]{16,})", re.IGNORECASE),
    re.compile(r"(xi-api-key[\"']?\s*[:=]\s*[\"']?)([0-9A-Za-z\-_]{16,})", re.IGNORECASE),
]


def redact_secrets(text: str) -> str:
    cleaned = text
    cleaned = _SECRET_PATTERNS[0].sub("[REDACTED_API_KEY]", cleaned)
    cleaned = _SECRET_PATTERNS[1].sub("[REDACTED_SK_KEY]", cleaned)
    cleaned = _SECRET_PATTERNS[2].sub(r"\1[REDACTED]", cleaned)
    cleaned = _SECRET_PATTERNS[3].sub(r"\1[REDACTED]", cleaned)
    cleaned = _SECRET_PATTERNS[4].sub(r"\1[REDACTED]", cleaned)
    return cleaned


class _RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return redact_secrets(super().format(record))


def setup_logger(logs_dir: Path, name: str = "ntm_engine", level: int = logging.INFO) -> logging.Logger:
    logs_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger

    logger.setLevel(level)
    fmt = _RedactingFormatter(
        "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    console = logging.StreamHandler()
    console.setLevel(level)
    console.setFormatter(fmt)

    file_handler = RotatingFileHandler(
        logs_dir / "engine.log",
        maxBytes=2 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(fmt)

    logger.addHandler(console)
    logger.addHandler(file_handler)
    logger.propagate = False
    return logger
