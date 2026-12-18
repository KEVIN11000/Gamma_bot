# Implementation Tasks: Remediación Integral de Producción, Seguridad, Resiliencia y CI (`v2.1.6`)

**Feature Branch**: `fix/remediacion-produccion-ci-v2-1-6`  
**Spec Document**: [spec.md](file:///e:/PG/vcp-s/Gamma_bot/docs/specs/remediacion-produccion-y-ci-v2-1-6/spec.md)  
**Plan Document**: [plan.md](file:///e:/PG/vcp-s/Gamma_bot/docs/specs/remediacion-produccion-y-ci-v2-1-6/plan.md)  
**Status**: v2.1.6 Listo para Despliegue (T01–T11 completos; commit/push y cierre de issues CI autorizados; tasklist.md pendiente de confirmación)

> **Regla de Ejecución Atómica (Fase 2):** Se implementa **UNA sola tarea por turno**, en orden estricto `T01` → `T12` (de P0 a P3). No se pasa a la siguiente tarea hasta verificar en terminal los tests de la tarea actual y marcarla `[x]`.

---

## Bloque 1 [P0 — Crítico]: Migración y Configuración Dinámica de Modelo Gemini

- [x] **T01: Configuración dinámica de modelo Gemini y fallbacks en `src/config.py`**
  - **Archivos:** `src/config.py`, `tests/test_ai_service.py` (nuevo o sección inicial de config)
  - **Alcance:**
    1. Definir `DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"`.
    2. Implementar `get_gemini_model() -> str` y `get_gemini_fallback_models() -> list[str]`.
    3. Añadir pruebas unitarias para default, override por `GEMINI_MODEL` y parseo/deduplicación de `GEMINI_FALLBACK_MODELS`.
  - **Criterio de Aceptación / Comando:** `pytest tests/test_ai_service.py -q` pasa al 100% sin acceder a red ni credenciales reales.

- [x] **T02: Refactor de `AIService` y `routes_avisos.py` con fallback ante `404 NOT_FOUND`**
  - **Archivos:** `src/logic/ai_service.py`, `src/api/v1/routes_avisos.py`, `tests/test_ai_service.py`
  - **Alcance:**
    1. Implementar `_is_model_not_found_error` y `_generate_with_model_fallback` en `src/logic/ai_service.py`.
    2. Reemplazar todas las ocurrencias de `model="gemini-2.5-flash"` en `src/logic/ai_service.py` (4 métodos) y `src/api/v1/routes_avisos.py` (línea 97).
    3. Verificar con mocks de `genai.Client` que los 4 métodos de `AIService` y `/api/v1/ia/interpretar/aviso` usan `get_gemini_model()` y reintentan con `GEMINI_FALLBACK_MODELS` ante `404 NOT_FOUND`.
  - **Criterio de Aceptación / Comando:** `pytest tests/test_ai_service.py tests/test_handlers_avisos.py tests/test_modo_dual.py -q` pasa al 100% y búsqueda de `gemini-2.5-flash` en `src/` devuelve 0 coincidencias.

---

## Bloque 2 [P1 — Alto / Seguridad]: Sanitización Universal de Secretos en Logs

- [x] **T03: Motor de sanitización en `src/logger_config.py` y alineación de `src/com/core/telemetry.py`**
  - **Archivos:** `src/logger_config.py`, `src/com/core/telemetry.py`, `tests/test_log_sanitization.py` (nuevo)
  - **Alcance:**
    1. Implementar `sanitize_sensitive_text(text: str) -> str` cubriendo URLs `/bot<ID>:<TOKEN>/`, query params (`key=`, `api_key=`, `token=`, `access_token=`, `secret=`), `Bearer <token>` y valores activos de `SENSITIVE_ENV_KEYS`.
    2. Implementar `SecretSanitizingFilter` y sanitización en `TimezoneFormatter.format()` (incluyendo `exc_info`/tracebacks) dentro de `setup_logger()`.
    3. Alinear `sanitizar_texto()` en `src/com/core/telemetry.py` con el mismo patrón regex de tokens Telegram y claves ampliadas.
  - **Criterio de Aceptación / Comando:** `pytest tests/test_log_sanitization.py -q` pasa validando redacción en consola, archivo y `sanitizar_texto`.

- [x] **T04: Defensa en profundidad en `GET /admin/logs` y errores de `cron_jobs.py`**
  - **Archivos:** `src/flask_app.py`, `src/logic/cron_jobs.py`, `tests/test_admin_logs.py`
  - **Alcance:**
    1. En `admin_logs()` (`src/flask_app.py`), aplicar `sanitize_sensitive_text()` sobre cada línea de `"lines"`.
    2. En `resumen_semanal` e `informe_estadistico_mensual` (`src/logic/cron_jobs.py`), sanitizar `{e}` antes de enviarlo vía `bot.send_message(...)`.
    3. Añadir test en `tests/test_admin_logs.py` comprobando que `/admin/logs` nunca devuelve `/bot<TOKEN>/` aunque exista en disco.
  - **Criterio de Aceptación / Comando:** `pytest tests/test_admin_logs.py tests/test_log_sanitization.py tests/test_cron_jobs.py -q` pasa al 100%.

---

## Bloque 3 [P1 — Alto / Disponibilidad]: Resiliencia del Servicio Climático (Open-Meteo `429`)

- [x] **T05: Caché TTL, stale-while-revalidate y aislamiento de tests en `obtener_datos_clima`**
  - **Archivos:** `src/logic/cron_jobs.py`, `tests/test_clima_api.py`
  - **Alcance:**
    1. Agregar `_CLIMA_CACHE`, `_CLIMA_CACHE_TS`, `clear_clima_cache()`, `CLIMA_CACHE_TTL_SECONDS` (1800s) y `CLIMA_STALE_MAX_SECONDS` (21600s) en `src/logic/cron_jobs.py`.
    2. Actualizar `obtener_datos_clima(use_cache: bool = True)` para servir caché fresca, actualizar en éxito y usar caché stale válida ante `429`/error de red.
    3. Agregar fixture `autouse=True` en `tests/test_clima_api.py` que invoque `clear_clima_cache()` antes/después de cada test + nuevos tests de cache hit y stale fallback ante `429`.
  - **Criterio de Aceptación / Comando:** `pytest tests/test_clima_api.py -q` pasa al 100% sin contaminación entre pruebas.

- [x] **T06: Proveedor meteorológico secundario ante `429` o caída de Open-Meteo**
  - **Archivos:** `src/logic/cron_jobs.py`, `tests/test_clima_api.py`
  - **Alcance:**
    1. Implementar `_fetch_secondary_clima()` usando proveedor gratuito sin API key (`api.met.no` con `User-Agent` identificativo), normalizando al contrato `ClimaResponse`.
    2. Integrar el proveedor secundario entre el fallo de Open-Meteo y el fallback stale / `"Servicio no disponible"`.
    3. Añadir tests unitarios en `tests/test_clima_api.py` para fallback secundario exitoso y caída simultánea de ambos proveedores.
  - **Criterio de Aceptación / Comando:** `pytest tests/test_clima_api.py -q` pasa al 100%.

---

## Bloque 4 [P2 — Medio / Estabilidad CI]: Estabilización de Suite `tests/test_mobile_api.py`

- [x] **T07: Corregir versión hardcodeada y fecha fija en `tests/test_mobile_api.py`**
  - **Archivos:** `tests/test_mobile_api.py`
  - **Alcance:**
    1. En `test_health_with_key` (líneas 51 y 57), comparar contra la lectura dinámica del archivo `VERSION`.
    2. En `test_contracts_parity_and_remediation` (líneas 976–982), usar fecha futura dinámica (`get_now_py() + timedelta(days=10)`).
  - **Criterio de Aceptación / Comando:** `pytest -q` completo pasa al 100% (0 fallos).

---

## Bloque 5 [P2 — Medio / Integraciones]: Resiliencia de Google Calendar

- [x] **T08: Reintento ante `BrokenPipeError`/`OSError(32/104)` y eliminación idempotente `404`/`410`**
  - **Archivos:** `src/logic/logic.py`, `tests/test_calendar_resilience.py` (nuevo)
  - **Alcance:**
    1. Añadir `ConexionSheets.resetear_servicio_calendar()` y helper de reintento único en `AgenteAutonomoHoras` ante `BrokenPipeError`, `ConnectionResetError` y `OSError` con `errno in (32, 104)`.
    2. Aplicar el helper en `guardar_aviso_calendar`, `obtener_lista_avisos_calendar` y `eliminar_aviso_calendar`.
    3. En `eliminar_aviso_calendar`, manejar `HttpError` 404/410 de forma idempotente retornando `True` con log informativo.
  - **Criterio de Aceptación / Comando:** `pytest tests/test_calendar_resilience.py tests/test_handlers_avisos.py -q` pasa al 100%.

- [x] **T09: Persistencia del `event_id` real de Google Calendar en `routes_avisos.py`**
  - **Archivos:** `src/logic/logic.py`, `src/api/v1/routes_avisos.py`, `tests/test_calendar_resilience.py`
  - **Alcance:**
    1. En `AgenteAutonomoHoras.guardar_aviso_calendar`, capturar `created = ...execute()` y guardar `self.last_calendar_event_id` manteniendo el retorno `str`.
    2. En `create_aviso` y `update_aviso` (`src/api/v1/routes_avisos.py`), usar `last_calendar_event_id` si existe o mantener el fallback `f"gcal-{aviso_id}"` cuando un mock devuelva solo string.
    3. Añadir test con retorno real `{"id": "..."}` y verificar no-regresión en `test_avisos_endpoints`.
  - **Criterio de Aceptación / Comando:** `pytest tests/test_calendar_resilience.py tests/test_mobile_api.py -k "avisos" -q` pasa al 100%.

---

## Bloque 6 [P3 — Bajo / Documentación, QA Global y Cierre]

- [x] **T10: Actualización de `docs/SYSTEM_MAP.md`**
  - **Archivos:** `docs/SYSTEM_MAP.md`
  - **Alcance:**
    1. Actualizar cabecera de versión, reemplazar referencia a "Gemini 2.5" por modelo Gemini configurable, documentar caché climática y añadir invariante **`INV-S1`** (Sanitización de Secretos en Logs y Telemetría).
  - **Criterio de Aceptación:** Revisión de `docs/SYSTEM_MAP.md` sin pérdida de capacidades ni invariantes previos (`INV-F1`..`INV-F8`, `INV-A4`).

- [x] **T11: Auditoría integral Fase 3 y preparación de artefactos de release (`v2.1.6`)**
  - **Archivos:** `VERSION`, `CHANGELOG.md`, `HANDOFF.md`
  - **Alcance:**
    1. Ejecutar suite completa y linters/seguridad (`pytest`, `black --check`, `flake8`, `mypy --no-site-packages`, `bandit -r src -ll`).
    2. Actualizar `VERSION` a `2.1.6`, `CHANGELOG.md` y `HANDOFF.md` (incluyendo nota operativa de rotación recomendada del token Telegram).
    3. Re-ejecutar `pytest` tras actualizar `VERSION` para validar lectura dinámica en `test_health_with_key`.
  - **Criterio de Aceptación / Comando:** 100% de tests en verde y 0 hallazgos en `black`, `flake8`, `mypy` y `bandit`.

- [ ] **T12: Gate de Autorización Humana (GitHub Issues, `tasklist.md` legacy y Despliegue)**
  - **Archivos / Recursos:** Reporte final al usuario, `tickets/`, GitHub Issues `GHI-1`..`GHI-38`, `tasklist.md`
  - **Alcance:**
    1. Presentar reporte completo (`git status`, diff, evidencia textual de tests y linters).
    2. Solicitar autorización explícita del usuario antes de: (a) cerrar issues históricos de CI en GitHub vía Vigía, (b) archivar/limpiar `tasklist.md` legacy, y (c) ejecutar `git push` / despliegue en PythonAnywhere.
  - **Criterio de Aceptación:** Aprobación textual explícita del usuario registrada antes de cualquier acción remota o destructiva.
