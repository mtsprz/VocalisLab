"""Asistente personal del Consultorio de Voz (Telegram).

Fase 2:
- Chat privado por Telegram: solo responde al chat vinculado del
  profesional. Entiende texto y notas de voz (Whisper de Groq; respaldo
  Gemini) y consulta la app con herramientas de lectura (agenda, pacientes,
  ficha resumida, práctica en casa, autoevaluaciones, pendientes).
- Acciones con confirmación: agendar, reprogramar, cancelar o marcar
  turnos, anotar en un turno, generar el enlace de autoevaluación y abrir
  una sala virtual. El modelo solo PROPONE; la acción se ejecuta cuando
  Matías toca «Confirmar» (o responde «sí»).
- Comandos rápidos sin modelo: /hoy, /manana, /semana, /pendientes,
  /repaso, /ayuda.
- Avisos proactivos: agenda de Fonoar importada y repaso del día de
  atención (07:30, lo dispara GitHub Actions).

Fase 3 (secretario confiable):
- La charla, la acción pendiente y el archivo recién mandado se guardan en
  asistente_config: sobreviven a los reinicios de Render.
- Varias acciones en un mensaje («pasala al jueves y anotale…»): se
  preparan todas y se confirman con un solo botón; si una falla, frena y
  avisa qué no hizo.
- Modelo: Claude (ANTHROPIC_API_KEY; ASISTENTE_MODELO, por defecto
  claude-opus-5-5) si está configurado; si no o si falla, Groq y Gemini.

Activación (desde la app, sin tocar variables salvo TELEGRAM_BOT_TOKEN):
POST /api/asistente/activar conecta el webhook de Telegram con este
servidor y devuelve un enlace t.me/<bot>?start=<código>; al tocarlo, el
chat queda vinculado (tabla asistente_config).

Privacidad: a Telegram y al modelo de lenguaje no se envían DNI, teléfono
ni email (los enlaces de WhatsApp van sin número). El audio de las notas de
voz se transcribe y no se guarda. Los mensajes automáticos usan el nombre del paciente y datos
clínicos resumidos.
"""
import hashlib
import hmac
import json
import os
import re
import secrets
import time
import traceback
import unicodedata
import uuid
from collections import deque
from datetime import date, datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request

router = APIRouter()

from fechas import ZONA, a_ar, dia_ar, largo, resolver_fecha, resolver_hora, iso_ar, txt as _txt_fecha
NOMBRE = "Asistente del Consultorio de Voz"
MAX_PASOS = 10
MAX_ACCIONES = 4    # acciones que se pueden pedir juntas en un mensaje
MAX_HIST = 16       # mensajes de memoria por chat
MAX_AUDIO_BYTES = 20 * 1024 * 1024  # límite de descarga de la Bot API
_PENDIENTES: dict = {}         # chat_id → acción propuesta esperando confirmación
_HISTORIAL: dict = {}          # chat_id → deque de mensajes (memoria corta)
_ADJUNTOS: dict = {}           # chat_id → {file_id, clase, mime, nombre, vence}
_UPDATES_VISTOS: deque = deque(maxlen=200)
_CACHE_CONFIG: dict = {}

PENDIENTES = ("programado", "confirmado", "tentativo")  # todavía no se sabe si vino
TIPO_TURNO = {"terapia": "tratamiento", "evaluacion": "evaluación", "control": "control",
              "primera_vez": "primera vez", "seguimiento": "seguimiento"}
NOMBRE_CENTRO = {"fonoar_la_plata": "Fonoar La Plata", "due_brandsen": "DUE Brandsen",
                 "virtual": "Virtual particular", "otro": "Otro lugar"}


# ─── Configuración persistente (tabla asistente_config) ────────────────

def _sb():
    from api_clinica import supabase
    return supabase


def config_leer(clave: str, defecto=None):
    if clave in _CACHE_CONFIG:
        return _CACHE_CONFIG[clave]
    try:
        filas = _sb().table("asistente_config").select("valor").eq("clave", clave).execute().data or []
        valor = filas[0]["valor"] if filas else defecto
    except Exception:
        valor = defecto
    if valor is not None:
        _CACHE_CONFIG[clave] = valor
    return valor


def config_guardar(clave: str, valor) -> bool:
    _CACHE_CONFIG[clave] = valor
    try:
        _sb().table("asistente_config").upsert({"clave": clave, "valor": valor},
                                               on_conflict="clave").execute()
        return True
    except Exception as e:
        print(f"[asistente] no se pudo guardar {clave}: {str(e)[:120]}")
        return False


def chat_vinculado() -> str:
    return str(config_leer("chat_id") or os.environ.get("TELEGRAM_NOTIFY_CHAT_ID", "") or "").strip()


# ─── Estado de cada chat (memoria, acción pendiente, archivo en mano) ───
# Se guarda en asistente_config además de en memoria: Render reinicia o duerme
# el servidor y antes se perdía la charla, la confirmación pendiente
# («Esa acción ya no está pendiente») y el archivo recién mandado.

def _clave_chat(chat_id: str, que: str) -> str:
    return f"chat:{chat_id}:{que}"


def _hist(chat_id: str) -> deque:
    if chat_id not in _HISTORIAL:
        guardado = config_leer(_clave_chat(chat_id, "hist")) or []
        _HISTORIAL[chat_id] = deque([m for m in guardado if isinstance(m, dict) and m.get("role")],
                                    maxlen=MAX_HIST)
    return _HISTORIAL[chat_id]


def _hist_agregar(chat_id: str, *mensajes: dict) -> None:
    h = _hist(chat_id)
    for m in mensajes:
        h.append({"role": m["role"], "content": str(m["content"])[:3000]})
    config_guardar(_clave_chat(chat_id, "hist"), list(h))


def _pend(chat_id: str):
    if chat_id not in _PENDIENTES:
        guardado = config_leer(_clave_chat(chat_id, "pend")) or {}
        if guardado:
            _PENDIENTES[chat_id] = guardado
    return _PENDIENTES.get(chat_id)


def _pend_poner(chat_id: str, valor) -> None:
    if valor:
        _PENDIENTES[chat_id] = valor
    else:
        _PENDIENTES.pop(chat_id, None)
    config_guardar(_clave_chat(chat_id, "pend"), valor or {})


def _adj(chat_id: str):
    if chat_id not in _ADJUNTOS:
        guardado = config_leer(_clave_chat(chat_id, "adj")) or {}
        if guardado:
            _ADJUNTOS[chat_id] = guardado
    a = _ADJUNTOS.get(chat_id)
    return a if a and a.get("vence", 0) > time.time() else None


def _adj_poner(chat_id: str, valor) -> None:
    if valor:
        _ADJUNTOS[chat_id] = valor
    else:
        _ADJUNTOS.pop(chat_id, None)
    config_guardar(_clave_chat(chat_id, "adj"), valor or {})


# ─── Telegram ──────────────────────────────────────────────────────────

def _token_bot() -> str:
    return os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()


def secreto_webhook() -> str:
    from sesion_web import _secreto
    return hmac.new(_secreto(), b"asistente-telegram", hashlib.sha256).hexdigest()[:48]


def _tg(metodo: str, datos: dict, timeout: float = 20) -> dict:
    token = _token_bot()
    if not token:
        return {"ok": False, "description": "Falta TELEGRAM_BOT_TOKEN"}
    try:
        r = httpx.post(f"https://api.telegram.org/bot{token}/{metodo}", json=datos, timeout=timeout)
        return r.json()
    except Exception as e:
        return {"ok": False, "description": str(e)[:200]}


def enviar(texto: str, chat_id: str = "") -> dict:
    """Manda un mensaje (en partes de 3800 caracteres si es largo)."""
    chat_id = chat_id or chat_vinculado()
    if not chat_id:
        return {"ok": False, "description": "Asistente sin chat vinculado"}
    res = {"ok": False}
    for i in range(0, max(len(texto), 1), 3800):
        res = _tg("sendMessage", {"chat_id": chat_id, "text": texto[i:i + 3800],
                                  "disable_web_page_preview": True})
    return res


def avisar(texto: str) -> None:
    """Aviso proactivo: nunca rompe el flujo que lo llama."""
    try:
        if chat_vinculado() and _token_bot():
            enviar(texto)
    except Exception:
        traceback.print_exc()


# ─── Herramientas (solo lectura) ───────────────────────────────────────

def _norm(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", (t or "").lower())
                   if unicodedata.category(c) != "Mn")


def _ahora() -> datetime:
    return datetime.now(ZONA)


def _consulta_tolerante(armar, campos_completos: str, campos_basicos: str):
    """Consulta con centro/obra social; si la base aún no tiene esas
    columnas (migración de centros sin correr), repite sin ellas."""
    try:
        return armar(campos_completos).execute().data or []
    except Exception as e:
        if "centro" in str(e) or "obra_social" in str(e):
            return armar(campos_basicos).execute().data or []
        raise


def h_agenda(desde: str = "", hasta: str = "") -> dict:
    """Turnos entre dos fechas (inclusive). Acepta AAAA-MM-DD o como lo dice
    Matías ('jueves', 'mañana', '26/11'): la fecha la calcula el código."""
    hoy = _ahora().date()
    d = resolver_fecha(desde, hoy).isoformat() if desde else hoy.isoformat()
    h = resolver_fecha(hasta, hoy).isoformat() if hasta else d
    base = "id, fecha_hora, duracion_min, tipo, estado, modalidad, motivo, notas, paciente_id, "
    filas = _consulta_tolerante(
        lambda campos: (_sb().table("turnos").select(campos)
                        .gte("fecha_hora", f"{d}T00:00:00-03:00").lte("fecha_hora", f"{h}T23:59:59-03:00")
                        .order("fecha_hora")),
        base + "pacientes(nombre_completo, centro, obra_social, tipo_atencion)", base + "pacientes(nombre_completo)")
    from tratamiento import es_canto, etiqueta, sesiones_por_turno
    try:
        sesiones = sesiones_por_turno([t.get("paciente_id") for t in filas if not es_canto(t)], _sb())
    except Exception:
        sesiones = {}
    turnos = []
    for t in filas:
        p = t.get("pacientes") or {}
        cuando = _txt_fecha(t.get("fecha_hora"))
        canto = es_canto(t)
        ses = sesiones.get(t.get("id")) if not canto else None
        turnos.append({"turno_id": t.get("id"), "cuando": cuando, "paciente": p.get("nombre_completo"),
                       "fecha_hora_iso": t.get("fecha_hora"),
                       "atencion": "clase de canto (alumno, no es paciente)" if canto else "paciente clínico (voz)",
                       "sesion": etiqueta(ses, (ses or {}).get("plan") or 8) if ses else "",
                       "paciente_id": t.get("paciente_id"),
                       "centro": NOMBRE_CENTRO.get(p.get("centro") or "", p.get("centro") or ""),
                       "obra_social": p.get("obra_social") or "",
                       "tipo": TIPO_TURNO.get(t.get("tipo"), t.get("tipo")), "estado": t.get("estado"),
                       "motivo": t.get("motivo"), "modalidad": t.get("modalidad"),
                       "duracion_min": t.get("duracion_min"),
                       "notas": (t.get("notas") or "")[:200]})
    activos = [t for t in turnos if t.get("estado") != "cancelado"]
    out = {"desde": largo(d), "hasta": largo(h), "cantidad": len(turnos),
           "pacientes_clinicos": sum(1 for t in activos if t.get("atencion", "paciente").startswith("paciente")),
           "clases_de_canto": sum(1 for t in activos if t.get("atencion", "paciente").startswith("clase")),
           "turnos": turnos}
    dudosos = _sin_identificar(d, h, activos)
    if dudosos:
        out["sin_identificar"] = dudosos
    falta = "" if dudosos else fonoar_sin_cargar(d, h, turnos)
    if falta:
        out["aviso"] = falta
    return out


def _sin_identificar(desde: str, hasta: str, activos: list) -> list:
    """Filas de Fonoar sin nombre o apellido («Javier») que siguen sin aclararse."""
    out = []
    for x in config_leer("fonoar_sin_identificar") or []:
        if not desde <= str(x.get("fecha")) <= hasta:
            continue
        dia, canto = str(x["fecha"]), x.get("motivo") == "Clase de canto"
        if any(dia_ar(t.get("fecha_hora_iso")) == dia
               and f"{a_ar(t['fecha_hora_iso']):%H:%M}" == x.get("hora") for t in activos):
            continue  # ya hay un turno a esa hora: se aclaró
        out.append({"fecha": dia, "hora": x.get("hora"), "dice": x.get("original") or x.get("paciente"),
                    "duracion_min": x.get("duracion_min") or 30,
                    "tipo": "clase de canto (alumno, no es paciente)" if canto else x.get("tipo"),
                    "posibles": x.get("posibles") or []})
    return out


def fonoar_sin_cargar(desde: str, hasta: str, turnos: list) -> str:
    """Los miércoles atiende en Fonoar y la agenda llega por mail el martes
    ~22 h. Si se consulta un miércoles cuya agenda todavía no entró, se avisa
    (para no decir «no hay pacientes» cuando todavía no se sabe)."""
    try:
        d0, d1 = datetime.fromisoformat(desde).date(), datetime.fromisoformat(hasta).date()
    except Exception:
        return ""
    hoy = _ahora().date()
    faltan = []
    dia = d0
    while dia <= d1 and len(faltan) < 3:
        if dia.weekday() == 2 and dia >= hoy and not any(
                "agenda de Fonoar" in (t.get("notas") or "") and t.get("cuando", "").find(dia.strftime("%d/%m")) >= 0
                for t in turnos):
            faltan.append(dia)
        dia += timedelta(days=1)
    if not faltan:
        return ""
    fechas_txt = ", ".join(largo(f.isoformat()) for f in faltan)
    return (f"La agenda de pacientes de Fonoar del {fechas_txt} todavía no llegó (Fonoar la manda por mail "
            "la noche anterior, cerca de las 22 h, y entra sola). Los pacientes de Fonoar de ese día todavía "
            "no están cargados: no digas que no hay pacientes, decí que la agenda aún no llegó.")


def h_buscar_paciente(texto: str) -> dict:
    """Pacientes cuyo nombre contiene las palabras buscadas; si no hay, los de
    nombre parecido (dictados y variantes: «Ferreira» / «Ferreyra»)."""
    from difflib import SequenceMatcher
    palabras = [w for w in re.split(r"\s+", _norm(texto)) if len(w) > 1]
    filas = _consulta_tolerante(
        lambda campos: _sb().table("pacientes").select(campos).limit(5000),
        "id, nombre_completo, nombre, centro, obra_social, ocupacion, activo",
        "id, nombre_completo, nombre, ocupacion, activo")
    hallados, parecidos, archivados = [], [], []
    for p in filas:
        nombre = _norm(p.get("nombre_completo") or p.get("nombre") or "")
        exacto = bool(palabras) and all(w in nombre for w in palabras)
        if p.get("activo") is False:
            if exacto:
                archivados.append({"paciente_id": p["id"], "nombre": p.get("nombre_completo") or p.get("nombre")})
            continue
        if exacto or (palabras and all(any(SequenceMatcher(None, w, n).ratio() >= 0.8 for n in nombre.split())
                                       for w in palabras)):
            (hallados if exacto else parecidos).append({"paciente_id": p["id"], "nombre": p.get("nombre_completo") or p.get("nombre"),
                             "centro": NOMBRE_CENTRO.get(p.get("centro") or "", p.get("centro") or ""),
                             "obra_social": p.get("obra_social") or "", "ocupacion": p.get("ocupacion") or ""})
    if not hallados and parecidos:
        return {"cantidad": len(parecidos), "pacientes": parecidos[:10],
                "nota": "No hay coincidencia exacta: son nombres parecidos."}
    return {"cantidad": len(hallados), "pacientes": hallados[:10],
            **({"archivados": archivados[:10]} if archivados else {})}


def _uno(tabla: str, pid: str, orden: str, campos: str = "*"):
    try:
        filas = (_sb().table(tabla).select(campos).eq("paciente_id", pid)
                 .order(orden, desc=True).limit(1).execute().data or [])
        return filas[0] if filas else None
    except Exception:
        return None


def h_resumen_paciente(paciente_id: str) -> dict:
    """Ficha resumida: datos, anamnesis, evaluación, acústica, F0, turnos y archivos."""
    sb = _sb()
    filas = sb.table("pacientes").select("*").eq("id", paciente_id).execute().data or []
    if not filas:
        return {"error": "Paciente inexistente"}
    p = filas[0]
    out = {
        "paciente": {"nombre": p.get("nombre_completo") or p.get("nombre"),
                     "sexo": p.get("sexo") or p.get("genero"), "fecha_nacimiento": p.get("fecha_nacimiento"),
                     "ocupacion": p.get("ocupacion"), "demanda_vocal_horas": p.get("demanda_vocal_horas"),
                     "centro": NOMBRE_CENTRO.get(p.get("centro") or "", p.get("centro") or ""),
                     "obra_social": p.get("obra_social"), "derivador": p.get("derivador"),
                     "notas_iniciales": (p.get("notas_iniciales") or "")[:300],
                     "tipo": "alumno de canto (no es paciente clínico)" if p.get("tipo_atencion") == "canto"
                     else "paciente clínico (voz)"},
    }
    if p.get("tipo_atencion") == "canto":
        out["canto"] = p.get("datos_canto") or {}
    else:
        try:
            from tratamiento import tratamiento_paciente
            tr = tratamiento_paciente(paciente_id, sb)
            out["tratamiento"] = dict(tr["actual"], sesiones_previas_a_la_app=tr.get("previas"))
        except Exception:
            out["tratamiento"] = None
        try:
            from estado_paciente import DATOS, resumen_paciente
            est = resumen_paciente(paciente_id, sb)
            out["estado"] = {"estado": est["nombre_estado"], "motivo": est["motivo"], "desde": est["desde"]}
            out["datos_que_faltan"] = [DATOS[c] for c in est["faltan"]]
        except Exception:
            traceback.print_exc()
    a = _uno("anamnesis", paciente_id, "fecha")
    out["anamnesis"] = {"fecha": a.get("fecha"), "motivo": a.get("motivo_consulta"),
                        "diagnostico_orl": a.get("diagnostico_orl"),
                        "resumen": (a.get("resumen_clinico") or "")[:600]} if a else None
    e = _uno("evaluaciones_clinicas", paciente_id, "fecha")
    out["ultima_evaluacion"] = {k: e.get(k) for k in (
        "fecha", "grbas", "rasati", "vhi10_score", "tme_o", "tme_s", "indice_so",
        "riesgo_vocal_score", "autopercepcion_vocal")} if e else None
    ac = _uno("analisis_acusticos", paciente_id, "fecha")
    out["ultimo_analisis_acustico"] = {k: ac.get(k) for k in (
        "fecha", "f0_mean_hz", "f0_mean", "jitter_local_pct", "shimmer_local_pct", "hnr_db",
        "cpps_db", "avqi") if k in ac} if ac else None
    # Evolución de F0 conversacional (Companion, PitchMeter, audios importados).
    try:
        ses = (sb.table("companion_sessions").select("id, recorded_at").eq("patient_id", paciente_id)
               .order("recorded_at", desc=True).limit(12).execute().data or [])
        ids = [s["id"] for s in ses]
        f0 = {}
        if ids:
            for r in (sb.table("session_acoustics").select("session_id, task_type, f0_median_hz")
                      .in_("session_id", ids).execute().data or []):
                if r.get("task_type") == "conversacion_espontanea" and r.get("f0_median_hz"):
                    f0[r["session_id"]] = r["f0_median_hz"]
        out["f0_conversacional"] = [{"fecha": dia_ar(s.get("recorded_at")), "mediana_hz": f0[s["id"]]}
                                    for s in reversed(ses) if s["id"] in f0]
    except Exception:
        out["f0_conversacional"] = []
    try:
        ts = (sb.table("turnos").select("fecha_hora, tipo, estado").eq("paciente_id", paciente_id)
              .order("fecha_hora", desc=True).limit(20).execute().data or [])
        ahora = _ahora()
        activos = [t for t in ts if t.get("estado") != "cancelado" and a_ar(t["fecha_hora"])]
        out["turnos"] = {"pasados": len([t for t in activos if a_ar(t["fecha_hora"]) < ahora]),
                         "proximos": [_txt_fecha(t["fecha_hora"]) for t in reversed(activos)
                                      if a_ar(t["fecha_hora"]) >= ahora][:3]}
    except Exception:
        out["turnos"] = None
    try:
        arch = (sb.table("archivos_paciente").select("tipo, titulo, fecha").eq("paciente_id", paciente_id)
                .order("fecha", desc=True).limit(10).execute().data or [])
        out["archivos"] = arch
    except Exception:
        out["archivos"] = None
    try:
        sala = (sb.table("sala_sesiones").select("creada_at, modo, objetivo, resultados, notas")
                .eq("paciente_id", paciente_id).order("creada_at", desc=True).limit(5).execute().data or [])
        out["sala_virtual"] = [{"fecha": _fecha_txt(x["creada_at"]), "modo": x.get("modo"),
                                "objetivo": (x.get("objetivo") or {}).get("nota"),
                                "mediana_hz": (x.get("resultados") or {}).get("mediana_hz"),
                                "en_objetivo_pct": (x.get("resultados") or {}).get("en_objetivo_pct"),
                                "tmf_s": (x.get("resultados") or {}).get("tmf_s") if x.get("modo") == "tmf" else None,
                                "notas": (x.get("notas") or "")[:200]} for x in sala]
    except Exception:
        out["sala_virtual"] = None
    c = _uno("cuadernillos_paciente", paciente_id, "fecha_creacion", "fecha_creacion, titulo")
    out["ultimo_cuadernillo"] = c
    return out


def _frontend() -> str:
    return os.environ.get("FRONTEND_URL", "https://vocalis-lab.vercel.app").strip().rstrip("/")


def _fecha_txt(valor) -> str:
    return _txt_fecha(valor)


def _nombre_paciente(pid: str) -> str:
    try:
        filas = _sb().table("pacientes").select("nombre_completo, nombre").eq("id", pid).execute().data or []
        return (filas[0].get("nombre_completo") or filas[0].get("nombre") or "") if filas else ""
    except Exception:
        return ""


def h_practica_paciente(paciente_id: str) -> dict:
    """Rutina de práctica en casa vigente, enlace y adherencia de 14 días."""
    from practica_guiada import adherencia
    sb = _sb()
    try:
        rutinas = (sb.table("practicas").select("*").eq("paciente_id", paciente_id)
                   .order("creada_at", desc=True).limit(3).execute().data or [])
        sesiones = (sb.table("practica_sesiones").select("id, creada_at, modo, ambiente, comentario, resultados")
                    .eq("paciente_id", paciente_id).order("creada_at", desc=True).limit(200).execute().data or [])
    except Exception as e:
        return {"error": f"La práctica guiada no está disponible ({str(e)[:100]})"}
    if not rutinas:
        return {"tiene_rutina": False}
    r = rutinas[0]
    veces = int(r.get("veces_por_dia") or 2)
    ad = adherencia(sesiones, veces, 14)
    ultima = sesiones[0].get("creada_at") if sesiones else None
    return {"tiene_rutina": True, "activa": bool(r.get("activa")), "creada": _fecha_txt(r.get("creada_at")),
            "vence": _fecha_txt(r.get("vence_at")), "veces_por_dia": veces,
            "ejercicios": [(f"{e['ref_cuadernillo']}: " if e.get("ref_cuadernillo") else "") + str(e.get("nombre"))
                           for e in (r.get("ejercicios") or []) if isinstance(e, dict)],
            "enlace": f"{_frontend()}/?practica={r.get('token', '')}",
            "adherencia_14_dias": {"hoy": ad["hoy"], "dias_cumplidos": ad["dias_cumplidos"],
                                   "dias_con_practica": ad["dias_con_practica"]},
            "ultima_practica": _fecha_txt(ultima) if ultima else None,
            "comentarios_recientes": [s["comentario"][:200] for s in sesiones[:10] if s.get("comentario")][:3],
            # Índice s/z medido en casa (mejor /s/ ÷ mejor /z/), más reciente primero.
            "indice_sz": [{"fecha": _fecha_txt(s.get("creada_at")), "indice": r.get("indice_sz"),
                           "s_s": r.get("s_max_s"), "z_s": r.get("z_max_s")}
                          for s in sesiones for r in (s.get("resultados") or [])
                          if (r or {}).get("medida") == "sz"][:6]}


