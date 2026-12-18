from __future__ import annotations

import logging
import os
import re
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
LOG_FILE = BASE_DIR / "gen_log.txt"
TZ_PARAGUAY = timezone(timedelta(hours=-3))

SENSITIVE_ENV_KEYS = (
    "TOKEN",
    "GEMINI_API_KEY",
    "CRON_SECRET",
    "GITHUB_TOKEN",
    "GH_TOKEN",
    "X_API_KEY",
    "GAMMA_MOBILE_API_KEY",
    "GITHUB_WEBHOOK_SECRET",
    "WHATSAPP_WEBHOOK_SECRET",
    "FLASK_SECRET_KEY",
    "PANEL_CLAVE",
)

_TELEGRAM_BOT_URL_RE = re.compile(r"(/bot)(\d+:[A-Za-z0-9_-]+)")
_QUERY_SECRET_RE = re.compile(
    r"(?i)([?&](?:key|api_key|token|access_token|secret)=)([^&\s'\"\\)]+)"
)
_BEARER_TOKEN_RE = re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9._~+/=-]+")


def sanitize_sensitive_text(text: Any) -> str:
    """Redact bot tokens, API keys, Bearer credentials, and sensitive env values."""
    # INVARIANT: Never persist raw bot tokens or API secrets in logs. Ref: SYSTEM_MAP #INV-S1
    if text is None:
        return ""
    raw = str(text)
    if not raw:
        return ""

    sanitized = _TELEGRAM_BOT_URL_RE.sub(r"\1[TELEGRAM_TOKEN_REDACTED]", raw)
    sanitized = _QUERY_SECRET_RE.sub(r"\1[REDACTED]", sanitized)
    sanitized = _BEARER_TOKEN_RE.sub(r"\1[REDACTED]", sanitized)

    for key in SENSITIVE_ENV_KEYS:
        val = os.getenv(key)
        if val:
            stripped = val.strip()
            if len(stripped) >= 4:
                sanitized = sanitized.replace(stripped, f"[{key}_REDACTED]")
    return sanitized


class SecretSanitizingFilter(logging.Filter):
    """Logging filter that masks sensitive values on record messages and args."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = sanitize_sensitive_text(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(
                sanitize_sensitive_text(a) if isinstance(a, str) else a
                for a in record.args
            )
        elif isinstance(record.args, dict):
            record.args = {
                k: (sanitize_sensitive_text(v) if isinstance(v, str) else v)
                for k, v in record.args.items()
            }
        return True


class TimezoneFormatter(logging.Formatter):
    def converter(self, timestamp):
        dt = datetime.fromtimestamp(timestamp, TZ_PARAGUAY)
        return dt.timetuple()

    def formatTime(self, record, datefmt=None):
        dt = datetime.fromtimestamp(record.created, TZ_PARAGUAY)
        if datefmt:
            return dt.strftime(datefmt)
        return dt.strftime("%Y-%m-%d %H:%M:%S")

    def format(self, record: logging.LogRecord) -> str:
        formatted = super().format(record)
        return sanitize_sensitive_text(formatted)


def setup_logger(name="gamma_bot") -> Any:
    logger = logging.getLogger(name)
    if not any(isinstance(f, SecretSanitizingFilter) for f in logger.filters):
        logger.addFilter(SecretSanitizingFilter())
    if not logger.handlers:
        logger.setLevel(logging.INFO)
        formatter = TimezoneFormatter("[%(asctime)s] %(message)s")

        file_handler = logging.FileHandler(LOG_FILE, encoding="utf-8")
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
        # Restrict log file permissions to owner only
        try:
            os.chmod(LOG_FILE, 0o600)
        except Exception:
            pass

        console_handler = logging.StreamHandler()
        console_handler.setFormatter(formatter)
        logger.addHandler(console_handler)
    return logger
