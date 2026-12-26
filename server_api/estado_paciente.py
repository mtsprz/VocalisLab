"""Estado de cada paciente clínico, fechas y sesiones, y datos que faltan pedirle.

Estados: evaluacion, tratamiento, reevaluacion (volvió después de un alta), apto (apto
fonoaudiológico: una única sesión de media hora) y alta. Si Matías no lo fijó, se
calcula de los turnos: la primera sesión siempre es evaluación. Lo que él fija queda
hasta que lo cambie o lo vuelva a «automático».

Se guarda con lo del tratamiento (asistente_config, clave "tratamientos"), sin migrar
la base: {paciente_id: {estado, estado_motivo, estado_desde, estado_historial,
reinicios: [fechas de reevaluación], datos_omitidos: [...]}}.

Los alumnos de canto no son pacientes: quedan afuera.
"""
import re
from datetime import date

from fastapi import APIRouter, HTTPException, Request

from fechas import a_ar, ahora_ar, dia_ar
from tratamiento import (PLAN_SESIONES, _config, _sb, datos_paciente, es_canto, guardar_datos_paciente, numerar,
                         tratamiento_paciente)

router = APIRouter()

ESTADOS = {"evaluacion": "Evaluación", "tratamiento": "Tratamiento", "reevaluacion": "Reevaluación",
           "apto": "Apto fonoaudiológico", "alta": "Alta"}
DATOS = {"dni": "DNI", "fecha_nacimiento": "fecha de nacimiento", "telefono": "teléfono", "email": "email",
         "obra_social": "obra social", "ocupacion": "ocupación / uso de la voz"}


# ─── Datos que faltan ──────────────────────────────────────────────────

def datos_faltantes(p: dict, omitidos=()) -> list:
    """Claves de DATOS vacías en la ficha (sin las que «no tiene / no aplica»)."""
    out = []
    for c in DATOS:
        v = str(p.get(c) or "").strip()
        if c not in (omitidos or ()) and (not v or (c == "dni" and v.startswith("SD-"))):
            out.append(c)
    return out


def limpiar_datos(datos: dict) -> dict:
    """Valida lo dictado o escrito. ValueError con un mensaje claro si algo no cierra."""
    out = {}
    for c in DATOS:
        v = re.sub(r"\s+", " ", str(datos.get(c) or "")).strip()
        if not v:
            continue
        if c == "dni":
            v = re.sub(r"[.\s-]", "", v)
            if not re.fullmatch(r"\d{7,9}", v):
                raise ValueError(f"El DNI «{datos[c]}» no parece completo.")
        elif c == "fecha_nacimiento":
            m = re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})", v)
            try:
                f = date(int(m.group(3)), int(m.group(2)), int(m.group(1))) if m else date.fromisoformat(v)
            except ValueError:
                raise ValueError("La fecha de nacimiento va con día, mes y año completo (por ejemplo 14/03/1985).")
            if not date(1900, 1, 1) <= f <= ahora_ar().date():
                raise ValueError(f"La fecha de nacimiento {v} no es posible.")
            v = f.isoformat()
        elif c == "telefono":
            if len(re.sub(r"\D", "", v)) < 8:
                raise ValueError(f"El teléfono «{v}» no parece completo (con característica).")
        elif c == "email":
            v = v.replace(" ", "")
            if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s.]+", v):
                raise ValueError(f"El email «{v}» no parece válido.")
        out[c] = v[:200]
    return out


# ─── Estado ────────────────────────────────────────────────────────────

def _pasadas(sesiones: list) -> list:
    return [s for s in sesiones if s["condicion"] in ("asistió", "sin confirmar")]


def estado_automatico(tr: dict, previas=None, evaluada_por: str = "") -> str:
    a = tr["actual"]
    vigentes = [s for s in tr["sesiones"] if s["condicion"] not in ("faltó", "canceló", "tentativo")]
    if vigentes and vigentes[-1].get("apto"):
        return "apto"  # Fonoar lo aclaró en la agenda
    ciclo = tr["sesiones"][-1]["ciclo"] if tr["sesiones"] else 0
    hechas = _pasadas([s for s in tr["sesiones"] if s["ciclo"] == ciclo])
    if a["empezo_con_evaluacion"]:
        if any(s["numero"] for s in hechas):
            return "tratamiento"
        return "reevaluacion" if ciclo >= 2 else "evaluacion"
    if evaluada_por:
        return "tratamiento"  # llegó derivada, ya evaluada por un colega
    # Sin evaluación registrada: la primera visita cuenta como evaluación.
    return "tratamiento" if previas or len(hechas) > 1 else "evaluacion"