def h_autoevaluaciones(paciente_id: str = "") -> dict:
    """Autoevaluaciones (VHI-10, riesgo, autopercepción): pendientes y respondidas."""
    q = _sb().table("autoevaluaciones").select(
        "id, paciente_id, estado, instrumentos, creada_at, vence_at, completada_at, vhi10_score, "
        "riesgo_vocal_score, autopercepcion, comentario, pacientes(nombre_completo)")
    if paciente_id:
        q = q.eq("paciente_id", paciente_id)
    try:
        filas = q.order("creada_at", desc=True).limit(20).execute().data or []
    except Exception as e:
        return {"error": f"Autoevaluaciones no disponibles ({str(e)[:100]})"}
    out = []
    for f in filas:
        out.append({"paciente": (f.get("pacientes") or {}).get("nombre_completo"), "estado": f.get("estado"),
                    "enviada": _fecha_txt(f.get("creada_at")),
                    "respondida": _fecha_txt(f.get("completada_at")) if f.get("completada_at") else None,
                    "vhi10": f.get("vhi10_score"), "riesgo_vocal": f.get("riesgo_vocal_score"),
                    "autopercepcion": f.get("autopercepcion"), "comentario": (f.get("comentario") or "")[:200]})
    return {"cantidad": len(out), "autoevaluaciones": out}


def h_pendientes(dias: int = 7) -> dict:
    """Qué falta completar para los pacientes con turno en los próximos días."""
    hoy = _ahora().date()
    agenda = h_agenda(hoy.isoformat(), (hoy + timedelta(days=max(1, min(int(dias or 7), 21)))).isoformat())
    sb = _sb()
    vistos, faltas = set(), []
    for t in agenda["turnos"]:
        pid = t.get("paciente_id")
        if not pid or pid in vistos or not t.get("atencion", "paciente").startswith("paciente"):
            continue
        vistos.add(pid)
        falta = []
        if not _uno("anamnesis", pid, "fecha", "id"):
            falta.append("anamnesis")
        if not _uno("evaluaciones_clinicas", pid, "fecha", "id"):
            falta.append("evaluación clínica")
        if not _uno("analisis_acusticos", pid, "fecha", "id"):
            falta.append("análisis acústico")
        try:
            pend = (sb.table("autoevaluaciones").select("id").eq("paciente_id", pid)
                    .eq("estado", "pendiente").limit(1).execute().data or [])
            if pend:
                falta.append("autoevaluación enviada sin responder")
        except Exception:
            pass
        if falta:
            faltas.append({"paciente": t.get("paciente"), "paciente_id": pid, "proximo_turno": t.get("cuando"),
                           "falta": falta})
    return {"dias": dias, "pacientes_con_turno": len(vistos), "con_pendientes": faltas}


# ─── Datos para cargar: todos los pacientes en tratamiento ───────────
# Pedido de Matías (22/12/2026): que el bot avise, de cualquier paciente, qué datos
# relevantes de la historia clínica faltan cargar (anamnesis, escalas del protocolo).
# Paciente «en tratamiento» = con turno clínico (no cancelado) en los últimos 60 días
# o en los próximos 14, y sin marcar como inactivo. Se arma en el código, sin modelo.

def _vacio(v) -> bool:
    return v is None or (isinstance(v, str) and not v.strip()) or (isinstance(v, (dict, list)) and not v)


def datos_pendientes(dias_atras: int = 60, dias_adelante: int = 14) -> list:
    hoy = _ahora().date()
    ag = h_agenda((hoy - timedelta(days=dias_atras)).isoformat(), (hoy + timedelta(days=dias_adelante)).isoformat())
    pacientes = {}
    for t in ag.get("turnos", []):
        pid = t.get("paciente_id")
        if not pid or t.get("estado") == "cancelado" or not t.get("atencion", "paciente").startswith("paciente"):
            continue
        pacientes.setdefault(pid, t.get("paciente") or "?")
    sb = _sb()
    salida = []
    _CACHE_CONFIG.pop("pendientes_pospuestos", None)
    pospuestos = config_leer("pendientes_pospuestos") or {}
    for pid, nombre in pacientes.items():
        if pospuestos.get(pid, "") > hoy.isoformat():
            continue
        try:
            p = sb.table("pacientes").select("activo").eq("id", pid).execute().data or []
            if p and p[0].get("activo") is False:
                continue
        except Exception:
            pass
        falta = []
        an = _uno("anamnesis", pid, "fecha", "id, motivo_consulta")
        if not an:
            falta.append("anamnesis")
        elif _vacio(an.get("motivo_consulta")):
            falta.append("motivo de consulta en la anamnesis")
        # Un dato cuenta si está en cualquiera de las evaluaciones (se cargan por partes).
        try:
            evs = (sb.table("evaluaciones_clinicas").select("grbas, rasati, vhi10_score, riesgo_vocal_score")
                   .eq("paciente_id", pid).order("fecha", desc=True).limit(30).execute().data or [])
        except Exception:
            evs = []
        ev = {k: next((e[k] for e in evs if not _vacio(e.get(k))), None)
              for k in ("grbas", "rasati", "vhi10_score", "riesgo_vocal_score")}
        if _vacio(ev.get("grbas")):
            falta.append("GRBAS")
        if _vacio(ev.get("rasati")):
            falta.append("RASATI")
        vhi = not _vacio(ev.get("vhi10_score"))
        if not vhi:
            try:
                vhi = bool(sb.table("autoevaluaciones").select("id").eq("paciente_id", pid)
                           .not_.is_("vhi10_score", "null").limit(1).execute().data)
            except Exception:
                vhi = False
        if not vhi:
            falta.append("VHI-10")
        # Ficha de evaluación de riesgo vocal (anexo 1 del cuadernillo de Fonoar): cuenta su puntaje
        # total, cargado en la evaluación o respondido por el paciente en la autoevaluación.
        riesgo = not _vacio(ev.get("riesgo_vocal_score"))
        if not riesgo:
            try:
                riesgo = bool(sb.table("autoevaluaciones").select("id").eq("paciente_id", pid)
                              .not_.is_("riesgo_vocal_score", "null").limit(1).execute().data)
            except Exception:
                riesgo = False
        if not riesgo:
            falta.append("ficha de riesgo vocal")
        if falta:
            salida.append({"paciente": nombre, "paciente_id": pid, "falta": falta})
    salida.sort(key=lambda x: (-len(x["falta"]), x["paciente"]))
    return salida


def texto_datos_pendientes(lista: list, tope: int = 15) -> str:
    if not lista:
        return ""
    lineas = [f"📝 Datos para cargar en Vocalis ({len(lista)} paciente{'s' if len(lista) != 1 else ''} en tratamiento):"]
    lineas += [f"• {x['paciente']}: {', '.join(x['falta'])}" for x in lista[:tope]]
    if len(lista) > tope:
        lineas.append(f"… y {len(lista) - tope} más.")
    lineas.append("Si ya los tenés anotados a mano, cargalos en la ficha y dejan de aparecer.")
    return "\n".join(lineas)


DIAS_POSPONER = 3


def botones_pendientes(lista: list, tope: int = 15) -> list:
    """Por paciente: cargar ahora (le paso los datos al asistente) o posponer."""
    return [[{"text": f"📝 Cargar · {x['paciente'][:28]}", "callback_data": f"dp:c:{x['paciente_id']}"},
             {"text": f"⏰ En {DIAS_POSPONER} días", "callback_data": f"dp:p:{x['paciente_id']}"}]
            for x in lista[:tope]]


def posponer_pendiente(pid: str) -> str:
    hasta = (_ahora().date() + timedelta(days=DIAS_POSPONER)).isoformat()
    _CACHE_CONFIG.pop("pendientes_pospuestos", None)
    pos = {k: v for k, v in (config_leer("pendientes_pospuestos") or {}).items() if v > _ahora().date().isoformat()}
    pos[pid] = hasta
    config_guardar("pendientes_pospuestos", pos)
    return f"Listo, te lo vuelvo a mostrar el {largo(date.fromisoformat(hasta))}."


def empezar_carga(chat_id: str, pid: str) -> str:
    nombre = _nombre_paciente(pid) or "el paciente"
    faltan = next((x["falta"] for x in datos_pendientes() if x["paciente_id"] == pid), [])
    config_guardar(_clave_chat(chat_id, "carga"), {"paciente_id": pid, "paciente": nombre,
                                                   "vence": time.time() + 3600})
    if not faltan:
        return f"De {nombre} no falta nada de lo que reviso. Si querés cargar otra cosa, decímela."
    return (f"Dale. Pasame lo que tengas de {nombre} (escrito o en audio). Falta: {', '.join(faltan)}.\n"
            "Por ejemplo: «GRBAS G2 R1 B1 A0 S1, RASATI R1 A0 S1 A0 T1 I0, VHI-10 18, motivo de consulta "
            "disfonía de 3 meses, riesgo vocal total 84». Antes de guardar te muestro qué va en cada campo para que confirmes.")


def carga_actual(chat_id: str):
    c = config_leer(_clave_chat(chat_id, "carga")) or {}
    return c if c.get("vence", 0) > time.time() else None


def aviso_diario_pendientes() -> bool:
    """Una vez por día, de 7 a 21 h: la lista de datos para cargar (si hay)."""
    ahora = _ahora()
    if not (7 <= ahora.hour < 21) or not chat_vinculado():
        return False
    hoy = ahora.date().isoformat()
    _CACHE_CONFIG.pop("ultimo_aviso_pendientes", None)
    if config_leer("ultimo_aviso_pendientes") == hoy:
        return False
    config_guardar("ultimo_aviso_pendientes", hoy)
    lista = datos_pendientes()
    texto = texto_datos_pendientes(lista)
    if texto:
        _responder(chat_vinculado(), {"texto": texto, "botones": botones_pendientes(lista)})
    return bool(texto)


# ─── Recordatorios sueltos («recordame el 2/1 a las 10 …») ───────────

def recordatorios_vencidos() -> list:
    """Recordatorios cuya hora ya llegó y no se mandaron; los marca como mandados."""
    _CACHE_CONFIG.pop("recordatorios", None)
    lista = config_leer("recordatorios") or []
    ahora = _ahora()
    vencidos = [r for r in lista if not r.get("enviado") and a_ar(r["cuando"]) <= ahora]
    if vencidos:
        for r in vencidos:
            r["enviado"] = True
        corte = (ahora - timedelta(days=30)).isoformat()
        config_guardar("recordatorios", [r for r in lista if not r.get("enviado") or r["cuando"] >= corte])
    return vencidos


def enviar_recordatorios() -> int:
    if not chat_vinculado():
        return 0
    vencidos = recordatorios_vencidos()
    for r in vencidos:
        enviar(f"⏰ Recordatorio ({_cuando_largo(r['cuando'])}): {r['texto']}")
    return len(vencidos)


def h_recordatorios() -> dict:
    lista = [r for r in (config_leer("recordatorios") or []) if not r.get("enviado")]
    return {"pendientes": [{"cuando": _cuando_largo(r["cuando"]), "texto": r["texto"]}
                           for r in sorted(lista, key=lambda r: r["cuando"])]}


def p_recordatorio(fecha: str, hora: str, texto: str) -> dict:
    fh = _fecha_hora(fecha, hora)
    if a_ar(fh) < _ahora():
        raise ValueError(f"El {_cuando_largo(fh)} ya pasó. ¿Qué fecha es?")
    texto = " ".join(str(texto or "").split())[:300]
    if not texto:
        raise ValueError("¿Qué te recuerdo?")
    return {"resumen": f"Recordarte el {_cuando_largo(fh)}: {texto}"}


def e_recordatorio(fecha: str, hora: str, texto: str) -> dict:
    fh = _fecha_hora(fecha, hora)
    texto = " ".join(str(texto or "").split())[:300]
    _CACHE_CONFIG.pop("recordatorios", None)
    lista = config_leer("recordatorios") or []
    lista.append({"id": uuid.uuid4().hex[:8], "cuando": fh, "texto": texto, "enviado": False})
    config_guardar("recordatorios", lista)
    return {"texto": f"✅ Te lo recuerdo por acá el {_cuando_largo(fh)}."}


HERRAMIENTAS = {
    "agenda": (h_agenda, "Turnos entre fechas, inclusive (incluye turno_id). args: {desde, hasta}: pasalas "
                         "COMO LAS DIJO MATÍAS ('hoy', 'jueves', 'próximo lunes', '26/11'); el código calcula el día."),
    "buscar_paciente": (h_buscar_paciente, "Busca pacientes por nombre. args: {texto}"),
    "resumen_paciente": (h_resumen_paciente,
                         "Ficha resumida de un paciente (usar el paciente_id de buscar_paciente o agenda). "
                         "args: {paciente_id}"),
    "practica_paciente": (h_practica_paciente,
                          "Rutina de práctica en casa: ejercicios, enlace, adherencia 14 días. args: {paciente_id}"),
    "autoevaluaciones": (h_autoevaluaciones,
                         "Autoevaluaciones enviadas/respondidas (VHI-10, riesgo, autopercepción). "
                         "args: {paciente_id?} (vacío = las últimas de todos)"),
    "pendientes": (h_pendientes, "Qué falta completar (anamnesis, evaluación, acústica, autoevaluación) de los "
                                 "pacientes con turno en los próximos días. args: {dias?: 7}"),
}


# ─── Acciones (cambian datos: siempre con confirmación) ────────────────
#
# Cada acción tiene `preparar(**args) -> {"resumen": str} | {"error": str}`
# (valida sin tocar nada) y `ejecutar(**args) -> {"texto": str, "botones"?}`.

def _llamar(corrutina):
    """Ejecuta una ruta async desde el hilo de BackgroundTasks."""
    import asyncio
    return asyncio.run(corrutina)


class _PedidoFalso:
    def __init__(self, cuerpo: dict, usuario: dict = None):
        self._cuerpo = cuerpo
        self.query_params = {}
        self.headers = {}

        class _Estado:
            pass
        self.state = _Estado()
        self.state.usuario = usuario or {"sub": "asistente-telegram"}

    async def json(self):
        return self._cuerpo


def _turno(turno_id: str) -> dict:
    filas = (_sb().table("turnos").select("id, fecha_hora, duracion_min, tipo, estado, notas, motivo, modalidad, "
                                          "paciente_id, pacientes(nombre_completo, tipo_atencion)")
             .eq("id", turno_id).execute().data or [])
    return filas[0] if filas else {}


def _fecha_hora(fecha: str, hora: str) -> str:
    """Fecha y hora tal como las dijo Matías → timestamp con zona argentina."""
    return iso_ar(resolver_fecha(fecha, _ahora().date()), resolver_hora(hora))


def _controles_fecha(fh: str) -> str:
    """Avisos que se muestran en la confirmación (no bloquean salvo el pasado)."""
    dt = a_ar(fh)
    if dt < _ahora() - timedelta(minutes=5):
        raise ValueError(f"El {largo(dt)} a las {dt:%H:%M} ya pasó. ¿Qué fecha es? "
                         "(Si la sesión ya se hizo y falta registrarla, usá agregar_sesion.)")
    avisos = []
    if dt.weekday() == 6:
        avisos.append("es domingo")
    if not 7 <= dt.hour <= 21:
        avisos.append(f"es a las {dt:%H:%M}")
    if (dt.date() - _ahora().date()).days > 120:
        avisos.append("es dentro de más de 4 meses")
    return f"\n⚠️ Revisá: {', '.join(avisos)}." if avisos else ""


def _cuando_largo(fh: str) -> str:
    dt = a_ar(fh)
    return f"{largo(dt)} a las {dt:%H:%M}"


def _superpuestos(fecha_hora: str, duracion: int, excluir: str = "") -> list:
    inicio = a_ar(fecha_hora)
    fin = inicio + timedelta(minutes=duracion)
    dia = inicio.date().isoformat()
    filas = (_sb().table("turnos").select("id, fecha_hora, duracion_min, estado, pacientes(nombre_completo)")
             .gte("fecha_hora", f"{dia}T00:00:00-03:00").lte("fecha_hora", f"{dia}T23:59:59-03:00")
             .execute().data or [])
    choques = []
    for t in filas:
        if t.get("id") == excluir or t.get("estado") == "cancelado":
            continue
        try:
            ti = a_ar(t["fecha_hora"])
        except Exception:
            continue
        if not ti:
            continue
        tf = ti + timedelta(minutes=int(t.get("duracion_min") or 45))
        if ti < fin and inicio < tf:
            choques.append(f"{ti.astimezone(ZONA).strftime('%H:%M')} {(t.get('pacientes') or {}).get('nombre_completo')}")
    for b in _bloqueos():
        bi, bf = a_ar(b["inicio"]), a_ar(b["fin"])
        if bi and bf and bi < fin and inicio < bf:
            choques.append(f"agenda bloqueada{' (' + b['motivo'] + ')' if b.get('motivo') else ''}")
    return choques


def p_agendar(paciente_id: str, fecha: str, hora: str, duracion_min: int = 45, tipo: str = "control",
              modalidad: str = "PRESENCIAL", motivo: str = "Consulta de Voz", tentativo: bool = False) -> dict:
    nombre = _nombre_paciente(paciente_id)
    if not nombre:
        return {"error": "Paciente inexistente: buscalo primero con buscar_paciente."}
    fh = _fecha_hora(fecha, hora)
    if tipo not in TIPO_TURNO:
        return {"error": f"tipo debe ser uno de {list(TIPO_TURNO)}"}
    aviso = _controles_fecha(fh)
    choques = _superpuestos(fh, int(duracion_min or 45))
    aviso += f"\n⚠️ Se superpone con: {', '.join(choques)}" if choques else ""
    return {"resumen": f"Agendar{' TENTATIVO' if tentativo else ''} a {nombre} el {_cuando_largo(fh)} ({int(duracion_min or 45)} min, "
                       f"{TIPO_TURNO[tipo]}, {str(modalidad).lower()}). Motivo: {motivo}.{aviso}"}


def e_agendar(paciente_id: str, fecha: str, hora: str, duracion_min: int = 45, tipo: str = "control",
              modalidad: str = "PRESENCIAL", motivo: str = "Consulta de Voz", tentativo: bool = False) -> dict:
    from api_clinica import crear_turno
    _llamar(crear_turno(paciente_id=paciente_id, fecha_hora=_fecha_hora(fecha, hora),
                        duracion_min=int(duracion_min or 45), tipo=tipo, modalidad=modalidad, motivo=motivo,
                        estado="tentativo" if tentativo else "programado",
                        notas="Agendado desde el asistente de Telegram", user_id=_google_id() or None,
                        sincronizar_google=bool(_google_id())))
    extra = ("" if _google_id() else
             " Si lo querés en Google Calendar, sincronizalo desde la agenda de la app.")
    return {"texto": f"✅ Turno {'tentativo ' if tentativo else ''}agendado: {_nombre_paciente(paciente_id)}, {_cuando_largo(_fecha_hora(fecha, hora))}.{extra}"}


def _google_id() -> str:
    """Cuenta de Google del profesional: si está, los cambios se reflejan en
    Google Calendar como cuando se hacen desde la app."""
    return os.environ.get("PROFESIONAL_GOOGLE_ID", "").strip()


def _actualizar_turno(turno_id: str, **cambios):
    from api_clinica import actualizar_turno
    campos = dict(estado=None, notas=None, modalidad=None, meet_link=None, motivo=None, fecha_hora=None,
                  duracion_min=None, tipo=None, user_id=_google_id() or None,
                  sincronizar_google=bool(_google_id()), zoom_meeting_id=None,
                  zoom_password=None, zoom_join_url=None)
    campos.update(cambios)
    return _llamar(actualizar_turno(turno_id, **campos))


RESUELTOS = ("no_asistio", "cancelado", "completado")  # moverlos borraría lo que pasó ese día


def p_reprogramar(turno_id: str, fecha: str, hora: str, tentativo: bool = False) -> dict:
    t = _turno(turno_id)
    if not t:
        return {"error": "Turno inexistente: consultá la agenda para obtener el turno_id."}
    fh = _fecha_hora(fecha, hora)
    aviso = _controles_fecha(fh)
    choques = _superpuestos(fh, int(t.get("duracion_min") or 45), excluir=turno_id)
    aviso += f"\n⚠️ Se superpone con: {', '.join(choques)}" if choques else ""
    como = " como TENTATIVO" if tentativo else ""
    nombre = (t.get("pacientes") or {}).get("nombre_completo")
    if t.get("estado") in RESUELTOS:
        return {"resumen": f"Nuevo turno para {nombre} el {_cuando_largo(fh)}{como}. El del "
                           f"{_cuando_largo(t['fecha_hora'])} queda como está.{aviso}"}
    return {"resumen": f"Pasar el turno de {nombre} del {_cuando_largo(t['fecha_hora'])} al "
                       f"{_cuando_largo(fh)}{como}.{aviso}"}


def e_reprogramar(turno_id: str, fecha: str, hora: str, tentativo: bool = False) -> dict:
    from agenda_fonoar import nota_movida
    t = _turno(turno_id)
    if t.get("estado") in RESUELTOS:
        return e_agendar(t["paciente_id"], fecha, hora, t.get("duracion_min") or 45, t.get("tipo") or "control",
                         t.get("modalidad") or "PRESENCIAL", t.get("motivo") or "Consulta de Voz", tentativo)
    notas = t.get("notas")
    _actualizar_turno(turno_id, fecha_hora=_fecha_hora(fecha, hora), **({"estado": "tentativo"} if tentativo else {}),
                      **({"notas": nota_movida(notas)} if notas and nota_movida(notas) != notas else {}))
    return {"texto": f"✅ Turno reprogramado al {_cuando_largo(_fecha_hora(fecha, hora))}."}


ESTADOS = {"cancelado": "cancelar", "confirmado": "marcar como confirmado", "completado": "marcar como realizado",
           "no_asistio": "marcar como ausente (faltó)", "programado": "volver a programado",
           "tentativo": "dejar tentativo (falta confirmar con el paciente)"}


def p_estado_turno(turno_id: str, estado: str) -> dict:
    t = _turno(turno_id)
    if not t:
        return {"error": "Turno inexistente: consultá la agenda para obtener el turno_id."}
    if estado not in ESTADOS:
        return {"error": f"estado debe ser uno de {list(ESTADOS)}"}
    return {"resumen": f"{ESTADOS[estado].capitalize()} el turno de "
                       f"{(t.get('pacientes') or {}).get('nombre_completo')} del {_cuando_largo(t['fecha_hora'])}."}


def e_estado_turno(turno_id: str, estado: str) -> dict:
    _actualizar_turno(turno_id, estado=estado)
    return {"texto": f"✅ Listo: turno {estado}."}


def p_anotar(turno_id: str, texto: str) -> dict:
    t = _turno(turno_id)
    if not t:
        return {"error": "Turno inexistente: consultá la agenda para obtener el turno_id."}
    if not str(texto or "").strip():
        return {"error": "Falta el texto de la nota."}
    return {"resumen": f"Anotar en el turno de {(t.get('pacientes') or {}).get('nombre_completo')} del "
                       f"{_fecha_txt(t['fecha_hora'])}:\n«{str(texto).strip()[:600]}»"}


def e_anotar(turno_id: str, texto: str) -> dict:
    t = _turno(turno_id)
    previo = (t.get("notas") or "").strip()
    sello = _ahora().strftime("%d/%m %H:%M")
    nuevas = (previo + "\n" if previo else "") + f"[{sello} · Telegram] {str(texto).strip()[:1500]}"
    _actualizar_turno(turno_id, notas=nuevas)
    return {"texto": "✅ Nota guardada en el turno."}


