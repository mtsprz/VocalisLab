"""Tratamiento clínico: número de sesión y asistencia.

Fonoar marca en su mail EVAL (evaluación = primer encuentro) y TTO
(tratamiento = cualquier otro). Un tratamiento es la evaluación MÁS, en
general, 8 sesiones de tratamiento (9 encuentros): la evaluación no es una
sesión de tratamiento. Acá se numeran las sesiones de cada paciente clínico
a partir de sus turnos:

- Una evaluación (o «primera vez») abre un tratamiento nuevo. Queda marcada
  como evaluación (numero = 0, es_evaluacion = True) y no consume número.
- Cada turno siguiente que no sea falta ni cancelación es la sesión siguiente
  (la primera después de la evaluación es la sesión 1 de 8).
- Un turno tentativo (sin confirmar con el paciente) no cuenta hasta que se confirma.
- Faltas (no_asistio) y cancelaciones no consumen número: quedan contadas
  aparte.
- Si el paciente ya venía de antes (su primer turno registrado es un TTO),
  el número real depende de cuántas sesiones tuvo antes de que la app lo
  registrara: `previas` (lo carga Matías, «Carla va por la 4ª»). Mientras no
  se sepa, los números son relativos («3ª registrada»).

Las clases de canto NO son sesiones clínicas: se excluyen siempre.

`previas` y `plan` por paciente se guardan en asistente_config
(clave "tratamientos": {paciente_id: {"previas": n, "plan": 8}}), así no hace
falta migrar la base.
"""
from datetime import date, datetime, timedelta

from fechas import a_ar, ahora_ar, dia_ar

PLAN_SESIONES = 8
TIPOS_INICIO = ("evaluacion", "primera_vez")
CONDICION = {"completado": "asistió", "no_asistio": "faltó", "cancelado": "canceló", "tentativo": "tentativo"}


def es_canto(turno: dict, paciente: dict = None) -> bool:
    """Clase de canto (no es una sesión clínica)."""
    p = paciente or turno.get("pacientes") or {}
    return ((p.get("tipo_atencion") or "") == "canto"
            or (turno.get("motivo") or "").strip().lower() == "clase de canto"
            or "planilla de alumnos de canto" in (turno.get("notas") or ""))


MOTIVO_APTO = "Apto fonoaudiológico"
VENTANA_EVAL = 90  # días en que otro EVAL se toma como error de carga si Matías ya fijó la fecha


def _mediodia(fecha: str) -> str:
    return f"{fecha}T12:00:00-03:00"


