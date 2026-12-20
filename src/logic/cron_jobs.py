from __future__ import annotations

import copy
import os
import time
from datetime import datetime, timedelta  # noqa: F401
from pathlib import Path
from typing import Any

import requests

from logger_config import sanitize_sensitive_text, setup_logger
from logic.logic import get_now_py

logger = setup_logger("cron_jobs")

BASE_DIR = Path(__file__).resolve().parents[1]

# ─────────────────────────────────────────────────────────────────────────────
# PUNTO 2 — Resumen Semanal de Productividad
# ─────────────────────────────────────────────────────────────────────────────


def resumen_semanal(bot: Any, chat_id: Any, spreadsheet_id: Any) -> Any:
    """
    Lee la última hoja del Spreadsheet y calcula las horas y monto
    acumulados en la semana actual (lunes a viernes).
    Llamado por cron-job.org todos los viernes a las 18:00 hs (Asunción).
    """
    try:
        from logic.logic import ConexionSheets

        MONTO_POR_HORA = 14634  # Gs. por hora

        cliente = ConexionSheets.obtener_cliente()
        wb = cliente.open_by_key(spreadsheet_id)

        # Obtener la ÚLTIMA hoja del Spreadsheet (la más reciente)
        hojas = wb.worksheets()
        if not hojas:
            bot.send_message(chat_id, "⚠️ No se encontraron hojas en el Spreadsheet.")
            return False
        ws = hojas[-1]
        logger.info(f"Leyendo hoja activa para resumen semanal: '{ws.title}'")

        # Calcular rango de la semana actual (lunes → hoy viernes)
        hoy = get_now_py()
        lunes = hoy - timedelta(days=hoy.weekday())  # weekday() 0=Lunes
        fechas_semana = set()
        for i in range(5):  # Lunes a Viernes
            dia = lunes + timedelta(days=i)
            fechas_semana.add(dia.strftime("%d/%m/%Y"))

        # Leer todas las filas de la hoja (columna B = fecha, columna G = horas)
        todos_datos = ws.get_all_values()
        total_horas = 0.0
        dias_trabajados = 0

        for fila in todos_datos[1:]:  # Saltar encabezado
            if len(fila) < 7:
                continue
            fecha_celda = fila[1].strip()  # Columna B
            horas_celda = fila[6].strip()  # Columna G

            if fecha_celda in fechas_semana and horas_celda:
                try:
                    horas_celda_float = float(horas_celda.replace(",", "."))
                    total_horas += horas_celda_float
                    dias_trabajados += 1
                except ValueError:
                    pass

        total_monto = int(total_horas * MONTO_POR_HORA)
        num_semana = hoy.isocalendar()[1]

        mensaje = (
            f"📊 *Resumen Semanal — Semana {num_semana}*\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"📅 Período: {lunes.strftime('%d/%m')} → {hoy.strftime('%d/%m/%Y')}\n"
            f"📋 Hoja activa: *{ws.title}*\n\n"
            f"⏱️ Horas trabajadas: *{total_horas:.1f} hs*\n"
            f"📆 Días registrados: *{dias_trabajados}*\n"
            f"💰 Monto estimado: *Gs. {total_monto:,}*\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"_¡Buen fin de semana!_ 🎉"
        )

        bot.send_message(chat_id, mensaje, parse_mode="Markdown")
        logger.info(
            f"Resumen semanal enviado. Horas: {total_horas:.1f} | Monto: Gs. {total_monto:,}"
        )
        return True

    except Exception as e:
        logger.error(f"resumen_semanal: {e}")
        safe_err = sanitize_sensitive_text(str(e))
        try:
            bot.send_message(
                chat_id, f"❌ Error al generar el resumen semanal: {safe_err}"
            )
        except Exception as notify_err:
            logger.warning(
                "resumen_semanal: no se pudo notificar error por Telegram: "
                f"{sanitize_sensitive_text(str(notify_err))}"
            )
        return False


# ─────────────────────────────────────────────────────────────────────────────
# PUNTO 3 — Asistente Climático (Open-Meteo, sin API key)
# ─────────────────────────────────────────────────────────────────────────────

# Coordenadas de Asunción, Paraguay
ASUNCION_LAT = -25.2867
ASUNCION_LON = -57.647

