"""Sección Canto: alumnos y clases, separados de la atención clínica.

Un alumno de canto NO es un paciente: no tiene anamnesis, evaluación ni
datos clínicos. Vive en la tabla pacientes con tipo_atencion='canto' (así
la agenda y la planilla de Fonoar siguen funcionando), y todo lo propio de
la clase va en datos_canto (JSONB):

- de la planilla de Fonoar (lo escribe la sincronización): edad, horario,
  pagos por mes;
- de la sección Canto (lo escribe Matías): nivel, tesitura (nota grave y
  aguda), objetivos, repertorio [{id, titulo, artista, tono, enlace, estado}],
  rutina [{id, nombre, patron, desde, hasta, tempo}] y bitácora de clases
  [{fecha, turno_id, trabajado, tarea}].

La sincronización con la planilla mezcla (no pisa) estas claves.
"""
import re
import secrets
from datetime import date, timedelta

from fastapi import APIRouter, HTTPException, Request

from fechas import a_ar, ahora_ar
from planilla_canto import MESES

router = APIRouter()

CAMPOS_EDITABLES = ("nivel", "tesitura_grave", "tesitura_aguda", "objetivos", "modalidad",
                    "repertorio", "rutina", "notas", "pausa_hasta")
ESTADOS_TEMA = ("nuevo", "en_proceso", "listo")
MAX_LISTA = 60


def _sb():
    from api_clinica import supabase
    if not supabase:
        raise HTTPException(status_code=503, detail="Supabase no configurado")
    return supabase


def _es_alumno(p: dict) -> bool:
    return (p.get("tipo_atencion") or "") == "canto"


def _mes_actual() -> str:
    return MESES[ahora_ar().month - 1].capitalize()


def _limpiar_lista(items, campos: tuple) -> list:
    salida = []
    for it in (items or [])[:MAX_LISTA]:
        if not isinstance(it, dict):
            continue
        limpio = {c: (str(it.get(c)).strip()[:300] if it.get(c) is not None else "") for c in campos}
        limpio["id"] = str(it.get("id") or secrets.token_hex(4))[:20]
        salida.append(limpio)
    return salida


def limpiar_cambios(body: dict) -> dict:
    """Valida lo que manda la sección Canto (solo campos conocidos)."""
    out = {}
    for c in CAMPOS_EDITABLES:
        if c not in body:
            continue
        v = body[c]
        if c == "repertorio":
            out[c] = _limpiar_lista(v, ("titulo", "artista", "tono", "enlace", "estado", "notas"))
            for t in out[c]:
                t["estado"] = t["estado"] if t["estado"] in ESTADOS_TEMA else "nuevo"
        elif c == "rutina":
            out[c] = _limpiar_lista(v, ("nombre", "patron", "desde", "hasta", "tempo", "vocal"))
        elif c == "pausa_hasta":  # vacaciones: la planilla no le genera clases antes de ese día
            try:
                out[c] = date.fromisoformat(str(v).strip()).isoformat() if str(v or "").strip() else ""
            except ValueError:
                raise HTTPException(status_code=400, detail="La fecha de regreso no es válida.")
        else:
            out[c] = str(v or "").strip()[:1500]
    return out


def resumen_clases(turnos: list, ahora=None) -> dict:
    """Asistencia de las clases (sin canceladas por la planilla)."""
    ahora = ahora or ahora_ar()
    out = {"asistidas": 0, "faltas": 0, "canceladas": 0, "sin_confirmar": 0, "proxima": None}
    for t in sorted(turnos, key=lambda x: x.get("fecha_hora") or ""):
        dt = a_ar(t.get("fecha_hora"))
        if not dt:
            continue
        e = t.get("estado") or "programado"
        if e == "completado":
            out["asistidas"] += 1
        elif e == "no_asistio":
            out["faltas"] += 1
        elif e == "cancelado":
            out["canceladas"] += 1
        elif dt < ahora:
            out["sin_confirmar"] += 1
        elif not out["proxima"]:
            out["proxima"] = t.get("fecha_hora")
    return out


def _turnos_de(sb, pids: list, desde_dias: int = 120) -> dict:
    if not pids:
        return {}
    desde = (ahora_ar() - timedelta(days=desde_dias)).isoformat()
    filas = (sb.table("turnos").select("id, paciente_id, fecha_hora, estado, notas, motivo, modalidad")
             .in_("paciente_id", pids).gte("fecha_hora", desde).order("fecha_hora").limit(3000)
             .execute().data or [])
    por = {}
    for t in filas:
        por.setdefault(t["paciente_id"], []).append(t)
    return por


def _alumno_publico(p: dict, turnos: list) -> dict:
    dc = p.get("datos_canto") or {}
    pagos = dc.get("pagos") or {}
    return {
        "id": p["id"], "nombre": p.get("nombre_completo") or p.get("nombre"),
        "telefono": p.get("telefono") or "", "email": p.get("email") or "",
        "activo": p.get("activo") is not False, "edad": dc.get("edad"), "horario": dc.get("horario") or "",
        "pago_mes": pagos.get(_mes_actual(), ""), "pagos": pagos,
        **{c: dc.get(c) or ([] if c in ("repertorio", "rutina") else "") for c in CAMPOS_EDITABLES},
        "bitacora": (dc.get("bitacora") or [])[-30:],
        "clases": resumen_clases(turnos),
    }