def _ultimo_ciclo(sesiones: list) -> int:
    return sesiones[-1]["ciclo"] if sesiones else 0


def resumen(p: dict, tr: dict, conf: dict) -> dict:
    a, ses = tr["actual"], tr["sesiones"]
    auto = estado_automatico(tr, conf.get("previas"), conf.get("evaluada_por") or "")
    estado = conf.get("estado") if conf.get("estado") in ESTADOS else auto
    pasadas = _pasadas(ses)
    if estado == "apto":
        cuenta = {"hechas": min(1, len(pasadas)), "plan": 1, "conocido": True}
    else:
        cuenta = {"hechas": a["ultima_numero"], "plan": a["plan"], "conocido": a["conocido"]}
        vuelve = max(conf.get("reinicios") or [""])
        if vuelve and not any(dia_ar(s["fecha_hora"]) >= vuelve for s in pasadas):
            cuenta.update(hechas=0, conocido=True)  # volvió para reevaluación y todavía no vino
    return {
        "paciente_id": p["id"], "estado": estado, "nombre_estado": ESTADOS[estado], "automatico": not conf.get("estado"),
        "motivo": conf.get("estado_motivo") or "" if conf.get("estado") else "",
        "desde": conf.get("estado_desde") or "" if conf.get("estado") else "",
        "cargado": p.get("created_at"),
        "primera_visita": pasadas[0]["fecha_hora"] if pasadas else None,
        "evaluacion": next((s["fecha_hora"] for s in ses if s["es_evaluacion"] and s["ciclo"] < _ultimo_ciclo(ses)),
                           a["evaluacion_fecha"]),
        "ultima_evaluacion": a["evaluacion_fecha"],
        "inicio_tratamiento": a["inicio_tratamiento_fecha"],
        "evaluada_por": conf.get("evaluada_por") or "",
        "corregido": [c for c in ("fecha_evaluacion", "fecha_inicio", "cuenta") if conf.get(c)],
        "sesiones": {**cuenta, "sin_confirmar": a["sin_confirmar"], "faltas": a["faltas"],
                     "canceladas": a["canceladas"]},
        "proxima": next((s["fecha_hora"] for s in ses if s["condicion"] == "próxima"), None),
        "faltan": datos_faltantes(p, conf.get("datos_omitidos")),
    }


def _paciente(pid: str, sb) -> dict:
    filas = sb.table("pacientes").select("*").eq("id", pid).execute().data or []
    if not filas:
        raise HTTPException(status_code=404, detail="Paciente inexistente")
    if filas[0].get("tipo_atencion") == "canto":
        raise HTTPException(status_code=400, detail="Es un alumno de canto, no un paciente.")
    return filas[0]


def resumen_paciente(pid: str, sb=None) -> dict:
    sb = sb or _sb()
    return resumen(_paciente(pid, sb), tratamiento_paciente(pid, sb), datos_paciente(pid))


def _cambios_estado(conf: dict, previo: str, estado: str, motivo: str = "", desde: str = "") -> dict:
    """estado "" = volver a automático. desde: día del cambio (por defecto, hoy)."""
    if estado and estado not in ESTADOS:
        raise ValueError(f"Estado inválido: usá {', '.join(ESTADOS)}.")
    hoy = ahora_ar().date().isoformat()
    desde = desde or (conf.get("estado_desde") if estado and estado == conf.get("estado") else "") or hoy
    motivo = re.sub(r"\s+", " ", str(motivo or "")).strip()[:200]
    cambios = {"estado": estado, "estado_motivo": motivo, "estado_desde": desde,
               "estado_historial": ((conf.get("estado_historial") or [])
                                    + [{"fecha": hoy, "estado": estado or "automatico", "motivo": motivo}])[-30:]}
    reinicios = list(conf.get("reinicios") or [])
    if estado == "reevaluacion" and conf.get("estado") == "reevaluacion" and conf.get("estado_desde") != desde:
        reinicios = [f for f in reinicios if f != conf.get("estado_desde")] + [desde]  # corrigió el día en que volvió
    elif estado == "reevaluacion" and previo != "reevaluacion" and desde not in reinicios:
        reinicios.append(desde)  # empieza otra cuenta de sesiones
    elif estado != "reevaluacion" and previo == "reevaluacion" and hoy in reinicios and conf.get("estado_desde") == hoy:
        reinicios.remove(hoy)  # se había marcado hoy por error
    cambios["reinicios"] = reinicios
    return cambios


