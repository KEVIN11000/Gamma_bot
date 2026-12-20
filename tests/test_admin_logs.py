"""Tests unitarios para el endpoint seguro /admin/logs en Flask."""

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))


class TestAdminLogs(unittest.TestCase):
    """Verifica autenticación y entrega de logs en /admin/logs."""

    def _make_app(self, cron_secret: str = "test_cron_secret_123"):
        os.environ["CRON_SECRET"] = cron_secret
        os.environ.setdefault("TOKEN", "test_token_123")
        os.environ.setdefault("SPREADSHEET_ID", "test_sheet_id")
        os.environ["FLASK_ENV"] = "development"

        with patch("com.bot.GAMMA") as MockGamma, patch(
            "logic.cron_jobs.notificacion_clima"
        ), patch("logic.cron_jobs.resumen_semanal"), patch(
            "logic.cron_jobs.rotar_logs"
        ):
            mock_instance = MockGamma.return_value
            mock_instance.bot = MagicMock()
            mock_instance.token = "test_token_123"

            import importlib
            import config as config_mod

            importlib.reload(config_mod)

            import flask_app as fa_mod

            importlib.reload(fa_mod)
            fa_mod.app.config["TESTING"] = True
            return fa_mod.app.test_client()

    def test_admin_logs_403_without_secret(self) -> None:
        client = self._make_app()
        resp = client.get("/admin/logs")
        self.assertEqual(resp.status_code, 403)

    def test_admin_logs_403_with_wrong_secret(self) -> None:
        client = self._make_app()
        resp = client.get(
            "/admin/logs", headers={"X-Cron-Secret": "secreto_equivocado"}
        )
        self.assertEqual(resp.status_code, 403)

    def test_admin_logs_200_with_valid_secret(self) -> None:
        client = self._make_app("clave_secreta_vigia")
        resp = client.get(
            "/admin/logs", headers={"X-Cron-Secret": "clave_secreta_vigia"}
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["status"], "ok")
        self.assertIn("lines", data)
        self.assertIn("server_time", data)
        self.assertIn("total_lines", data)

    def test_admin_logs_respects_lines_param(self) -> None:
        client = self._make_app("clave_secreta_vigia")
        resp = client.get(
            "/admin/logs?lines=3",
            headers={"X-Cron-Secret": "clave_secreta_vigia"},
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertLessEqual(data["returned_lines"], 3)

    @patch("logic.financiero.execute_monthly_closing")
    @patch("logic.cron_jobs.informe_estadistico_mensual")
    def test_cron_cierre_mensual_endpoint(self, mock_informe, mock_closing) -> None:
        mock_closing.return_value = "backup_drive_id"
        mock_informe.return_value = True
        os.environ["CHAT_ID"] = "123456"
        client = self._make_app("clave_secreta_vigia")
        resp = client.get(
            "/cron/cierre-mensual",
            headers={"X-Cron-Secret": "clave_secreta_vigia"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("backup_drive_id", resp.get_data(as_text=True))
        mock_closing.assert_called_once()
        mock_informe.assert_called_once()

    def test_admin_logs_sanitizes_bot_tokens_from_disk(self) -> None:
        import tempfile
        from pathlib import Path

        client = self._make_app("clave_secreta_vigia")
        import flask_app as fa_mod

        with tempfile.TemporaryDirectory() as tmp_dir:
            fake_src = Path(tmp_dir) / "src"
            fake_src.mkdir(parents=True, exist_ok=True)
            log_file = fake_src / "gen_log.txt"
            log_file.write_text(
                "[2026-12-14 08:33:08] ProxyError https://api.telegram.org/bot987654321:SECRET_XYZ/sendMessage?chat_id=1\n",
                encoding="utf-8",
            )
            with patch.object(fa_mod, "__file__", str(fake_src / "flask_app.py")):
                resp = client.get(
                    "/admin/logs?lines=10",
                    headers={"X-Cron-Secret": "clave_secreta_vigia"},
                )

        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        joined = "\n".join(data["lines"])
        self.assertNotIn("987654321:SECRET_XYZ", joined)
        self.assertIn("/bot[TELEGRAM_TOKEN_REDACTED]/sendMessage", joined)

    def test_admin_telegram_status_403_without_secret(self) -> None:
        client = self._make_app("clave_secreta_vigia")
        resp = client.get("/admin/telegram-status")
        self.assertEqual(resp.status_code, 403)

    def test_admin_telegram_status_ok_without_leaking_token(self) -> None:
        from types import SimpleNamespace

        client = self._make_app("clave_secreta_vigia")
        import flask_app as fa_mod

        fake_tok = "123456:FAKE_SECRET_TOKEN_999"
        fa_mod.bot_instance.token = fake_tok
        fa_mod.bot_instance.bot.get_me.return_value = SimpleNamespace(
            username="GammaTestBot"
        )
        fa_mod.bot_instance.bot.get_webhook_info.return_value = SimpleNamespace(
            url=f"https://kevin11000.pythonanywhere.com/{fake_tok}",
            pending_update_count=2,
            last_error_message="",
        )

        resp = client.get(
            "/admin/telegram-status",
            headers={"X-Cron-Secret": "clave_secreta_vigia"},
        )
        self.assertEqual(resp.status_code, 200)
        raw_text = resp.get_data(as_text=True)
        self.assertNotIn(fake_tok, raw_text)
        data = resp.get_json()
        self.assertTrue(data["token_valid"])
        self.assertEqual(data["bot_username"], "GammaTestBot")
        self.assertTrue(data["webhook_set"])
        self.assertTrue(data["webhook_matches_current_token"])
        self.assertEqual(data["pending_update_count"], 2)
        self.assertIsNone(data["error"])

    def test_admin_telegram_status_handles_401_unauthorized(self) -> None:
        client = self._make_app("clave_secreta_vigia")
        import flask_app as fa_mod

        fa_mod.bot_instance.bot.get_me.side_effect = RuntimeError(
            "Error code: 401. Description: Unauthorized"
        )
        fa_mod.bot_instance.bot.get_webhook_info.side_effect = RuntimeError(
            "Error code: 401. Description: Unauthorized"
        )

        resp = client.get(
            "/admin/telegram-status",
            headers={"X-Cron-Secret": "clave_secreta_vigia"},
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertFalse(data["token_valid"])
        self.assertFalse(data["webhook_set"])
        self.assertFalse(data["webhook_matches_current_token"])
        self.assertIn("401", data["error"])


if __name__ == "__main__":
    unittest.main()