# Caché en memoria para proteger contra rate limits (429) de proveedores gratuitos
_CLIMA_CACHE: dict[str, Any] | None = None
_CLIMA_CACHE_TS: float = 0.0
DEFAULT_CLIMA_CACHE_TTL_SECONDS = 1800  # 30 minutos
DEFAULT_CLIMA_STALE_MAX_SECONDS = 21600  # 6 horas


def _get_clima_cache_ttl() -> int:
    try:
        return max(
            0,
            int(os.getenv("CLIMA_CACHE_TTL_SECONDS", DEFAULT_CLIMA_CACHE_TTL_SECONDS)),
        )
    except ValueError:
        return DEFAULT_CLIMA_CACHE_TTL_SECONDS


def _get_clima_stale_max() -> int:
    try:
        return max(
            0,
            int(os.getenv("CLIMA_STALE_MAX_SECONDS", DEFAULT_CLIMA_STALE_MAX_SECONDS)),
        )
    except ValueError:
        return DEFAULT_CLIMA_STALE_MAX_SECONDS


def clear_clima_cache() -> None:
    """Limpia la caché climática en memoria (útil en tests y refresco forzado)."""
    global _CLIMA_CACHE, _CLIMA_CACHE_TS
    _CLIMA_CACHE = None
    _CLIMA_CACHE_TS = 0.0


# Códigos WMO → descripción + emoji
CODIGOS_CLIMA = {
    0: ("☀️", "Despejado"),
    1: ("🌤️", "Mayormente despejado"),
    2: ("⛅", "Parcialmente nublado"),
    3: ("☁️", "Nublado"),
    45: ("🌫️", "Neblina"),
    48: ("🌫️", "Neblina con escarcha"),
    51: ("🌦️", "Llovizna leve"),
    53: ("🌦️", "Llovizna moderada"),
    55: ("🌧️", "Llovizna intensa"),
    61: ("🌧️", "Lluvia leve"),
    63: ("🌧️", "Lluvia moderada"),
    65: ("🌧️", "Lluvia intensa"),
    80: ("🌦️", "Lluvia con chaparrones"),
    81: ("🌧️", "Chaparrones moderados"),
    82: ("⛈️", "Chaparrones fuertes"),
    95: ("⛈️", "Tormenta eléctrica"),
    96: ("⛈️", "Tormenta con granizo"),
    99: ("⛈️", "Tormenta fuerte con granizo"),
}


def _build_clima_umbrella_alert(precip_pct: int) -> dict[str, Any]:
    if precip_pct >= 60:
        return {
            "necesita_paraguas": True,
            "probabilidad_lluvia": precip_pct,
            "motivo": "Alta probabilidad de lluvia. ¡No olvides el paraguas!",
        }
    if precip_pct >= 35:
        return {
            "necesita_paraguas": True,
            "probabilidad_lluvia": precip_pct,
            "motivo": "Posibles lluvias por la tarde. Lleva el paraguas por las dudas.",
        }
    return {
        "necesita_paraguas": False,
        "probabilidad_lluvia": precip_pct,
        "motivo": "Baja probabilidad de precipitaciones.",
    }


def _fetch_open_meteo_clima() -> dict[str, Any]:
    """Consulta Open-Meteo y normaliza la respuesta al contrato ClimaResponse."""
    url = (
        f"https://api.open-meteo.com/v1/forecast"
        f"?latitude={ASUNCION_LAT}&longitude={ASUNCION_LON}"
        f"&daily=weathercode,temperature_2m_max,temperature_2m_min,"
        f"precipitation_probability_max,windspeed_10m_max"
        f"&current_weather=true&timezone=America%2FAsuncion&forecast_days=1"
    )

    resp = requests.get(url, timeout=10)
    resp.raise_for_status()
    data = resp.json()

    daily = data.get("daily", {})
    current = data.get("current_weather", {})

    wmo_codes = daily.get("weathercode", [0])
    wmo_code = int(wmo_codes[0]) if wmo_codes else 0

    max_temps = daily.get("temperature_2m_max", [0.0])
    temp_max = float(max_temps[0]) if max_temps else 0.0

    min_temps = daily.get("temperature_2m_min", [0.0])
    temp_min = float(min_temps[0]) if min_temps else 0.0

    precip_probs = daily.get("precipitation_probability_max", [0])
    precip_pct = int(precip_probs[0]) if precip_probs else 0

    windspeeds = daily.get("windspeed_10m_max", [0.0])
    viento = float(windspeeds[0]) if windspeeds else 0.0

    temp_actual = float(current.get("temperature", temp_max))
    emoji, descripcion = CODIGOS_CLIMA.get(wmo_code, ("🌡️", "Condición desconocida"))

    return {
        "temperatura_actual": round(temp_actual, 1),
        "temperatura_min": round(temp_min, 1),
        "temperatura_max": round(temp_max, 1),
        "condicion": descripcion,
        "alerta_paraguas": _build_clima_umbrella_alert(precip_pct),
        "actualizado_at": get_now_py().isoformat(),
        "viento": round(viento, 1),
        "emoji": emoji,
    }