def p_autoevaluacion(paciente_id: str, instrumentos: list = None) -> dict:
    from autoevaluacion import INSTRUMENTOS
    nombre = _nombre_paciente(paciente_id)
    if not nombre:
        return {"error": "Paciente inexistente: buscalo primero con buscar_paciente."}
    elegidos = [i for i in (instrumentos or INSTRUMENTOS) if i in INSTRUMENTOS]
    if not elegidos:
        return {"error": f"instrumentos válidos: {list(INSTRUMENTOS)}"}
    return {"resumen": f"Generar el enlace de autoevaluación ({', '.join(elegidos)}) para {nombre}."}


def e_autoevaluacion(paciente_id: str, instrumentos: list = None) -> dict:
    from autoevaluacion import INSTRUMENTOS, crear
    from urllib.parse import quote
    elegidos = [i for i in (instrumentos or INSTRUMENTOS) if i in INSTRUMENTOS]
    r = _llamar(crear(_PedidoFalso({"paciente_id": paciente_id, "instrumentos": elegidos})))
    msj = (f"Hola {r.get('nombre') or ''}, te paso el cuestionario de voz para completar antes de la próxima "
           f"sesión (lleva unos minutos): {r['enlace']}")
    return {"texto": f"✅ Enlace de autoevaluación (vence en 14 días):\n{r['enlace']}",
            "botones": [[{"text": "Enviar por WhatsApp", "url": f"https://wa.me/?text={quote(msj)}"}]]}


def p_sala(paciente_id: str, modo: str = "habla") -> dict:
    from sala_virtual import MODOS
    nombre = _nombre_paciente(paciente_id)
    if not nombre:
        return {"error": "Paciente inexistente: buscalo primero con buscar_paciente."}
    if modo not in MODOS:
        return {"error": f"modo debe ser uno de {list(MODOS)}"}
    return {"resumen": f"Abrir una sala virtual en vivo ({MODOS[modo]}) para {nombre}."}


def e_sala(paciente_id: str, modo: str = "habla") -> dict:
    from sala_virtual import crear_sala
    from urllib.parse import quote
    r = _llamar(crear_sala(_PedidoFalso({"paciente_id": paciente_id, "modo": modo})))
    msj = f"Hola {r.get('nombre') or ''}, entrá a la sala de práctica en vivo desde acá: {r['enlace']}"
    return {"texto": f"✅ Sala abierta. Enlace para el paciente:\n{r['enlace']}\n"
                     "Seguila desde la app: Sala virtual → Salas abiertas → Retomar.",
            "botones": [[{"text": "Enviar por WhatsApp", "url": f"https://wa.me/?text={quote(msj)}"}],
                        [{"text": "Abrir la app", "url": _frontend()}]]}


# ─── Adjuntos: fotos, PDF, audios y videos que llegan por Telegram ─────
#
# El adjunto queda "en mano" 30 minutos; el modelo decide qué hacer (archivarlo
# en la ficha o analizar la voz) y la acción se confirma con botón.

TIPO_ARCHIVO = {"foto": "foto", "documento": "documento", "audio": "audio", "video": "video"}


def adjunto_de(msg: dict):
    """Describe el adjunto de un mensaje, o None. Las notas de voz propias son
    órdenes (se transcriben); las reenviadas son audios de pacientes."""
    if msg.get("photo"):
        f = msg["photo"][-1]
        return {"file_id": f["file_id"], "clase": "foto", "mime": "image/jpeg", "nombre": "foto.jpg"}
    if msg.get("document"):
        d = msg["document"]
        mime = d.get("mime_type") or "application/octet-stream"
        clase = "audio" if mime.startswith("audio/") else "video" if mime.startswith("video/") else \
            "foto" if mime.startswith("image/") else "documento"
        return {"file_id": d["file_id"], "clase": clase, "mime": mime, "nombre": d.get("file_name") or "archivo"}
    if msg.get("audio"):
        a = msg["audio"]
        return {"file_id": a["file_id"], "clase": "audio", "mime": a.get("mime_type") or "audio/mpeg",
                "nombre": a.get("file_name") or "audio.mp3"}
    if msg.get("video"):
        v = msg["video"]
        return {"file_id": v["file_id"], "clase": "video", "mime": v.get("mime_type") or "video/mp4",
                "nombre": v.get("file_name") or "video.mp4"}
    if msg.get("voice") and (msg.get("forward_origin") or msg.get("forward_date")):
        v = msg["voice"]
        return {"file_id": v["file_id"], "clase": "audio", "mime": v.get("mime_type") or "audio/ogg",
                "nombre": "nota_de_voz.ogg"}
    return None


def _adjunto(chat_id: str) -> dict:
    a = _adj(chat_id)
    if not a:
        raise ValueError("No hay ningún archivo pendiente: mandalo de nuevo.")
    return a


def _descargar_a_temporal(a: dict) -> str:
    import tempfile
    datos, _n = _descargar_archivo(a["file_id"])
    ext = os.path.splitext(a.get("nombre") or "")[1][:10] or {"foto": ".jpg", "audio": ".ogg"}.get(a["clase"], "")
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=ext)
    tmp.write(datos)
    tmp.close()
    return tmp.name


def p_archivar(paciente_id: str, tipo: str = "", titulo: str = "", origen: str = "otro", chat_id: str = "") -> dict:
    from archivos_drive import ORIGENES, TIPOS
    a = _adjunto(chat_id)
    nombre = _nombre_paciente(paciente_id)
    if not nombre:
        return {"error": "Paciente inexistente: buscalo primero con buscar_paciente."}
    if not _google_id():
        return {"error": "Para archivar en Drive falta PROFESIONAL_GOOGLE_ID en Render; por ahora subilo desde la app."}
    tipo = tipo if tipo in TIPOS else TIPO_ARCHIVO.get(a["clase"], "documento")
    origen = origen if origen in ORIGENES else "otro"
    return {"resumen": f"Guardar {a['clase']} «{a['nombre']}» en la ficha de {nombre} como {TIPOS[tipo]}"
                       f"{f' ({titulo})' if titulo else ''}. Queda en su carpeta de Drive."}


def e_archivar(paciente_id: str, tipo: str = "", titulo: str = "", origen: str = "otro", chat_id: str = "") -> dict:
    from archivos_drive import ORIGENES, TIPOS, subir_archivo
    from starlette.datastructures import Headers, UploadFile
    a = _adjunto(chat_id)
    ruta = _descargar_a_temporal(a)
    try:
        with open(ruta, "rb") as fh:
            up = UploadFile(file=fh, filename=a["nombre"], headers=Headers({"content-type": a["mime"]}))
            pedido = _PedidoFalso({}, {"sub": _google_id()})
            r = _llamar(subir_archivo(paciente_id, pedido, up,
                                      tipo if tipo in TIPOS else TIPO_ARCHIVO.get(a["clase"], "documento"),
                                      origen if origen in ORIGENES else "otro", titulo or "",
                                      _ahora().date().isoformat(), "Recibido por Telegram"))
    finally:
        try:
            os.unlink(ruta)
        except Exception:
            pass
    _adj_poner(chat_id, None)
    if isinstance(r, dict) and r.get("ok"):
        url = (r.get("archivo") or {}).get("drive_url")
        extra = f" Sumé {r['imagenes_extraidas']} imágenes a la galería." if r.get("imagenes_extraidas") else ""
        return {"texto": f"✅ Archivado en la ficha.{extra}",
                "botones": [[{"text": "Abrir en Drive", "url": url}]] if url else None}
    detalle = getattr(r, "body", b"")
    return {"texto": f"No se pudo archivar: {detalle[:200] if detalle else r}"}


def _resumen_acustico(m: dict) -> str:
    def v(k, unidad, dec=1):
        x = m.get(k)
        return f"{round(float(x), dec)} {unidad}".strip() if isinstance(x, (int, float)) else "—"
    return ("• F0 media: " + v("f0_mean", "Hz") + f" (rango {v('f0_min', '')}–{v('f0_max', 'Hz')})\n"
            "• Jitter: " + v("jitter_pct", "%", 2) + " · Shimmer: " + v("shimmer_pct", "%", 2) + "\n"
            "• HNR: " + v("hnr_db", "dB") + " · CPPS: " + v("cpps_db", "dB") + "\n"
            "• AVQI: " + (v("avqi", "", 2) if m.get("avqi_calculable") else "no calculable con esta muestra"))


MUESTRAS = {"vocal": "vocal sostenida", "habla": "habla / lectura"}


def _es_alumno(paciente_id: str) -> bool:
    try:
        filas = _sb().table("pacientes").select("tipo_atencion").eq("id", paciente_id).execute().data or []
        return bool(filas) and (filas[0].get("tipo_atencion") or "") == "canto"
    except Exception:
        return False


def _guardar_audio_drive(paciente_id: str, ruta: str, a: dict, titulo: str) -> str:
    """Deja el audio original en la carpeta del paciente (para volver a
    escucharlo). Devuelve "" o un aviso; nunca corta el análisis."""
    if not _google_id():
        return ""
    try:
        from archivos_drive import subir_archivo
        from starlette.datastructures import Headers, UploadFile
        with open(ruta, "rb") as fh:
            up = UploadFile(file=fh, filename=a["nombre"], headers=Headers({"content-type": a["mime"]}))
            _llamar(subir_archivo(paciente_id, _PedidoFalso({}, {"sub": _google_id()}), up, "audio",
                                  "whatsapp_paciente", titulo, _ahora().date().isoformat(), "Recibido por Telegram"))
        return ""
    except Exception as e:
        return f"\n(El audio no se pudo guardar en Drive: {str(e)[:80]})"


def p_analizar(paciente_id: str, chat_id: str = "", tipo_muestra: str = "vocal") -> dict:
    a = _adjunto(chat_id)
    if a["clase"] not in ("audio", "video"):
        return {"error": "El archivo pendiente no es un audio."}
    nombre = _nombre_paciente(paciente_id)
    if not nombre:
        return {"error": "Paciente inexistente: buscalo primero con buscar_paciente."}
    if _es_alumno(paciente_id):
        return {"error": f"{nombre} es alumno/a de canto, no paciente: usá analizar_canto."}
    tipo = MUESTRAS.get(tipo_muestra, MUESTRAS["vocal"])
    return {"resumen": f"Analizar la voz del audio «{a['nombre']}» ({tipo}), guardar el análisis acústico en la "
                       f"ficha de {nombre} (seguimiento semanal) y el audio en su carpeta."}


def e_analizar(paciente_id: str, chat_id: str = "", tipo_muestra: str = "vocal") -> dict:
    from engine_bioacustico import procesar_muestras_acusticas
    from voicelab_analysis import asegurar_wav_compatible
    a = _adjunto(chat_id)
    ruta = _descargar_a_temporal(a)
    wav = ruta
    tipo = tipo_muestra if tipo_muestra in MUESTRAS else "vocal"
    try:
        wav = asegurar_wav_compatible(ruta)
        m = procesar_muestras_acusticas(wav)
        aviso_drive = _guardar_audio_drive(paciente_id, ruta, a, f"Audio ({MUESTRAS[tipo]}) "
                                           f"{_ahora().strftime('%d/%m')} · analizado")
    except Exception as e:
        return {"texto": f"No pude analizar ese audio ({str(e)[:150]}). Probá con una /a/ sostenida de 3-5 s, "
                         "sin ruido de fondo."}
    finally:
        for r in {ruta, wav}:
            try:
                os.unlink(r)
            except Exception:
                pass
    metricas = {"f0_mean": m.get("f0_mean"), "f0_min": m.get("f0_min"), "f0_max": m.get("f0_max"),
                "f0_sd": m.get("f0_sd"), "jitter_local_pct": m.get("jitter_pct"),
                "shimmer_local_pct": m.get("shimmer_pct"), "hnr_db": m.get("hnr_db"),
                "cpps_db": m.get("cpps_db"), "avqi": m.get("avqi") if m.get("avqi_calculable") else None}
    from api_clinica import guardar_analisis
    _llamar(guardar_analisis(paciente_id=paciente_id, evaluacion_id="", metrics_json=json.dumps(metricas),
                             cross_check_json="{}", charts_json="{}",
                             modo="whatsapp-habla" if tipo == "habla" else "telegram"))
    _adj_poner(chat_id, None)
    audio = m.get("audio") or {}
    aviso = ""
    if audio.get("issues"):
        aviso = "\n⚠️ Calidad de la muestra: " + "; ".join(audio["issues"][:3]) + ". Tomalo como orientativo."
    if tipo == "habla":
        aviso += "\nEs habla: jitter, shimmer y AVQI son poco fiables acá; mirá F0 y CPPS."
    try:
        previos = h_audios_recientes(paciente_id)["analisis"][:-1][-3:]
        if previos:
            aviso += "\nAnteriores (F0 · CPPS): " + " → ".join(
                f"{x['fecha']}: {x.get('f0') or '—'} Hz · {x.get('cpps') or '—'} dB" for x in previos)
    except Exception:
        pass
    return {"texto": f"✅ Análisis guardado en la ficha de {_nombre_paciente(paciente_id)}:\n"
                     f"{_resumen_acustico(m)}{aviso}{aviso_drive}\nGrabado con celular: orientativo, "
                     "no reemplaza la toma en consultorio."}


def h_audios_recientes(paciente_id: str) -> dict:
    """Análisis acústicos del paciente en orden (seguimiento semana a semana)."""
    filas = (_sb().table("analisis_acusticos").select("*").eq("paciente_id", paciente_id)
             .order("fecha", desc=True).limit(12).execute().data or [])

    def r(x, d=1):
        return round(float(x), d) if isinstance(x, (int, float)) else None
    return {"analisis": [{"fecha": _fecha_txt(x.get("fecha")), "origen": x.get("modo") or "",
                          "f0": r(x.get("f0_mean_hz") or x.get("f0_mean")), "cpps": r(x.get("cpps_db")),
                          "hnr": r(x.get("hnr_db")), "jitter": r(x.get("jitter_local_pct"), 2),
                          "shimmer": r(x.get("shimmer_local_pct"), 2), "avqi": r(x.get("avqi"), 2)}
                         for x in reversed(filas)]}


def p_analizar_canto(paciente_id: str, chat_id: str = "") -> dict:
    a = _adjunto(chat_id)
    if a["clase"] not in ("audio", "video"):
        return {"error": "El archivo pendiente no es un audio."}
    nombre = _nombre_paciente(paciente_id)
    if not nombre:
        return {"error": "Alumno inexistente: buscalo primero con buscar_paciente."}
    if not _es_alumno(paciente_id):
        return {"error": f"{nombre} es paciente clínico, no alumno de canto: usá analizar_audio."}
    return {"resumen": f"Analizar la grabación cantada «{a['nombre']}» de {nombre} (extensión, afinación, "
                       "vibrato) y anotarla en su bitácora de canto."}


def e_analizar_canto(paciente_id: str, chat_id: str = "") -> dict:
    from canto import analizar_canto, anotar_en_bitacora, texto_canto
    from voicelab_analysis import asegurar_wav_compatible
    a = _adjunto(chat_id)
    ruta = _descargar_a_temporal(a)
    wav = ruta
    try:
        wav = asegurar_wav_compatible(ruta)
        est = analizar_canto(wav)
    except Exception as e:
        return {"texto": f"No pude analizar esa grabación ({str(e)[:150]})."}
    finally:
        for r in {ruta, wav}:
            try:
                os.unlink(r)
            except Exception:
                pass
    texto = texto_canto(est, f"Grabación de WhatsApp «{a['nombre']}»")
    anotar_en_bitacora(paciente_id, texto)
    _adj_poner(chat_id, None)
    return {"texto": f"🎤 {texto}\nLo anoté en la bitácora de {_nombre_paciente(paciente_id)} (sección Canto)."}


def p_crear_paciente(nombre_completo: str, sexo: str = "", centro: str = "", obra_social: str = "",
                     ocupacion: str = "", derivador: str = "", notas: str = "") -> dict:
    nombre_completo = re.sub(r"\s+", " ", str(nombre_completo or "")).strip()
    if len(nombre_completo.split()) < 2:
        return {"error": "Necesito nombre y apellido."}
    parecidos = h_buscar_paciente(nombre_completo)["pacientes"]
    if centro and centro not in NOMBRE_CENTRO:
        return {"error": f"centro debe ser uno de {list(NOMBRE_CENTRO)}"}
    aviso = f"\n⚠️ Ya existe alguien parecido: {', '.join(p['nombre'] for p in parecidos)}" if parecidos else ""
    detalle = ", ".join(x for x in (sexo, NOMBRE_CENTRO.get(centro, ""), obra_social, ocupacion,
                                    f"derivado por {derivador}" if derivador else "") if x)
    return {"resumen": f"Cargar paciente nuevo: {nombre_completo}{f' ({detalle})' if detalle else ''}.{aviso}"}


def e_crear_paciente(nombre_completo: str, sexo: str = "", centro: str = "", obra_social: str = "",
                     ocupacion: str = "", derivador: str = "", notas: str = "") -> dict:
    from api_clinica import crear_paciente
    _llamar(crear_paciente(nombre_completo=re.sub(r"\s+", " ", nombre_completo).strip(), dni="",
                           fecha_nacimiento="", sexo=sexo, telefono="", email="", ocupacion=ocupacion,
                           demanda_vocal_horas=0, derivador=derivador, notas_iniciales=notas,
                           centro=centro, obra_social=obra_social))
    return {"texto": f"✅ {nombre_completo} quedó cargado. El DNI, el teléfono y la fecha de nacimiento "
                     "completalos desde la app."}


def h_orientacion(paciente_id: str) -> dict:
    """Última orientación clínica integral guardada (texto revisado por Matías)."""
    try:
        filas = (_sb().table("orientaciones_clinicas").select("creada_at, texto, etapa_quirurgica, editado")
                 .eq("paciente_id", paciente_id).order("creada_at", desc=True).limit(1).execute().data or [])
    except Exception as e:
        return {"error": f"Orientaciones no disponibles ({str(e)[:100]})"}
    if not filas:
        return {"tiene": False, "nota": "No hay orientación guardada; se genera desde la ficha integral en la app."}
    f = filas[0]
    return {"tiene": True, "fecha": _fecha_txt(f["creada_at"]), "revisada_por_matias": f.get("editado"),
            "etapa_quirurgica": f.get("etapa_quirurgica"), "texto": (f.get("texto") or "")[:3500]}


HERRAMIENTAS["datos_pendientes"] = (lambda: {"pacientes": datos_pendientes()},
                                    "Qué datos faltan cargar (anamnesis, GRBAS, RASATI, VHI-10, ficha de riesgo vocal) de TODOS los pacientes "
                                    "en tratamiento (turno en los últimos 60 días o próximos 14). args: {}")
HERRAMIENTAS["recordatorios"] = (h_recordatorios, "Recordatorios que Matías pidió y todavía no se mandaron. args: {}")
HERRAMIENTAS["orientacion_clinica"] = (h_orientacion, "Última orientación clínica integral guardada del paciente "
                                                      "(lectura integrada de toda la ficha). args: {paciente_id}")

# ─── Cargar datos dictados en la historia clínica ────────────────────
# Solo lo que Matías dice: el modelo no completa ni deduce valores. Cada carga se
# confirma con botón (paciente, campo y valor) antes de guardarse.

ESCALAS = {"grbas": ("G", "R", "B", "A", "S"), "rasati": ("R", "A", "S", "A2", "T", "I")}
CAMPOS_ANAMNESIS = {"motivo_consulta": "motivo de consulta", "diagnostico_orl": "diagnóstico ORL",
                    "metodo_exploracion": "método de exploración ORL", "antecedentes_salud": "antecedentes de salud",
                    "resumen_clinico": "resumen clínico"}


def _escala(nombre: str, valor) -> dict:
    if valor in (None, "", {}):
        return {}
    if isinstance(valor, str):
        valor = json.loads(valor) if valor.strip().startswith("{") else \
            {k.upper(): int(v) for k, v in re.findall(r"([A-Za-z]2?)\s*[:=]?\s*([0-3])", valor)}
    out = {}
    for k, v in dict(valor).items():
        k = str(k).strip().upper()
        if k not in ESCALAS[nombre]:
            raise ValueError(f"{nombre.upper()} no tiene «{k}»: usa {', '.join(ESCALAS[nombre])}.")
        v = int(v)
        if not 0 <= v <= 3:
            raise ValueError(f"{nombre.upper()} {k} va de 0 a 3 (dijiste {v}).")
        out[k] = v
    faltan = [k for k in ESCALAS[nombre] if k not in out]
    if faltan:
        raise ValueError(f"Para {nombre.upper()} me faltan {', '.join(faltan)}. ¿Cuánto es cada uno?")
    return {k: out[k] for k in ESCALAS[nombre]}


def _vhi10(valor):
    if valor in (None, ""):
        return None
    v = int(valor)
    if not 0 <= v <= 40:
        raise ValueError(f"El VHI-10 va de 0 a 40 (dijiste {v}).")
    return v


def _txt_escala(d: dict) -> str:
    return " ".join(f"{k}{v}" for k, v in d.items())


def _faltantes_de(pid: str) -> list:
    return next((x["falta"] for x in datos_pendientes() if x["paciente_id"] == pid), [])


def _riesgo(valor):
    if valor in (None, ""):
        return None
    v = int(valor)
    if not 0 <= v <= 207:
        raise ValueError(f"El puntaje total de la ficha de riesgo vocal va de 0 a 207 (dijiste {v}).")
    return v


def p_cargar_escalas(paciente_id: str, grbas=None, rasati=None, vhi10=None, riesgo_vocal=None) -> dict:
    nombre = _nombre_paciente(paciente_id)
    if not nombre:
        return {"error": "Paciente inexistente: buscalo primero con buscar_paciente."}
    from autoevaluacion import grupo_riesgo
    g, r, v, rv = _escala("grbas", grbas), _escala("rasati", rasati), _vhi10(vhi10), _riesgo(riesgo_vocal)
    partes = ([f"GRBAS {_txt_escala(g)}"] if g else []) + ([f"RASATI {_txt_escala(r)}"] if r else []) + \
        ([f"VHI-10 {v}"] if v is not None else []) + \
        ([f"ficha de riesgo vocal, total {rv}/207 ({grupo_riesgo(rv)})"] if rv is not None else [])
    if not partes:
        raise ValueError("¿Qué valores cargo? GRBAS, RASATI, VHI-10 o el total de la ficha de riesgo vocal.")
    return {"resumen": f"Cargar en la evaluación de {nombre} (con fecha de hoy): " + "; ".join(partes) + "."}


def e_cargar_escalas(paciente_id: str, grbas=None, rasati=None, vhi10=None, riesgo_vocal=None) -> dict:
    g, r, v, rv = _escala("grbas", grbas), _escala("rasati", rasati), _vhi10(vhi10), _riesgo(riesgo_vocal)
    campos = {**({"grbas": g} if g else {}), **({"rasati": r} if r else {}),
              **({"vhi10_score": v} if v is not None else {}), **({"riesgo_vocal_score": rv} if rv is not None else {})}
    sb = _sb()
    hoy = _ahora().date().isoformat()
    ev = _uno("evaluaciones_clinicas", paciente_id, "fecha", "id, fecha")
    dia_ev = a_ar(ev.get("fecha")) if ev else None
    if ev and dia_ev and dia_ev.date().isoformat() == hoy:
        sb.table("evaluaciones_clinicas").update(campos).eq("id", ev["id"]).execute()
    else:
        sb.table("evaluaciones_clinicas").insert({"paciente_id": paciente_id, **campos,
                                                  "observaciones": "Cargado desde el asistente de Telegram"}).execute()
    resta = _faltantes_de(paciente_id)
    return {"texto": f"✅ Guardado en la evaluación de {_nombre_paciente(paciente_id)}."
                     + (f" Todavía falta: {', '.join(resta)}." if resta else " No falta nada de lo que reviso.")}


def _campos_anamnesis(datos: dict) -> dict:
    out = {}
    datos = dict(datos or {})
    if isinstance(datos.get("campos"), dict):
        datos.update(datos.pop("campos"))
    for k, v in datos.items():
        if k not in CAMPOS_ANAMNESIS:
            raise ValueError(f"No tengo el campo «{k}» en la anamnesis. Uso: {', '.join(CAMPOS_ANAMNESIS.values())}.")
        v = " ".join(str(v or "").split())
        if v:
            out[k] = v[:1500]
    if not out:
        raise ValueError("¿Qué dato de la anamnesis cargo?")
    return out


