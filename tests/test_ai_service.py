from __future__ import annotations

import os
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(
    0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))
)

import config
from logic.ai_service import AIService


def test_get_gemini_model_default(monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    assert config.get_gemini_model() == "gemini-3.5-flash-lite"


def test_get_gemini_model_empty_uses_default(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_MODEL", "   ")
    assert config.get_gemini_model() == config.DEFAULT_GEMINI_MODEL


def test_get_gemini_model_override(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_MODEL", "  gemini-2.5-flash-lite  ")
    assert config.get_gemini_model() == "gemini-2.5-flash-lite"


def test_get_gemini_fallback_models_empty(monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_FALLBACK_MODELS", raising=False)
    assert config.get_gemini_fallback_models() == []


def test_get_gemini_fallback_models_deduplicated_and_excludes_primary(
    monkeypatch,
) -> None:
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setenv(
        "GEMINI_FALLBACK_MODELS",
        " gemini-3.5-flash-lite , gemini-2.5-flash-lite, , gemini-2.0-flash, gemini-2.5-flash-lite ",
    )
    assert config.get_gemini_fallback_models() == [
        "gemini-2.5-flash-lite",
        "gemini-2.0-flash",
    ]


def test_ai_service_uses_configured_model_for_all_methods(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.delenv("GEMINI_FALLBACK_MODELS", raising=False)

    mock_client = MagicMock()
    mock_client.models.generate_content.side_effect = [
        SimpleNamespace(
            text='{"proveedor_cliente":"Super","nro_factura":"S/N","neto":"10000","iva":"0","total":"10000","categoria":"Comida","comprobante":"No Legal"}'
        ),
        SimpleNamespace(text="*Resumen OK*"),
        SimpleNamespace(
            text='{"proveedor_cliente":"Farmacia","nro_factura":"001","neto":"50000","iva":"5000","total":"55000","categoria":"Farmacia","comprobante":"Física Legal"}'
        ),
        SimpleNamespace(
            text='{"titulo":"Pagar luz","fecha":"25/12/2026","hora":"09:00"}'
        ),
    ]

    with patch("logic.ai_service.genai.Client", return_value=mock_client):
        res_mov = AIService.procesar_movimiento_con_ia("Café 10000", "Gasto")
        res_ins = AIService.generar_insights_financieros({"saldo": 100}, "fila 1")
        res_ocr = AIService.analizar_ticket_con_ia(b"fake-img", "image/jpeg")
        res_frase = AIService.interpretar_frase_con_ia("Pagar luz mañana")

    assert res_mov["total"] == "10000"
    assert res_mov["tipo"] == "Gasto"
    assert res_ins == "*Resumen OK*"
    assert res_ocr["proveedor_cliente"] == "Farmacia"
    assert res_frase["titulo"] == "Pagar luz"

    called_models = [
        call.kwargs["model"]
        for call in mock_client.models.generate_content.call_args_list
    ]
    assert called_models == ["gemini-3.5-flash-lite"] * 4


def test_ai_service_falls_back_on_404_not_found(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-deprecated-model")
    monkeypatch.setenv("GEMINI_FALLBACK_MODELS", "gemini-3.5-flash-lite")

    mock_client = MagicMock()
    mock_client.models.generate_content.side_effect = [
        RuntimeError("404 NOT_FOUND. This model is no longer available"),
        SimpleNamespace(text="Insight generado con fallback"),
    ]

    with patch("logic.ai_service.genai.Client", return_value=mock_client):
        out = AIService.generar_insights_financieros({"ingresos": 1000}, "- mov 1")

    assert out == "Insight generado con fallback"
    called_models = [
        call.kwargs["model"]
        for call in mock_client.models.generate_content.call_args_list
    ]
    assert called_models == ["gemini-deprecated-model", "gemini-3.5-flash-lite"]


def test_ai_service_does_not_retry_non_404_errors(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setenv("GEMINI_FALLBACK_MODELS", "gemini-2.5-flash-lite")

    mock_client = MagicMock()
    mock_client.models.generate_content.side_effect = RuntimeError("401 UNAUTHORIZED")

    with patch("logic.ai_service.genai.Client", return_value=mock_client):
        out = AIService.interpretar_frase_con_ia("Cita médica")

    assert "error" in out
    assert mock_client.models.generate_content.call_count == 1


def test_route_interpretar_aviso_uses_configured_gemini_model(monkeypatch) -> None:
    monkeypatch.setenv("TOKEN", "test_token_123")
    monkeypatch.setenv("CHAT_ID", "123456")
    monkeypatch.setenv("SPREADSHEET_ID", "test_sheet_id")
    monkeypatch.setenv("FLASK_ENV", "development")
    monkeypatch.setenv("X_API_KEY", "test-secret-key")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

    with patch("com.bot.GAMMA") as mock_gamma, patch(
        "logic.cron_jobs.notificacion_clima"
    ), patch("logic.cron_jobs.resumen_semanal"), patch("logic.cron_jobs.rotar_logs"):
        mock_gamma.return_value.bot = MagicMock()
        mock_gamma.return_value.token = "test_token_123"
        from flask_app import app

        app.config["TESTING"] = True
        mock_client = MagicMock()
        mock_client.models.generate_content.return_value = SimpleNamespace(
            text='{"titulo":"Pagar factura","fecha_evento":"30/12/2030 10:00"}'
        )

        with patch("google.genai.Client", return_value=mock_client):
            with app.test_client() as client:
                res = client.post(
                    "/api/v1/ia/interpretar/aviso",
                    headers={"X-API-KEY": "test-secret-key"},
                    json={"texto": "Pagar factura el 30/12/2030 a las 10:00"},
                )

    assert res.status_code == 200
    data = res.get_json()
    assert data["titulo"] == "Pagar factura"
    assert data["fecha_evento"] == "30/12/2030 10:00"
    assert (
        mock_client.models.generate_content.call_args.kwargs["model"]
        == "gemini-3.5-flash-lite"
    )
