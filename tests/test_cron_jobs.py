import unittest
from unittest.mock import patch, MagicMock  # noqa: F401

from logic.cron_jobs import sincronizar_avisos_vencimientos


class TestCronJobs(unittest.TestCase):

    @patch("repositories.sheets_repository.SheetsRepository")
    @patch("logic.logic.AgenteAutonomoHoras")
    @patch("logic.logic.get_now_py")
    def test_sincronizar_avisos_vencimientos(self, mock_get_now, MockAgente, MockRepo):
        import datetime
        from dateutil.tz import tzutc

        mock_get_now.return_value = datetime.datetime(2026, 9, 15, tzinfo=tzutc())

        repo_instance = MockRepo.return_value
        repo_instance.get_todas_obligaciones.return_value = [
            {
                "Estado": "Activo",
                "Dia_Vencimiento": 20,
                "Nombre": "Prestamo",
                "Cuota_Referencia_Gs": 1000,
            }
        ]

        agente_instance = MockAgente.return_value
        agente_instance.guardar_aviso_calendar.return_value = "Evento creado"

        res = sincronizar_avisos_vencimientos()

        self.assertEqual(res["synced"], 1)
        self.assertEqual(res["errors"], 0)

        agente_instance.guardar_aviso_calendar.assert_called_once()
        args, kwargs = agente_instance.guardar_aviso_calendar.call_args
        datos_evento = args[0]

        self.assertEqual(datos_evento["hora"], "08:00")
        self.assertEqual(len(datos_evento["reminders"]), 4)
        reminders = [r["minutes"] for r in datos_evento["reminders"]]
        self.assertIn(7 * 24 * 60, reminders)
        self.assertIn(5 * 24 * 60, reminders)
        self.assertIn(3 * 24 * 60, reminders)
        self.assertIn(1 * 24 * 60, reminders)

    def test_resumen_semanal_does_not_raise_when_telegram_returns_401(self):
        from logic.cron_jobs import resumen_semanal

        mock_bot = MagicMock()
        mock_bot.send_message.side_effect = RuntimeError(
            "Error code: 401. Description: Unauthorized"
        )
        with patch("logic.logic.ConexionSheets.obtener_cliente") as mock_cli:
            mock_cli.side_effect = RuntimeError("Sheets error")
            res = resumen_semanal(mock_bot, "123456", "sheet_id")
        self.assertFalse(res)

    def test_informe_mensual_does_not_raise_when_telegram_returns_401(self):
        from logic.cron_jobs import informe_estadistico_mensual

        mock_app = MagicMock()
        mock_app.bot.send_message.side_effect = RuntimeError(
            "Error code: 401. Description: Unauthorized"
        )
        res = informe_estadistico_mensual(mock_app, "123456")
        self.assertFalse(res)


if __name__ == "__main__":
    unittest.main()