def _map_metno_symbol(symbol_code: str) -> tuple[str, str, int]:
    """Mapea códigos de símbolo de Met.no a (emoji, descripción, prob_lluvia_base)."""
    code = (symbol_code or "").lower()
    if "thunder" in code:
        return "⛈️", "Tormenta eléctrica", 85
    if "heavyrain" in code:
        return "🌧️", "Lluvia intensa", 85
    if "rain" in code:
        return "🌧️", "Lluvia moderada", 70
    if "sleet" in code or "drizzle" in code:
        return "🌦️", "Llovizna leve", 45
    if "fog" in code:
        return "🌫️", "Neblina", 15
    if "cloudy" in code and "partly" not in code:
        return "☁️", "Nublado", 15
    if "partlycloudy" in code:
        return "⛅", "Parcialmente nublado", 10
    if "fair" in code:
        return "🌤️", "Mayormente despejado", 5
    if "clearsky" in code:
        return "☀️", "Despejado", 0
    return "🌤️", "Mayormente despejado", 10


def _fetch_secondary_clima() -> dict[str, Any]:
    """Consulta proveedor secundario gratuito (Met.no) ante 429 o fallo de Open-Meteo."""
    url = (
        f"https://api.met.no/weatherapi/locationforecast/2.0/compact"
        f"?lat={ASUNCION_LAT}&lon={ASUNCION_LON}"
    )
    headers = {"User-Agent": "GammaBot/2.1 (+https://github.com/KEVIN11000/Gamma_bot)"}
    resp = requests.get(url, headers=headers, timeout=10)
    resp.raise_for_status()
    data = resp.json()

    timeseries = data.get("properties", {}).get("timeseries", [])
    if not timeseries:
        raise ValueError("Respuesta vacía de proveedor secundario Met.no")

    first = timeseries[0].get("data", {})
    instant = first.get("instant", {}).get("details", {})
    temp_actual = float(instant.get("air_temperature", 0.0))
    wind_ms = float(instant.get("wind_speed", 0.0))
    viento_kmh = round(wind_ms * 3.6, 1)

    temps_24h: list[float] = []
    precip_amounts: list[float] = []
    symbol_code = ""

    for entry in timeseries[:24]:
        d = entry.get("data", {})
        inst_t = d.get("instant", {}).get("details", {}).get("air_temperature")
        if inst_t is not None:
            temps_24h.append(float(inst_t))
        next_block = d.get("next_1_hours") or d.get("next_6_hours") or {}
        if not symbol_code:
            symbol_code = next_block.get("summary", {}).get("symbol_code", "")
        precip_val = next_block.get("details", {}).get("precipitation_amount")
        if precip_val is not None:
            precip_amounts.append(float(precip_val))

    temp_min = min(temps_24h) if temps_24h else temp_actual
    temp_max = max(temps_24h) if temps_24h else temp_actual
    emoji, descripcion, base_prob = _map_metno_symbol(symbol_code)

    max_precip_mm = max(precip_amounts) if precip_amounts else 0.0
    if max_precip_mm >= 5.0:
        precip_pct = max(base_prob, 80)
    elif max_precip_mm >= 1.0:
        precip_pct = max(base_prob, 60)
    elif max_precip_mm > 0.0:
        precip_pct = max(base_prob, 40)
    else:
        precip_pct = base_prob

    return {
        "temperatura_actual": round(temp_actual, 1),
        "temperatura_min": round(temp_min, 1),
        "temperatura_max": round(temp_max, 1),
        "condicion": descripcion,
        "alerta_paraguas": _build_clima_umbrella_alert(precip_pct),
        "actualizado_at": get_now_py().isoformat(),
        "viento": viento_kmh,
        "emoji": emoji,
    }