def numerar(turnos: list, previas=None, plan: int = PLAN_SESIONES, ahora: datetime = None, reinicios=None,
            conf: dict = None) -> dict:
    """Numera las sesiones clínicas de UN paciente.

    turnos: [{id, fecha_hora, tipo, estado, ...}] en cualquier orden.
    previas: sesiones que tuvo antes del primer turno registrado (None = no se sabe).
    reinicios: fechas (AAAA-MM-DD) en que volvió para una reevaluación: el primer turno
    desde ese día abre otra cuenta, aunque Fonoar no lo haya marcado EVAL.
    conf: correcciones a mano de Matías, que mandan sobre lo que dice la agenda:
      fecha_evaluacion (AAAA-MM-DD): cuándo fue la evaluación del tratamiento en curso;
      fecha_inicio (AAAA-MM-DD): cuándo empezó el tratamiento;
      evaluada_por: quién la evaluó, si llegó derivada directo a tratamiento;
      cuenta {"hechas": n, "al": ISO}: «hasta ese momento lleva n sesiones»; sigue sumando sola.
    Devuelve {"sesiones": [...], "actual": {...resumen del último tratamiento}}.
    """
    ahora = ahora or ahora_ar()
    conf = conf or {}
    if previas is None and conf.get("evaluada_por"):
        previas = 0  # la evaluó un colega y llegó para tratamiento: la primera acá es la sesión 1
    f_eval, cuenta = conf.get("fecha_evaluacion") or "", conf.get("cuenta") or {}
    ventana = [(date.fromisoformat(f_eval) + timedelta(days=d)).isoformat()
               for d in (-VENTANA_EVAL, VENTANA_EVAL)] if f_eval else []
    eval_ubicada = False
    orden = sorted((t for t in turnos if a_ar(t.get("fecha_hora"))), key=lambda t: a_ar(t["fecha_hora"]))
    sesiones = []
    numero = previas or 0
    conocido = previas is not None
    ciclo = 0
    pendientes = sorted(reinicios or [])
    for t in orden:
        dt = a_ar(t["fecha_hora"])
        estado = t.get("estado") or "programado"
        item = {"turno_id": t.get("id"), "fecha_hora": t["fecha_hora"], "tipo": t.get("tipo"),
                "estado": estado, "numero": None, "ciclo": ciclo, "es_evaluacion": False,
                "apto": (t.get("motivo") or "").startswith(MOTIVO_APTO)}
        if estado in ("cancelado", "no_asistio", "tentativo"):
            item["condicion"] = CONDICION[estado]
        else:
            vuelve = [f for f in pendientes if dt.date().isoformat() >= f]
            pendientes = [f for f in pendientes if f not in vuelve]
            dia = dt.date().isoformat()
            abre = t.get("tipo") in TIPOS_INICIO
            if f_eval and dia == f_eval:
                abre, eval_ubicada = not eval_ubicada, True
            elif f_eval and ventana[0] <= dia <= ventana[1]:
                abre = False  # la evaluación fue la que fijó Matías: esto es una sesión
            if abre or vuelve:
                ciclo += 1
                numero, conocido = 0, True
                item["es_evaluacion"] = True
            else:
                numero += 1
            item["ciclo"] = ciclo
            item["numero"] = numero
            if estado == "completado":
                item["condicion"] = "asistió"
            elif dt < ahora:
                item["condicion"] = "sin confirmar"
            else:
                item["condicion"] = "próxima"
        item["conocido"] = conocido
        sesiones.append(item)
    contada = None  # ciclo al que se aplica la cuenta corregida
    if cuenta:
        antes = [s for s in sesiones if s["numero"] is not None and a_ar(s["fecha_hora"]) <= a_ar(cuenta["al"])]
        contada = antes[-1]["ciclo"] if antes else 0
        corre = int(cuenta["hechas"]) - (antes[-1]["numero"] if antes else previas or 0)
        for s in sesiones:
            if s["ciclo"] == contada and s["numero"] is not None and not s["es_evaluacion"]:
                s["numero"], s["conocido"] = max(0, s["numero"] + corre), True
    # Resumen del tratamiento en curso (desde la última evaluación).
    del_ciclo = [s for s in sesiones if s["ciclo"] == ciclo]
    numeradas = [s for s in del_ciclo if s["numero"]]
    hechas = [s for s in numeradas if a_ar(s["fecha_hora"]) < ahora]
    actual = {
        "plan": plan,
        "conocido": bool(numeradas and numeradas[-1]["conocido"]) or (not numeradas and conocido) or contada == ciclo,
        "asistidas": sum(1 for s in del_ciclo if s["condicion"] == "asistió"),
        "faltas": sum(1 for s in del_ciclo if s["condicion"] == "faltó"),
        "canceladas": sum(1 for s in del_ciclo if s["condicion"] == "canceló"),
        "sin_confirmar": sum(1 for s in del_ciclo if s["condicion"] == "sin confirmar"),
        "proximas": sum(1 for s in del_ciclo if s["condicion"] == "próxima"),
        "ultima_numero": hechas[-1]["numero"] if hechas else int(cuenta["hechas"]) if contada == ciclo else 0,
        "maximo_agendado": numeradas[-1]["numero"] if numeradas else 0,
        "empezo_con_evaluacion": any(s.get("es_evaluacion") for s in del_ciclo),
        "evaluacion_turno_id": next((s["turno_id"] for s in del_ciclo if s.get("es_evaluacion")), None),
        "evaluacion_fecha": next((s["fecha_hora"] for s in del_ciclo if s.get("es_evaluacion")), None),
        # Inicio del tratamiento: la primera sesión de tratamiento después de la evaluación
        # (la sesión 1; si todavía no vino, es la agendada). Faltas y cancelaciones no cuentan.
        "inicio_tratamiento_fecha": next((s["fecha_hora"] for s in del_ciclo
                                          if s["numero"] and not s.get("es_evaluacion")), None),
    }
    actual["evaluada_por"] = conf.get("evaluada_por") or ""
    dia_eval = dia_ar(actual["evaluacion_fecha"]) if actual["evaluacion_fecha"] else ""
    if f_eval and dia_eval <= f_eval:
        actual.update(evaluacion_fecha=actual["evaluacion_fecha"] if dia_eval == f_eval else _mediodia(f_eval),
                      empezo_con_evaluacion=True)
        dia_eval = f_eval
    f_inicio = conf.get("fecha_inicio") or ""
    if f_inicio and dia_eval <= f_inicio:
        actual["inicio_tratamiento_fecha"] = _mediodia(f_inicio)
    actual["restantes"] = max(0, plan - actual["maximo_agendado"]) if actual["conocido"] else None
    return {"sesiones": sesiones, "actual": actual}


