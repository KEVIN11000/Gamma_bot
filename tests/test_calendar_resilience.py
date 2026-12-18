from __future__ import annotations

import os
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

sys.path.insert(
    0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))
)

from logic.logic import AgenteAutonomoHoras, ConexionSheets


def test_calendar_list_retries_once_on_broken_pipe(monkeypatch) -> None:
    stale_svc = MagicMock()
    stale_svc.events.return_value.list.return_value.execute.side_effect = (
        BrokenPipeError(32, "Broken pipe")
    )

    fresh_svc = MagicMock()
    fresh_svc.events.return_value.list.return_value.execute.return_value = {
        "items": [
            {
                "id": "ev-real-1",
                "summary": "Pago tarjeta",
                "start": {"dateTime": "2026-12-20T09:00:00-03:00"},
            }
        ]
    }

    servicios = iter([stale_svc, fresh_svc])
    reset_calls = 0

    def fake_obtener() -> MagicMock:
        return next(servicios)

    def fake_reset() -> None:
        nonlocal reset_calls
        reset_calls += 1

    monkeypatch.setattr(ConexionSheets, "obtener_servicio_calendar", fake_obtener)
    monkeypatch.setattr(ConexionSheets, "resetear_servicio_calendar", fake_reset)
    monkeypatch.setenv("CALENDAR_ID", "cal-test-123")

    agente = AgenteAutonomoHoras(spreadsheet_id="sheet-test", local_repo=MagicMock())
    avisos = agente.obtener_lista_avisos_calendar()

    assert reset_calls == 1
    assert len(avisos) == 1
    assert avisos[0]["id"] == "ev-real-1"
    assert avisos[0]["titulo"] == "Pago tarjeta"


def test_calendar_insert_and_delete_retry_on_oserror_104(monkeypatch) -> None:
    stale_svc = MagicMock()
    stale_svc.events.return_value.insert.return_value.execute.side_effect = OSError(
        104, "Connection reset by peer"
    )
    stale_svc.events.return_value.delete.return_value.execute.side_effect = (
        BrokenPipeError(32, "Broken pipe")
    )

    fresh_svc = MagicMock()
    fresh_svc.events.return_value.insert.return_value.execute.return_value = {
        "id": "real_gcal_99"
    }
    fresh_svc.events.return_value.delete.return_value.execute.return_value = {}

    servicios = iter([stale_svc, fresh_svc, stale_svc, fresh_svc])
    reset_calls = 0

    def fake_obtener() -> MagicMock:
        return next(servicios)

    def fake_reset() -> None:
        nonlocal reset_calls
        reset_calls += 1

    monkeypatch.setattr(ConexionSheets, "obtener_servicio_calendar", fake_obtener)
    monkeypatch.setattr(ConexionSheets, "resetear_servicio_calendar", fake_reset)
    monkeypatch.setenv("CALENDAR_ID", "cal-test-123")

    agente = AgenteAutonomoHoras(spreadsheet_id="sheet-test", local_repo=MagicMock())
    res_save = agente.guardar_aviso_calendar(
        {"titulo": "Test", "fecha": "20/12/2026", "hora": "10:00"}
    )
    res_del = agente.eliminar_aviso_calendar("real_gcal_99")

    assert "✅" in res_save
    assert res_del is True
    assert reset_calls == 2


def test_calendar_list_fails_gracefully_after_second_broken_pipe(monkeypatch) -> None:
    stale_svc = MagicMock()
    stale_svc.events.return_value.list.return_value.execute.side_effect = (
        BrokenPipeError(32, "Broken pipe")
    )

    reset_calls = 0

    def fake_reset() -> None:
        nonlocal reset_calls
        reset_calls += 1

    monkeypatch.setattr(ConexionSheets, "obtener_servicio_calendar", lambda: stale_svc)
    monkeypatch.setattr(ConexionSheets, "resetear_servicio_calendar", fake_reset)
    monkeypatch.setenv("CALENDAR_ID", "cal-test-123")

    agente = AgenteAutonomoHoras(spreadsheet_id="sheet-test", local_repo=MagicMock())
    avisos = agente.obtener_lista_avisos_calendar()

    assert avisos == []
    assert reset_calls == 1