def resumen_alumno(pid: str) -> list:
    """Líneas para el aviso de Telegram antes de la clase (sin datos clínicos)."""
    sb = _sb()
    filas = sb.table("pacientes").select("id, datos_canto").eq("id", pid).execute().data or []
    dc = (filas[0].get("datos_canto") or {}) if filas else {}
    lineas = []
    pago = (dc.get("pagos") or {}).get(_mes_actual())
    if pago:
        lineas.append(f"• Pago de {_mes_actual().lower()}: {pago}")
    temas = [t for t in dc.get("repertorio") or [] if t.get("estado") != "listo"]
    if temas:
        lineas.append("• Repertorio: " + ", ".join(t["titulo"] for t in temas[:4] if t.get("titulo")))
    bit = dc.get("bitacora") or []
    if bit:
        ult = bit[-1]
        if ult.get("tarea"):
            lineas.append(f"• Tarea que le dejaste: {ult['tarea'][:200]}")
        elif ult.get("trabajado"):
            lineas.append(f"• Última clase: {ult['trabajado'][:200]}")
    return lineas


@router.get("/api/canto/alumnos")
async def listar_alumnos():
    sb = _sb()
    filas = (sb.table("pacientes").select("*").eq("tipo_atencion", "canto").limit(1000).execute().data or [])
    por = _turnos_de(sb, [p["id"] for p in filas])
    alumnos = [_alumno_publico(p, por.get(p["id"], [])) for p in filas]
    alumnos.sort(key=lambda a: (not a["activo"], a["clases"]["proxima"] or "9999", a["nombre"] or ""))
    return {"alumnos": alumnos, "mes": _mes_actual()}


@router.get("/api/canto/alumnos/{pid}")
async def ver_alumno(pid: str):
    sb = _sb()
    filas = sb.table("pacientes").select("*").eq("id", pid).execute().data or []
    if not filas or not _es_alumno(filas[0]):
        raise HTTPException(status_code=404, detail="No es un alumno de canto")
    turnos = _turnos_de(sb, [pid], 365).get(pid, [])
    out = _alumno_publico(filas[0], turnos)
    out["historial"] = [{"turno_id": t["id"], "fecha_hora": t["fecha_hora"], "estado": t.get("estado"),
                         "modalidad": t.get("modalidad")} for t in turnos][-60:]
    return out


@router.put("/api/canto/alumnos/{pid}")
async def editar_alumno(pid: str, request: Request):
    sb = _sb()
    body = await request.json()
    filas = sb.table("pacientes").select("id, tipo_atencion, datos_canto").eq("id", pid).execute().data or []
    if not filas or not _es_alumno(filas[0]):
        raise HTTPException(status_code=404, detail="No es un alumno de canto")
    dc = dict(filas[0].get("datos_canto") or {})
    dc.update(limpiar_cambios(body or {}))
    sb.table("pacientes").update({"datos_canto": dc}).eq("id", pid).execute()
    return {"ok": True, "datos_canto": dc}


@router.post("/api/canto/alumnos/{pid}/clase")
async def anotar_clase(pid: str, request: Request):
    """Bitácora de la clase: qué se trabajó y qué tarea queda. Si viene
    turno_id y asistio=true, marca la clase como asistida."""
    sb = _sb()
    body = await request.json() or {}
    filas = sb.table("pacientes").select("id, tipo_atencion, datos_canto").eq("id", pid).execute().data or []
    if not filas or not _es_alumno(filas[0]):
        raise HTTPException(status_code=404, detail="No es un alumno de canto")
    entrada = {"fecha": str(body.get("fecha") or ahora_ar().date().isoformat())[:10],
               "turno_id": str(body.get("turno_id") or "")[:40],
               "trabajado": str(body.get("trabajado") or "").strip()[:1500],
               "tarea": str(body.get("tarea") or "").strip()[:800]}
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", entrada["fecha"]):
        raise HTTPException(status_code=400, detail="Fecha inválida (AAAA-MM-DD)")
    if not entrada["trabajado"] and not entrada["tarea"]:
        raise HTTPException(status_code=400, detail="Escribí qué se trabajó o la tarea")
    dc = dict(filas[0].get("datos_canto") or {})
    bit = [b for b in dc.get("bitacora") or [] if not (entrada["turno_id"] and b.get("turno_id") == entrada["turno_id"])]
    bit.append(entrada)
    dc["bitacora"] = sorted(bit, key=lambda b: b.get("fecha") or "")[-200:]
    sb.table("pacientes").update({"datos_canto": dc}).eq("id", pid).execute()
    if entrada["turno_id"] and body.get("asistio"):
        sb.table("turnos").update({"estado": "completado"}).eq("id", entrada["turno_id"]).eq("paciente_id", pid).execute()
    return {"ok": True, "bitacora": dc["bitacora"][-30:]}