def obtener_datos_clima(use_cache: bool = True) -> dict[str, Any]:
    """
    Consulta el clima para Asunción, Paraguay con caché TTL en memoria,
    proveedor secundario (Met.no) y respaldo stale-while-revalidate ante
    rate limits (429) o caídas de red.
    Si la consulta falla y no hay caché válida, devuelve el fallback seguro.
    """
    global _CLIMA_CACHE, _CLIMA_CACHE_TS

    now_mono = time.monotonic()
    ttl_seconds = _get_clima_cache_ttl()
    stale_max_seconds = _get_clima_stale_max()

    if (
        use_cache
        and _CLIMA_CACHE is not None
        and (now_mono - _CLIMA_CACHE_TS) < ttl_seconds
    ):
        return copy.deepcopy(_CLIMA_CACHE)

    try:
        datos = _fetch_open_meteo_clima()
        _CLIMA_CACHE = copy.deepcopy(datos)
        _CLIMA_CACHE_TS = time.monotonic()
        return datos
    except Exception as e:
        logger.error(f"Error obteniendo datos de clima: {e}")
        try:
            datos_sec = _fetch_secondary_clima()
            _CLIMA_CACHE = copy.deepcopy(datos_sec)
            _CLIMA_CACHE_TS = time.monotonic()
            logger.info(
                "Clima obtenido exitosamente desde proveedor secundario (Met.no)."
            )
            return datos_sec
        except Exception as e_sec:
            logger.warning(f"Error en proveedor climático secundario: {e_sec}")

        if (
            use_cache
            and _CLIMA_CACHE is not None
            and (time.monotonic() - _CLIMA_CACHE_TS) < stale_max_seconds
        ):
            logger.warning(
                "Usando caché climática reciente (stale-while-revalidate) ante fallo externo."
            )
            return copy.deepcopy(_CLIMA_CACHE)

        return {
            "temperatura_actual": 0.0,
            "temperatura_min": 0.0,
            "temperatura_max": 0.0,
            "condicion": "Servicio no disponible",
            "alerta_paraguas": {
                "necesita_paraguas": False,
                "probabilidad_lluvia": 0,
                "motivo": "No se pudo consultar el servicio meteorológico.",
            },
            "actualizado_at": get_now_py().isoformat(),
            "viento": 0.0,
            "emoji": "🌡️",
        }


def notificacion_clima(bot: Any, chat_id: Any) -> Any:
    """
    Consulta Open-Meteo (gratuito, sin API key) y envía el pronóstico
    del día para Asunción a las 07:00 AM.
    """
    try:
        datos = obtener_datos_clima()
        if datos["condicion"] == "Servicio no disponible":
            logger.warning("No se pudo obtener el clima para notificación matutina.")
            return False

        temp_min = datos["temperatura_min"]
        temp_max = datos["temperatura_max"]
        descripcion = datos["condicion"]
        alerta = datos["alerta_paraguas"]
        precip_pct = alerta["probabilidad_lluvia"]
        viento = datos.get("viento", 0.0)
        emoji = datos.get("emoji", "🌡️")

        # Alerta contextual de lluvia
        alerta_lluvia = ""
        if precip_pct >= 60:
            alerta_lluvia = (
                "\n☂️ _Alta probabilidad de lluvia. ¡No olvides el paraguas!_"
            )
        elif precip_pct >= 35:
            alerta_lluvia = (
                "\n🌂 _Posibles lluvias por la tarde. Lleva el paraguas por las dudas._"
            )

        hoy = get_now_py().strftime("%A %d de %B").capitalize()

        mensaje = (
            f"{emoji} *Buenos días — Pronóstico de hoy*\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"📍 Asunción, Paraguay — {hoy}\n\n"
            f"🌡️ Temperatura: *{temp_min:.0f}°C — {temp_max:.0f}°C*\n"
            f"🌤️ Condición: *{descripcion}*\n"
            f"🌧️ Prob. lluvia: *{precip_pct}%*\n"
            f"💨 Viento máx.: *{viento:.0f} km/h*"
            f"{alerta_lluvia}\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"_¡Que tengas un excelente día!_ 💪"
        )

        bot.send_message(chat_id, mensaje, parse_mode="Markdown")
        logger.info(
            f"Notificación climática enviada. {descripcion}, {temp_max}°C, {precip_pct}% lluvia."
        )
        return True

    except Exception as e:
        logger.error(f"notificacion_clima: {e}")
        return False