def test_calendar_delete_404_is_idempotent(monkeypatch) -> None:
    class FakeHttpError(Exception):
        def __init__(self, status: int) -> None:
            super().__init__(f"<HttpError {status} Not Found>")
            self.resp = SimpleNamespace(status=status)

    svc = MagicMock()
    svc.events.return_value.delete.return_value.execute.side_effect = FakeHttpError(404)

    monkeypatch.setattr(ConexionSheets, "obtener_servicio_calendar", lambda: svc)
    monkeypatch.setenv("CALENDAR_ID", "cal-test-123")

    agente = AgenteAutonomoHoras(spreadsheet_id="sheet-test", local_repo=MagicMock())
    assert agente.eliminar_aviso_calendar("gcal-missing") is True


def test_guardar_aviso_calendar_captures_real_event_id(monkeypatch) -> None:
    svc = MagicMock()
    svc.events.return_value.insert.return_value.execute.return_value = {
        "id": "real_gcal_event_777"
    }

    monkeypatch.setattr(ConexionSheets, "obtener_servicio_calendar", lambda: svc)
    monkeypatch.setenv("CALENDAR_ID", "cal-test-123")

    agente = AgenteAutonomoHoras(spreadsheet_id="sheet-test", local_repo=MagicMock())
    res = agente.guardar_aviso_calendar(
        {"titulo": "Vencimiento alquiler", "fecha": "25/12/2026", "hora": "09:00"}
    )

    assert "✅" in res
    assert agente.last_calendar_event_id == "real_gcal_event_777"


def test_route_create_aviso_persists_real_calendar_event_id(
    monkeypatch, tmp_path
) -> None:
    from unittest.mock import patch

    monkeypatch.setenv("TOKEN", "test_token_123")
    monkeypatch.setenv("CHAT_ID", "123456")
    monkeypatch.setenv("SPREADSHEET_ID", "test_sheet_id")
    monkeypatch.setenv("FLASK_ENV", "development")
    monkeypatch.setenv("X_API_KEY", "test-secret-key")
    monkeypatch.setenv("CALENDAR_ID", "cal-test-123")

    svc = MagicMock()
    svc.events.return_value.insert.return_value.execute.return_value = {
        "id": "gcal_real_from_google_abc"
    }
    svc.events.return_value.list.return_value.execute.return_value = {"items": []}
    svc.events.return_value.delete.return_value.execute.return_value = {}

    fake_avisos = tmp_path / "avisos.json"

    with patch("com.bot.GAMMA") as mock_gamma, patch(
        "logic.cron_jobs.notificacion_clima"
    ), patch("logic.cron_jobs.resumen_semanal"), patch("logic.cron_jobs.rotar_logs"):
        mock_gamma.return_value.bot = MagicMock()
        mock_gamma.return_value.token = "test_token_123"
        from flask_app import app

        app.config["TESTING"] = True
        with patch("api.blueprint.AVISOS_FILE", fake_avisos), patch.object(
            ConexionSheets, "obtener_servicio_calendar", return_value=svc
        ):
            with app.test_client() as client:
                res_post = client.post(
                    "/api/v1/avisos",
                    headers={
                        "X-API-KEY": "test-secret-key",
                        "X-Forwarded-For": "10.0.2.1",
                    },
                    json={
                        "titulo": "Pago seguro",
                        "fecha_evento": "28/12/2026 10:00",
                        "repeticion": "NINGUNA",
                        "hitos_minutos": [1440],
                    },
                )
                assert res_post.status_code == 201
                aviso = res_post.get_json()
                assert aviso["event_id"] == "gcal_real_from_google_abc"

                res_del = client.delete(
                    f"/api/v1/avisos/{aviso['id']}",
                    headers={
                        "X-API-KEY": "test-secret-key",
                        "X-Forwarded-For": "10.0.2.1",
                    },
                )
                assert res_del.status_code == 200
                svc.events.return_value.delete.assert_called_with(
                    calendarId="cal-test-123", eventId="gcal_real_from_google_abc"
                )