# ─── Grabaciones cantadas (audios que manda el alumno) ─────────────────

NOTAS_ES = ["Do", "Do#", "Re", "Re#", "Mi", "Fa", "Fa#", "Sol", "Sol#", "La", "La#", "Si"]


def nombre_nota(midi: float) -> str:
    m = int(round(midi))
    return f"{NOTAS_ES[m % 12]}{m // 12 - 2}"   # franco-belga: Do3 = Do central


def estadisticas_canto(midis: list, paso: float = 0.02) -> dict:
    """midis: contorno de afinación (None = sin voz) cada `paso` segundos."""
    voz = sorted(m for m in midis if m is not None)
    if len(voz) < 10:
        return {"con_voz_pct": 0}

    def pct(p):
        return voz[min(len(voz) - 1, int(p * len(voz)))]
    desvios, vibratos, ini = [], [], 0
    for i in range(1, len(midis) + 1):
        a = midis[ini]
        b = midis[i] if i < len(midis) else None
        if i < len(midis) and a is not None and b is not None and abs(b - a) <= 0.5:
            continue
        tramo = [x for x in midis[ini:i] if x is not None]
        if len(tramo) * paso >= 0.3:
            medio = sum(tramo) / len(tramo)
            desvios.append(abs(medio - round(medio)) * 100)
            cruces = sum(1 for k in range(1, len(tramo)) if (tramo[k] - medio) * (tramo[k - 1] - medio) < 0)
            f = cruces / 2 / (len(tramo) * paso)
            amp = (sum((x - medio) ** 2 for x in tramo) / len(tramo)) ** 0.5 * 100 * 2 ** 0.5
            if 4 <= f <= 8 and amp >= 15 and len(tramo) * paso >= 0.6:
                vibratos.append((f, amp))
        ini = i
    return {
        "con_voz_pct": round(100 * len(voz) / max(1, len(midis))),
        "grave": nombre_nota(pct(0.05)), "agudo": nombre_nota(pct(0.95)), "centro": nombre_nota(pct(0.5)),
        "afinacion_cents": round(sum(desvios) / len(desvios)) if desvios else None,
        "notas_sostenidas": len(desvios),
        "vibrato": ({"hz": round(sum(v[0] for v in vibratos) / len(vibratos), 1),
                     "cents": round(sum(v[1] for v in vibratos) / len(vibratos))} if vibratos else None),
    }


def analizar_canto(ruta_wav: str) -> dict:
    """Contorno de afinación con Praat (parselmouth) y estadísticas de canto."""
    import math
    import parselmouth
    snd = parselmouth.Sound(ruta_wav)
    if snd.n_channels > 1:
        snd = snd.convert_to_mono()
    if snd.duration > 300:
        snd = snd.extract_part(0, 300)
    pitch = snd.to_pitch(time_step=0.02, pitch_floor=70, pitch_ceiling=1100)
    midis = [69 + 12 * math.log2(f / 440) if f > 0 else None for f in pitch.selected_array["frequency"]]
    # Saltos aislados: mediana de 5 cuadros.
    suav = []
    for i, m in enumerate(midis):
        if m is None:
            suav.append(None)
            continue
        vec = sorted(x for x in midis[max(0, i - 2):i + 3] if x is not None)
        suav.append(vec[len(vec) // 2])
    est = estadisticas_canto(suav, 0.02)
    est["duracion_s"] = round(snd.duration)
    return est


def texto_canto(est: dict, titulo: str = "Grabación") -> str:
    if not est.get("con_voz_pct") or est["con_voz_pct"] < 10:
        return f"{titulo}: casi no se detecta voz cantada."
    partes = [f"{titulo} ({est.get('duracion_s', '?')} s): extensión usada {est['grave']}–{est['agudo']}",
              f"centro {est['centro']}",
              (f"afinación de notas sostenidas ±{est['afinacion_cents']} cents ({est['notas_sostenidas']} notas)"
               if est.get("afinacion_cents") is not None else "sin notas sostenidas medibles"),
              (f"vibrato {est['vibrato']['hz']} Hz, ±{est['vibrato']['cents']} cents" if est.get("vibrato")
               else "sin vibrato regular")]
    return ", ".join(partes) + "."


def anotar_en_bitacora(pid: str, trabajado: str, fecha: str = "") -> None:
    sb = _sb()
    filas = sb.table("pacientes").select("id, tipo_atencion, datos_canto").eq("id", pid).execute().data or []
    if not filas or not _es_alumno(filas[0]):
        raise ValueError("No es un alumno de canto")
    dc = dict(filas[0].get("datos_canto") or {})
    bit = list(dc.get("bitacora") or [])
    bit.append({"fecha": fecha or ahora_ar().date().isoformat(), "turno_id": "", "trabajado": trabajado[:1500], "tarea": ""})
    dc["bitacora"] = sorted(bit, key=lambda b: b.get("fecha") or "")[-200:]
    sb.table("pacientes").update({"datos_canto": dc}).eq("id", pid).execute()