# ─────────────────────────────────────────────────────────────────────────────
# PUNTO 4 — Rotación Anual de Logs
# ─────────────────────────────────────────────────────────────────────────────


def rotar_logs() -> Any:
    """
    Renombra gen_log.txt → gen_log_YYYY.txt y crea uno nuevo vacío.
    Llamado por cron-job.org el 1° de enero a las 00:01 AM.
    """
    try:

        path_actual = BASE_DIR / "gen_log.txt"
        anio_anterior = get_now_py().year - 1
        path_backup = BASE_DIR / f"gen_log_{anio_anterior}.txt"

        if path_actual.exists():
            os.rename(path_actual, path_backup)

        # Crear un log nuevo y limpio
        with open(path_actual, "w", encoding="utf-8") as f:
            f.write(
                f"[LOG INICIADO] {get_now_py().strftime('%Y-%m-%d %H:%M:%S')} — Rotación anual completada.\n"
            )

        logger.info(
            f"Log rotado: gen_log_{anio_anterior}.txt guardado. Nuevo gen_log.txt creado."
        )
        return True

    except Exception as e:
        logger.error(f"rotar_logs: {e}")
        return False


# ─────────────────────────────────────────────────────────────────────────────
# PUNTO 5 — Informe Estadístico Mensual
# ─────────────────────────────────────────────────────────────────────────────


def informe_estadistico_mensual(gamma_app: Any, chat_id: Any) -> Any:
    """
    Genera y envía automáticamente los reportes PDF (Horas y Finanzas)
    con fines puramente estadísticos. No cierra la hoja de asistencia.
    """
    try:
        from logic.pdf_service import PDFService

        bot = gamma_app.bot
        logger.info("[cron_mensual] Iniciando informe estadístico.")

        bot.send_message(
            chat_id, "📊 *[CRON]* Generando Informe Estadístico Mensual..."
        )

        # 1. Reporte de Asistencia (Horas)
        datos_horas, err_h = gamma_app.agente_excel.preparar_datos_reporte(
            descuento=0.0
        )
        if err_h:
            bot.send_message(chat_id, f"⚠️ Error en reporte de horas: {err_h}")
        else:
            ruta_pdf_h, msg_h = PDFService.generar_reporte_generico(datos_horas)
            if ruta_pdf_h:
                with open(ruta_pdf_h, "rb") as f:
                    bot.send_document(chat_id, f, caption=f"📊 {msg_h}")
                os.remove(ruta_pdf_h)
            else:
                bot.send_message(chat_id, f"⚠️ Fallo PDF horas: {msg_h}")

        # 2. Reporte Financiero (Libro Diario)
        datos_finanzas, err_f = gamma_app.agente_financiero.preparar_datos_reporte()
        if err_f:
            bot.send_message(chat_id, f"⚠️ Error en reporte financiero: {err_f}")
        else:
            ruta_pdf_f, msg_f = PDFService.generar_reporte_generico(datos_finanzas)
            if ruta_pdf_f:
                with open(ruta_pdf_f, "rb") as f:
                    bot.send_document(chat_id, f, caption=f"📊 {msg_f}")
                os.remove(ruta_pdf_f)
            else:
                bot.send_message(chat_id, f"⚠️ Fallo PDF finanzas: {msg_f}")

        logger.info("[cron_mensual] Informe mensual finalizado con éxito.")
        return True

    except Exception as e:
        logger.error(f"informe_estadistico_mensual: {e}")
        safe_err = sanitize_sensitive_text(str(e))
        try:
            gamma_app.bot.send_message(
                chat_id, f"❌ Error en cierre mensual: {safe_err}"
            )
        except Exception as notify_err:
            logger.warning(
                "informe_estadistico_mensual: no se pudo notificar error por Telegram: "
                f"{sanitize_sensitive_text(str(notify_err))}"
            )
        return False


