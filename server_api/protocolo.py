"""Protocolo clínico por centro: qué pide cada lugar y qué falta en cada paciente.

Matías trabaja en dos marcos distintos y no se tienen que mezclar:

- Fonoar (fonoar_la_plata): se atiene a la terapéutica del centro. Evaluación
  (primer encuentro, aparte) + 8 sesiones de tratamiento = 9 encuentros. En la
  evaluación se le anota al paciente: pedir turno por 8 sesiones, el
  cuadernillo terapéutico de Fonoar y que se haga un análisis acústico de la
  voz. El análisis tiene que estar antes del alta (aviso fuerte desde la
  sesión 7 de 8). Terapéutica: cuadernillo de Fonoar + tracto vocal
  semiocluido (incluido con resistencia en agua).
- Práctica propia (DUE, virtual, sin centro): trabaja solo, sin equipo;
  deriva a médicos y estudios por su cuenta. Terapéutica propia.

Todo se calcula con reglas en el código: ningún dato del paciente va a un
modelo de IA. Lo que la app puede ver sola (anamnesis, análisis acústico
cargado, informe ORL) se marca solo; lo que pasa en papel (las indicaciones de
la evaluación, un análisis que trajo impreso) lo marca Matías con un botón.
Las marcas se guardan por tratamiento (cada evaluación abre uno nuevo) en
asistente_config, clave "protocolos": {paciente_id: {ciclo: {paso: fecha}}},
así no hace falta migrar la base.
"""
import re
import unicodedata

from fechas import a_ar, ahora_ar

FONOAR = "fonoar"
PROPIO = "propio"

PROTOCOLOS = {
    FONOAR: {
        "nombre": "Protocolo Fonoar",
        "marco": "Fonoar: cuadernillo de Fonoar + tracto vocal semiocluido (con resistencia en agua)",
        "terapeutica": ("Terapéutica de Fonoar: cuadernillo terapéutico de Fonoar y ejercicios de tracto vocal "
                        "semiocluido (incluido con resistencia en agua). Tu enfoque propio va fuera de Fonoar."),
        "plan": 8,
        "pasos": [
            {"id": "anamnesis", "codigo": "n", "texto": "Anamnesis cargada", "corto": "anamnesis",
             "auto": True, "desde": 0},
            {"id": "indicaciones", "codigo": "i",
             "texto": "Indicaciones de la evaluación anotadas (turno por 8 sesiones, cuadernillo Fonoar y "
                      "análisis acústico de la voz)",
             "corto": "indicaciones de la evaluación", "boton": "📝 Ya anoté las indicaciones", "desde": 0},
            {"id": "analisis", "codigo": "a", "texto": "Análisis acústico de la voz recibido (antes del alta)",
             "corto": "análisis acústico", "boton": "🎙️ Ya tengo el análisis", "auto": True, "desde": 0,
             "urgente_desde": 7},
        ],
    },
    PROPIO: {
        "nombre": "Tu práctica",
        "marco": "tu práctica (terapéutica propia; derivaciones y estudios por tu cuenta)",
        "terapeutica": ("Terapéutica propia (fuera de Fonoar). Trabajás solo: las derivaciones a médicos y los "
                        "estudios los pedís vos."),
        "plan": 8,
        "pasos": [
            {"id": "anamnesis", "codigo": "n", "texto": "Anamnesis cargada", "corto": "anamnesis",
             "auto": True, "desde": 0},
            {"id": "orl", "codigo": "o", "texto": "Informe ORL o derivación al ORL", "corto": "informe ORL",
             "boton": "🩺 Ya lo derivé al ORL", "auto": True, "desde": 0},
        ],
    },
}

CODIGOS = {p["codigo"]: p["id"] for prot in PROTOCOLOS.values() for p in prot["pasos"]}


def protocolo_de_centro(centro) -> str:
    return FONOAR if (centro or "").startswith("fonoar") else PROPIO