def fijar_estado(pid: str, estado: str, motivo: str = "", sb=None) -> dict:
    return editar_seguimiento(pid, {"estado": estado, "motivo": motivo}, sb)


def _dia(valor, que: str) -> str:
    v = str(valor or "").strip()
    if not v:
        return ""
    try:
        f = date.fromisoformat(v[:10])
    except ValueError:
        raise ValueError(f"{que}: la fecha «{v}» no es válida.")
    if not date(2000, 1, 1) <= f <= ahora_ar().date():
        raise ValueError(f"{que}: tiene que ser una fecha de hoy o anterior.")
    return f.isoformat()


def _entero(valor, que: str, desde: int, hasta: int) -> int:
    try:
        n = int(str(valor).strip())
    except ValueError:
        raise ValueError(f"{que}: tiene que ser un número.")
    if not desde <= n <= hasta:
        raise ValueError(f"{que}: tiene que estar entre {desde} y {hasta}.")
    return n


def _tratamiento_con(pid: str, conf: dict, sb) -> dict:
    return numerar(_turnos_de(sb, [pid]).get(pid, []), conf.get("previas"), int(conf.get("plan") or PLAN_SESIONES),
                   reinicios=conf.get("reinicios"), conf=conf)


def calcular_edicion(pid: str, datos: dict, sb=None) -> tuple:
    """(cambios a guardar, cómo queda). Solo toca lo que viene; "" vuelve a lo automático. No guarda."""
    sb = sb or _sb()
    p, conf = _paciente(pid, sb), datos_paciente(pid)
    cambios = {}
    if "estado" in datos:
        previo = resumen(p, _tratamiento_con(pid, conf, sb), conf)["estado"]
        cambios.update(_cambios_estado(conf, previo, str(datos["estado"] or ""), datos.get("motivo") or "",
                                       _dia(datos.get("desde"), "Desde")))
    if "fecha_evaluacion" in datos:
        cambios["fecha_evaluacion"] = _dia(datos["fecha_evaluacion"], "Evaluación")
    if "fecha_inicio" in datos:
        cambios["fecha_inicio"] = _dia(datos["fecha_inicio"], "Inicio del tratamiento")
    if "evaluada_por" in datos:
        cambios["evaluada_por"] = re.sub(r"\s+", " ", str(datos["evaluada_por"] or "")).strip()[:120]
    if datos.get("plan") not in (None, ""):
        cambios["plan"] = _entero(datos["plan"], "Total de sesiones", 1, 60)
    if "hechas" in datos:
        cambios["cuenta"] = {} if datos["hechas"] in (None, "") else {
            "hechas": _entero(datos["hechas"], "Sesiones hechas", 0, 200), "al": ahora_ar().isoformat()}
    if not cambios:
        raise ValueError("No hay ningún cambio para guardar.")
    nueva = {**conf, **cambios}
    queda = resumen(p, _tratamiento_con(pid, nueva, sb), nueva)
    # Si otra evaluación posterior abrió otro tratamiento, la corrección no tendría efecto: avisarlo.
    if cambios.get("fecha_evaluacion") and dia_ar(queda["ultima_evaluacion"]) != cambios["fecha_evaluacion"]:
        raise ValueError("Después de esa fecha hay otra evaluación, que abrió el tratamiento actual.")
    if nueva.get("fecha_inicio") and dia_ar(queda["inicio_tratamiento"] or "") != nueva["fecha_inicio"] \
            and ({"fecha_inicio", "fecha_evaluacion"} & set(cambios)):
        raise ValueError("El inicio del tratamiento no puede ser anterior a la evaluación.")
    return cambios, queda


def editar_seguimiento(pid: str, datos: dict, sb=None) -> dict:
    sb = sb or _sb()
    cambios, _ = calcular_edicion(pid, datos, sb)
    guardar_datos_paciente(pid, **cambios)
    guardado = datos_paciente(pid)  # se relee de la base
    if any(guardado.get(k) != v for k, v in cambios.items()):
        raise HTTPException(status_code=503, detail="No se pudo guardar. Probá de nuevo.")
    return resumen_paciente(pid, sb)


# ─── Rutas ─────────────────────────────────────────────────────────────

def _turnos_de(sb, pids: list) -> dict:
    """{paciente_id: turnos clínicos}. De a páginas: Supabase corta en 1000 filas."""
    por, desde = {}, 0
    while pids:
        filas = (sb.table("turnos").select("id, paciente_id, fecha_hora, tipo, estado, motivo, notas")
                 .in_("paciente_id", pids).order("fecha_hora").order("id")
                 .range(desde, desde + 999).execute().data or [])
        for t in filas:
            if not es_canto(t):
                por.setdefault(t["paciente_id"], []).append(t)
        if len(filas) < 1000:
            break
        desde += 1000
    return por