# ─────────────────────────────────────────────────────────────────────────────
# PUNTO 6 — Asesor IA Proactivo (Fase 4)
# ─────────────────────────────────────────────────────────────────────────────


def alerta_asesor_financiero(gamma_app: Any, chat_id: Any) -> Any:
    """
    Extrae los datos financieros del Libro Diario, genera insights usando Gemini
    y los envía al usuario de forma proactiva.
    """
    try:
        from logic.ai_service import AIService

        bot = gamma_app.bot
        logger.info("[asesor_ia] Iniciando generación de insights proactivos.")

        datos, err = gamma_app.agente_financiero.preparar_datos_reporte()
        if err:
            logger.error(f"[asesor_ia] Error obteniendo datos: {err}")
            return False

        # Extraemos totales usando obtener_balance()
        totales = gamma_app.agente_financiero.obtener_balance() or {}

        # Armamos un resumen de las últimas 15 filas para darle contexto a la IA
        # f es [Fecha, Tipo, Detalle, Factura, Monto, Categoría]
        resumen_filas = ""
        ultimas_filas = datos.filas[-15:] if len(datos.filas) > 15 else datos.filas
        for f in ultimas_filas:
            if len(f) >= 6:
                resumen_filas += f"- {f[0]} | {f[1]} | {f[4]} | {f[5]} ({f[2]})\n"

        if not resumen_filas:
            resumen_filas = "No hay movimientos recientes."

        insights = AIService.generar_insights_financieros(totales, resumen_filas)

        mensaje = f"🧠 *GAMMA Asesor IA*\n" f"━━━━━━━━━━━━━━━━━━━━━\n" f"{insights}"

        bot.send_message(chat_id, mensaje, parse_mode="Markdown")
        logger.info("[asesor_ia] Insights enviados correctamente.")
        return True

    except Exception as e:
        logger.error(f"alerta_asesor_financiero: {e}")
        return False


def sincronizar_avisos_vencimientos() -> dict:
    """
    Sincroniza los vencimientos de deudas activas con Google Calendar.
    Genera un objeto de evento para el mes actual y lo pasa a guardar_aviso_calendar.
    Reglas de antelación temporal de avisos: 7, 5, 3 y 1 días antes.
    """
    from repositories.sheets_repository import SheetsRepository
    from logic.logic import AgenteAutonomoHoras, safe_int
    import os
    import calendar

    repo = SheetsRepository()
    obligaciones = repo.get_todas_obligaciones()
    hoy = get_now_py()

    agente = AgenteAutonomoHoras(spreadsheet_id=os.getenv("SPREADSHEET_ID") or "")

    count_ok = 0
    count_err = 0

    for d in obligaciones:
        if str(d.get("Estado", "")).lower() == "activo":
            dia = safe_int(d.get("Dia_Vencimiento", 0))
            if dia > 0:
                ultimo_dia = calendar.monthrange(hoy.year, hoy.month)[1]
                dia_evento = dia if dia <= ultimo_dia else ultimo_dia

                fecha_evento = hoy.replace(day=dia_evento)

                titulo = f"Vencimiento: {d.get('Nombre', 'Deuda')} (Gs. {safe_int(d.get('Cuota_Referencia_Gs', 0)):,})".replace(  # noqa: E501
                    ",", "."
                )
                fecha_str = fecha_evento.strftime("%d/%m/%Y")

                # Reglas de antelación en minutos: 7, 5, 3 y 1 días
                reminders = [
                    {"method": "popup", "minutes": 7 * 24 * 60},
                    {"method": "popup", "minutes": 5 * 24 * 60},
                    {"method": "popup", "minutes": 3 * 24 * 60},
                    {"method": "popup", "minutes": 1 * 24 * 60},
                ]

                datos_evento = {
                    "titulo": titulo,
                    "fecha": fecha_str,
                    "hora": "08:00",
                    "reminders": reminders,
                }

                res = agente.guardar_aviso_calendar(datos_evento)
                if "Error" in res or "❌" in res:
                    logger.error(f"Error sincronizando {titulo}: {res}")
                    count_err += 1
                else:
                    count_ok += 1

    logger.info(
        f"Sincronización de avisos completada: {count_ok} OK, {count_err} Errores."
    )
    return {"status": "ok", "synced": count_ok, "errors": count_err}
