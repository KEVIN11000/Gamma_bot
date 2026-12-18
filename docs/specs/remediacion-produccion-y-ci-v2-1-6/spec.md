# Feature Specification: Remediación Integral de Producción, Seguridad, Resiliencia y CI (`v2.1.6`)

**Feature Branch**: `fix/remediacion-produccion-ci-v2-1-6`  
**Created**: 2026-12-17  
**Status**: Draft — Pendiente de Aprobación Fase 0  
**Target Release**: `v2.1.6`  
**Inputs**:
- Logs en vivo de producción (`https://kevin11000.pythonanywhere.com/admin/logs`, corte `2026-12-03` → `2026-12-17`)
- [HANDOFF.md](file:///e:/PG/vcp-s/Gamma_bot/HANDOFF.md) (pendientes de cierre v2.1.5)
- [weekly_code_review_20261212_122905.md](file:///e:/PG/vcp-s/Gamma_bot/audit_and_maintenance/reports/weekly_code_review_20261212_122905.md)
- Issues de CI en GitHub: `GHI-37` (Run `#42096783210`) y `GHI-38` (Run `#43238014640`)
- [SYSTEM_MAP.md](file:///e:/PG/vcp-s/Gamma_bot/docs/SYSTEM_MAP.md)

---

## 1. Alcance y Priorización (P0 → P3)

Esta especificación define el plan de remediación end-to-end para resolver los fallos activos detectados en producción (PythonAnywhere), vulnerabilidades de fuga de secretos en logs, regresiones en la suite de pruebas/CI y deuda documental del backend `Gamma_bot`, ejecutándose estrictamente en orden de criticidad (**de P0 a P3**):

| Bloque | Prioridad | Problema / Evidencia Empírica | Módulos / Archivos Ancla |
|---|---|---|---|
| **Bloque 1** | **P0 — Crítico** | API de Gemini devuelve `404 NOT_FOUND` para `models/gemini-2.5-flash` (`2026-12-14` y `2026-12-17 17:14:40`), dejando inoperativos OCR, Asesor IA, interpretación de movimientos y avisos IA. | `src/config.py`, `src/logic/ai_service.py`, `src/api/v1/routes_avisos.py` |
| **Bloque 2** | **P1 — Alto (Seguridad)** | Excepciones `ProxyError 503` y errores de red registran la URL completa `https://api.telegram.org/bot<TOKEN>/sendMessage?...` en `gen_log.txt`, `/admin/logs` y mensajes de error. | `src/logger_config.py`, `src/com/core/telemetry.py`, `src/flask_app.py`, `src/logic/cron_jobs.py` |
| **Bloque 3** | **P1 — Alto (Disponibilidad)** | Open-Meteo devuelve `429 Too Many Requests` (51 ocurrencias en 300 líneas, 10 fallos en notificación matutina) por falta de caché TTL y ausencia de proveedor meteorológico secundario. | `src/logic/cron_jobs.py`, `tests/test_clima_api.py` |
| **Bloque 4** | **P2 — Medio (Estabilidad CI)** | 2 tests fallando en `pytest` y GitHub Actions (`GHI-37`, `GHI-38`): versión hardcodeada `"2.1.4"` en `test_health_with_key` y fecha pasada fija `"25/11/2026"` en `test_contracts_parity_and_remediation`. | `tests/test_mobile_api.py` |
| **Bloque 5** | **P2 — Medio (Integraciones)** | Google Calendar falla con `[Errno 32] Broken pipe` (3x) en conexión singleton stale y `HttpError 404` (6x) al eliminar eventos por guardar ID sintético `gcal-<id>` en vez del `event_id` real. | `src/logic/logic.py`, `src/api/v1/routes_avisos.py` |
| **Bloque 6** | **P3 — Bajo (Higiene & Docs)** | Desfase documental en `SYSTEM_MAP.md` (v2.1.4, referencia a Gemini 2.5), versionado v2.1.6, limpieza opcional de issues CI resueltos en GitHub (`GHI-1`..`GHI-38`) y `tasklist.md` legacy. | `docs/SYSTEM_MAP.md`, `HANDOFF.md`, `VERSION`, `CHANGELOG.md` |

---

## 2. Casos de Uso, Entradas/Salidas y Escenarios de Aceptación

### US-1 [Bloque 1 — P0]: Migración y Configuración Dinámica de Modelo Gemini

Como usuario de Telegram y Gamma Mobile, quiero que las funciones de IA (OCR de comprobantes, interpretación de movimientos, Asesor Financiero proactivo e interpretación de avisos) usen un modelo Gemini vigente configurable por entorno y con respaldo automático ante `404 NOT_FOUND`, para evitar interrupciones ante deprecaciones de modelos en Google AI.

- **Entradas:**
  - Variables de entorno opcionales: `GEMINI_MODEL` (default `"gemini-3.5-flash-lite"`) y `GEMINI_FALLBACK_MODELS` (lista separada por comas).
  - Texto de usuario, resumen financiero o bytes de imagen (`image/jpeg`, etc.).
- **Salidas:**
  - Mismo contrato JSON/dict/str actual de `AIService` y `POST /api/v1/ia/interpretar/aviso`.
- **Independent Test:** Invocar los 4 métodos de `AIService` y `POST /api/v1/ia/interpretar/aviso` con `genai.Client` mockeado; simular `404 NOT_FOUND` en el modelo primario y verificar fallback transparente sin llamadas reales ni credenciales vivas.
- **Escenarios de Aceptación:**
  1. **Given** `GEMINI_MODEL` no está definido en el entorno.
     **When** se consulta `get_gemini_model()`.
     **Then** retorna `"gemini-3.5-flash-lite"`.
  2. **Given** `GEMINI_MODEL` está configurado (ej. `"gemini-2.5-flash-lite"`) o `GEMINI_FALLBACK_MODELS` contiene modelos alternativos.
     **When** el modelo primario responde con error `404` / `NOT_FOUND`.
     **Then** el helper `_generate_with_model_fallback` reintenta secuencialmente con los modelos de fallback sin lanzar excepción al llamador si alguno responde correctamente.
  3. **Given** ninguna ocurrencia fija de `"gemini-2.5-flash"` permanece en `src/`.
     **When** se invoca cualquiera de los flujos IA (`procesar_movimiento_con_ia`, `generar_insights_financieros`, `analizar_ticket_con_ia`, `interpretar_frase_con_ia`, `interpretar_aviso_ia`).
     **Then** todos usan `get_gemini_model()` / el helper centralizado.

---

### US-2 [Bloque 2 — P1]: Sanitización Universal de Secretos y Tokens en Logs y Errores

Como administrador del sistema, quiero que cualquier secreto, API key o token de Telegram (incluyendo URLs completas de `api.telegram.org/bot<TOKEN>/...` en excepciones `ProxyError`) sea enmascarado automáticamente antes de persistirse en `gen_log.txt`, servirse en `GET /admin/logs`, reportarse a Vigía o enviarse a Telegram, para eliminar fugas de credenciales.

- **Entradas:**
  - Mensajes de log (`record.msg`, `record.args`, `exc_text`/tracebacks), líneas leídas de `gen_log.txt` en `/admin/logs`, textos de error enviados a Telegram o telemetría Vigía.
- **Salidas:**
  - Cadenas sanitizadas con tokens reemplazados por placeholders explícitos (`[TELEGRAM_TOKEN_REDACTED]`, `[REDACTED]`, `[<KEY>_REDACTED]`).
- **Independent Test:** Emitir logs con URLs de `api.telegram.org/bot123456:ABC-xyz/sendMessage`, cabeceras `Bearer ...`, parámetros `?key=...` y variables de entorno sensibles; verificar archivo de log, respuesta de `GET /admin/logs`, `sanitizar_texto` y mensajes enviados a `bot.send_message`.
- **Escenarios de Aceptación:**
  1. **Given** una excepción `requests.exceptions.ProxyError` cuya representación textual contiene `https://api.telegram.org/bot8747967191:AAHj.../sendMessage?chat_id=123`.
     **When** se registra con `logger.error(...)` (o dentro de un traceback `logger.exception`).
     **Then** en consola y en `gen_log.txt` aparece `/bot[TELEGRAM_TOKEN_REDACTED]/sendMessage` y nunca el token real ni el valor de `TOKEN`.
  2. **Given** líneas históricas en `gen_log.txt` que contuvieran algún secreto o token previo.
     **When** un cliente autorizado consulta `GET /admin/logs`.
     **Then** cada línea en `"lines"` es sanitizada antes de serializar la respuesta JSON.
  3. **Given** fallos en `resumen_semanal` o `informe_estadistico_mensual`.
     **When** se notifica el error vía `bot.send_message`.
     **Then** el texto de la excepción `{e}` pasa previamente por `sanitize_sensitive_text`.

---

### US-3 [Bloque 3 — P1]: Resiliencia del Servicio Climático (Open-Meteo `429`)

Como usuario de Gamma Mobile y del resumen matutino de Telegram, quiero que el servicio climático implemente caché TTL en memoria, respaldo stale-while-revalidate y un proveedor secundario gratuito sin API key, para mantener disponibilidad continua incluso cuando Open-Meteo limite la IP compartida de PythonAnywhere con HTTP `429`.

- **Entradas:**
  - Consultas a `obtener_datos_clima(use_cache: bool = True)` desde `GET /api/v1/clima`, `GET /api/v1/dashboard/summary` y `notificacion_clima`.
  - Variables opcionales: `CLIMA_CACHE_TTL_SECONDS` (default `1800`) y `CLIMA_STALE_MAX_SECONDS` (default `21600`).
- **Salidas:**
  - Diccionario compatible 100% con el esquema `ClimaResponse` (`temperatura_actual`, `temperatura_min`, `temperatura_max`, `condicion`, `alerta_paraguas`, `actualizado_at`, `viento`, `emoji`).
- **Independent Test:** Mockear llamadas HTTP secuenciales en `tests/test_clima_api.py` (con limpieza automática de caché por fixture) validando hit de caché, fallback al proveedor secundario ante `429`, uso de caché stale si ambos proveedores fallan dentro de la ventana permitida, y retorno `"Servicio no disponible"` cuando no hay caché válida ni proveedor disponible.
- **Escenarios de Aceptación:**
  1. **Given** una consulta exitosa reciente dentro de `CLIMA_CACHE_TTL_SECONDS`.
     **When** se llama nuevamente a `obtener_datos_clima()`.
     **Then** retorna los datos cacheados sin realizar nuevas peticiones HTTP externas.
  2. **Given** caché fresca expirada o vacía y Open-Meteo responde HTTP `429` o error de red.
     **When** el proveedor secundario gratuito responde con datos válidos.
     **Then** se normalizan los valores al contrato `ClimaResponse` y se actualiza la caché.
  3. **Given** ambos proveedores (Open-Meteo y secundario) fallan y existe caché previa dentro de `CLIMA_STALE_MAX_SECONDS`.
     **When** se solicita el clima.
     **Then** retorna la última medición válida cacheada en lugar de degradar a `"Servicio no disponible"`.
  4. **Given** ambos proveedores fallan y no existe caché válida o está expirada más allá de `CLIMA_STALE_MAX_SECONDS`.
     **When** se solicita el clima.
     **Then** retorna el diccionario fallback `"Servicio no disponible"` (preservando la compatibilidad con `notificacion_clima` y `test_get_clima_fallback_on_network_error`).

---

### US-4 [Bloque 4 — P2]: Estabilización de Suite de Pruebas (`tests/test_mobile_api.py`)

Como desarrollador y pipeline CI/CD, quiero que `tests/test_mobile_api.py` valide la versión dinámicamente desde `VERSION` y use fechas futuras relativas, para que la suite completa vuelva a estar 100% verde y sea inmune al paso del tiempo o bumps de versión.

- **Entradas:** Archivo `VERSION` en la raíz y `get_now_py()` para fecha relativa.
- **Salidas:** Ejecución limpia de `pytest` (0 fallos).
- **Independent Test:** `pytest tests/test_mobile_api.py -k "test_health_with_key or test_contracts_parity_and_remediation"`.
- **Escenarios de Aceptación:**
  1. **Given** `VERSION` contiene `"2.1.5"` (o cualquier versión futura).
     **When** se ejecuta `test_health_with_key`.
     **Then** compara `data["version"]` y `data["version_api"]` contra el valor leído dinámicamente de `VERSION`.
  2. **Given** cualquier fecha de ejecución del sistema.
     **When** se ejecuta `test_contracts_parity_and_remediation`.
     **Then** construye la fecha de prueba sumando 10 días a `get_now_py()`, asegurando `aviso_data["dias_restantes"] >= 1`.

---

### US-5 [Bloque 5 — P2]: Resiliencia de Google Calendar (`BrokenPipe` + `event_id` Real)

Como usuario de avisos y sincronización de vencimientos, quiero que el cliente singleton de Google Calendar se recupere automáticamente ante conexiones cerradas (`Broken pipe` / `ECONNRESET`), guarde el `id` real del evento retornado por Google Calendar y trate las eliminaciones `404`/`410` de forma idempotente, para eliminar errores falsos y huérfanos en Calendar.

- **Entradas:** Llamadas a `guardar_aviso_calendar`, `obtener_lista_avisos_calendar`, `eliminar_aviso_calendar` y rutas `/api/v1/avisos`.
- **Salidas:**
  - `guardar_aviso_calendar(...)` mantiene su retorno `str` (`"✅..."` o `"❌..."`) y expone `self.last_calendar_event_id`.
  - `POST/PUT /api/v1/avisos` guarda el `event_id` real si está disponible, o fallback `f"gcal-{aviso_id}"` si el mock o entorno no proveyó ID real.
- **Independent Test:** Tests unitarios en `tests/test_calendar_resilience.py` simulando `BrokenPipeError` (reintento único tras `resetear_servicio_calendar()`), captura de `created["id"]` y `HttpError 404` idempotente, además de verificar `tests/test_mobile_api.py::test_avisos_endpoints` sin regresiones.
- **Escenarios de Aceptación:**
  1. **Given** `ConexionSheets._servicio_calendar` tiene un socket cerrado que lanza `BrokenPipeError` o `OSError(errno=32/104)`.
     **When** se invoca `obtener_lista_avisos_calendar`, `guardar_aviso_calendar` o `eliminar_aviso_calendar`.
     **Then** se resetea `_servicio_calendar = None` y se reintenta la operación exactamente 1 vez.
  2. **Given** `servicio.events().insert(...).execute()` retorna `{"id": "real_gcal_abc123"}`.
     **When** `create_aviso` o `update_aviso` crea el evento.
     **Then** `AgenteAutonomoHoras` registra `last_calendar_event_id = "real_gcal_abc123"`, `routes_avisos.py` persiste `"real_gcal_abc123"` en `event_id`, y un `DELETE /api/v1/avisos/<id>` posterior elimina el evento real en Calendar.
  3. **Given** `eliminar_aviso_calendar` recibe `HttpError` con status `404` o `410`.
     **When** se ejecuta la eliminación.
     **Then** registra aviso informativo (no `ERROR`) y retorna `True` de forma idempotente.

---

### US-6 [Bloque 6 — P3]: Sincronización Documental, QA Global y Cierre Controlado

Como mantenedor del proyecto, quiero mantener `docs/SYSTEM_MAP.md`, `HANDOFF.md`, `VERSION` y `CHANGELOG.md` sincronizados con el estado real del sistema, y contar con un gate explícito antes de cerrar issues históricos en GitHub o desplegar a producción.

- **Independent Test:** Auditoría completa (`pytest`, `black --check`, `flake8`, `mypy`, `bandit`) con 0 errores y `git status` limpio tras confirmar cada paso.

---

## 3. Lo que Queda Excluido (No-Scope)

1. **Desarrollo en cliente Android `GammaMobile`** (consumo de `/api/v1/capacidades`, `ConfiguracionNotificacionesScreen`, `ClimaWorker`, `AsistenciaReminderWorker`, `PresupuestoScreen`) por residir en un repositorio separado.
2. **Cambios disruptivos en contratos DTO públicos** (`ClimaResponse`, `HealthResponse`, `AvisoCreate`/`AvisoUpdate`, respuestas de `AIService`).
3. **Rotación manual de credenciales externas** (ej. regeneración del token de Telegram en `@BotFather` y actualización en `.env` de PythonAnywhere): queda documentada como recomendación operativa para el usuario.
4. **Acciones remotas o destructivas sin autorización explícita** (`git push`, merge a `Main-stable`, reload de WSGI en PythonAnywhere, cierre masivo de issues `GHI-1`..`GHI-38` en GitHub o eliminación de `tasklist.md`).

---

## 4. Matriz de Impacto sobre Invariantes Existentes (`docs/SYSTEM_MAP.md`)

| Invariante | Impacto Esperado | Mecanismo de Preservación |
|---|---|---|
| **INV-F1** (Aislamiento hojas contables vs laborales) | Ninguno | No se modifican `sync_service.py` ni resolución de `SPREADSHEET_ID` / `LIBRO_CONTABLE_ID`. |
| **INV-F2** (Invarianza del MLD) | Ninguno | No se altera `src/logic/financiero.py` ni el cálculo de margen libre. |
| **INV-F3** (Asiento unificado en abono de deudas) | Ninguno | Sin cambios en amortizaciones ni `Libro_Diario`. |
| **INV-F4** (Consistencia numérica pre-cierre) | Ninguno | Sin cambios en `execute_monthly_closing` ni validaciones de cierre. |
| **INV-F5** (Cooldown anti-spam presupuestario) | Ninguno | Sin cambios en `presupuesto_service.py`. |
| **INV-F6** (Seguridad de credenciales en canales públicos) | **Reforzado** | Se extiende protección de credenciales hacia logs y excepciones mediante nuevo `INV-S1`. |
| **INV-F7** (Preservación de fórmulas en Sheets laborales) | Ninguno | Sin cambios en escritura a Google Sheets. |
| **INV-F8** (Inmutabilidad criptográfica de releases) | Ninguno | Sin cambios en workflows de firma ni fallbacks. |
| **INV-A4** (Hoja única A4 en liquidación laboral) | Ninguno | Sin cambios en `pdf_service.py`. |
| **INV-S1 [NUEVO]** (Sanitización de Secretos en Logs y Telemetría) | **Introducido** | Todo log en `logger_config.py`, salida de `/admin/logs`, telemetría Vigía y error enviado a Telegram debe redactar tokens de bot, API keys y secretos antes de persistir o transmitir. |