def _norm(t: str) -> str:
    t = unicodedata.normalize("NFD", (t or "").lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


# ─── Reglas (puras, sin base) ───────────────────────────────────────────

def evaluar(protocolo: str, numero, datos: dict, marcas: dict = None, plan: int = None) -> dict:
    """Estado del protocolo en un momento del tratamiento.

    numero: sesión de tratamiento (0 = evaluación, 1..plan; None = no se sabe).
    datos: lo que la app ve sola {"anamnesis": bool, "analisis": bool, "orl": bool}.
    marcas: lo que marcó Matías {paso_id: "AAAA-MM-DD"}.
    """
    prot = PROTOCOLOS[protocolo]
    plan = plan or prot["plan"]
    marcas = marcas or {}
    pasos, faltan, avisos, con_aviso = [], [], [], set()
    for p in prot["pasos"]:
        auto = bool(p.get("auto") and datos.get(p["id"]))
        hecho = auto or bool(marcas.get(p["id"]))
        aplica = numero is None or numero >= p["desde"]
        urgente = (not hecho and p.get("urgente_desde") is not None and numero is not None
                   and numero >= p["urgente_desde"])
        item = {"id": p["id"], "texto": p["texto"], "hecho": hecho, "aplica": aplica, "urgente": urgente,
                "como": "lo veo en la app" if auto else (f"marcado el {marcas[p['id']]}" if marcas.get(p["id"])
                                                         else ""),
                "marcable": bool(p.get("boton")) and not hecho, "codigo": p["codigo"],
                "boton": p.get("boton") or ""}
        pasos.append(item)
        if aplica and not hecho:
            faltan.append((p["id"], p["corto"]))
    if protocolo == FONOAR:
        analisis = next(x for x in pasos if x["id"] == "analisis")
        if not analisis["hecho"] and numero is not None:
            if numero >= 7 or numero >= plan:
                con_aviso.add("analisis")
            if numero >= plan:
                avisos.append("⚠️ Última sesión: falta el análisis acústico de la voz. No des el alta sin él.")
            elif numero >= 7:
                avisos.append("⚠️ Falta el análisis acústico de la voz y quedan pocas sesiones: pedíselo para "
                              "tenerlo antes del alta.")
        indic = next(x for x in pasos if x["id"] == "indicaciones")
        if numero == 0 and not indic["hecho"]:
            con_aviso.add("indicaciones")
            avisos.append("📝 Es la evaluación: anotale en el papel turno por 8 sesiones, el cuadernillo de "
                          "Fonoar y el análisis acústico de la voz.")
    return {"protocolo": protocolo, "nombre": prot["nombre"], "terapeutica": prot["terapeutica"],
            "marco": prot["marco"],
            "sesion": numero, "plan": plan, "pasos": pasos, "faltan": [c for _, c in faltan],
            "faltan_sin_aviso": [c for i, c in faltan if i not in con_aviso], "avisos": avisos}


def lineas(estado: dict) -> list:
    """Líneas para el aviso antes del turno y el repaso."""
    if not estado:
        return []
    out = list(estado.get("avisos") or [])
    resto = estado.get("faltan_sin_aviso") or []
    if resto:
        out.append(f"• {estado['nombre']}: falta {', '.join(resto)}")
    return out


def botones(estado: dict, paciente_id: str) -> list:
    """Botones de Telegram para marcar lo que pasa en papel (callback pr:<codigo>:<paciente_id>)."""
    if not estado or not paciente_id:
        return []
    return [[{"text": p["boton"], "callback_data": f"pr:{p['codigo']}:{paciente_id}"}]
            for p in estado["pasos"] if p["marcable"] and p["aplica"]]


# ─── Datos ──────────────────────────────────────────────────────────────

def _sb():
    from api_clinica import supabase
    return supabase


def _config():
    from asistente import _CACHE_CONFIG, config_leer
    _CACHE_CONFIG.pop("protocolos", None)
    return config_leer("protocolos") or {}


def _clave_ciclo(actual: dict) -> str:
    return (actual or {}).get("evaluacion_turno_id") or "sin_evaluacion"


def _filas(sb, tabla: str, pid: str, campos: str) -> list:
    try:
        q = sb.table(tabla).select(campos).eq("paciente_id", pid)
        return q.limit(200).execute().data or []
    except Exception:
        return []


def _desde(fila: dict, campo: str, desde) -> bool:
    if not desde:
        return True
    try:
        return a_ar(fila.get(campo)).date() >= a_ar(desde).date()
    except Exception:
        return True  # sin fecha legible: cuenta


def datos_app(pid: str, desde=None, sb=None) -> dict:
    """Lo que la app ve sola. `desde` = fecha de la evaluación del tratamiento en curso."""
    sb = sb or _sb()
    anam = _filas(sb, "anamnesis", pid, "id, fecha, diagnostico_orl")
    acus = _filas(sb, "analisis_acusticos", pid, "id, fecha")
    arch = _filas(sb, "archivos_paciente", pid, "id, tipo, titulo, notas, fecha")
    orl = _filas(sb, "informes_orl", pid, "id, estado")
    analisis = any(_desde(a, "fecha", desde) for a in acus) or any(
        (a.get("tipo") == "estudio" and re.search(r"acust", _norm(f"{a.get('titulo')} {a.get('notas')}"))
         and _desde(a, "fecha", desde)) for a in arch)
    return {
        "anamnesis": bool(anam),
        "analisis": bool(analisis),
        "orl": bool([o for o in orl if o.get("estado") != "descartado"])
        or any(a.get("tipo") == "informe_orl" for a in arch)
        or any((a.get("diagnostico_orl") or "").strip() for a in anam),
    }


def estado_paciente(pid: str, numero="actual", sb=None, ahora=None, turno_id: str = "") -> dict:
    """Estado del protocolo de un paciente clínico (None si es alumno de canto).

    numero: la sesión a mirar (0 = evaluación); "actual" = la última pasada o la de hoy.
    turno_id: mirar la sesión de ese turno (aviso antes del turno).
    """
    sb = sb or _sb()
    filas = sb.table("pacientes").select("id, centro, tipo_atencion").eq("id", pid).execute().data or []
    if not filas or filas[0].get("tipo_atencion") == "canto":
        return None
    from tratamiento import tratamiento_paciente
    tr = tratamiento_paciente(pid, sb, ahora)
    actual = tr["actual"]
    if turno_id:
        ses = next((x for x in tr["sesiones"] if x["turno_id"] == turno_id), None)
        numero = (ses["numero"] if ses and ses.get("conocido") else None) if ses else "actual"
    if numero == "actual":
        numero = actual["ultima_numero"] if actual["conocido"] else None
        if numero == 0 and not actual.get("empezo_con_evaluacion"):
            numero = None
    prot = protocolo_de_centro(filas[0].get("centro"))
    marcas = (_config().get(pid) or {}).get(_clave_ciclo(actual)) or {}
    est = evaluar(prot, numero, datos_app(pid, actual.get("evaluacion_fecha"), sb), marcas, actual["plan"])
    est["paciente_id"] = pid
    return est


def marcar(pid: str, paso: str, hecho: bool = True, sb=None) -> dict:
    """Marca (o desmarca) un paso que pasa en papel, en el tratamiento en curso."""
    from asistente import config_guardar
    validos = {p["id"] for prot in PROTOCOLOS.values() for p in prot["pasos"]}
    if paso not in validos:
        raise ValueError("paso desconocido")
    from tratamiento import tratamiento_paciente
    actual = tratamiento_paciente(pid, sb or _sb())["actual"]
    todo = _config()
    del_pac = dict(todo.get(pid) or {})
    ciclo = dict(del_pac.get(_clave_ciclo(actual)) or {})
    if hecho:
        ciclo[paso] = ahora_ar().date().isoformat()
    else:
        ciclo.pop(paso, None)
    del_pac[_clave_ciclo(actual)] = ciclo
    todo[pid] = del_pac
    config_guardar("protocolos", todo)
    return ciclo


# ─── Rutas ─────────────────────────────────────────────────────────────

from fastapi import APIRouter, HTTPException, Request  # noqa: E402

router = APIRouter()


@router.get("/api/protocolo/{pid}")
async def ver_protocolo(pid: str):
    """Protocolo del centro del paciente y qué falta en el tratamiento en curso."""
    est = estado_paciente(pid)
    if est is None:
        raise HTTPException(status_code=404, detail="Paciente inexistente o alumno de canto")
    return est


@router.put("/api/protocolo/{pid}")
async def marcar_protocolo(pid: str, request: Request):
    """{paso, hecho: bool}: marca o desmarca un paso que pasa en papel."""
    body = await request.json() or {}
    try:
        marcar(pid, str(body.get("paso") or ""), bool(body.get("hecho", True)))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return estado_paciente(pid)
