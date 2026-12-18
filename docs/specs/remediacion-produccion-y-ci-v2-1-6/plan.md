# Technical Plan: Remediación Integral de Producción, Seguridad, Resiliencia y CI (`v2.1.6`)

**Feature Branch**: `fix/remediacion-produccion-ci-v2-1-6`  
**Spec Document**: [spec.md](file:///e:/PG/vcp-s/Gamma_bot/docs/specs/remediacion-produccion-y-ci-v2-1-6/spec.md)  
**Target Release**: `v2.1.6`

---

## 1. Arquitectura Modular por Bloque (Orden de Criticidad P0 → P3)

### Bloque 1 [P0]: Configuración Dinámica y Fallback de Gemini

- **`src/config.py`**:
  - Definir constante `DEFAULT_GEMINI_MODEL: str = "gemini-3.5-flash-lite"`.
  - `get_gemini_model() -> str`: lee `os.getenv("GEMINI_MODEL", "").strip()` y retorna `DEFAULT_GEMINI_MODEL` si está vacío.
  - `get_gemini_fallback_models() -> list[str]`: lee `os.getenv("GEMINI_FALLBACK_MODELS", "").strip()`, divide por `,`, elimina duplicados y excluye el modelo primario activo.
- **`src/logic/ai_service.py`**:
  - Añadir helper privado `_is_model_not_found_error(exc: Exception) -> bool` (detecta `"404"` o `"not_found"` o `"no longer available"` en `str(exc).lower()`).
  - Añadir helper `_generate_with_model_fallback(client: Any, contents: Any, config: Any = None) -> Any`:
    1. Construye lista ordenada `[get_gemini_model(), *get_gemini_fallback_models()]`.
    2. Llama a `client.models.generate_content(model=candidate, contents=contents, config=config)` (omitiendo `config` si es `None`).
    3. Si falla con `_is_model_not_found_error` y hay más candidatos, registra `logger.warning(...)` y continúa con el siguiente candidato; si se agotan o el error es de otro tipo, propaga la última excepción.
  - Reemplazar las 4 llamadas directas en `procesar_movimiento_con_ia`, `generar_insights_financieros`, `analizar_ticket_con_ia` e `interpretar_frase_con_ia`.
- **`src/api/v1/routes_avisos.py`**:
  - En `interpretar_aviso_ia()`, reemplazar `model="gemini-2.5-flash"` por `get_gemini_model()` (o `_generate_with_model_fallback`).

---

### Bloque 2 [P1]: Sanitización Universal de Secretos en Logs, `/admin/logs` y Errores

- **`src/logger_config.py`**:
  - Definir lista `SENSITIVE_ENV_KEYS` (incluye `TOKEN`, `GEMINI_API_KEY`, `CRON_SECRET`, `GITHUB_TOKEN`, `GH_TOKEN`, `X_API_KEY`, `GAMMA_MOBILE_API_KEY`, `GITHUB_WEBHOOK_SECRET`, `WHATSAPP_WEBHOOK_SECRET`, `FLASK_SECRET_KEY`, `PANEL_CLAVE`).
  - Implementar `sanitize_sensitive_text(text: str) -> str`:
    1. Patrón Telegram Bot API URL: `re.sub(r"(/bot)(\d+:[A-Za-z0-9_-]+)", r"\1[TELEGRAM_TOKEN_REDACTED]", text)`.
    2. Token suelto de Telegram si coincide con `TOKEN` en entorno o formato query/header:
       - Query params sensibles (`(?i)([?&](?:key|api_key|token|access_token|secret)=)([^&\s'\"]+)` → `\1[REDACTED]`).
       - Cabeceras `Authorization: Bearer ...` (`(?i)(Bearer\s+)[A-Za-z0-9._~+/=-]+` → `\1[REDACTED]`).
    3. Reemplazo literal de valores no vacíos (`len >= 4`) presentes en `SENSITIVE_ENV_KEYS` por `[<KEY>_REDACTED]`.
  - Implementar `SecretSanitizingFilter(logging.Filter)`: sanitiza `record.msg` cuando es `str` y args de tipo `str` o representa el mensaje si aplica.
  - En `TimezoneFormatter.format(self, record)`: llamar a `super().format(record)` y aplicar `sanitize_sensitive_text(...)` sobre el string final formateado (esto cubre `msg`, `args` formateados y `exc_info`/tracebacks completos).
  - En `setup_logger(...)`: adjuntar `SecretSanitizingFilter()` al logger.
- **`src/com/core/telemetry.py`**:
  - Actualizar `sanitizar_texto(texto: str) -> str` reutilizando `sanitize_sensitive_text` (o aplicando los mismos patrones regex y claves ampliadas `X_API_KEY`, `GAMMA_MOBILE_API_KEY`, `WHATSAPP_WEBHOOK_SECRET`) preservando la firma y el comportamiento fail-safe.
- **`src/flask_app.py`**:
  - En `admin_logs()`: sanitizar cada línea leída de `gen_log.txt` con `sanitize_sensitive_text(line.rstrip("\r\n"))` antes de incluirla en `"lines"`.
- **`src/logic/cron_jobs.py`**:
  - En `resumen_semanal` e `informe_estadistico_mensual`, sanitizar `str(e)` con `sanitize_sensitive_text` antes de llamar a `bot.send_message(...)`.

---

### Bloque 3 [P1]: Caché TTL, Stale-While-Revalidate y Fallback Meteorológico

```
obtener_datos_clima(use_cache=True)
  ├── [use_cache & cache fresca (< TTL 1800s)] ──▶ retorna copia de _CLIMA_CACHE
  ├── [Open-Meteo HTTP 200] ──▶ normaliza, actualiza _CLIMA_CACHE + _CLIMA_CACHE_TS ──▶ retorna
  └── [Open-Meteo 429 / Timeout / Error]
        ├── [Proveedor Secundario HTTP 200 (met.no / wttr.in)] ──▶ normaliza, actualiza caché ──▶ retorna
        ├── [Cache stale válida (< STALE_MAX 21600s)] ──▶ log warning + retorna copia stale
        └── [Sin caché válida] ──▶ retorna diccionario fallback "Servicio no disponible"
```

- **`src/logic/cron_jobs.py`**:
  - Variables de módulo: `_CLIMA_CACHE: dict[str, Any] | None = None`, `_CLIMA_CACHE_TS: float = 0.0`.
  - Helpers de configuración por entorno: `_get_clima_cache_ttl() -> int` (`CLIMA_CACHE_TTL_SECONDS`, default `1800`) y `_get_clima_stale_max() -> int` (`CLIMA_STALE_MAX_SECONDS`, default `21600`).
  - `clear_clima_cache() -> None`: reinicia `_CLIMA_CACHE = None` y `_CLIMA_CACHE_TS = 0.0`.
  - `_fetch_open_meteo_clima() -> dict[str, Any]`: encapsula la consulta y parseo actual a Open-Meteo.
  - `_fetch_secondary_clima() -> dict[str, Any]`: consulta `https://api.met.no/weatherapi/locationforecast/2.0/compact?lat=-25.2867&lon=-57.647` con header `User-Agent: GammaBot/2.1 (+https://github.com/KEVIN11000/Gamma_bot)`, mapea `symbol_code` a `(emoji, descripcion)`, temperatura instantánea, min/max próximas 24h, probabilidad/precipitación y viento al mismo diccionario `ClimaResponse`.
  - `obtener_datos_clima(use_cache: bool = True) -> dict[str, Any]`: firma retrocompatible sin parámetros obligatorios.

> **Pitfall Crítico (Tests):** `tests/test_clima_api.py` corre múltiples tests en el mismo proceso con distintos mocks de `requests.get`. Debe agregarse un fixture `@pytest.fixture(autouse=True)` que llame a `clear_clima_cache()` antes y después de cada test para evitar contaminación de caché entre casos.

---

### Bloque 4 [P2]: Estabilización de Suite de Pruebas (`tests/test_mobile_api.py`)

- **`tests/test_mobile_api.py`**:
  - En `test_health_with_key`: leer `(Path(__file__).resolve().parent.parent / "VERSION").read_text(encoding="utf-8").strip()` y verificar `data["version"] == expected_version` y `data["version_api"] == expected_version`.
  - En `test_contracts_parity_and_remediation`: generar `fecha_futura = (get_now_py() + timedelta(days=10)).strftime("%d/%m/%Y")`, enviar `f"Reunión de balance el {fecha_futura} a las 15:00"` y validar `fecha_futura in aviso_data["fecha_evento"]` y `aviso_data["dias_restantes"] >= 1`.

---

### Bloque 5 [P2]: Resiliencia de Google Calendar (`BrokenPipe` + `event_id` Real)

- **`src/logic/logic.py`**:
  - En `ConexionSheets`: añadir `resetear_servicio_calendar(cls) -> None` que asigna `cls._servicio_calendar = None`.
  - Añadir helper `_is_transient_socket_error(exc: Exception) -> bool`: detecta `BrokenPipeError`, `ConnectionResetError` o `OSError` con `getattr(exc, "errno", None) in (32, 104)` (o `"broken pipe"` en `str(exc).lower()`).
  - Añadir helper `_execute_calendar_with_retry(operation_fn)` en `AgenteAutonomoHoras`: obtiene `ConexionSheets.obtener_servicio_calendar()`, ejecuta `operation_fn(servicio)`; si lanza `_is_transient_socket_error`, llama `ConexionSheets.resetear_servicio_calendar()`, obtiene nuevo servicio y reintenta 1 vez.
  - En `AgenteAutonomoHoras.guardar_aviso_calendar`: inicializar `self.last_calendar_event_id = ""`, capturar `created = ...execute()`, almacenar `self.last_calendar_event_id = str(created.get("id", "")) if isinstance(created, dict) else ""`, manteniendo retorno `str` idéntico.
  - En `AgenteAutonomoHoras.obtener_lista_avisos_calendar`: usar `_execute_calendar_with_retry`.
  - En `AgenteAutonomoHoras.eliminar_aviso_calendar`: usar `_execute_calendar_with_retry`; si recibe `HttpError` con status `404` o `410` (`getattr(getattr(e, "resp", None), "status", None) in (404, 410)` o `"notFound"` en `str(e)`), registrar `logger.info(...)` y retornar `True` (eliminación idempotente).
- **`src/api/v1/routes_avisos.py`**:
  - En `create_aviso` (línea 249) y `update_aviso` (línea 360): tras `guardar_aviso_calendar`, leer `real_id = getattr(agente_horas, "last_calendar_event_id", "") or ""` y asignar `event_id = real_id if real_id else f"gcal-{aviso_id}"`.

> **Pitfall Crítico (Tests):** `tests/test_mobile_api.py::test_avisos_endpoints` mockea `guardar_aviso_calendar` devolviendo `"✅..."` sin setear `last_calendar_event_id` y aserta `data_post["event_id"] == f"gcal-{aviso_id}"`. El fallback `f"gcal-{aviso_id}"` cuando `last_calendar_event_id` está vacío preserva 100% la compatibilidad de ese test mientras en producción persiste el ID real de Google Calendar.

---

### Bloque 6 [P3]: Sincronización Documental, QA Global y Gate Final

- Actualizar [SYSTEM_MAP.md](file:///e:/PG/vcp-s/Gamma_bot/docs/SYSTEM_MAP.md) con versión `2.1.6`, modelo Gemini configurable, caché climática e invariante `INV-S1`.
- Ejecutar suite completa y herramientas estáticas (`pytest`, `black --check`, `flake8`, `mypy`, `bandit`).
- Presentar Gate de Autorización Humana antes de bump/release (`VERSION`, `CHANGELOG.md`, `HANDOFF.md`), limpieza de issues CI en GitHub (`GHI-1`..`GHI-38`) y manejo de `tasklist.md` legacy.

---

## 2. Contratos de Variables de Entorno Opcionales

| Variable | Tipo / Formato | Default Seguro | Bloque |
|---|---|---|---|
| `GEMINI_MODEL` | `str` | `"gemini-3.5-flash-lite"` | Bloque 1 |
| `GEMINI_FALLBACK_MODELS` | `str` (CSV) | `""` (lista vacía) | Bloque 1 |
| `CLIMA_CACHE_TTL_SECONDS` | `int` (segundos) | `1800` (30 min) | Bloque 3 |
| `CLIMA_STALE_MAX_SECONDS` | `int` (segundos) | `21600` (6 h) | Bloque 3 |

---

## 3. Estrategia de Verificación (Por Bloque y Global)

- **Python oficial del entorno:** `D:\Program Files\Anaconda\python.exe` (o `pytest` directo en PATH).
- **Verificación unitaria por tarea:** ejecutar el archivo de test específico tras cada edición atómica antes de marcar `[x]` en `tasks.md`.
- **Quality Gates globales (Fase 3):**
  - `D:\Program Files\Anaconda\python.exe -m pytest -q`
  - `D:\Program Files\Anaconda\python.exe -m black --check .`
  - `D:\Program Files\Anaconda\python.exe -m flake8 --config=.flake8 docs scripts src tests --max-line-length=88 --extend-ignore=E501,W293,F821,E402,E203,F401,W503 --show-source --statistics`
  - `D:\Program Files\Anaconda\python.exe -m mypy docs scripts src tests --no-site-packages`
  - `D:\Program Files\Anaconda\python.exe -m bandit -r src -ll`