def p_cargar_anamnesis(paciente_id: str, **datos) -> dict:
    nombre = _nombre_paciente(paciente_id)
    if not nombre:
        return {"error": "Paciente inexistente: buscalo primero con buscar_paciente."}
    campos = _campos_anamnesis(datos)
    an = _uno("anamnesis", paciente_id, "fecha", "id, " + ", ".join(CAMPOS_ANAMNESIS)) or {}
    lineas = []
    for k, v in campos.items():
        previo = (an.get(k) or "").strip()
        lineas.append(f"• {CAMPOS_ANAMNESIS[k]}: «{v}»" + (" (se agrega a lo que ya estaba)" if previo else ""))
    return {"resumen": f"Cargar en la anamnesis de {nombre}:\n" + "\n".join(lineas)}


def e_cargar_anamnesis(paciente_id: str, **datos) -> dict:
    campos = _campos_anamnesis(datos)
    sb = _sb()
    an = _uno("anamnesis", paciente_id, "fecha", "id, " + ", ".join(CAMPOS_ANAMNESIS))
    if an:
        nuevos = {k: (f"{an[k].strip()} · {v}" if (an.get(k) or "").strip() else v) for k, v in campos.items()}
        sb.table("anamnesis").update(nuevos).eq("id", an["id"]).execute()
    else:
        sb.table("anamnesis").insert({"paciente_id": paciente_id, **campos}).execute()
    resta = _faltantes_de(paciente_id)
    return {"texto": f"✅ Guardado en la anamnesis de {_nombre_paciente(paciente_id)}."
                     + (f" Todavía falta: {', '.join(resta)}." if resta else " No falta nada de lo que reviso.")}


ACCIONES = {
    "cargar_escalas": (p_cargar_escalas, e_cargar_escalas,
                       "Guarda escalas que Matías DICTÓ para un paciente, en la evaluación de hoy. "
                       "args: {paciente_id, grbas?: {G,R,B,A,S} 0-3, rasati?: {R,A,S,A2,T,I} 0-3, vhi10?: 0-40, "
                       "riesgo_vocal?: puntaje TOTAL de la ficha de evaluación de riesgo vocal (anexo 1), 0-207}. "
                       "Solo valores que él dijo explícitamente: nunca completes, deduzcas ni redondees; si falta "
                       "un ítem de la escala, preguntale."),
    "cargar_anamnesis": (p_cargar_anamnesis, e_cargar_anamnesis,
                         "Guarda en la anamnesis datos que Matías DICTÓ. args: {paciente_id, motivo_consulta?, "
                         "diagnostico_orl?, metodo_exploracion?, antecedentes_salud?, resumen_clinico?} (texto). "
                         "Usá sus palabras, sin agregar diagnósticos, interpretaciones ni datos que no dijo; si no "
                         "queda claro a qué campo va algo o de qué paciente es, preguntale antes."),
    "recordatorio": (p_recordatorio, e_recordatorio,
                     "Le manda a Matías un recordatorio por este chat en una fecha y hora. args: {fecha: COMO LA "
                     "DIJO, hora: como la dijo, texto: qué recordarle, en sus palabras}"),
    "agendar_turno": (p_agendar, e_agendar,
                      "Agenda un turno. args: {paciente_id, fecha: COMO LA DIJO MATÍAS ('jueves', 'mañana', '26/11', "
                      "'26 de noviembre'), hora: como la dijo ('10', '10:30', '5 de la tarde'), duracion_min?: 45, "
                      f"tipo?: uno de {list(TIPO_TURNO)}, modalidad?: 'PRESENCIAL'|'VIRTUAL', motivo?, tentativo?: true si falta confirmarlo con el paciente}}"),
    "reprogramar_turno": (p_reprogramar, e_reprogramar,
                          "Cambia fecha/hora de un turno. args: {turno_id, fecha: como la dijo Matías, hora: como la dijo, "
                          "tentativo?: true si falta confirmarlo con el paciente}. Si faltó o canceló, eso queda "
                          "registrado y se crea el turno nuevo."),
    "estado_turno": (p_estado_turno, e_estado_turno,
                     f"Cancela o marca un turno. args: {{turno_id, estado: uno de {list(ESTADOS)}}}"),
    "anotar_turno": (p_anotar, e_anotar, "Agrega una nota clínica breve a un turno. args: {turno_id, texto}"),
    "enviar_autoevaluacion": (p_autoevaluacion, e_autoevaluacion,
                              "Genera el enlace de autoevaluación para el paciente. args: {paciente_id, "
                              "instrumentos?: lista de 'autopercepcion','vhi10','riesgo'}"),
    "archivar_adjunto": (p_archivar, e_archivar,
                         "Guarda el archivo que mandó Matías (foto, PDF, audio, video) en la ficha del paciente "
                         "(Drive). args: {paciente_id, tipo?: 'informe_orl'|'estudio'|'foto'|'video'|'audio'|"
                         "'documento', titulo?, origen?: 'whatsapp_paciente'|'whatsapp_orl'|'orl'|'consultorio'|'otro'}"),
    "analizar_audio": (p_analizar, e_analizar,
                       "Audio de la voz de un PACIENTE clínico (p. ej. reenviado de WhatsApp): analiza F0, jitter, "
                       "shimmer, HNR, CPPS y AVQI, lo guarda en su ficha (seguimiento semanal) y el audio en su "
                       "carpeta. args: {paciente_id, tipo_muestra?: 'vocal' (vocal sostenida, por defecto) | "
                       "'habla' (habla, lectura o conteo)}"),
    "analizar_canto": (p_analizar_canto, e_analizar_canto,
                       "Grabación cantada de un ALUMNO de canto (canción o vocalización): extensión usada, "
                       "afinación y vibrato; se anota en su bitácora de canto. args: {paciente_id}"),
    "crear_paciente": (p_crear_paciente, e_crear_paciente,
                       "Carga un paciente nuevo. args: {nombre_completo, sexo?: 'masculino'|'femenino', centro?: "
                       "'fonoar_la_plata'|'due_brandsen'|'virtual'|'otro', obra_social?, ocupacion?, derivador?, notas?}"),
    "abrir_sala": (p_sala, e_sala, "Abre una sala virtual en vivo para el paciente. args: {paciente_id, "
                                   "modo?: 'habla'|'nota'|'canto'|'tmf'}"),
}


# ─── Agenda como secretario (fase 4) ──────────────────────────────────
# Horario de atención y bloqueos se guardan en asistente_config (no tocan la
# tabla de turnos): sirven para calcular huecos y avisar choques.

HORARIO_DEFECTO = {str(d): ["09:00", "20:00"] for d in range(5)}   # lunes a viernes
NOMBRES_DIA = {"lunes": 0, "martes": 1, "miercoles": 2, "jueves": 3, "viernes": 4, "sabado": 5, "domingo": 6}


def _horario() -> dict:
    h = config_leer("horario_atencion")
    return h if isinstance(h, dict) else dict(HORARIO_DEFECTO)


def _bloqueos(futuros: bool = True) -> list:
    lista = [b for b in (config_leer("bloqueos") or []) if isinstance(b, dict) and b.get("fin")]
    if futuros:
        ahora = _ahora()
        lista = [b for b in lista if a_ar(b["fin"]) and a_ar(b["fin"]) > ahora]
    return sorted(lista, key=lambda b: b["inicio"])


