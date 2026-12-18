from __future__ import annotations

import logging
import os
import sys

sys.path.insert(
    0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))
)

from com.core.telemetry import sanitizar_texto
from logger_config import TimezoneFormatter, sanitize_sensitive_text, setup_logger


def test_sanitize_telegram_bot_url_and_env_tokens(monkeypatch) -> None:
    fake_bot_token = "8747967191:AAFakeTelegramSecretTokenXYZ"
    monkeypatch.setenv("TOKEN", fake_bot_token)
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaFakeGeminiKey123456")

    raw = (
        f"ProxyError: Max retries exceeded with url: "
        f"https://api.telegram.org/bot{fake_bot_token}/sendMessage?chat_id=12345 "
        f"using key=AIzaFakeGeminiKey123456 and Bearer super.jwt.token"
    )
    cleaned = sanitize_sensitive_text(raw)

    assert fake_bot_token not in cleaned
    assert "AIzaFakeGeminiKey123456" not in cleaned
    assert "super.jwt.token" not in cleaned
    assert "/bot[TELEGRAM_TOKEN_REDACTED]/sendMessage" in cleaned
    assert "Bearer [REDACTED]" in cleaned


def test_sanitize_query_params() -> None:
    raw = "GET https://example.com/hook?api_key=secret999&token=abc123&ok=1"
    cleaned = sanitize_sensitive_text(raw)
    assert "secret999" not in cleaned
    assert "abc123" not in cleaned
    assert "api_key=[REDACTED]" in cleaned
    assert "token=[REDACTED]" in cleaned
    assert "ok=1" in cleaned


def test_logger_redacts_message_and_exception_traceback(tmp_path, monkeypatch) -> None:
    fake_token = "999888777:AAFakeSecretInTraceback"
    monkeypatch.setenv("TOKEN", fake_token)
    monkeypatch.setenv("X_API_KEY", "mobile-secret-key-xyz")

    log_file = tmp_path / "test_sanitized.log"
    test_logger = setup_logger("test_sanitized_logger")
    # Replace handlers to isolate file output into tmp_path
    test_logger.handlers.clear()
    fh = logging.FileHandler(log_file, encoding="utf-8")
    fh.setFormatter(TimezoneFormatter("[%(asctime)s] %(message)s"))
    test_logger.addHandler(fh)

    try:
        raise RuntimeError(
            f"Tunnel failed for https://api.telegram.org/bot{fake_token}/sendMessage "
            f"with header mobile-secret-key-xyz"
        )
    except RuntimeError:
        test_logger.exception(
            "alerta_asesor_financiero fallo con https://api.telegram.org/bot%s/sendMessage",
            fake_token,
        )

    fh.flush()
    fh.close()
    content = log_file.read_text(encoding="utf-8")
    assert fake_token not in content
    assert "mobile-secret-key-xyz" not in content
    assert "/bot[TELEGRAM_TOKEN_REDACTED]/sendMessage" in content
    assert "[X_API_KEY_REDACTED]" in content


def test_telemetry_sanitizar_texto_redacts_telegram_and_mobile_keys(
    monkeypatch,
) -> None:
    monkeypatch.setenv("GAMMA_MOBILE_API_KEY", "gm-secret-987654")
    raw = (
        "Error en https://api.telegram.org/bot123456:FakeTok_ABC/sendMessage "
        "con key gm-secret-987654"
    )
    cleaned = sanitizar_texto(raw)
    assert "123456:FakeTok_ABC" not in cleaned
    assert "gm-secret-987654" not in cleaned
    assert "/bot[TELEGRAM_TOKEN_REDACTED]/sendMessage" in cleaned
    assert "[GAMMA_MOBILE_API_KEY_REDACTED]" in cleaned