@router.get("/api/pacientes-estado")
async def listar_estados():
    """{paciente_id: resumen} de los pacientes clínicos activos (lista de Pacientes)."""
    sb = _sb()
    if not sb:
        return {"pacientes": {}, "estados": ESTADOS}
    pacientes = [p for p in sb.table("pacientes").select("*").eq("activo", True).limit(1000).execute().data or []
                 if p.get("tipo_atencion") != "canto"]
    por = _turnos_de(sb, [p["id"] for p in pacientes])
    conf = _config()
    out = {}
    for p in pacientes:
        c = conf.get(p["id"]) or {}
        tr = numerar(por.get(p["id"], []), c.get("previas"), int(c.get("plan") or PLAN_SESIONES),
                     reinicios=c.get("reinicios"), conf=c)
        out[p["id"]] = resumen(p, tr, c)
    return {"pacientes": out, "estados": ESTADOS}


@router.put("/api/pacientes/{pid}/estado")
async def cambiar_estado(pid: str, request: Request):
    body = await request.json() or {}
    try:
        return fijar_estado(pid, str(body.get("estado") or ""), body.get("motivo") or "")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.put("/api/pacientes/{pid}/seguimiento")
async def corregir_seguimiento(pid: str, request: Request):
    """{estado?, motivo?, desde?, fecha_evaluacion?, evaluada_por?, fecha_inicio?, hechas?, plan?}: solo lo que cambia;
    "" vuelve a lo automático."""
    try:
        return editar_seguimiento(pid, await request.json() or {})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


def guardar_datos(pid: str, datos: dict, omitir=(), sb=None) -> dict:
    """Completa la ficha con los datos validados. Solo toca lo que viene con valor."""
    sb = sb or _sb()
    _paciente(pid, sb)
    limpios = limpiar_datos(datos)
    if limpios:
        from api_clinica import _es_dni_duplicado
        try:
            sb.table("pacientes").update(limpios).eq("id", pid).execute()
        except Exception as e:
            if _es_dni_duplicado(str(e)):
                raise ValueError("Ya hay otro paciente con ese DNI.")
            raise
    nuevos = [c for c in omitir or () if c in DATOS]
    if nuevos:
        ya = datos_paciente(pid).get("datos_omitidos") or []
        guardar_datos_paciente(pid, datos_omitidos=sorted(set(ya) | set(nuevos)))
    return resumen_paciente(pid, sb)


@router.put("/api/pacientes/{pid}/datos")
async def completar_datos(pid: str, request: Request):
    """{datos: {dni?, telefono?…}, omitir?: ["email"]} — «omitir» = no tiene / no aplica."""
    body = await request.json() or {}
    try:
        return guardar_datos(pid, body.get("datos") or {}, body.get("omitir") or [])
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/api/paciente-ahora")
async def paciente_ahora():
    """El paciente que se está atendiendo (o está por entrar) y qué falta pedirle."""
    sb = _sb()
    if not sb:
        return {"turno": None}
    from companion_google import turno_para_proponer
    ahora = ahora_ar()
    hoy = ahora.date().isoformat()
    filas = (sb.table("turnos").select("*, pacientes(*)").gte("fecha_hora", f"{hoy}T00:00:00-03:00")
             .lte("fecha_hora", f"{hoy}T23:59:59-03:00").order("fecha_hora").execute().data or [])
    t = turno_para_proponer([{**x, "fecha_hora_iso": x.get("fecha_hora"),
                              "paciente": (x.get("pacientes") or {}).get("nombre_completo"),
                              "atencion": "clase" if es_canto(x) else "paciente"} for x in filas], ahora)
    if not t:
        return {"turno": None}
    r = resumen(t["pacientes"], tratamiento_paciente(t["paciente_id"], sb), datos_paciente(t["paciente_id"]))
    avisos = []
    try:
        from protocolo import estado_paciente, lineas
        avisos = [x.lstrip("• ") for x in lineas(estado_paciente(t["paciente_id"], sb=sb, turno_id=t["id"]))]
    except Exception as e:
        print(f"[estado_paciente] sin protocolo: {str(e)[:120]}")
    return {"turno": {"id": t["id"], "hora": f"{a_ar(t['fecha_hora']):%H:%M}"},
            "paciente": {"id": t["paciente_id"], "nombre": t["paciente"]},
            "resumen": r, "faltan": [{"campo": c, "nombre": DATOS[c]} for c in r["faltan"]], "avisos": avisos}