def _minutos(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def _ocupado(desde_dia, hasta_dia) -> list:
    """(inicio, fin, etiqueta) de turnos activos y bloqueos entre dos días."""
    filas = (_sb().table("turnos").select("id, fecha_hora, duracion_min, estado, pacientes(nombre_completo)")
             .gte("fecha_hora", f"{desde_dia.isoformat()}T00:00:00-03:00")
             .lte("fecha_hora", f"{hasta_dia.isoformat()}T23:59:59-03:00").execute().data or [])
    out = []
    for t in filas:
        ti = a_ar(t.get("fecha_hora"))
        if not ti or t.get("estado") == "cancelado":
            continue
        out.append((ti, ti + timedelta(minutes=int(t.get("duracion_min") or 45)),
                    (t.get("pacientes") or {}).get("nombre_completo") or "turno"))
    for b in _bloqueos(futuros=False):
        bi, bf = a_ar(b["inicio"]), a_ar(b["fin"])
        if bi and bf and bi.date() <= hasta_dia and bf.date() >= desde_dia:
            out.append((bi, bf, f"bloqueado ({b.get('motivo') or 'sin motivo'})"))
    return out


def h_huecos(desde: str = "", hasta: str = "", duracion_min: int = 45) -> dict:
    """Horarios libres dentro del horario de atención (hasta 14 días)."""
    hoy = _ahora().date()
    d = resolver_fecha(desde, hoy) if desde else hoy
    h = resolver_fecha(hasta, hoy) if hasta else d
    if (h - d).days > 13:
        h = d + timedelta(days=13)
    dur = max(15, int(duracion_min or 45))
    ocupado = _ocupado(d, h)
    horario = _horario()
    dias = []
    dia = d
    while dia <= h:
        rango = horario.get(str(dia.weekday()))
        if not rango:
            dias.append({"dia": largo(dia), "huecos": [], "nota": "no atendés ese día"})
            dia += timedelta(days=1)
            continue
        ini = datetime.combine(dia, datetime.min.time(), ZONA) + timedelta(minutes=_minutos(rango[0]))
        fin = datetime.combine(dia, datetime.min.time(), ZONA) + timedelta(minutes=_minutos(rango[1]))
        if dia == hoy:
            ahora = _ahora()
            redondeo = ahora + timedelta(minutes=(15 - ahora.minute % 15) % 15)
            ini = max(ini, redondeo.replace(second=0, microsecond=0))
        libres, cursor = [], ini
        for oi, of, _e in sorted(x for x in ocupado if x[0].date() <= dia <= x[1].date()):
            if oi > cursor and (oi - cursor).total_seconds() / 60 >= dur:
                libres.append((cursor, min(oi, fin)))
            cursor = max(cursor, of)
        if fin > cursor and (fin - cursor).total_seconds() / 60 >= dur:
            libres.append((cursor, fin))
        dias.append({"dia": largo(dia), "huecos": [f"{a:%H:%M}–{b:%H:%M}" for a, b in libres if b > a],
                     "horario": f"{rango[0]}–{rango[1]}"})
        dia += timedelta(days=1)
    return {"duracion_min": dur, "dias": dias,
            "bloqueos": [{"bloqueo_id": b["id"], "desde": _txt_fecha(b["inicio"]), "hasta": _txt_fecha(b["fin"]),
                          "motivo": b.get("motivo")} for b in _bloqueos()]}


def _rango_bloqueo(fecha: str, desde: str = "", hasta: str = "", fecha_hasta: str = ""):
    hoy = _ahora().date()
    d = resolver_fecha(fecha, hoy)
    dh = resolver_fecha(fecha_hasta, hoy) if fecha_hasta else d
    if dh < d:
        raise ValueError("La fecha final es anterior a la inicial.")
    ini = iso_ar(d, resolver_hora(desde) if desde else "00:00")
    fin = iso_ar(dh, resolver_hora(hasta) if hasta else "23:59")
    if a_ar(fin) <= a_ar(ini):
        raise ValueError("El horario final tiene que ser después del inicial.")
    return ini, fin


def p_bloquear(fecha: str, desde: str = "", hasta: str = "", motivo: str = "", fecha_hasta: str = "") -> dict:
    ini, fin = _rango_bloqueo(fecha, desde, hasta, fecha_hasta)
    choques = [f"{a:%d/%m %H:%M} {e}" for a, b, e in _ocupado(a_ar(ini).date(), a_ar(fin).date())
               if a < a_ar(fin) and a_ar(ini) < b and not e.startswith("bloqueado")]
    aviso = f"\n⚠️ Ya hay turnos en ese rango: {', '.join(choques)} (no los cancelo; pedímelo aparte)." \
        if choques else ""
    cuando = (f"todo el {largo(ini)}" if not desde and not hasta and not fecha_hasta else
              f"del {largo(ini)} {a_ar(ini):%H:%M} al {largo(fin)} {a_ar(fin):%H:%M}")
    return {"resumen": f"Bloquear la agenda {cuando}" + (f" ({motivo})" if motivo else "") + "." + aviso}


def e_bloquear(fecha: str, desde: str = "", hasta: str = "", motivo: str = "", fecha_hasta: str = "") -> dict:
    ini, fin = _rango_bloqueo(fecha, desde, hasta, fecha_hasta)
    lista = _bloqueos() + [{"id": secrets.token_hex(3), "inicio": ini, "fin": fin, "motivo": str(motivo)[:120]}]
    config_guardar("bloqueos", lista)
    return {"texto": "🚫 Horario bloqueado: no te propongo turnos ahí y te aviso si alguien quiere agendar."}


def p_desbloquear(bloqueo_id: str) -> dict:
    b = next((x for x in _bloqueos() if x["id"] == bloqueo_id), None)
    if not b:
        return {"error": "No existe ese bloqueo: mirá la lista con huecos_libres (campo bloqueos)."}
    return {"resumen": f"Quitar el bloqueo del {_txt_fecha(b['inicio'])} al {_txt_fecha(b['fin'])}"
                       + (f" ({b.get('motivo')})" if b.get("motivo") else "") + "."}


def e_desbloquear(bloqueo_id: str) -> dict:
    config_guardar("bloqueos", [x for x in _bloqueos() if x["id"] != bloqueo_id])
    return {"texto": "✅ Bloqueo quitado."}


def _dias_de(dias) -> list:
    if isinstance(dias, str):
        dias = re.split(r"[,\s]+y\s+|[,\s]+", dias)
    out = []
    for x in dias or []:
        k = _norm(str(x)).strip()
        if k in ("lunes a viernes", "semana", "habiles"):
            out += [0, 1, 2, 3, 4]
        elif k in NOMBRES_DIA:
            out.append(NOMBRES_DIA[k])
    return sorted(set(out))


def p_horario(dias, desde: str = "", hasta: str = "") -> dict:
    nums = _dias_de(dias)
    if not nums:
        return {"error": "No entendí los días: pasá una lista como ['lunes','miércoles']."}
    nombres = ", ".join(DIAS[n] for n in nums)
    if not desde and not hasta:
        return {"resumen": f"Marcar que no atendés los {nombres}."}
    return {"resumen": f"Horario de atención de los {nombres}: {resolver_hora(desde)} a {resolver_hora(hasta)}."}


def e_horario(dias, desde: str = "", hasta: str = "") -> dict:
    h = _horario()
    for n in _dias_de(dias):
        h[str(n)] = [resolver_hora(desde), resolver_hora(hasta)] if desde and hasta else None
    config_guardar("horario_atencion", h)
    return {"texto": "✅ Horario de atención actualizado."}


def h_horario() -> dict:
    h = _horario()
    return {"horario": {DIAS[i]: (f"{h[str(i)][0]}–{h[str(i)][1]}" if h.get(str(i)) else "no atiende")
                        for i in range(7)}}


def _fechas_fijas(fecha: str, semanas: int) -> list:
    primera = resolver_fecha(fecha, _ahora().date())
    return [primera + timedelta(days=7 * k) for k in range(max(1, min(int(semanas or 4), 24)))]


def p_agendar_fijo(paciente_id: str, fecha: str, hora: str, semanas: int = 4, duracion_min: int = 45,
                   tipo: str = "terapia", modalidad: str = "PRESENCIAL", motivo: str = "Consulta de Voz") -> dict:
    nombre = _nombre_paciente(paciente_id)
    if not nombre:
        return {"error": "Paciente inexistente: buscalo primero con buscar_paciente."}
    if tipo not in TIPO_TURNO:
        return {"error": f"tipo debe ser uno de {list(TIPO_TURNO)}"}
    hh = resolver_hora(hora)
    fechas = _fechas_fijas(fecha, semanas)
    _controles_fecha(iso_ar(fechas[0], hh))
    choques = []
    for f in fechas:
        c = _superpuestos(iso_ar(f, hh), int(duracion_min or 45))
        if c:
            choques.append(f"{f:%d/%m}: {', '.join(c)}")
    aviso = f"\n⚠️ Se superpone: {'; '.join(choques)}" if choques else ""
    return {"resumen": f"Turno fijo de {nombre} los {DIAS[fechas[0].weekday()]} a las {hh}, "
                       f"{len(fechas)} semanas ({fechas[0]:%d/%m} al {fechas[-1]:%d/%m}), "
                       f"{TIPO_TURNO[tipo]}, {str(modalidad).lower()}.{aviso}"}


def e_agendar_fijo(paciente_id: str, fecha: str, hora: str, semanas: int = 4, duracion_min: int = 45,
                   tipo: str = "terapia", modalidad: str = "PRESENCIAL", motivo: str = "Consulta de Voz") -> dict:
    from api_clinica import crear_turno
    hh = resolver_hora(hora)
    hechos = []
    for f in _fechas_fijas(fecha, semanas):
        _llamar(crear_turno(paciente_id=paciente_id, fecha_hora=iso_ar(f, hh), duracion_min=int(duracion_min or 45),
                            tipo=tipo, modalidad=modalidad, motivo=motivo,
                            notas="Turno fijo agendado desde el asistente de Telegram",
                            user_id=_google_id() or None, sincronizar_google=bool(_google_id())))
        hechos.append(f"{f:%d/%m}")
    return {"texto": f"✅ {len(hechos)} turnos agendados para {_nombre_paciente(paciente_id)} a las {hh}: "
                     f"{', '.join(hechos)}."}


def _turno_para_evolucion(paciente_id: str, turno_id: str = ""):
    if turno_id:
        return _turno(turno_id)
    hoy = _ahora().date()
    filas = (_sb().table("turnos").select("id, fecha_hora, estado, notas, pacientes(nombre_completo)")
             .eq("paciente_id", paciente_id)
             .gte("fecha_hora", f"{(hoy - timedelta(days=3)).isoformat()}T00:00:00-03:00")
             .lte("fecha_hora", f"{hoy.isoformat()}T23:59:59-03:00")
             .order("fecha_hora", desc=True).execute().data or [])
    filas = [t for t in filas if t.get("estado") != "cancelado"]
    return filas[0] if filas else None


def p_evolucion(paciente_id: str, texto: str, turno_id: str = "", marcar_realizado: bool = True) -> dict:
    if not str(texto or "").strip():
        return {"error": "Falta el texto de la evolución."}
    t = _turno_para_evolucion(paciente_id, turno_id)
    if not t:
        return {"error": "Ese paciente no tuvo turno en los últimos 3 días: preguntá a qué turno va; si "
                         "la sesión se hizo y no figura, usá agregar_sesion con la nota."}
    nombre = (t.get("pacientes") or {}).get("nombre_completo") or _nombre_paciente(paciente_id)
    extra = " y marcarlo como realizado" if marcar_realizado and t.get("estado") in PENDIENTES else ""
    return {"resumen": f"Guardar la evolución de {nombre} en el turno del {_fecha_txt(t['fecha_hora'])}{extra}:\n"
                       f"{str(texto).strip()[:1500]}"}


def e_evolucion(paciente_id: str, texto: str, turno_id: str = "", marcar_realizado: bool = True) -> dict:
    t = _turno_para_evolucion(paciente_id, turno_id)
    previo = (t.get("notas") or "").strip()
    sello = _ahora().strftime("%d/%m %H:%M")
    nuevas = (previo + "\n\n" if previo else "") + f"[{sello} · Evolución] {str(texto).strip()[:3000]}"
    cambios = {"notas": nuevas}
    if marcar_realizado and t.get("estado") in PENDIENTES:
        cambios["estado"] = "completado"
    _actualizar_turno(t["id"], **cambios)
    return {"texto": "✅ Evolución guardada en la historia" + (" y turno marcado como realizado." if "estado" in cambios else ".")}


# ─── Aviso antes de cada turno ─────────────────────────────────────────

def _ultima_evolucion(paciente_id: str, antes_de: str) -> str:
    try:
        filas = (_sb().table("turnos").select("fecha_hora, notas").eq("paciente_id", paciente_id)
                 .lt("fecha_hora", antes_de).order("fecha_hora", desc=True).limit(5).execute().data or [])
    except Exception:
        return ""
    for t in filas:
        if (t.get("notas") or "").strip():
            return f"{_fecha_txt(t['fecha_hora'])}: {t['notas'].strip()[-400:]}"
    return ""


def _protocolo_turno(turno: dict):
    """Protocolo del centro para el turno de un paciente clínico (None si no aplica o falla).
    Reglas en el código: no pasa por ningún modelo."""
    if not turno.get("paciente_id") or not turno.get("atencion", "paciente").startswith("paciente"):
        return None
    try:
        from protocolo import estado_paciente
        return estado_paciente(turno["paciente_id"], turno_id=turno.get("turno_id") or "")
    except Exception:
        traceback.print_exc()
        return None


def protocolo_lineas(est) -> list:
    from protocolo import lineas
    return lineas(est)


def protocolo_botones(est) -> list:
    from protocolo import botones
    return botones(est, (est or {}).get("paciente_id") or "")


def evaluacion_previa(turno: dict, est) -> tuple:
    """(líneas, botones) de evaluación para el aviso antes de un turno de Fonoar. Reglas fijas."""
    try:
        from agenda_fonoar import tipo_sin_codigo
        from protocolo import lineas_evaluacion
        crudo = {**turno, "tipo": {v: k for k, v in TIPO_TURNO.items()}.get(turno.get("tipo"), turno.get("tipo"))}
        return lineas_evaluacion(crudo, est, tipo_sin_codigo(turno.get("notas") or ""))
    except Exception:
        traceback.print_exc()
        return [], []


def texto_previa(turno: dict, minutos: int) -> str:
    if not turno.get("atencion", "paciente").startswith("paciente"):
        # Alumno de canto: no es un paciente clínico, sin datos clínicos.
        lineas = [f"🎤 En {minutos} min: clase de canto con {turno.get('paciente')} — {turno['cuando'][-5:]}"]
        try:
            from canto import resumen_alumno
            lineas += resumen_alumno(turno["paciente_id"])
        except Exception:
            pass
        return "\n".join(lineas)
    f = h_resumen_paciente(turno["paciente_id"]) if turno.get("paciente_id") else {}
    est = _protocolo_turno(turno)
    eval_lineas, _ = evaluacion_previa(turno, est)
    lineas = eval_lineas + [f"⏰ En {minutos} min: {turno.get('paciente')} — {turno['cuando'][-5:]}, {turno.get('tipo')}"
              + (f", {turno['sesion']}" if turno.get("sesion") else "")
              + (f" ({turno['centro']})" if turno.get("centro") else "")
              + (" · TENTATIVO, falta confirmar" if turno.get("estado") == "tentativo" else "")]
    if f.get("datos_que_faltan"):
        lineas.append(f"📋 Pedile: {', '.join(f['datos_que_faltan'])} (me los podés dictar)")
    an = f.get("anamnesis") or {}
    if an.get("motivo") or an.get("diagnostico_orl"):
        lineas.append(f"• Motivo: {an.get('motivo') or '—'} · ORL: {an.get('diagnostico_orl') or '—'}")
    else:
        lineas.append("• Sin anamnesis cargada")
    ev = f.get("ultima_evaluacion") or {}
    if ev:
        lineas.append(f"• Última evaluación {ev.get('fecha') or ''}: VHI-10 {ev.get('vhi10_score') if ev.get('vhi10_score') is not None else '—'}"
                      f", TMF /a/ {ev.get('tme_o') or '—'} s, s/z {ev.get('indice_so') or '—'}")
    ac = f.get("ultimo_analisis_acustico") or {}
    if ac:
        f0 = ac.get("f0_mean_hz") or ac.get("f0_mean")
        lineas.append(f"• Acústica {ac.get('fecha') or ''}: F0 {f0 or '—'} Hz, jitter {ac.get('jitter_local_pct') or '—'} %, "
                      f"HNR {ac.get('hnr_db') or '—'} dB, AVQI {ac.get('avqi') or '—'}")
    f0c = f.get("f0_conversacional") or []
    if f0c:
        lineas.append("• F0 al hablar: " + " → ".join(f"{x['mediana_hz']:.0f}" for x in f0c[-4:]) + " Hz")
    tr = f.get("tratamiento") or {}
    if tr:
        lineas.append(f"• Tratamiento: {tr.get('asistidas', 0)} asistidas, {tr.get('faltas', 0)} faltas, "
                      f"{tr.get('canceladas', 0)} canceladas"
                      + (f", quedan {tr['restantes']} de {tr['plan']}" if tr.get("restantes") is not None
                         else " (falta saber cuántas sesiones tuvo antes de la app)"))
    if est:
        from protocolo import AVISO_EVALUACION
        lineas.append(f"• Marco: {est['marco']}")
        # Si arriba ya dice que es evaluación con lo que se pide, no se repite.
        lineas += [x for x in protocolo_lineas(est) if not (eval_lineas and x == AVISO_EVALUACION)]
    evo = _ultima_evolucion(turno["paciente_id"], turno.get("fecha_hora") or _ahora().isoformat()) \
        if turno.get("paciente_id") else ""
    if evo:
        lineas.append(f"• Última nota ({evo})")
    try:
        pr = h_practica_paciente(turno["paciente_id"])
        ad = pr.get("adherencia_14_dias") or {}
        if pr.get("tiene_rutina"):
            lineas.append(f"• Práctica en casa: {ad.get('dias_con_practica', 0)} de 14 días"
                          + (f", última {pr['ultima_practica']}" if pr.get("ultima_practica") else ""))
    except Exception:
        pass
    return "\n".join(lineas)


def previas_pendientes(margen_min: int = 40) -> list:
    """Turnos que empiezan en los próximos `margen_min` minutos y todavía no se avisaron."""
    ahora = _ahora()
    ag = h_agenda(ahora.date().isoformat(), ahora.date().isoformat())
    _CACHE_CONFIG.pop("previas_enviadas", None)
    enviadas = config_leer("previas_enviadas") or {}
    ya = set(enviadas.get(ahora.date().isoformat(), []))
    salida = []
    for t in ag["turnos"]:
        if t.get("estado") == "cancelado" or t["turno_id"] in ya:
            continue
        ti = a_ar(f"{ahora.date().isoformat()}T{t['cuando'][-5:]}:00-03:00")
        falta = (ti - ahora).total_seconds() / 60
        if 0 <= falta <= margen_min:
            t["fecha_hora"] = ti.isoformat()
            salida.append((t, int(round(falta))))
    return salida


def marcar_previa(turno_id: str) -> None:
    hoy = _ahora().date().isoformat()
    enviadas = config_leer("previas_enviadas") or {}
    config_guardar("previas_enviadas", {hoy: list(set(enviadas.get(hoy, [])) | {turno_id})})


def h_tratamiento(paciente_id: str) -> dict:
    """Sesiones del tratamiento clínico numeradas, con asistencia."""
    from tratamiento import etiqueta, tratamiento_paciente
    tr = tratamiento_paciente(paciente_id)
    plan = tr["actual"]["plan"]
    return {"paciente": _nombre_paciente(paciente_id), "resumen": tr["actual"],
            "sesiones_previas_a_la_app": tr.get("previas"),
            "sesiones": [{"turno_id": x["turno_id"], "cuando": _txt_fecha(x["fecha_hora"]),
                          "tipo": TIPO_TURNO.get(x["tipo"], x["tipo"]), "sesion": etiqueta(x, plan),
                          "condicion": x["condicion"]} for x in tr["sesiones"]][-20:]}


def _sesion_objetivo(paciente_id: str, turno_id: str = ""):
    """(sesión elegida, tratamiento): la del turno pedido, o la de hoy / la última pasada."""
    from tratamiento import tratamiento_paciente
    tr = tratamiento_paciente(paciente_id)
    ses = [x for x in tr["sesiones"] if x.get("numero")]
    if turno_id:
        return next((x for x in ses if x["turno_id"] == turno_id), None), tr
    hoy = _ahora().date()
    pasadas = [x for x in ses if a_ar(x["fecha_hora"]).date() <= hoy]
    return ((pasadas or ses)[-1] if ses else None), tr


def p_fijar_sesion(paciente_id: str, numero: int, turno_id: str = "", plan: int = 0) -> dict:
    from tratamiento import etiqueta
    s, tr = _sesion_objetivo(paciente_id, turno_id)
    if not s:
        return {"error": "No encontré esa sesión (sin sesiones clínicas, o el turno está cancelado, es una "
                         "falta o una clase de canto)."}
    if s["ciclo"] > 0:
        return {"error": "Ese turno viene después de una evaluación registrada: su número ya se calcula solo "
                         f"({etiqueta(s, tr['actual']['plan'])})."}
    try:
        numero = int(numero)
        assert numero >= 1
    except Exception:
        return {"error": "numero debe ser un número de sesión (1, 2, 3…)."}
    extra = f" y el plan en {int(plan)} sesiones" if plan else ""
    return {"resumen": f"Dejar sentado que el turno del {_fecha_txt(s['fecha_hora'])} de "
                       f"{_nombre_paciente(paciente_id)} es la sesión {numero}{extra}. Las demás se recalculan."}


def e_fijar_sesion(paciente_id: str, numero: int, turno_id: str = "", plan: int = 0) -> dict:
    from tratamiento import fijar_numero, guardar_datos_paciente
    s, _tr = _sesion_objetivo(paciente_id, turno_id)
    fijar_numero(paciente_id, s["turno_id"], int(numero))
    if plan:
        guardar_datos_paciente(paciente_id, plan=int(plan))
    r = h_tratamiento(paciente_id)["resumen"]
    return {"texto": f"✅ Listo. Va por la sesión {r['ultima_numero']} de {r['plan']}"
                     + (f"; quedan {r['restantes']}." if r.get("restantes") is not None else ".")}


HERRAMIENTAS.update({
    "audios_recientes": (h_audios_recientes, "Análisis acústicos del paciente en orden (audios de WhatsApp, "
                                             "consultorio): para ver la evolución semana a semana. args: {paciente_id}"),
    "tratamiento": (h_tratamiento, "Sesiones del tratamiento clínico de un paciente: número de sesión (la "
                                   "evaluación va aparte y después vienen en general 8 de tratamiento), asistió/faltó/canceló/sin confirmar. "
                                   "args: {paciente_id}"),
    "huecos_libres": (h_huecos, "Horarios libres de la agenda según el horario de atención, turnos y bloqueos "
                                "(también lista los bloqueos con su bloqueo_id). args: {desde?, hasta?: como "
                                "los dijo Matías, duracion_min?: 45}"),
    "horario_atencion": (h_horario, "Días y horas en que atiende Matías. args: {}"),
})


def h_sugerir_ejercicios(paciente_id: str = "", caso: str = "") -> dict:
    """Ejercicios del banco sugeridos para un paciente o un caso descripto, con justificación,
    dosis, precauciones y fuente. Al modelo van datos sin nombre ni contacto (ver ejercicios_bot)."""
    import ejercicios_bot as EB
    if paciente_id:
        datos = EB.datos_paciente(_sb(), paciente_id)
        extra = EB.limpiar_texto(caso, "")
        if extra and not datos.get("error"):
            datos["caso"]["nota_de_matias"] = extra
            datos["diagnostico"] += " . " + extra
            datos["fuentes"]["tu mensaje"] = extra
    elif str(caso or "").strip():
        datos = EB.datos_caso_libre(caso)
    else:
        return {"error": "Falta el paciente o la descripción del caso."}
    # El texto ya viene armado (fuentes del banco): se manda tal cual, sin reescribir.
    return {"mensaje_final": EB.sugerir(datos)["texto"]}


HERRAMIENTAS["sugerir_ejercicios"] = (
    h_sugerir_ejercicios,
    "Sugiere ejercicios del Cuadernillo para un diagnóstico, con justificación, dosis, precauciones y fuente. "
    "args: {paciente_id?: de buscar_paciente, caso?: el diagnóstico y los datos que contó Matías}. Usala cuando "
    "pida ejercicios para un paciente o un cuadro; su respuesta se le manda tal cual.")
ACCIONES.update({
    "bloquear_horario": (p_bloquear, e_bloquear,
                         "Bloquea la agenda (vacaciones, congreso, trámite). args: {fecha, desde?: hora, hasta?: "
                         "hora, fecha_hasta?: para varios días, motivo?}. Sin horas = el día entero."),
    "quitar_bloqueo": (p_desbloquear, e_desbloquear, "Quita un bloqueo. args: {bloqueo_id} (de huecos_libres)."),
    "fijar_horario": (p_horario, e_horario,
                      "Cambia el horario de atención. args: {dias: lista ('lunes','miércoles' o 'lunes a viernes'), "
                      "desde?, hasta?}. Sin horas = no atiende esos días."),
    "agendar_fijo": (p_agendar_fijo, e_agendar_fijo,
                     "Turno fijo semanal: agenda el mismo día y hora varias semanas. args: {paciente_id, fecha: "
                     "primera fecha como la dijo Matías, hora, semanas?: 4 (máx. 24), duracion_min?, tipo?, "
                     "modalidad?, motivo?}"),
    "fijar_sesion": (p_fijar_sesion, e_fijar_sesion,
                     "Deja sentado en qué número de sesión va un paciente que ya venía antes de la app "
                     "(«Carla hoy hizo la 4ª»). args: {paciente_id, numero, turno_id?: por defecto el de hoy "
                     "o el último, plan?: total de sesiones si no son 8}"),
    "registrar_evolucion": (p_evolucion, e_evolucion,
                            "Guarda la evolución de la sesión (lo que Matías dicta al terminar) en el turno de hoy "
                            "o de los últimos 3 días y lo marca realizado. args: {paciente_id, texto, turno_id?, "
                            "marcar_realizado?: true}. Ordená el dictado sin inventar, con estas líneas si hay "
                            "datos: «Trabajado:», «Respuesta:», «Indicaciones para casa:», «Próxima sesión:»."),
})


# ─── Turnos mal cargados desde Fonoar ─────────────────────────────────

_TABLAS_FICHA = (("anamnesis", "paciente_id"), ("evaluaciones_clinicas", "paciente_id"),
                 ("analisis_acusticos", "paciente_id"), ("autoevaluaciones", "paciente_id"),
                 ("archivos_paciente", "paciente_id"), ("practicas", "paciente_id"),
                 ("companion_sessions", "patient_id"))


def _ficha_vacia(pid: str) -> bool:
    """True solo si se pudo comprobar que la ficha no tiene datos clínicos."""
    try:
        return not any(_sb().table(t).select("id").eq(c, pid).limit(1).execute().data for t, c in _TABLAS_FICHA)
    except Exception:
        return False


def _ficha_provisoria(pid: str, turno_id: str) -> str:
    """Nombre de la ficha si la creó la importación sin nombre completo («Javier»), está
    vacía y no tiene otros turnos: se puede archivar. "" si hay cualquier duda."""
    from agenda_fonoar import es_bloqueado, nombre_incompleto
    try:
        p = (_sb().table("pacientes").select("*").eq("id", pid).execute().data or [{}])[0]
        nombre = p.get("nombre_completo") or p.get("nombre") or ""
        automatica = (p.get("origen") == "agenda_fonoar"
                      or str(p.get("notas_iniciales") or "").startswith("Alta automática desde la agenda de Fonoar"))
        if not automatica or p.get("activo") is False or not (nombre_incompleto(nombre) or es_bloqueado(nombre)):
            return ""
        otros = [t for t in _sb().table("turnos").select("id").eq("paciente_id", pid).execute().data or []
                 if t.get("id") != turno_id]
        return nombre if not otros and _ficha_vacia(pid) else ""
    except Exception:
        return ""


def _horario_corregido(t: dict, fecha: str, hora: str) -> str:
    dt = a_ar(t["fecha_hora"])
    return _fecha_hora(fecha or dt.date().isoformat(), hora or f"{dt:%H:%M}")


def p_corregir_paciente(turno_id: str, paciente_id: str, fecha: str = "", hora: str = "") -> dict:
    t = _turno(turno_id)
    if not t:
        return {"error": "Turno inexistente: consultá la agenda para obtener el turno_id."}
    nombre = _nombre_paciente(paciente_id)
    if not nombre:
        return {"error": "Paciente inexistente: buscalo primero con buscar_paciente."}
    if t.get("paciente_id") == paciente_id:
        return {"error": "Ese turno ya es de ese paciente; para cambiar el horario usá reprogramar_turno."}
    viejo = (t.get("pacientes") or {}).get("nombre_completo") or "sin nombre"
    texto = f"El turno de «{viejo}» del {_cuando_largo(t['fecha_hora'])} pasa a ser de {nombre}"
    fh = _horario_corregido(t, fecha, hora)
    if a_ar(fh) != a_ar(t["fecha_hora"]):
        texto += f", el {_cuando_largo(fh)}"
        choques = _superpuestos(fh, int(t.get("duracion_min") or 45), excluir=turno_id)
        if choques:
            texto += f".\n⚠️ Se superpone con: {', '.join(choques)}"
    texto += "."
    if t.get("estado") == "completado" or "Evolución" in (t.get("notas") or ""):
        texto += f"\n⚠️ Ese turno ya tiene la sesión registrada: queda en la ficha de {nombre}."
    dia = dia_ar(fh)
    otros = [x for x in (_sb().table("turnos").select("id, fecha_hora, estado").eq("paciente_id", paciente_id)
                         .gte("fecha_hora", f"{dia}T00:00:00-03:00").lte("fecha_hora", f"{dia}T23:59:59-03:00")
                         .execute().data or []) if x.get("id") != turno_id and x.get("estado") != "cancelado"]
    if otros:
        horas = ", ".join(f"{a_ar(x['fecha_hora']):%H:%M}" for x in otros)
        texto += f"\n⚠️ {nombre} ya tiene otro turno ese día a las {horas}: sigue en pie, decime si lo cancelo."
    if _ficha_provisoria(t.get("paciente_id"), turno_id):
        texto += f"\nArchivo la ficha provisoria «{viejo}», que está vacía."
    return {"resumen": texto}


def e_corregir_paciente(turno_id: str, paciente_id: str, fecha: str = "", hora: str = "") -> dict:
    t = _turno(turno_id)
    if not t:
        raise ValueError("ese turno ya no existe")
    viejo_id = t.get("paciente_id")
    provisoria = _ficha_provisoria(viejo_id, turno_id)
    fh = _horario_corregido(t, fecha, hora)
    cambia_hora = a_ar(fh) != a_ar(t["fecha_hora"])
    sb = _sb()
    sb.table("turnos").update({"paciente_id": paciente_id}).eq("id", turno_id).execute()
    fila = (sb.table("turnos").select("*").eq("id", turno_id).execute().data or [{}])[0]
    if cambia_hora or fila.get("google_event_id"):
        from agenda_fonoar import nota_movida
        _actualizar_turno(turno_id, fecha_hora=fh,  # también actualiza el evento de Google
                          **({"notas": nota_movida(fila["notas"])} if cambia_hora and fila.get("notas") else {}))
    texto = f"✅ Corregido: {_nombre_paciente(paciente_id)}, {_cuando_largo(fh)}."
    if provisoria:
        sb.table("pacientes").update({"activo": False}).eq("id", viejo_id).execute()
        texto += f" Archivé la ficha provisoria «{provisoria}»."
    return {"texto": texto}


def _falsos_bloqueados() -> list:
    """Pacientes «Bloqueado» que creó la importación, sin datos clínicos, con sus turnos activos."""
    from agenda_fonoar import es_bloqueado
    out = []
    for p in _sb().table("pacientes").select("*").limit(5000).execute().data or []:
        nombre = p.get("nombre_completo") or p.get("nombre") or ""
        if p.get("activo") is False or not es_bloqueado(nombre) or not _ficha_vacia(p["id"]):
            continue
        turnos = [t for t in _sb().table("turnos").select("*").eq("paciente_id", p["id"]).execute().data or []
                  if t.get("estado") != "cancelado"]
        out.append({"id": p["id"], "nombre": nombre, "turnos": turnos})
    return out


def p_limpiar_bloqueados() -> dict:
    falsos = _falsos_bloqueados()
    if not falsos:
        return {"error": "No hay pacientes «Bloqueado» para limpiar."}
    n = sum(len(f["turnos"]) for f in falsos)
    return {"resumen": f"Limpiar la agenda: archivar {len(falsos)} ficha(s) que no son pacientes "
                       f"({', '.join(f['nombre'] for f in falsos)[:300]}) y cancelar sus {n} turno(s). "
                       "Los horarios que todavía no pasaron quedan bloqueados."}


def e_limpiar_bloqueados() -> dict:
    falsos, sb = _falsos_bloqueados(), _sb()
    nuevos = [{"id": secrets.token_hex(3), "inicio": a_ar(t["fecha_hora"]).isoformat(),
               "fin": (a_ar(t["fecha_hora"]) + timedelta(minutes=int(t.get("duracion_min") or 30))).isoformat(),
               "motivo": "Bloqueado en la agenda de Fonoar"}
              for f in falsos for t in f["turnos"] if a_ar(t["fecha_hora"]) > _ahora()]
    if nuevos:
        config_guardar("bloqueos", _bloqueos() + nuevos)
    for f in falsos:
        for t in f["turnos"]:
            sb.table("turnos").update({"estado": "cancelado"}).eq("id", t["id"]).execute()
        sb.table("pacientes").update({"activo": False}).eq("id", f["id"]).execute()
    return {"texto": f"✅ Listo: archivé {len(falsos)} ficha(s) falsa(s) y dejé {len(nuevos)} horario(s) bloqueado(s)."}


def _clinico(pid: str) -> dict:
    p = (_sb().table("pacientes").select("*").eq("id", pid).execute().data or [{}])[0]
    return p if p.get("id") and p.get("tipo_atencion") != "canto" else {}


def p_estado_paciente(paciente_id: str, estado: str, motivo: str = "") -> dict:
    from estado_paciente import ESTADOS as EP, resumen_paciente
    if estado not in EP:
        return {"error": f"estado debe ser uno de {list(EP)}."}
    p = _clinico(paciente_id)
    if not p:
        return {"error": "Paciente inexistente o alumno de canto: buscalo con buscar_paciente."}
    r = resumen_paciente(paciente_id, _sb())
    texto = f"Pasar a {p.get('nombre_completo')} de «{r['nombre_estado']}» a «{EP[estado]}»"
    if motivo:
        texto += f" ({str(motivo).strip()[:200]})"
    if estado == "reevaluacion" and r["estado"] != "reevaluacion":
        texto += ". La cuenta de sesiones arranca de nuevo desde hoy"
    return {"resumen": texto + "."}


def e_estado_paciente(paciente_id: str, estado: str, motivo: str = "") -> dict:
    from estado_paciente import fijar_estado
    r = fijar_estado(paciente_id, estado, motivo, _sb())
    return {"texto": f"✅ {_nombre_paciente(paciente_id)}: {r['nombre_estado']}."}


def p_completar_datos(paciente_id: str, **datos) -> dict:
    from estado_paciente import DATOS, limpiar_datos
    p = _clinico(paciente_id)
    if not p:
        return {"error": "Paciente inexistente o alumno de canto: buscalo con buscar_paciente."}
    try:
        limpios = limpiar_datos(datos)
    except ValueError as e:
        return {"error": str(e)}
    if not limpios:
        return {"error": f"No hay ningún dato para guardar. Campos: {list(DATOS)}."}
    lineas = []
    for c, v in limpios.items():
        antes = str(p.get(c) or "").strip()
        ver = "/".join(reversed(v.split("-"))) if c == "fecha_nacimiento" else v
        lineas.append(f"• {DATOS[c]}: {ver}"
                      + (f" (⚠️ reemplaza «{antes}»)" if antes and antes != v and not antes.startswith("SD-") else ""))
    return {"resumen": f"Guardar en la ficha de {p.get('nombre_completo')}:\n" + "\n".join(lineas)}


def e_completar_datos(paciente_id: str, **datos) -> dict:
    from estado_paciente import DATOS, guardar_datos
    r = guardar_datos(paciente_id, datos, sb=_sb())
    faltan = [DATOS[c] for c in r["faltan"]]
    return {"texto": f"✅ Guardado en la ficha de {_nombre_paciente(paciente_id)}."
                     + (f" Todavía falta: {', '.join(faltan)}." if faltan else " No falta ningún dato.")}


def _dia_pasado(texto) -> str:
    """Fecha ya ocurrida, como la dijo: «10/12» o «el lunes» son los últimos, no los próximos."""
    from fechas import resolver_fecha
    d, hoy = resolver_fecha(texto), _ahora().date()
    if d > hoy:
        d = d.replace(year=d.year - 1) if re.search(r"\d", str(texto)) else d - timedelta(days=7)
    return d.isoformat()


def _edicion(datos: dict) -> dict:
    out = {}
    for k in ("estado", "motivo", "desde", "evaluada_por", "fecha_evaluacion", "fecha_inicio", "hechas", "plan"):
        v = datos.get(k)
        if v is None or v == "":
            continue
        if str(v).strip().lower() in ("automatico", "automático"):
            out[k] = ""
        else:
            out[k] = _dia_pasado(v) if k in ("desde", "fecha_evaluacion", "fecha_inicio") else v
    return out


def _dd(iso) -> str:
    return a_ar(iso).strftime("%d/%m/%Y") if iso else "sin fecha"


def p_corregir_seguimiento(paciente_id: str, **datos) -> dict:
    from estado_paciente import calcular_edicion
    p = _clinico(paciente_id)
    if not p:
        return {"error": "Paciente inexistente o alumno de canto: buscalo con buscar_paciente."}
    datos = _edicion(datos)
    if "desde" in datos and "estado" not in datos:
        return {"error": "Decime también a qué estado corresponde esa fecha."}
    try:
        _, r = calcular_edicion(paciente_id, datos, _sb())
    except ValueError as e:
        return {"error": str(e)}
    s = r["sesiones"]
    return {"resumen": f"Corregir el seguimiento de {p.get('nombre_completo')}. Queda así:\n"
                       f"• Estado: {r['nombre_estado']}{' (automático)' if r['automatico'] else ''}\n"
                       f"• Evaluación: {('la hizo ' + r['evaluada_por']) if r['evaluada_por'] else _dd(r['ultima_evaluacion'])}\n"
                       f"• Inicio del tratamiento: {_dd(r['inicio_tratamiento'])}\n"
                       f"• Sesiones: {s['hechas']} de {s['plan']}"}


def e_corregir_seguimiento(paciente_id: str, **datos) -> dict:
    from estado_paciente import editar_seguimiento
    editar_seguimiento(paciente_id, _edicion(datos), _sb())
    return {"texto": f"✅ Corregido el seguimiento de {_nombre_paciente(paciente_id)}."}


TIPOS_CORREGIBLES = {"evaluacion": ("evaluacion", "Evaluación"), "tratamiento": ("terapia", "Tratamiento"),
                     "control": ("control", "Control"), "apto": ("evaluacion", "Apto fonoaudiológico")}


def p_tipo_turno(turno_id: str, tipo: str) -> dict:
    t = _turno(turno_id)
    if not t:
        return {"error": "Turno inexistente: consultá la agenda para obtener el turno_id."}
    if tipo not in TIPOS_CORREGIBLES:
        return {"error": f"tipo debe ser uno de {list(TIPOS_CORREGIBLES)}"}
    return {"resumen": f"Corregir el turno de {(t.get('pacientes') or {}).get('nombre_completo')} del "
                       f"{_cuando_largo(t['fecha_hora'])}: es {TIPOS_CORREGIBLES[tipo][1].lower()}."}


def e_tipo_turno(turno_id: str, tipo: str) -> dict:
    t, motivo = TIPOS_CORREGIBLES[tipo]
    _actualizar_turno(turno_id, tipo=t, motivo=motivo)
    return {"texto": f"✅ Listo: ese turno es {motivo.lower()}."}


CAMPOS_FICHA = {"nombre_completo": "nombre", "sexo": "sexo", "centro": "lugar", "derivador": "derivador"}


def _campos_ficha(datos: dict) -> dict:
    out = {k: " ".join(str(datos.get(k) or "").split())[:200] for k in CAMPOS_FICHA if datos.get(k)}
    if not out:
        raise ValueError("¿Qué corrijo de la ficha? Puedo cambiar nombre, sexo, lugar o derivador.")
    if out.get("centro") and out["centro"] not in NOMBRE_CENTRO:
        raise ValueError(f"centro debe ser uno de {list(NOMBRE_CENTRO)}")
    if out.get("sexo") and out["sexo"] not in ("masculino", "femenino"):
        raise ValueError("sexo: masculino o femenino")
    if out.get("nombre_completo") and len(out["nombre_completo"].split()) < 2:
        raise ValueError("Decime nombre y apellido.")
    return out


def p_corregir_ficha(paciente_id: str, **datos) -> dict:
    p = (_sb().table("pacientes").select("*").eq("id", paciente_id).execute().data or [{}])[0]
    if not p.get("id"):
        return {"error": "Paciente inexistente: buscalo con buscar_paciente."}
    ver = lambda c, v: NOMBRE_CENTRO.get(v, v) if c == "centro" else v  # noqa: E731
    lineas = [f"• {CAMPOS_FICHA[c]}: «{ver(c, p.get(c)) or 'vacío'}» → «{ver(c, v)}»" for c, v in _campos_ficha(datos).items()]
    return {"resumen": f"Corregir la ficha de {p.get('nombre_completo')}:\n" + "\n".join(lineas)}


def e_corregir_ficha(paciente_id: str, **datos) -> dict:
    c = _campos_ficha(datos)
    if c.get("nombre_completo"):
        c["nombre"] = c["nombre_completo"]
    _sb().table("pacientes").update(c).eq("id", paciente_id).execute()
    return {"texto": f"✅ Ficha corregida: {_nombre_paciente(paciente_id)}."}


def p_archivar_paciente(paciente_id: str, reactivar: bool = False) -> dict:
    nombre = _nombre_paciente(paciente_id)
    if not nombre:
        return {"error": "Paciente inexistente: buscalo con buscar_paciente."}
    return {"resumen": f"Volver a poner a {nombre} en la lista de pacientes." if reactivar else
            f"Archivar a {nombre}: sale de la lista y se conserva todo."}


def e_archivar_paciente(paciente_id: str, reactivar: bool = False) -> dict:
    _sb().table("pacientes").update({"activo": bool(reactivar)}).eq("id", paciente_id).execute()
    return {"texto": f"✅ {_nombre_paciente(paciente_id)}: {'de nuevo en la lista' if reactivar else 'archivado'}."}


def h_notas_sesiones(paciente_id: str) -> dict:
    from notas_sesion import listar
    r = listar(paciente_id, _sb())
    return {"paciente": r["paciente"],
            "grabaciones_sin_sesion_registrada": [_dd(g["fecha"]) for g in r["grabaciones_sin_turno"][:5]], "sesiones": [
        {k: s[k] for k in ("turno_id", "fecha_hora", "etiqueta", "condicion", "notas")} for s in r["sesiones"][:15]]}


def _sesion_pasada(paciente_id: str, fecha: str, hora: str = "") -> tuple:
    from fechas import resolver_hora
    from notas_sesion import hora_habitual
    h = resolver_hora(hora) if str(hora or "").strip() else hora_habitual(paciente_id, _sb())
    if not h:
        raise ValueError("¿A qué hora fue?")
    return _dia_pasado(fecha), h


def p_agregar_sesion(paciente_id: str, fecha: str, hora: str = "", tipo: str = "tratamiento", nota: str = "") -> dict:
    from notas_sesion import validar_sesion
    p = _clinico(paciente_id)
    if not p:
        return {"error": "Paciente inexistente o alumno de canto: buscalo con buscar_paciente."}
    try:
        cuando, (_t, motivo) = validar_sesion(paciente_id, *_sesion_pasada(paciente_id, fecha, hora), tipo, _sb())
    except ValueError as e:
        return {"error": str(e)}
    return {"resumen": f"Registrar una sesión que faltaba de {p.get('nombre_completo')}: {_cuando_largo(cuando)}, "
                       f"{motivo.lower()}, asistió{'' if hora else ' (la hora es la de su último turno)'}."
                       + (f"\nNota: {str(nota).strip()[:1500]}" if str(nota or "").strip() else "")}


def e_agregar_sesion(paciente_id: str, fecha: str, hora: str = "", tipo: str = "tratamiento", nota: str = "") -> dict:
    from notas_sesion import agregar_sesion
    agregar_sesion(paciente_id, *_sesion_pasada(paciente_id, fecha, hora), tipo, nota, "bot", _sb())
    return {"texto": f"✅ Sesión registrada para {_nombre_paciente(paciente_id)}."}


def h_borrador_nota(paciente_id: str) -> dict:
    """Nota sugerida desde la última grabación transcripta. No guarda nada."""
    from notas_sesion import _grabaciones, borrador
    grab = [g for g in _grabaciones(paciente_id, _sb()) if g["transcripta"]]  # la más nueva primero
    if not grab:
        return {"error": "Ese paciente no tiene grabaciones transcriptas."}
    return {"grabacion": _dd(grab[0]["fecha"]), **borrador(paciente_id, grab[0]["id"], _sb()),
            "aviso": "Es un borrador: mostráselo y guardalo solo si Matías lo aprueba."}


def _nota_actual(paciente_id: str, turno_id: str, indice, empieza: str) -> str:
    from notas_sesion import listar
    s = next((x for x in listar(paciente_id, _sb())["sesiones"] if x["turno_id"] == turno_id), None)
    n = next((x for x in (s or {}).get("notas", []) if x["indice"] == int(indice)), None)
    if not n or not str(empieza or "").strip() or not n["texto"].startswith(str(empieza).strip()[:40]):
        raise ValueError("No encuentro esa nota o cambió: volvé a leer notas_sesiones.")
    if n["origen"] == "agenda":
        raise ValueError("Eso lo escribió la agenda: agregá una nota aparte con anotar_turno.")
    return n["texto"]


def p_corregir_nota(paciente_id: str, turno_id: str, indice, empieza: str, texto: str) -> dict:
    antes = _nota_actual(paciente_id, turno_id, indice, empieza)
    if not str(texto or "").strip():
        return {"error": "La nota no puede quedar vacía: la historia clínica no se borra."}
    return {"resumen": f"Corregir la nota de {_nombre_paciente(paciente_id)} del "
                       f"{_cuando_largo(_turno(turno_id)['fecha_hora'])}.\nAntes: {antes}\nQueda: {str(texto).strip()}"}


def e_corregir_nota(paciente_id: str, turno_id: str, indice, empieza: str, texto: str) -> dict:
    from notas_sesion import editar
    editar(paciente_id, turno_id, int(indice), texto, _nota_actual(paciente_id, turno_id, indice, empieza), _sb())
    return {"texto": "✅ Nota corregida."}


HERRAMIENTAS["notas_sesiones"] = (h_notas_sesiones, "Notas del paciente sesión por sesión (con turno_id e indice de "
                                                    "cada nota). args: {paciente_id}")
HERRAMIENTAS["borrador_nota"] = (h_borrador_nota, "Arma un borrador de nota desde la última grabación del paciente. "
                                                  "Mostralo; si lo aprueba, guardalo con registrar_evolucion o "
                                                  "anotar_turno. args: {paciente_id}")
ACCIONES.update({
    "corregir_seguimiento": (p_corregir_seguimiento, e_corregir_seguimiento,
                             "Corrige a mano lo que la app calculó mal (error de la agenda): args: {paciente_id, "
                             "fecha_evaluacion?, fecha_inicio? (inicio del tratamiento), hechas? (sesiones hechas "
                             "hasta hoy), plan? (total), estado?: 'evaluacion'|'tratamiento'|'reevaluacion'|'apto'|"
                             "'alta', desde? (fecha de ese estado), motivo?, evaluada_por? (quién la evaluó, si llegó "
                             "derivada por un colega directo a tratamiento)}. Fechas COMO LAS DIJO. 'automatico' en "
                             "un campo lo devuelve al cálculo automático. Solo los campos que él nombró."),
    "agregar_sesion": (p_agregar_sesion, e_agregar_sesion,
                       "Registra una sesión YA HECHA que no vino en la agenda («a Claudia la vi el miércoles y no "
                       "figura»). args: {paciente_id, fecha: COMO LA DIJO, hora?: vacía = la de su último turno, tipo?: "
                       "'tratamiento'|'evaluacion'|'control'|'apto', nota?}. Para una fecha futura usá agendar_turno."),
    "tipo_turno": (p_tipo_turno, e_tipo_turno, "Corrige qué es UN turno: args: {turno_id, tipo: "
                                               f"uno de {list(TIPOS_CORREGIBLES)}}}"),
    "corregir_ficha": (p_corregir_ficha, e_corregir_ficha,
                       "Corrige nombre, sexo, lugar o derivador de una ficha. args: {paciente_id, nombre_completo?, "
                       "sexo?: 'masculino'|'femenino', centro?: 'fonoar_la_plata'|'due_brandsen'|'virtual'|'otro', "
                       "derivador?}. Para DNI, teléfono, email, etc. usá completar_datos."),
    "archivar_paciente": (p_archivar_paciente, e_archivar_paciente,
                          "Saca a un paciente de la lista conservando todo, o lo vuelve a poner. args: {paciente_id, "
                          "reactivar?: true} (los archivados salen en 'archivados' de buscar_paciente)."),
    "corregir_nota": (p_corregir_nota, e_corregir_nota,
                      "Corrige una nota ya guardada. args: {paciente_id, turno_id, indice, empieza: primeras palabras "
                      "EXACTAS de la nota actual, texto: la nota completa corregida} (de notas_sesiones)."),
})


def p_borrar_paciente(paciente_id: str) -> dict:
    from borrar_errores import motivo_no, revisar
    try:
        r = revisar(paciente_id, _sb())
    except HTTPException as e:
        return {"error": str(e.detail)}
    if not r["se_puede_borrar"]:
        return {"error": motivo_no(r)}
    datos = f" Ojo: tiene cargado {', '.join(r['datos'])}." if r["datos"] else ""
    return {"resumen": f"BORRAR a «{r['nombre']}» porque no es un paciente, con sus {r['turnos']} turno(s). No se puede "
                       f"deshacer. No tiene nada clínico cargado.{datos} Si Fonoar lo vuelve a mandar, no lo cargo."}


def e_borrar_paciente(paciente_id: str) -> dict:
    from borrar_errores import borrar_paciente
    return {"texto": f"✅ Borré a «{borrar_paciente(paciente_id, _sb())['nombre']}» y sus turnos."}


def p_borrar_turno(turno_id: str) -> dict:
    from borrar_errores import turno_protegido
    t = _turno(turno_id)
    if not t:
        return {"error": "Turno inexistente: consultá la agenda para obtener el turno_id."}
    motivo = turno_protegido(t, _sb())
    if motivo:
        return {"error": motivo}
    return {"resumen": f"BORRAR el turno de {(t.get('pacientes') or {}).get('nombre_completo')} del "
                       f"{_cuando_largo(t['fecha_hora'])}, que se cargó por error. No se puede deshacer. El paciente queda."}


def e_borrar_turno(turno_id: str) -> dict:
    from borrar_errores import borrar_turno
    borrar_turno(turno_id, _sb())
    return {"texto": "✅ Turno borrado."}


ACCIONES.update({
    "borrar_mal_cargado": (p_borrar_paciente, e_borrar_paciente,
                           "«Borrá eso, no es un paciente»: borra una ficha creada por error y sus turnos. Solo si "
                           "está vacía. args: {paciente_id}. No la uses para un paciente real que dejó de venir."),
    "borrar_turno": (p_borrar_turno, e_borrar_turno,
                     "Borra UN turno cargado por error (no existió). Si el paciente canceló o faltó usá estado_turno. "
                     "args: {turno_id}"),
    "estado_paciente": (p_estado_paciente, e_estado_paciente,
                        "Cambia el estado de un paciente clínico. args: {paciente_id, estado: 'evaluacion'|"
                        "'tratamiento'|'reevaluacion' (volvió después de un alta: lo mandó el otorrino, lo operaron, "
                        "retoma)|'apto' (apto fonoaudiológico, una sola sesión)|'alta', motivo?: en sus palabras}"),
    "completar_datos": (p_completar_datos, e_completar_datos,
                        "Completa datos personales del paciente que Matías DICTÓ. args: {paciente_id, dni?, "
                        "fecha_nacimiento?: día/mes/año, telefono?, email?, obra_social?, ocupacion?}. Solo lo que "
                        "dijo; si un número o un email no quedó claro, preguntale. Lo que falta está en "
                        "resumen_paciente ('datos_que_faltan')."),
    "corregir_paciente_turno": (p_corregir_paciente, e_corregir_paciente,
                                "El turno está a nombre de otro o de alguien mal cargado («el Javier de las 14 es "
                                "Ferreyra Javier»): lo pasa al paciente correcto y, si hace falta, cambia el horario. "
                                "args: {turno_id (de agenda), paciente_id: el correcto (de buscar_paciente), "
                                "fecha?: como la dijo, hora?: como la dijo}"),
    "limpiar_bloqueados": (p_limpiar_bloqueados, e_limpiar_bloqueados,
                           "Saca de la agenda los pacientes falsos «Bloqueado» que vinieron de Fonoar. args: {}"),
})


# ─── Cerebro ───────────────────────────────────────────────────────────

DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


def _sistema() -> str:
    ahora = _ahora()
    lista = "\n".join(f"- {n}: {d}" for n, (_f, d) in HERRAMIENTAS.items())
    acciones = "\n".join(f"- {n}: {d}" for n, (_p, _e, d) in ACCIONES.items())
    calendario = ", ".join(f"{DIAS[(ahora + timedelta(days=i)).weekday()]} {(ahora + timedelta(days=i)).date().isoformat()}"
                           for i in range(0, 15))
    return (
        f"Sos el {NOMBRE}, el asistente personal de Matías Pérez, fonoaudiólogo especializado en voz "
        "(La Plata, Argentina). Trabajás como una secretaria clínica atenta: cercano y profesional, "
        "en español rioplatense, con respuestas claras y breves para leer en el celular (Telegram, "
        "texto plano, sin Markdown ni tablas; podés usar viñetas con «•»).\n"
        f"Ahora es {DIAS[ahora.weekday()]} {ahora.strftime('%d/%m/%Y %H:%M')} (hora de Argentina).\n"
        f"Próximos días: {calendario}.\n"
        "Centros: Fonoar La Plata (entrega su propio cuadernillo; si el turno es virtual es Fonoar virtual), DUE Brandsen, Virtual particular y Otro lugar.\n"
        "Si un mensaje empieza con «(adjunto pendiente: …)», Matías mandó un archivo: preguntá de qué "
        "paciente o alumno es si no lo dice, y proponé archivar_adjunto (fotos, PDF, informes); para un audio "
        "de un paciente clínico, analizar_audio (tipo_muestra 'vocal' si es una vocal sostenida, 'habla' si "
        "habla o lee): queda en su seguimiento semanal; para un alumno de canto que canta, analizar_canto.\n"
        "Los mensajes que empiezan con «(nota de voz)» son transcripciones automáticas: pueden traer "
        "errores en nombres propios; si un nombre no aparece, buscá por partes o preguntá.\n\n"
        "FECHAS: no calcules fechas ni días de la semana. Pasá a las herramientas y acciones la expresión "
        "tal como la dijo Matías ('el jueves', 'pasado mañana', '26/11'); el sistema la resuelve y en la "
        "respuesta usá el día que te devuelve la herramienta (campo 'desde'/'cuando'), nunca uno propio.\n\n"
        "Reglas:\n"
        "- Usá las herramientas para cualquier dato de la app; NUNCA inventes datos clínicos, fechas, "
        "nombres ni ids. Si un dato no está, decilo.\n"
        "- No diagnostiques: describí lo que muestran los datos (ej. «la F0 subió 2 semitonos») y, si "
        "corresponde, sugerí qué revisar.\n"
        "- Para cambiar datos usá una ACCIÓN: queda propuesta y Matías la confirma con un botón. Antes, "
        "conseguí los ids reales (buscar_paciente / agenda). Si en un mensaje pide varias cosas, preparalas "
        f"todas (hasta {MAX_ACCIONES}), una llamada por acción: se confirman juntas con un solo botón.\n"
        "- Trabajá como un secretario que entiende a la primera: Matías habla suelto ('pasá a Juan al jueves', "
        "'cancelá lo de la tarde', 'anotale que trajo el informe'). Deducí lo que puedas de la agenda y de la "
        "charla (por ejemplo 'el de las 18' = el turno de esa hora; 'a ella' = la paciente de la que venían "
        "hablando) y preguntá solo lo que de verdad falta, todo en una sola pregunta.\n"
        "- Para ofrecer horarios o ver si hay lugar usá huecos_libres. Si Matías cuenta cómo le fue en una "
        "sesión (o dicta la evolución), usá registrar_evolucion con el texto ordenado.\n"
        "- Lo que no está en la lista (cuadernillos, informes) se hace "
        "desde la app: decilo.\n"
        "- Si hay varios pacientes o turnos posibles, preguntá cuál, por nombre y horario.\n"
        "- NUNCA le pidas ni le muestres a Matías un ID: no los ve en ningún lado. El turno_id sale de agenda y "
        "el paciente_id de buscar_paciente o agenda; si no los tenés en este mensaje, volvé a consultarlos.\n"
        "- Fonoar a veces manda nombres incompletos («Javier»). Si Matías aclara quién es y el turno ya está en "
        "la agenda, usá corregir_paciente_turno. Si la agenda lo trae en 'sin_identificar', todavía NO tiene "
        "turno: avisalo y, cuando aclare quién es, si ese paciente ya tenía turno ese día a otra hora usá "
        "reprogramar_turno (se lo cambiaron); si no, agendar_turno con esa fecha, hora y duración "
        "(si es de canto, motivo «Clase de canto»). No crees "
        "un paciente nuevo sin nombre y apellido. «Bloqueado» no es un paciente: es un horario que no se toma.\n"
        "- PACIENTES Y ALUMNOS SON COSAS DISTINTAS. Un paciente clínico (voz) es atención fonoaudiológica; "
        "un alumno de canto toma clases (no es paciente, no tiene datos clínicos). En la agenda cada turno "
        "trae 'atencion'. Si Matías pregunta por pacientes, hablá solo de pacientes clínicos y mencioná las "
        "clases de canto aparte, nunca como pacientes. Si la agenda trae 'aviso' (la agenda de Fonoar de "
        "ese día aún no llegó), decilo en vez de afirmar que no hay pacientes.\n"
        "- Tratamiento: en Fonoar EVAL = evaluación (aparte, no es sesión de tratamiento) y TTO = tratamiento; en general son 8 "
        "sesiones. Cada turno clínico trae 'sesion' («sesión 3 de 8», o «3ª registrada» si falta saber "
        "cuántas tuvo antes de la app: preguntalo y usá fijar_sesion). Para marcar asistencia usá "
        "estado_turno (completado = vino, no_asistio = faltó, cancelado = canceló). «Tentativo» = horario guardado "
        "que falta confirmar con el paciente; al confirmarse pasa a programado.\n\n"
        f"Herramientas (lectura):\n{lista}\n\nAcciones (requieren confirmación):\n{acciones}\n\n"
        "Respondé SIEMPRE un único objeto JSON, sin texto fuera de él, con una de estas formas:\n"
        '{"accion": "herramienta", "nombre": "<herramienta o acción>", "args": {...}}\n'
        '{"accion": "responder", "texto": "<mensaje para Matías>"}'
    )


def _claude_json(mensajes: list) -> dict:
    """Claude (si hay ANTHROPIC_API_KEY): entiende mejor órdenes sueltas y encadenadas."""
    import anthropic
    sistema = "\n\n".join(m["content"] for m in mensajes if m["role"] == "system")
    charla = [{"role": m["role"], "content": m["content"]} for m in mensajes if m["role"] in ("user", "assistant")]
    cliente = anthropic.Anthropic(timeout=90.0, max_retries=1)
    resp = cliente.beta.messages.create(
        model=os.environ.get("ASISTENTE_MODELO", "claude-opus-5-5"),
        max_tokens=16000,
        system=sistema,
        messages=charla,
        output_config={"effort": os.environ.get("ASISTENTE_ESFUERZO", "medium")},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError("el modelo no quiso responder")
    texto = "".join(b.text for b in resp.content if b.type == "text")
    return json.loads(re.search(r"\{.*\}", texto, re.DOTALL).group(0))


def _llm_json(mensajes: list) -> dict:
    """JSON del primer proveedor que responda (Claude si está configurado, Groq, Gemini)."""
    errores = []
    if os.environ.get("ANTHROPIC_API_KEY", "").strip():
        try:
            return _claude_json(mensajes)
        except Exception as e:
            errores.append(f"claude: {str(e)[:120]}")
    try:
        from llm_client import groq_chat
        txt, _m = groq_chat(mensajes, temperature=0.2, max_tokens=1800,
                            response_format={"type": "json_object"}, timeout=45)
        return json.loads(re.search(r"\{.*\}", txt, re.DOTALL).group(0))
    except Exception as e:
        errores.append(f"groq: {str(e)[:120]}")
    try:
        from llm_client import gemini_generate, gemini_texto
        texto = "\n\n".join(f"[{m['role']}]\n{m['content']}" for m in mensajes)
        data, _m = gemini_generate([{"text": texto}], {"temperature": 0.2,
                                                        "responseMimeType": "application/json"}, timeout=60)
        return json.loads(re.search(r"\{.*\}", gemini_texto(data), re.DOTALL).group(0))
    except Exception as e:
        errores.append(f"gemini: {str(e)[:120]}")
    raise RuntimeError("Sin modelo disponible: " + " | ".join(errores))


def _resultado_texto(datos) -> str:
    texto = json.dumps(datos, ensure_ascii=False, default=str)
    return texto if len(texto) <= 7000 else texto[:7000] + "…(recortado)"


_PIDE_ID = re.compile(r"\b(?:turno|paciente)_id\b|\bIDs?\b|\bid\s+(?:del?\s+)?(?:turno|paciente)", re.UNICODE)


def pensar(pregunta: str, historial: list = None, llm=None, propuestas: list = None, chat_id: str = "") -> str:
    """Bucle del asistente: decide herramientas hasta poder responder.
    Las acciones no se ejecutan: se validan y se agregan a `propuestas`."""
    llm = llm or _llm_json
    mensajes = [{"role": "system", "content": _sistema()}]
    mensajes += list(historial or [])
    mensajes.append({"role": "user", "content": pregunta})
    corregido = False
    for _ in range(MAX_PASOS):
        decision = llm(mensajes)
        accion = decision.get("accion")
        nombre = decision.get("nombre")
        if accion == "responder" and not corregido and _PIDE_ID.search(str(decision.get("texto") or "")):
            corregido = True
            mensajes.append({"role": "assistant", "content": json.dumps(decision, ensure_ascii=False)})
            mensajes.append({"role": "user", "content":
                             "(sistema) Matías no ve los ID: no se los pidas ni se los muestres. Buscalos vos con "
                             "agenda y buscar_paciente; si hay dudas, preguntá por nombre, día u horario."})
            continue
        if accion == "responder":
            return str(decision.get("texto") or "").strip() or "No tengo una respuesta para eso."
        if accion == "herramienta" and (nombre in HERRAMIENTAS or nombre in ACCIONES):
            args = decision.get("args") or {}
            if nombre in ACCIONES:
                if propuestas is None:
                    resultado = {"error": "Las acciones solo se pueden proponer desde el chat."}
                elif len(propuestas) >= MAX_ACCIONES:
                    resultado = {"error": f"Ya hay {MAX_ACCIONES} acciones preparadas en este mensaje; respondé "
                                          "y el resto lo pide en otro mensaje."}
                else:
                    import inspect
                    args = {k: v for k, v in args.items() if k != "chat_id"}
                    if "chat_id" in inspect.signature(ACCIONES[nombre][0]).parameters:
                        args["chat_id"] = chat_id
                    try:
                        resultado = ACCIONES[nombre][0](**args)
                    except Exception as e:
                        resultado = {"error": f"{type(e).__name__}: {str(e)[:200]}"}
                    if "resumen" in resultado:
                        propuestas.append({"nombre": nombre, "args": args, "resumen": resultado["resumen"]})
                        resultado = {"propuesta": resultado["resumen"], "estado": (
                            f"Preparada ({len(propuestas)} en este mensaje); se ejecuta cuando Matías toque "
                            "Confirmar. Si pidió algo más, preparalo; si no, respondé con una frase breve "
                            "(el detalle y los botones se muestran aparte).")}
            else:
                try:
                    resultado = HERRAMIENTAS[nombre][0](**args)
                except Exception as e:
                    resultado = {"error": f"{type(e).__name__}: {str(e)[:200]}"}
                if isinstance(resultado, dict) and resultado.get("mensaje_final"):
                    return str(resultado["mensaje_final"])
            mensajes.append({"role": "assistant", "content": json.dumps(decision, ensure_ascii=False)})
            mensajes.append({"role": "user", "content": f"Resultado de {nombre}: {_resultado_texto(resultado)}"})
            continue
        mensajes.append({"role": "user", "content":
                         "Formato inválido. Respondé solo con el JSON pedido (herramienta o responder)."})
    if propuestas:
        return "Te dejo lo pedido listo para confirmar."
    return "Me trabé buscando esa información. ¿Me lo preguntás de otra forma?"


def conversar(chat_id: str, texto: str) -> dict:
    """Respuesta para el chat: {"texto", "propuesta"?}."""
    propuestas: list = []
    try:
        respuesta = pensar(texto, list(_hist(chat_id)), propuestas=propuestas, chat_id=chat_id)
    except Exception as e:
        traceback.print_exc()
        respuesta = f"Ahora no puedo consultar el modelo ({str(e)[:120]}). Probá en un rato."
    _hist_agregar(chat_id, {"role": "user", "content": texto},
                  {"role": "assistant", "content": json.dumps({"accion": "responder", "texto": respuesta},
                                                              ensure_ascii=False)})
    out = {"texto": respuesta}
    if propuestas:
        out["propuesta"] = _agrupar(propuestas)
    return out


def _agrupar(propuestas: list) -> dict:
    """Una o varias acciones preparadas → una sola propuesta para confirmar."""
    if len(propuestas) == 1:
        return dict(propuestas[0], acciones=[propuestas[0]])
    resumen = "\n".join(f"{i}. {p['resumen']}" for i, p in enumerate(propuestas, 1))
    return {"acciones": propuestas, "resumen": f"Son {len(propuestas)} cosas:\n{resumen}"}


def proponer(chat_id: str, propuesta: dict, texto: str = "", minutos: int = 30) -> None:
    """Guarda la acción y muestra el detalle con botones Confirmar/Cancelar."""
    pid = secrets.token_hex(3)
    acciones = [{"nombre": a["nombre"], "args": a.get("args") or {}, "resumen": a.get("resumen", "")}
                for a in (propuesta.get("acciones") or [propuesta])]
    _pend_poner(chat_id, {"id": pid, "vence": time.time() + minutos * 60, "resumen": propuesta["resumen"],
                          "acciones": acciones})
    cuerpo = (texto.strip() + "\n\n" if texto.strip() else "") + f"📝 {propuesta['resumen']}"
    _tg("sendMessage", {"chat_id": chat_id, "text": cuerpo[:3900], "disable_web_page_preview": True,
                        "reply_markup": {"inline_keyboard": [[
                            {"text": "✅ Confirmar" if len(acciones) == 1 else f"✅ Confirmar las {len(acciones)}", "callback_data": f"ok:{pid}"},
                            {"text": "✖️ Cancelar", "callback_data": f"no:{pid}"}]]}})


def resolver_pendiente(chat_id: str, confirmar: bool, pid: str = "") -> dict:
    """Ejecuta o descarta la acción pendiente. Devuelve {"texto", "botones"?}."""
    pend = _pend(chat_id)
    if not pend or (pid and pend.get("id") != pid):
        return {"texto": "Esa acción ya no está pendiente."}
    _pend_poner(chat_id, None)
    if pend.get("vence", 0) < time.time():
        return {"texto": "La propuesta venció. Pedímela de nuevo."}
    if not confirmar:
        return {"texto": "Cancelado, no cambié nada."}
    acciones = pend.get("acciones") or [{"nombre": pend.get("nombre"), "args": pend.get("args") or {},
                                         "resumen": pend.get("resumen", "")}]
    textos, botones = [], []
    for i, acc in enumerate(acciones):
        try:
            res = ACCIONES[acc["nombre"]][1](**acc["args"])
        except Exception as e:
            traceback.print_exc()
            detalle = str(getattr(e, "detail", None) or e)[:300]
            falla = f"No se pudo: {detalle}" if len(acciones) == 1 else f"❌ {acc['resumen']}: {detalle}"
            textos.append(falla)
            if i + 1 < len(acciones):
                textos.append("Frené ahí: no hice " + "; ".join(a["resumen"] for a in acciones[i + 1:]) + ".")
            break
        textos.append(res.get("texto", ""))
        botones += res.get("botones") or []
    out = {"texto": "\n\n".join(t for t in textos if t) or "Listo."}
    if botones:
        out["botones"] = botones
    _hist_agregar(chat_id, {"role": "user", "content": f"(confirmó: {pend.get('resumen', '')[:600]})"},
                  {"role": "assistant", "content": json.dumps({"accion": "responder", "texto": out["texto"]},
                                                              ensure_ascii=False)})
    return out


# ─── Notas de voz ──────────────────────────────────────────────────────

VOCABULARIO = ("Fonoaudiología, voz, turno, paciente, F0, VHI-10, GRBAS, RASATI, AVQI, CPPS, jitter, shimmer, "
               "TMF, índice s/z, Fonoar, DUE Brandsen, IOMA, cuadernillo, autoevaluación, anamnesis.")


def _descargar_archivo(file_id: str) -> tuple:
    info = _tg("getFile", {"file_id": file_id})
    if not info.get("ok"):
        raise RuntimeError(f"Telegram no entregó el audio: {info.get('description')}")
    ruta = info["result"]["file_path"]
    if int(info["result"].get("file_size") or 0) > MAX_AUDIO_BYTES:
        raise RuntimeError("el audio supera 20 MB")
    r = httpx.get(f"https://api.telegram.org/file/bot{_token_bot()}/{ruta}", timeout=60)
    r.raise_for_status()
    return r.content, ruta.rsplit("/", 1)[-1] or "nota.oga"


def _whisper_groq(audio: bytes, nombre: str) -> str:
    key = os.environ.get("GROQ_API_KEY", "").strip()
    if not key:
        raise RuntimeError("GROQ_API_KEY no configurada")
    if nombre.endswith(".oga"):
        nombre = nombre[:-4] + ".ogg"  # Groq no reconoce la extensión .oga de Telegram
    errores = []
    for modelo in ("whisper-large-v3-turbo", "whisper-large-v3"):
        try:
            r = httpx.post("https://api.groq.com/openai/v1/audio/transcriptions",
                           headers={"Authorization": f"Bearer {key}"},
                           data={"model": modelo, "language": "es", "temperature": "0",
                                 "prompt": VOCABULARIO, "response_format": "json"},
                           files={"file": (nombre, audio, "audio/ogg")}, timeout=90)
            r.raise_for_status()
            return (r.json().get("text") or "").strip()
        except Exception as e:
            errores.append(f"{modelo}: {str(e)[:100]}")
    raise RuntimeError(" | ".join(errores))


def _transcribir_gemini(audio: bytes, mime: str) -> str:
    import base64
    from llm_client import gemini_generate, gemini_texto
    data, _m = gemini_generate([
        {"text": "Transcribí literalmente esta nota de voz en español rioplatense. Devolvé solo el texto, "
                 f"sin comentarios. Vocabulario posible: {VOCABULARIO}"},
        {"inline_data": {"mime_type": mime or "audio/ogg", "data": base64.b64encode(audio).decode()}},
    ], {"temperature": 0}, timeout=90)
    return gemini_texto(data).strip()


def transcribir(file_id: str, mime: str = "audio/ogg") -> str:
    audio, nombre = _descargar_archivo(file_id)
    errores = []
    for fn in (lambda: _whisper_groq(audio, nombre), lambda: _transcribir_gemini(audio, mime)):
        try:
            texto = fn()
            if texto:
                return texto
        except Exception as e:
            errores.append(str(e)[:150])
    raise RuntimeError("; ".join(errores) or "transcripción vacía")


# ─── Comandos rápidos (sin modelo) ─────────────────────────────────────

AYUDA = (
    "Esto puedo hacer (escribime o mandame un audio):\n"
    "• Agenda: «¿qué tengo el jueves?», «¿cuándo viene Carla?»\n"
    "• Pacientes: «¿cómo viene la F0 de Javier?», «¿practica en casa Laura?»\n"
    "• Autoevaluaciones: «¿quién respondió el VHI-10?»\n"
    "• Pendientes: «¿qué me falta completar esta semana?»\n"
    "• Archivos: mandame una foto, PDF o informe ORL y lo guardo en la ficha (Drive).\n"
    "• Voz: reenviame el audio de un paciente (una /a/ sostenida) y te devuelvo F0, jitter, shimmer, "
    "HNR, CPPS y AVQI, guardado en su ficha.\n"
    "• Pacientes nuevos: «cargá a Ana Gómez, IOMA, docente, viene por Fonoar».\n"
    "• Datos que faltan: «el teléfono de Ana es 221…, nació el 14/3/1985». Estado: «Ana pasa a reevaluación, la operaron».\n"
    "• Acciones (con confirmación): agendar, reprogramar, cancelar o marcar turnos realizados, "
    "anotar en un turno, mandar la autoevaluación, abrir una sala virtual. Varias juntas en un mensaje.\n"
    "• Agenda: «¿qué huecos tengo el jueves?», «bloqueá del 2 al 9 de enero, vacaciones», "
    "«a Juan dejale fijo los martes a las 18», «los sábados no atiendo».\n"
    "• Evolución: al terminar la sesión, dictame cómo le fue («Juan: trabajamos SOVTE, mejoró el ataque, "
    "para casa tubo en agua») y la guardo en su historia.\n"
    "• Ejercicios: «/ejercicios Ana Gómez» (paciente cargado) o «/ejercicios nódulos bilaterales, docente, "
    "GRBAS G2R1B1» (caso libre, sin nombres ni contacto). Te sugiero ejercicios del Cuadernillo con el porqué, "
    "la dosis, las precauciones y la fuente, para que evalúes vos.\n"
    "• Antes de cada turno te mando un resumen del paciente, con lo que falta del protocolo de su centro "
    "(en Fonoar: indicaciones de la evaluación y análisis acústico antes del alta) y botones para marcarlo.\n"
    "• Protocolo: «/protocolo» te dice qué falta en los pacientes de los próximos 7 días.\n\n"
    "Comandos: /hoy /manana /semana /huecos /pendientes /repaso /protocolo /ejercicios /ayuda"
)

COMANDOS_VERSION = 5  # subir cuando cambia la lista, para volver a publicarla en Telegram

COMANDOS = [
    {"command": "hoy", "description": "Turnos de hoy"},
    {"command": "manana", "description": "Turnos de mañana"},
    {"command": "semana", "description": "Turnos de los próximos 7 días"},
    {"command": "huecos", "description": "Horarios libres de hoy y mañana"},
    {"command": "pendientes", "description": "Qué falta completar de los próximos pacientes"},
    {"command": "repaso", "description": "Repaso clínico de los pacientes de hoy"},
    {"command": "protocolo", "description": "Qué falta del protocolo en los próximos pacientes"},
    {"command": "ejercicios", "description": "Ejercicios sugeridos para un paciente o un diagnóstico"},
    {"command": "ayuda", "description": "Qué puede hacer el asistente"},
]


ESTADO_TXT = {"completado": "asistió", "no_asistio": "faltó", "confirmado": "confirmado",
              "tentativo": "TENTATIVO, falta confirmar"}


def _lineas_turnos(turnos: list, varios_dias: bool, canto: bool) -> list:
    lineas, dia_previo = [], ""
    for t in turnos:
        dia, hora = t["cuando"][:-6], t["cuando"][-5:]
        if varios_dias and dia != dia_previo:
            lineas.append(f"{dia}:")
            dia_previo = dia
        extra = (f" · {ESTADO_TXT.get(t.get('estado'), t.get('estado'))}"
                 if t.get("estado") not in (None, "programado") else "")
        if canto:
            lineas.append(f"• {hora} {t['paciente']}{extra}")
        else:
            lineas.append(f"• {hora} {t['paciente']} — {t['tipo']}"
                          + (f", {t['sesion']}" if t.get("sesion") else "")
                          + f" ({t['centro'] or 'sin centro'}){extra}")
    return lineas


def _texto_agenda(desde, hasta, titulo: str) -> str:
    ag = h_agenda(desde.isoformat(), hasta.isoformat())
    activos = [t for t in ag["turnos"] if t.get("estado") != "cancelado"]
    clinicos = [t for t in activos if t.get("atencion", "paciente").startswith("paciente")]
    canto = [t for t in activos if not t.get("atencion", "paciente").startswith("paciente")]
    varios = desde != hasta
    lineas = [f"{titulo}:"]
    if clinicos:
        lineas.append(f"\n🩺 Pacientes ({len(clinicos)}):")
        lineas += _lineas_turnos(clinicos, varios, False)
    else:
        lineas.append("\n🩺 Pacientes: ninguno cargado.")
    if ag.get("aviso"):
        lineas.append("⚠️ " + ag["aviso"].split(": no digas")[0] + ".")
    if canto:
        lineas.append(f"\n🎤 Clases de canto ({len(canto)}):")
        lineas += _lineas_turnos(canto, varios, True)
    return "\n".join(lineas)


def _texto_pendientes() -> str:
    p = h_pendientes(7)
    if not p["con_pendientes"]:
        return f"Próximos 7 días: {p['pacientes_con_turno']} pacientes con turno y nada pendiente. 👌"
    lineas = [f"Pendientes de los próximos 7 días ({len(p['con_pendientes'])} de {p['pacientes_con_turno']} pacientes):"]
    for x in p["con_pendientes"]:
        lineas.append(f"• {x['paciente']} ({x['proximo_turno']}): falta {', '.join(x['falta'])}")
    return "\n".join(lineas)


def _texto_huecos(desde, hasta) -> str:
    hu = h_huecos(desde.isoformat(), hasta.isoformat())
    lineas = ["Horarios libres (turnos de 45 min):"]
    for d in hu["dias"]:
        lineas.append(f"• {d['dia']}: " + (", ".join(d["huecos"]) if d["huecos"] else d.get("nota") or "completo"))
    return "\n".join(lineas)


def comando(texto: str):
    """Respuesta de un comando rápido, o None si no es un comando conocido."""
    cmd = _norm(texto.split()[0].split("@")[0]) if texto.startswith("/") else ""
    hoy = _ahora().date()
    if cmd in ("/start", "/ayuda", "/help"):
        return AYUDA
    if cmd == "/hoy":
        return _texto_agenda(hoy, hoy, "Hoy")
    if cmd == "/huecos":
        return _texto_huecos(hoy, hoy + timedelta(days=1))
    if cmd in ("/manana",):
        m = hoy + timedelta(days=1)
        return _texto_agenda(m, m, "Mañana")
    if cmd == "/semana":
        return _texto_agenda(hoy, hoy + timedelta(days=6), "Próximos 7 días")
    if cmd == "/pendientes":
        return _texto_pendientes()
    if cmd == "/repaso":
        return repaso_del_dia() or "Hoy no hay turnos para repasar."
    if cmd == "/protocolo":
        return texto_protocolo()
    if cmd == "/ejercicios":
        return texto_ejercicios(texto.split(None, 1)[1] if len(texto.split(None, 1)) > 1 else "")
    return None


def texto_ejercicios(resto: str) -> str:
    """/ejercicios <paciente>[: nota] o /ejercicios <caso libre>."""
    resto = (resto or "").strip()
    if not resto:
        return ("Decime para quién o para qué cuadro. Por ejemplo:\n"
                "• /ejercicios Ana Gómez\n"
                "• /ejercicios Ana Gómez: ahora canta en un coro\n"
                "• /ejercicios nódulos bilaterales, docente de 35 años, GRBAS G2R1B1, TMF 9 s\n"
                "En el caso libre no pongas nombres ni datos de contacto.")
    quien, _sep, nota = resto.partition(":")
    if len(quien.split()) <= 5:
        hallados = h_buscar_paciente(quien).get("pacientes") or []
        if len(hallados) == 1:
            res = h_sugerir_ejercicios(paciente_id=hallados[0]["paciente_id"], caso=nota)
            return res.get("mensaje_final") or res.get("error") or "No pude armar las sugerencias."
        if len(hallados) > 1:
            return ("Hay varios pacientes con ese nombre. Escribilo más completo:\n"
                    + "\n".join(f"• {h['nombre']}" + (f" ({h['centro']})" if h.get("centro") else "")
                                 for h in hallados[:8]))
    res = h_sugerir_ejercicios(caso=resto)
    return res.get("mensaje_final") or res.get("error") or "No pude armar las sugerencias."


# ─── Avisos proactivos ─────────────────────────────────────────────────

def _propuesta_fonoar(d: dict, fecha: str) -> dict:
    """Acción para confirmar cuando se sabe quién puede ser «Hoy Javier»: mover el turno que ya
    tenía ese día o, si no tenía, agendarlo. {} si no hay una única opción."""
    p = d.get("propuesta") or {}
    if p.get("turno_id"):
        nombre, args = "reprogramar_turno", {"turno_id": p["turno_id"], "fecha": fecha, "hora": d["hora"]}
    elif p.get("paciente_id"):
        nombre, args = "agendar_turno", {"paciente_id": p["paciente_id"], "fecha": fecha, "hora": d["hora"],
                                         "duracion_min": d.get("duracion_min") or 30, "tipo": d.get("tipo") or "control",
                                         "motivo": d.get("motivo") or "Consulta de Voz"}
    else:
        return {}
    try:
        res = ACCIONES[nombre][0](**args)
    except Exception:
        return {}
    return {"nombre": nombre, "args": args, "resumen": res["resumen"]} if res.get("resumen") else {}


def aviso_agenda_importada(resultado: dict) -> None:
    """Después de importar la agenda de Fonoar."""
    dudosos = resultado.get("sin_identificar") or []
    if resultado.get("simulacion") or not (
            resultado.get("turnos_nuevos") or resultado.get("turnos_movidos") or dudosos):
        return
    try:
        fecha = datetime.fromisoformat(resultado["fecha"]).strftime("%d/%m")
    except Exception:
        fecha = resultado.get("fecha", "")
    lineas = [f"Llegó la agenda de Fonoar del {fecha}: {len(resultado.get('detalle') or [])} turnos."]
    for d in resultado.get("detalle") or []:
        extra = " · NUEVO" if d.get("accion_paciente") == "nuevo" else ""
        if d.get("accion_turno") == "movido":
            extra += f" · lo pasé de las {d['antes']}"
        tipo = "apto fonoaudiológico" if (d.get("motivo") or "").startswith("Apto") else \
            TIPO_TURNO.get(d.get("tipo"), d.get("tipo"))
        os_txt = f", {d['obra_social']}" if d.get("obra_social") else ""
        lineas.append(f"• {d['hora']} {d['paciente']} ({tipo}{os_txt}){extra}")
    if resultado.get("bloqueados"):
        lineas.append(f"🚫 Horarios bloqueados: {', '.join(resultado['bloqueados'])}. "
                      "Si alguno es de alguien (paciente o clase de canto), decime quién y lo agendo.")
    propuestas = []
    for d in dudosos:
        linea = f"❓ {d['hora']} «{d.get('original') or d['paciente']}»: no queda claro quién es y NO lo agendé."
        prop = _propuesta_fonoar(d, resultado.get("fecha", ""))
        if prop:
            propuestas.append(prop)
            linea += f" Creo que es {d['posibles'][0]}: abajo te dejo el cambio para confirmar."
        else:
            linea += (f" ¿Es {' o '.join(d['posibles'])}?" if d.get("posibles") else "") + " Decime quién es y lo agendo."
        lineas.append(linea)
    nuevos = resultado.get("pacientes_nuevos") or 0
    if nuevos:
        lineas.append(f"Cargué {nuevos} paciente{'s' if nuevos > 1 else ''} nuevo{'s' if nuevos > 1 else ''} en la app.")
    sin_numero = [d["paciente"] for d in resultado.get("detalle") or []
                  if d.get("accion_paciente") == "nuevo" and d.get("tipo") in ("terapia", "control")
                  and d.get("motivo", "") != "Clase de canto"]
    if sin_numero:
        lineas.append(f"Vienen como tratamiento sin evaluación registrada: {', '.join(sin_numero)}. "
                      "¿Por qué sesión van? Decime, por ejemplo, «Carla va por la 4ª» y llevo la cuenta.")
    lineas.append("A las 7:30 de ese día te mando el repaso de cada paciente.")
    avisar("\n".join(lineas))
    if propuestas and chat_vinculado():
        # La agenda llega de noche: hasta la mañana siguiente para confirmar.
        proponer(chat_vinculado(), _agrupar(propuestas), "Si es así, confirmame:", minutos=14 * 60)


def aviso_clases_canto(res: dict) -> None:
    """Después de leer la planilla de canto: solo si cambió algo cercano."""
    cambios = res.get("cambios") or []
    if res.get("simulacion") or not cambios:
        return
    lineas = ["La planilla de alumnos de canto cambió:"]
    lineas += [f"• {c}" for c in cambios[:15]]
    if len(cambios) > 15:
        lineas.append(f"… y {len(cambios) - 15} cambios más (los ves en la agenda).")
    avisar("\n".join(lineas))


def alerta_sincronizacion(ahora: datetime = None) -> str:
    """Aviso si el script de Google dejó de leer la planilla (corre cada hora)
    o si un miércoles no entró la agenda de Fonoar. "" si todo está bien."""
    ahora = ahora or _ahora()
    avisos = []
    _CACHE_CONFIG.pop("sync_canto", None)
    _CACHE_CONFIG.pop("ultima_agenda_fonoar", None)
    ultima = a_ar(config_leer("sync_canto") or "")
    if not ultima or ahora - ultima > timedelta(hours=6):
        cuando = f"desde el {_txt_fecha(ultima)}" if ultima else "todavía"
        avisos.append(f"⚠️ El script de Google no leyó la planilla de canto {cuando}. "
                      "Revisá en script.google.com (cuenta del consultorio) que tenga sus activadores.")
    if ahora.weekday() == 2 and config_leer("ultima_agenda_fonoar") != ahora.date().isoformat():
        avisos.append("⚠️ No entró la agenda de Fonoar de hoy. Si llegó el mail, cargala con "
                      "Agenda → «Importar agenda Fonoar».")
    return "\n".join(avisos)


def repaso_del_dia(llm=None, fecha: str = "") -> str:
    """Texto del repaso de los pacientes del día ("" si no hay turnos)."""
    dia = fecha or _ahora().date().isoformat()
    agenda = h_agenda(dia, dia)
    activos = [t for t in agenda["turnos"] if t.get("estado") != "cancelado"]
    clinicos = [t for t in activos if t.get("atencion", "paciente").startswith("paciente")]
    canto = [t for t in activos if not t.get("atencion", "paciente").startswith("paciente")]
    if not activos and not agenda.get("aviso"):
        return ""
    texto = ""
    if clinicos:
        fichas = [{"turno": t, "ficha": h_resumen_paciente(t["paciente_id"]) if t.get("paciente_id") else {}}
                  for t in clinicos]
        pedido = (
            "Armá el repaso de los PACIENTES CLÍNICOS de hoy para Matías (las clases de canto van aparte, no "
            "las incluyas), un bloque por paciente en orden de hora: hora, nombre, centro y tipo de turno; "
            "número de sesión del tratamiento (campo 'sesion', ej. «sesión 4 de 8»; si es relativo, decí que "
            "falta saber cuántas tuvo antes), faltas o cancelaciones previas, última evaluación; evolución de "
            "la F0 conversacional si hay datos (en Hz y, si podés, en semitonos); y qué conviene revisar o "
            "completar (ej. falta anamnesis, falta informe ORL, VHI-10 pendiente). Breve y concreto. Cerrá "
            "con una línea de resumen. Datos:\n" + _resultado_texto(fichas)
        )
        try:
            texto = pensar(pedido, llm=llm)
        except Exception:
            texto = ""
        if not texto or texto.startswith("Me trabé"):
            texto = "\n".join([f"🩺 Pacientes de hoy ({len(clinicos)}):"] + _lineas_turnos(clinicos, False, False))
    elif agenda.get("aviso"):
        texto = "🩺 Pacientes: " + agenda["aviso"].split(": no digas")[0] + "."
    else:
        texto = "🩺 Hoy no hay pacientes clínicos."
    if clinicos:
        bloque = texto_protocolo_turnos(clinicos)
        if bloque:
            texto += "\n\n" + bloque
    if canto:
        texto += f"\n\n🎤 Clases de canto ({len(canto)}):\n" + "\n".join(_lineas_turnos(canto, False, True))
    return texto


def texto_protocolo_turnos(turnos: list) -> str:
    """Bloque «📋 Protocolo» armado en el código (sin modelo): qué falta por paciente."""
    partes = []
    for t in turnos:
        est = _protocolo_turno(t)
        ls = protocolo_lineas(est)
        if ls:
            quien = f"{t['cuando'][-5:]} {t.get('paciente') or '?'}" + (f" ({t['sesion']})" if t.get("sesion") else "")
            partes.append(quien + "\n" + "\n".join(x if x.startswith("•") else "• " + x for x in ls))
    return ("📋 Protocolo, qué falta:\n" + "\n".join(partes)) if partes else ""


# ─── Asistencia: «¿vino?» al terminar cada turno ───────────────────────

ASISTENCIA = {"v": ("completado", "✅ Vino"), "f": ("no_asistio", "❌ Faltó"), "c": ("cancelado", "🚫 Canceló")}


def asistencia_sin_confirmar(ahora: datetime = None, dias: int = 7, margen_min: int = 10) -> list:
    """Turnos (pacientes y alumnos) ya terminados, todavía en programado o
    confirmado: hay que dejar sentado si vino, faltó o canceló."""
    ahora = ahora or _ahora()
    ag = h_agenda((ahora.date() - timedelta(days=dias)).isoformat(), ahora.date().isoformat())
    salida = []
    for t in ag["turnos"]:
        if t.get("estado") not in PENDIENTES:
            continue
        ini = a_ar(t.get("fecha_hora_iso") or "")
        if not ini:
            continue
        fin = ini + timedelta(minutes=int(t.get("duracion_min") or 45) + margen_min)
        if fin <= ahora:
            salida.append(t)
    return salida


def botones_asistencia(turnos: list) -> list:
    filas = []
    for t in turnos[:12]:
        nombre = (t.get("paciente") or "?").split()[0]
        icono = "" if t.get("atencion", "paciente").startswith("paciente") else "🎤 "
        quien = f"{icono}{nombre} {t['cuando'][-11:-6].strip()} {t['cuando'][-5:]}"
        filas.append([{"text": f"{ASISTENCIA['v'][1]} · {quien}", "callback_data": f"as:v:{t['turno_id']}"},
                      {"text": ASISTENCIA["f"][1], "callback_data": f"as:f:{t['turno_id']}"},
                      {"text": ASISTENCIA["c"][1], "callback_data": f"as:c:{t['turno_id']}"}])
    return filas


def preguntar_asistencia(ahora: datetime = None, solo_nuevos: bool = True) -> int:
    """Manda un mensaje con botones por los turnos terminados sin confirmar
    (una vez por turno si solo_nuevos). Devuelve cuántos preguntó."""
    turnos = asistencia_sin_confirmar(ahora)
    if solo_nuevos:
        _CACHE_CONFIG.pop("asistencia_preguntada", None)
        ya = set(config_leer("asistencia_preguntada") or [])
        turnos = [t for t in turnos if t["turno_id"] not in ya]
    if not turnos:
        return 0
    ya = set(config_leer("asistencia_preguntada") or []) | {t["turno_id"] for t in turnos}
    config_guardar("asistencia_preguntada", sorted(ya)[-300:])
    clin = [t for t in turnos if t.get("atencion", "paciente").startswith("paciente")]
    texto = ("¿Cómo fueron estos turnos? Tocá una opción y lo dejo registrado"
             + (" (cuenta para el número de sesión del tratamiento)" if clin else "") + ":")
    lineas = [f"• {t['cuando']} {t['paciente']}"
              + (f" — {t['sesion']}" if t.get("sesion") else (" — clase de canto" if t not in clin else ""))
              for t in turnos[:12]]
    _responder(chat_vinculado(), {"texto": texto + "\n" + "\n".join(lineas), "botones": botones_asistencia(turnos)})
    return len(turnos)


def registrar_asistencia(turno_id: str, codigo: str) -> str:
    estado, txt = ASISTENCIA[codigo]
    t = _turno(turno_id)
    if not t:
        return "Ese turno ya no existe."
    _actualizar_turno(turno_id, estado=estado)
    nombre = (t.get("pacientes") or {}).get("nombre_completo") or "el paciente"
    extra = ""
    try:
        from tratamiento import es_canto, etiqueta, tratamiento_paciente
        if not es_canto(t) and t.get("paciente_id"):
            tr = tratamiento_paciente(t["paciente_id"])
            s = next((x for x in tr["sesiones"] if x["turno_id"] == turno_id), None)
            a = tr["actual"]
            extra = (f" ({etiqueta(s, a['plan'])})" if s and (s.get("numero") or s.get("es_evaluacion")) else "") + \
                    f". Tratamiento: {a['asistidas']} asistidas, {a['faltas']} faltas"
            if a.get("restantes") is not None:
                extra += f", quedan {a['restantes']} de {a['plan']}"
    except Exception:
        traceback.print_exc()
    return f"{txt.split(' ', 1)[0]} {nombre}, {_fecha_txt(t['fecha_hora'])}: {txt.split(' ', 1)[1].lower()}{extra}."


def registrar_tipo_turno(turno_id: str, codigo: str) -> str:
    """Matías confirma si un turno de Fonoar sin código es evaluación (e) o tratamiento (t)."""
    from protocolo import SOLICITAR_EVALUACION
    if codigo == "e":
        _actualizar_turno(turno_id, tipo="evaluacion", motivo="Evaluación")
        return ("✅ Anotado: es evaluación. Desde este turno empieza a contar el tratamiento.\n"
                + "\n".join(f"• {x}" for x in SOLICITAR_EVALUACION))
    _actualizar_turno(turno_id, tipo="terapia", motivo="Tratamiento")
    return "✅ Anotado: es tratamiento."


def registrar_protocolo(paciente_id: str, codigo: str) -> str:
    """Botón «Ya tengo el análisis» / «Ya anoté las indicaciones» / «Ya lo derivé al ORL»."""
    from protocolo import CODIGOS, marcar, texto_de_paso
    paso = CODIGOS.get(codigo)
    if not paso:
        return "No reconozco ese paso."
    marcar(paciente_id, paso)
    texto = texto_de_paso(paso)
    return f"✅ Anotado para {_nombre_paciente(paciente_id)}: {texto[0].lower() + texto[1:]}."


def texto_protocolo(dias: int = 7) -> str:
    """/protocolo: qué falta del protocolo en los pacientes clínicos de los próximos días."""
    hoy = _ahora().date()
    ag = h_agenda(hoy.isoformat(), (hoy + timedelta(days=dias - 1)).isoformat())
    vistos, turnos = set(), []
    for t in ag.get("turnos") or []:
        if (t.get("estado") != "cancelado" and t.get("atencion", "paciente").startswith("paciente")
                and t.get("paciente_id") and t["paciente_id"] not in vistos):
            vistos.add(t["paciente_id"])
            turnos.append(t)
    if not turnos:
        return f"No hay pacientes clínicos en los próximos {dias} días."
    bloque = texto_protocolo_turnos(turnos)
    return bloque.replace("📋 Protocolo, qué falta:", f"📋 Protocolo, próximos {dias} días:") if bloque else \
        f"Los {len(turnos)} pacientes de los próximos {dias} días tienen el protocolo al día."


# ─── Rutas ─────────────────────────────────────────────────────────────

def _url_publica(request: Request) -> str:
    host = request.headers.get("x-forwarded-host") or request.url.hostname
    return f"https://{host}"


@router.get("/api/asistente/estado")
async def estado():
    info = {"bot_configurado": bool(_token_bot()), "vinculado": bool(chat_vinculado()),
            "bot_usuario": config_leer("bot_usuario") or ""}
    if info["bot_configurado"] and not info["bot_usuario"]:
        me = _tg("getMe", {})
        if me.get("ok"):
            info["bot_usuario"] = me["result"].get("username", "")
            config_guardar("bot_usuario", info["bot_usuario"])
    # Bots activados antes de la fase 2: publica el menú de comandos una vez.
    if info["bot_configurado"] and info["vinculado"] and config_leer("comandos_version") != COMANDOS_VERSION:
        if _tg("setMyCommands", {"commands": COMANDOS}).get("ok"):
            config_guardar("comandos_version", COMANDOS_VERSION)
    return info


@router.post("/api/asistente/activar")
async def activar(request: Request):
    """Conecta Telegram con este servidor y devuelve el enlace para vincular el chat."""
    if not _token_bot():
        raise HTTPException(status_code=400, detail=(
            "Falta TELEGRAM_BOT_TOKEN en Render. Creá el bot con @BotFather en Telegram (/newbot), "
            "copiá el token y cargalo en Render → Environment."))
    me = _tg("getMe", {})
    if not me.get("ok"):
        raise HTTPException(status_code=400, detail=f"Telegram rechazó el token: {me.get('description')}")
    usuario = me["result"].get("username", "")
    config_guardar("bot_usuario", usuario)
    wh = _tg("setWebhook", {"url": f"{_url_publica(request)}/api/asistente/telegram",
                            "secret_token": secreto_webhook(),
                            "allowed_updates": ["message", "callback_query"],
                            "drop_pending_updates": True})
    if not wh.get("ok"):
        raise HTTPException(status_code=502, detail=f"No se pudo conectar Telegram: {wh.get('description')}")
    _tg("setMyCommands", {"commands": COMANDOS})
    config_guardar("comandos_version", COMANDOS_VERSION)
    codigo = secrets.token_hex(4)
    config_guardar("codigo_vinculacion", {"codigo": codigo, "vence": int(time.time()) + 1800})
    return {"ok": True, "bot_usuario": usuario, "enlace": f"https://t.me/{usuario}?start={codigo}",
            "vinculado": bool(chat_vinculado())}


@router.post("/api/asistente/probar")
async def probar():
    r = enviar(f"Hola Matías, soy tu {NOMBRE}. Ya estoy conectado. Probá preguntarme «¿qué tengo mañana?», mandame un audio o usá /ayuda.")
    if not r.get("ok"):
        raise HTTPException(status_code=400, detail=r.get("description") or "No se pudo enviar")
    return {"ok": True}


SI = {"si", "sí", "dale", "confirmo", "confirmar", "ok", "okay", "listo", "hacelo", "de una", "perfecto"}
NO = {"no", "cancelar", "cancela", "cancelá", "dejalo", "mejor no", "nada"}


def _responder(chat_id: str, res: dict) -> None:
    """Manda {"texto", "botones"?, "propuesta"?} al chat."""
    if res.get("propuesta"):
        proponer(chat_id, res["propuesta"], res.get("texto", ""))
        return
    if res.get("botones") and all(fila and all(b.get("url") or b.get("callback_data") for b in fila)
                                  for fila in res["botones"]):
        _tg("sendMessage", {"chat_id": chat_id, "text": res["texto"][:3900], "disable_web_page_preview": True,
                            "reply_markup": {"inline_keyboard": res["botones"]}})
        return
    enviar(res.get("texto") or "…", chat_id)


def _procesar_callback(cb: dict) -> None:
    chat_id = str(((cb.get("message") or {}).get("chat") or {}).get("id") or "")
    datos = str(cb.get("data") or "")
    _tg("answerCallbackQuery", {"callback_query_id": cb.get("id")})
    if not chat_id or chat_id != chat_vinculado() or ":" not in datos:
        return
    msg_id = (cb.get("message") or {}).get("message_id")
    m = re.fullmatch(r"as:([vfc]):([0-9a-f-]{8,})", datos)
    if m:  # asistencia: saca solo la fila de ese turno
        filas = (((cb.get("message") or {}).get("reply_markup") or {}).get("inline_keyboard") or [])
        quedan = [f for f in filas if not any(m.group(2) in (b.get("callback_data") or "") for b in f)]
        if msg_id:
            _tg("editMessageReplyMarkup", {"chat_id": chat_id, "message_id": msg_id,
                                           "reply_markup": {"inline_keyboard": quedan}})
        try:
            enviar(registrar_asistencia(m.group(2), m.group(1)), chat_id)
        except Exception as e:
            traceback.print_exc()
            enviar(f"No pude registrarlo ({str(e)[:120]}). Probá de nuevo o marcalo en la agenda.", chat_id)
        return
    m = re.fullmatch(r"dp:([cp]):([0-9a-f-]{8,})", datos)
    if m:  # datos para cargar: cargar ahora o posponer; saca la fila de ese paciente
        filas = (((cb.get("message") or {}).get("reply_markup") or {}).get("inline_keyboard") or [])
        quedan = [f for f in filas if not any(m.group(2) in (b.get("callback_data") or "") for b in f)]
        if msg_id:
            _tg("editMessageReplyMarkup", {"chat_id": chat_id, "message_id": msg_id,
                                           "reply_markup": {"inline_keyboard": quedan}})
        try:
            enviar(empezar_carga(chat_id, m.group(2)) if m.group(1) == "c" else posponer_pendiente(m.group(2)), chat_id)
        except Exception as e:
            traceback.print_exc()
            enviar(f"No pude hacerlo ({str(e)[:120]}). Probá de nuevo.", chat_id)
        return
    m = re.fullmatch(r"pr:([a-z]):([0-9a-f-]{8,})", datos)
    if m:  # protocolo: marca un paso que pasó en papel y saca ese botón
        filas = (((cb.get("message") or {}).get("reply_markup") or {}).get("inline_keyboard") or [])
        quedan = [f for f in filas if not any(b.get("callback_data") == datos for b in f)]
        if msg_id:
            _tg("editMessageReplyMarkup", {"chat_id": chat_id, "message_id": msg_id,
                                           "reply_markup": {"inline_keyboard": quedan}})
        try:
            enviar(registrar_protocolo(m.group(2), m.group(1)), chat_id)
        except Exception as e:
            traceback.print_exc()
            enviar(f"No pude anotarlo ({str(e)[:120]}). Probá de nuevo o marcalo en la ficha.", chat_id)
        return
    m = re.fullmatch(r"tt:([et]):([0-9a-f-]{8,})", datos)
    if m:  # tipo de un turno de Fonoar que vino sin EVAL ni TTO: lo confirma Matías
        filas = (((cb.get("message") or {}).get("reply_markup") or {}).get("inline_keyboard") or [])
        quedan = [f for f in filas if not any(m.group(2) in (b.get("callback_data") or "")
                                              and (b.get("callback_data") or "").startswith("tt:") for b in f)]
        if msg_id:
            _tg("editMessageReplyMarkup", {"chat_id": chat_id, "message_id": msg_id,
                                           "reply_markup": {"inline_keyboard": quedan}})
        try:
            enviar(registrar_tipo_turno(m.group(2), m.group(1)), chat_id)
        except Exception as e:
            traceback.print_exc()
            enviar(f"No pude anotarlo ({str(e)[:120]}). Cambialo en la agenda de la app.", chat_id)
        return
    tipo, pid = datos.split(":", 1)
    if msg_id:  # saca los botones para que no se toque dos veces
        _tg("editMessageReplyMarkup", {"chat_id": chat_id, "message_id": msg_id,
                                       "reply_markup": {"inline_keyboard": []}})
    _responder(chat_id, resolver_pendiente(chat_id, tipo == "ok", pid))


def _procesar_update(update: dict) -> None:
    if update.get("callback_query"):
        _procesar_callback(update["callback_query"])
        return
    msg = update.get("message") or {}
    chat_id = str((msg.get("chat") or {}).get("id") or "")
    texto = (msg.get("text") or "").strip()
    if not chat_id:
        return
    # Vinculación: /start <código> desde el enlace de la app.
    m = re.match(r"^/start\s+([0-9a-f]{8})$", texto)
    if m:
        pend = config_leer("codigo_vinculacion") or {}
        _CACHE_CONFIG.pop("codigo_vinculacion", None)
        if pend.get("codigo") == m.group(1) and int(pend.get("vence", 0)) > time.time():
            config_guardar("chat_id", chat_id)
            config_guardar("codigo_vinculacion", {})
            enviar(f"¡Listo! Quedé vinculado a este chat. Soy tu {NOMBRE}: te aviso cuando llegue la "
                   "agenda de Fonoar, te mando el repaso del día a las 7:30 y podés preguntarme o pedirme "
                   "cosas por escrito o con un audio.\n\n" + AYUDA, chat_id)
        else:
            enviar("Ese enlace de vinculación venció. Generá uno nuevo desde la app (Inicio → Asistente).", chat_id)
        return
    if chat_id != chat_vinculado():
        return  # Solo atiende al chat del profesional.

    # Archivos (fotos, PDF, audios de pacientes, videos): quedan en mano y se pregunta qué hacer.
    adj = adjunto_de(msg)
    if adj:
        _adj_poner(chat_id, dict(adj, vence=time.time() + 3600))
        leyenda = (msg.get("caption") or "").strip()
        if not leyenda:
            que = ("analizarlo y sumarlo a su seguimiento (paciente: vocal sostenida o habla; alumno de "
                   "canto: afinación y extensión) o solo archivarlo" if adj["clase"] == "audio"
                   else "archivarlo en su ficha")
            enviar(f"Recibí {('la ' if adj['clase'] == 'foto' else 'el ')}{adj['clase']} «{adj['nombre']}». "
                   f"¿De quién es? Puedo {que}.", chat_id)
            return
        texto = leyenda
    # Notas de voz propias y videomensajes: se transcriben y siguen como texto.
    audio = None if adj else (msg.get("voice") or msg.get("video_note"))
    de_voz = False
    if audio and not texto:
        _tg("sendChatAction", {"chat_id": chat_id, "action": "typing"})
        try:
            texto = transcribir(audio["file_id"], audio.get("mime_type") or "audio/ogg")
        except Exception as e:
            traceback.print_exc()
            enviar(f"No pude entender el audio ({str(e)[:150]}). ¿Me lo escribís?", chat_id)
            return
        if not texto:
            enviar("El audio llegó vacío o no se entiende. ¿Lo repetís?", chat_id)
            return
        enviar(f"🎙️ «{texto[:900]}»", chat_id)
        de_voz = True
    if not texto:
        return

    # Confirmación escrita o hablada de una acción pendiente.
    corto = _norm(texto).strip(" .!¡¿?")
    if _pend(chat_id) and (corto in {_norm(x) for x in SI} or corto in {_norm(x) for x in NO}):
        _responder(chat_id, resolver_pendiente(chat_id, corto in {_norm(x) for x in SI}))
        return

    if _norm(texto).startswith("/ejercicios"):
        _tg("sendChatAction", {"chat_id": chat_id, "action": "typing"})  # tarda unos segundos
    rapido = comando(texto)
    if rapido is not None:
        enviar(rapido, chat_id)
        return
    _tg("sendChatAction", {"chat_id": chat_id, "action": "typing"})
    pend = _adj(chat_id)
    prefijo = f"(adjunto pendiente: {pend['clase']} «{pend['nombre']}») " if pend else ""
    carga = carga_actual(chat_id)
    if carga:
        prefijo += (f"(Matías está cargando datos de {carga['paciente']}, paciente_id {carga['paciente_id']}, "
                    "salvo que nombre a otro paciente) ")
    _responder(chat_id, conversar(chat_id, prefijo + ("(nota de voz) " if de_voz else "") + texto))


@router.post("/api/asistente/telegram")
async def webhook(request: Request, tareas: BackgroundTasks):
    """Webhook de Telegram. Responde enseguida y procesa en segundo plano
    (si tarda, Telegram reintenta y el mensaje se duplicaría)."""
    if not hmac.compare_digest(request.headers.get("x-telegram-bot-api-secret-token", ""), secreto_webhook()):
        raise HTTPException(status_code=403, detail="Secreto inválido")
    update = await request.json()
    uid = update.get("update_id")
    if uid in _UPDATES_VISTOS:
        return {"ok": True}
    _UPDATES_VISTOS.append(uid)
    tareas.add_task(_procesar_update, update)
    return {"ok": True}


def _avisos_generales() -> None:
    """Recordatorios vencidos y, una vez por día, los datos para cargar."""
    for f in (enviar_recordatorios, aviso_diario_pendientes):
        try:
            f()
        except Exception:
            traceback.print_exc()


@router.post("/api/asistente/repaso-dia")
async def repaso_dia(tareas: BackgroundTasks):
    """Lo disparan el cron de Vercel y GitHub Actions a las 07:30. El repaso de los
    pacientes va una vez por día y solo de 6 a 12 h; los datos para cargar y los
    recordatorios vencidos se mandan con cualquier llamada (GitHub se atrasa horas)."""
    ahora = _ahora()
    hoy = ahora.date().isoformat()
    tareas.add_task(_avisos_generales)
    if not (6 <= ahora.hour < 12):
        return {"ok": False, "motivo": "fuera de horario"}
    if not chat_vinculado():
        return {"ok": False, "motivo": "asistente sin chat vinculado"}
    _CACHE_CONFIG.pop("ultimo_repaso", None)
    if config_leer("ultimo_repaso") == hoy:
        return {"ok": True, "motivo": "ya enviado hoy"}
    config_guardar("ultimo_repaso", hoy)

    def _enviar():
        try:
            alerta = alerta_sincronizacion()
            if alerta:
                enviar(alerta)
        except Exception:
            traceback.print_exc()
        texto = repaso_del_dia()
        if texto:
            enviar(texto)
        try:  # recordatorio de los turnos de días anteriores sin confirmar
            preguntar_asistencia(solo_nuevos=False)
        except Exception:
            traceback.print_exc()
    tareas.add_task(_enviar)
    return {"ok": True, "motivo": "enviando"}


@router.post("/api/asistente/previa")
async def previa(tareas: BackgroundTasks):
    """Lo dispara GitHub Actions cada 15 min en horario de atención: resumen del
    paciente para cada turno que empieza en los próximos 40 min (uno por turno)."""
    ahora = _ahora()
    tareas.add_task(_avisos_generales)
    if not (7 <= ahora.hour < 22):
        return {"ok": False, "motivo": "fuera de horario"}
    if not chat_vinculado():
        return {"ok": False, "motivo": "asistente sin chat vinculado"}
    pendientes = previas_pendientes()
    for t, _m in pendientes:
        marcar_previa(t["turno_id"])

    def _enviar():
        for t, minutos in pendientes:
            try:
                texto = texto_previa(t, minutos)
                est_t = _protocolo_turno(t)
                botones = evaluacion_previa(t, est_t)[1] + protocolo_botones(est_t)
                if botones:
                    _responder(chat_vinculado(), {"texto": texto, "botones": botones})
                else:
                    enviar(texto)
            except Exception:
                traceback.print_exc()
        try:  # turnos que ya terminaron: ¿vino, faltó o canceló?
            preguntar_asistencia()
        except Exception:
            traceback.print_exc()
    tareas.add_task(_enviar)
    return {"ok": True, "avisos": len(pendientes)}