def etiqueta(sesion: dict, plan: int = PLAN_SESIONES) -> str:
    """«evaluación» / «sesión 3 de 8» / «3ª registrada» / «faltó»."""
    if sesion and sesion.get("es_evaluacion") and sesion.get("numero") is not None:
        return "evaluación"
    if not sesion or not sesion.get("numero"):
        return (sesion or {}).get("condicion") or ""
    if sesion.get("conocido"):
        extra = " (extra)" if sesion["numero"] > plan else ""
        return f"sesión {sesion['numero']} de {plan}{extra}"
    return f"{sesion['numero']}ª registrada"


# ─── Acceso a datos ─────────────────────────────────────────────────────

def _config():
    from asistente import _CACHE_CONFIG, config_leer
    _CACHE_CONFIG.pop("tratamientos", None)
    return config_leer("tratamientos") or {}


def datos_paciente(pid: str) -> dict:
    return _config().get(pid) or {}


def guardar_datos_paciente(pid: str, **cambios) -> dict:
    from asistente import config_guardar
    todo = _config()
    actual = dict(todo.get(pid) or {})
    actual.update({k: v for k, v in cambios.items() if v is not None})
    todo[pid] = actual
    config_guardar("tratamientos", todo)
    return actual


def _sb():
    from api_clinica import supabase
    return supabase


def tratamiento_paciente(pid: str, sb=None, ahora: datetime = None) -> dict:
    """Sesiones clínicas numeradas de un paciente (sin clases de canto)."""
    sb = sb or _sb()
    turnos = (sb.table("turnos").select("id, fecha_hora, tipo, estado, motivo, notas")
              .eq("paciente_id", pid).order("fecha_hora").limit(500).execute().data or [])
    clinicos = [t for t in turnos if not es_canto(t)]
    conf = datos_paciente(pid)
    plan = int(conf.get("plan") or PLAN_SESIONES)
    res = numerar(clinicos, conf.get("previas"), plan, ahora, conf.get("reinicios"), conf)
    res["previas"] = conf.get("previas")
    return res


def sesiones_por_turno(pids: list, sb=None, ahora: datetime = None) -> dict:
    """{turno_id: sesion} para varios pacientes (agenda, repaso)."""
    salida = {}
    for pid in {p for p in pids if p}:
        try:
            tr = tratamiento_paciente(pid, sb, ahora)
        except Exception:
            continue
        plan = tr["actual"]["plan"]
        for s in tr["sesiones"]:
            s["plan"] = plan
            salida[s["turno_id"]] = s
    return salida


def fijar_numero(pid: str, turno_id: str, numero: int, sb=None) -> dict:
    """«En el turno X el paciente va por la sesión N» → calcula `previas`."""
    tr = numerar([t for t in (sb or _sb()).table("turnos").select("id, fecha_hora, tipo, estado, motivo, notas")
                  .eq("paciente_id", pid).limit(500).execute().data or [] if not es_canto(t)], previas=0)
    s = next((x for x in tr["sesiones"] if x["turno_id"] == turno_id), None)
    if not s or not s.get("numero"):
        raise ValueError("Ese turno no es una sesión válida (cancelada, falta o de canto).")
    if s["ciclo"] > 0:
        raise ValueError("Ese turno está después de una evaluación: su número ya se sabe.")
    return guardar_datos_paciente(pid, previas=max(0, int(numero) - s["numero"]), cuenta={})


# ─── Rutas ─────────────────────────────────────────────────────────────

from fastapi import APIRouter, HTTPException, Request  # noqa: E402

router = APIRouter()


@router.get("/api/tratamiento/{pid}")
async def ver_tratamiento(pid: str):
    """Sesiones clínicas numeradas del paciente, con asistencia."""
    return tratamiento_paciente(pid)


@router.put("/api/tratamiento/{pid}")
async def ajustar_tratamiento(pid: str, request: Request):
    """{plan?: total de sesiones} y/o {turno_id, numero}: número real de una
    sesión de un paciente que venía de antes de la app."""
    body = await request.json() or {}
    try:
        if body.get("plan") is not None:
            plan = int(body["plan"])
            if not 1 <= plan <= 60:
                raise ValueError("plan entre 1 y 60")
            guardar_datos_paciente(pid, plan=plan)
        if body.get("turno_id") and body.get("numero") is not None:
            numero = int(body["numero"])
            if not 1 <= numero <= 200:
                raise ValueError("número de sesión inválido")
            fijar_numero(pid, str(body["turno_id"]), numero)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return tratamiento_paciente(pid)
