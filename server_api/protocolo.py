"""Protocolo clínico por centro: qué pide cada lugar y qué falta en cada paciente.

Matías trabaja en dos marcos distintos y no se tienen que mezclar:

- Fonoar (fonoar_la_plata): se atiene a la terapéutica del centro. Evaluación
  (primer encuentro, aparte) + 8 sesiones de tratamiento = 9 encuentros. En la
  evaluación se le anota al paciente: pedir turno por 8 sesiones, el
  cuadernillo terapéutico de Fonoar y que se haga un análisis acústico de la
  voz. El análisis tiene que estar antes del alta (aviso fuerte desde la
  sesión 7 de 8). Terapéutica: cuadernillo de Fonoar + tracto vocal
  semiocluido (incluido con resistencia en agua). Análisis acústico al
  empezar y al terminar (Mariana Chimi), para comparar: el inicial va hasta
  antes de la sesión 5 y el final desde ahí; mientras se espera el resultado
  se marca «pedido» y avisa si pasan más de 3 semanas.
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
            # Mariana Chimi: análisis al empezar y al terminar, para comparar.
            {"id": "analisis_inicial", "codigo": "b", "texto": "Análisis acústico inicial de la voz recibido",
             "corto": "análisis acústico inicial", "boton": "🎙️ Ya tengo el análisis inicial", "auto": True,
             "desde": 0, "hasta": 6, "pedido": "analisis_inicial_pedido", "codigo_pedido": "p",
             "boton_pedido": "📨 Ya pedí el análisis inicial"},
            # Se mantiene el id "analisis" (y el código "a") para las marcas y botones ya enviados.
            {"id": "analisis", "codigo": "a", "texto": "Análisis acústico final de la voz recibido (antes del alta)",
             "corto": "análisis acústico final", "boton": "🎙️ Ya tengo el análisis final", "auto": True,
             "desde": 6, "urgente_desde": 7, "pedido": "analisis_pedido", "codigo_pedido": "q",
             "boton_pedido": "📨 Ya pedí el análisis final"},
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
# Marcas de "pedido, esperando resultado" (el análisis se pidió pero no llegó).
PEDIDOS = {p["pedido"]: p for prot in PROTOCOLOS.values() for p in prot["pasos"] if p.get("pedido")}
CODIGOS.update({p["codigo_pedido"]: pid for pid, p in PEDIDOS.items()})
DIAS_ESPERA = 21  # pedido hace más de 3 semanas y sin resultado: avisar


def texto_de_paso(paso: str) -> str:
    """Texto para confirmar una marca (paso o pedido)."""
    if paso in PEDIDOS:
        return f"{PEDIDOS[paso]['corto'][0].upper()}{PEDIDOS[paso]['corto'][1:]} pedido, esperando resultado"
    return next(p["texto"] for prot in PROTOCOLOS.values() for p in prot["pasos"] if p["id"] == paso)


def _fecha_corta(iso: str) -> str:
    try:
        a, m, d = str(iso)[:10].split("-")
        return f"{int(d):02d}/{int(m):02d}"
    except Exception:
        return str(iso)


def _dias_desde(iso: str, hoy) -> int:
    from datetime import date
    try:
        return (hoy - date.fromisoformat(str(iso)[:10])).days
    except Exception:
        return 0


def protocolo_de_centro(centro) -> str:
    return FONOAR if (centro or "").startswith("fonoar") else PROPIO


def _norm(t: str) -> str:
    t = unicodedata.normalize("NFD", (t or "").lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


# ─── Reglas (puras, sin base) ───────────────────────────────────────────

def evaluar(protocolo: str, numero, datos: dict, marcas: dict = None, plan: int = None, hoy=None) -> dict:
    """Estado del protocolo en un momento del tratamiento.

    numero: sesión de tratamiento (0 = evaluación, 1..plan; None = no se sabe).
    datos: lo que la app ve sola {"anamnesis", "analisis_inicial", "analisis" (final), "orl": bool}.
    marcas: lo que marcó Matías {paso_id: "AAAA-MM-DD"}, incluidos los pedidos
            ("analisis_inicial_pedido", "analisis_pedido").
    """
    prot = PROTOCOLOS[protocolo]
    plan = plan or prot["plan"]
    marcas = marcas or {}
    hoy = hoy or ahora_ar().date()
    pasos, faltan, avisos, con_aviso = [], [], [], set()
    for p in prot["pasos"]:
        auto = bool(p.get("auto") and datos.get(p["id"]))
        hecho = auto or bool(marcas.get(p["id"]))
        aplica = numero is None or (numero >= p["desde"] and numero <= p.get("hasta", numero))
        urgente = (not hecho and p.get("urgente_desde") is not None and numero is not None
                   and numero >= p["urgente_desde"])
        pedido = (marcas.get(p["pedido"]) if p.get("pedido") and not hecho else None) or None
        como = ""
        if auto:
            como = "lo veo en la app"
        elif marcas.get(p["id"]):
            como = f"marcado el {marcas[p['id']]}"
        elif pedido:
            como = f"pedido el {_fecha_corta(pedido)}, esperando resultado"
        item = {"id": p["id"], "texto": p["texto"], "hecho": hecho, "aplica": aplica, "urgente": urgente,
                "como": como, "marcable": bool(p.get("boton")) and not hecho, "codigo": p["codigo"],
                "boton": p.get("boton") or "", "pedido": pedido,
                "pedible": bool(p.get("pedido")) and not hecho and not pedido,
                "paso_pedido": p.get("pedido") or "", "codigo_pedido": p.get("codigo_pedido") or "",
                "boton_pedido": p.get("boton_pedido") or ""}
        pasos.append(item)
        if aplica and not hecho:
            faltan.append((p["id"], p["corto"] + (" (pedido, esperando)" if pedido else "")))
    if protocolo == FONOAR:
        por_id = {x["id"]: x for x in pasos}
        final = por_id["analisis"]
        if not final["hecho"] and numero is not None:
            if numero >= 7 or numero >= plan:
                con_aviso.add("analisis")
            espera = f" Se pidió el {_fecha_corta(final['pedido'])} y todavía no llegó." if final["pedido"] else ""
            if numero >= plan:
                avisos.append("⚠️ Última sesión: falta el análisis acústico final de la voz." + espera
                              + " No des el alta sin él.")
            elif numero >= 7:
                avisos.append("⚠️ Falta el análisis acústico final de la voz y quedan pocas sesiones." + espera
                              + ("" if espera else " Pedíselo para tenerlo antes del alta."))
        inicial = por_id["analisis_inicial"]
        if not inicial["hecho"] and inicial["aplica"] and numero is not None and numero >= 2:
            con_aviso.add("analisis_inicial")
            if inicial["pedido"]:
                if _dias_desde(inicial["pedido"], hoy) > DIAS_ESPERA:
                    avisos.append(f"⏳ El análisis acústico inicial se pidió el {_fecha_corta(inicial['pedido'])} "
                                  "y todavía no está cargado: preguntá si ya se lo hizo.")
                else:
                    con_aviso.discard("analisis_inicial")
            else:
                avisos.append("🎙️ Falta el análisis acústico inicial: pedíselo pronto para poder compararlo "
                              "con el final.")
        if (not final["hecho"] and final["pedido"] and final["aplica"] and "analisis" not in con_aviso
                and _dias_desde(final["pedido"], hoy) > DIAS_ESPERA):
            con_aviso.add("analisis")
            avisos.append(f"⏳ El análisis acústico final se pidió el {_fecha_corta(final['pedido'])} "
                          "y todavía no está cargado: preguntá si ya se lo hizo.")
        indic = por_id["indicaciones"]
        if numero == 0 and not indic["hecho"]:
            con_aviso.add("indicaciones")
            avisos.append(AVISO_EVALUACION)
    return {"protocolo": protocolo, "nombre": prot["nombre"], "terapeutica": prot["terapeutica"],
            "marco": prot["marco"],
            "sesion": numero, "plan": plan, "pasos": pasos, "faltan": [c for _, c in faltan],
            "faltan_sin_aviso": [c for i, c in faltan if i not in con_aviso], "avisos": avisos}


# Lo que Matías escribe a mano en el papelito de la evaluación de Fonoar (con su firma y sello).
SOLICITAR_EVALUACION = (
    "Solicitar: 8 sesiones de fonoaudiología",
    "Solicitar: cuadernillo terapéutico vocal Fonoar",
    "Solicitar: análisis acústico de la voz / laboratorio de la voz",
)
AVISO_EVALUACION = "📝 Es la evaluación. En el papel:\n" + "\n".join(f"• {x}" for x in SOLICITAR_EVALUACION)


def lineas_evaluacion(turno: dict, est=None, sin_codigo: bool = False) -> tuple:
    """Primeras líneas del aviso antes de un turno de Fonoar: (líneas, botones).

    - Evaluación: «Mati, el que sigue es evaluación» y las tres líneas del papel.
    - La agenda de Fonoar no dijo EVAL ni TTO (sin_codigo) y el turno sigue como «control»:
      avisa igual y pide que confirme cuál es, con un botón para cada opción. Si además es su
      primer turno, le recuerda lo que se pide si es evaluación.
    Reglas fijas: no pasa por ningún modelo.
    """
    t = turno or {}
    fonoar = (est or {}).get("protocolo") == FONOAR or "fonoar" in (t.get("centro") or "").lower()
    if not fonoar:
        return [], []
    if (est or {}).get("sesion") == 0 or t.get("sesion") == "evaluación":
        return ["📋 Mati, el que sigue es evaluación."] + [f"• {x}" for x in SOLICITAR_EVALUACION], []
    if not sin_codigo or t.get("tipo") not in ("control", None, ""):
        return [], []
    tid = t.get("turno_id") or ""
    botones = [[{"text": "📋 Es evaluación", "callback_data": f"tt:e:{tid}"},
                {"text": "Es tratamiento", "callback_data": f"tt:t:{tid}"}]] if tid else []
    if t.get("sesion") == "1ª registrada":
        return (["❓ Mati, el que sigue es su primer turno y la agenda de Fonoar no dice si es evaluación "
                 "o tratamiento. Confirmame cuál es.", "Si es evaluación:"]
                + [f"• {x}" for x in SOLICITAR_EVALUACION], botones)
    return (["❓ Mati, la agenda de Fonoar no dice si el que sigue es evaluación o tratamiento: por ahora "
             "lo cuento como tratamiento. Confirmame cuál es."], botones)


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
    filas = []
    for p in estado["pasos"]:
        if not (p["marcable"] and p["aplica"]):
            continue
        if p.get("pedible"):
            filas.append([{"text": p["boton_pedido"], "callback_data": f"pr:{p['codigo_pedido']}:{paciente_id}"}])
        filas.append([{"text": p["boton"], "callback_data": f"pr:{p['codigo']}:{paciente_id}"}])
    return filas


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


def _dia(valor):
    try:
        d = a_ar(valor)
        return d.date() if d else None
    except Exception:
        return None


DIAS_CORTE = 35          # sin fecha de la sesión 5: evaluación + 5 semanas
DIAS_ANTES_EVALUACION = 60  # un análisis hecho poco antes de la evaluación cuenta como inicial


def clasificar_analisis(filas: list, evaluacion=None, corte=None) -> tuple:
    """Separa los análisis del tratamiento en curso en (iniciales, finales).

    filas: [{"fecha": ...}, ...]. evaluacion: fecha de la evaluación. corte: fecha de la sesión 5.
    Inicial: desde 60 días antes de la evaluación hasta antes del corte. Final: desde el corte.
    Sin fecha de evaluación no se puede saber el tratamiento: el primero cuenta como inicial y,
    si hay más de uno, el último como final. Un análisis sin fecha legible no cuenta.
    """
    from datetime import timedelta
    con_fecha = sorted((f for f in filas if _dia(f.get("fecha"))), key=lambda f: _dia(f.get("fecha")))
    ev = _dia(evaluacion)
    if not ev:
        return (con_fecha[:1], con_fecha[-1:] if len(con_fecha) >= 2 else [])
    co = _dia(corte) or ev + timedelta(days=DIAS_CORTE)
    desde = ev - timedelta(days=DIAS_ANTES_EVALUACION)
    ini = [f for f in con_fecha if desde <= _dia(f["fecha"]) < co]
    fin = [f for f in con_fecha if _dia(f["fecha"]) >= co]
    return ini, fin


COLUMNAS_COMPARABLES = [
    ("f0_mean", "F0 media", "Hz"), ("jitter_local_pct", "Jitter local", "%"),
    ("shimmer_local_pct", "Shimmer local", "%"), ("hnr_db", "HNR", "dB"), ("cpps_db", "CPPS", "dB"),
    ("avqi", "AVQI", ""), ("f1_hz", "F1", "Hz"), ("f2_hz", "F2", "Hz"), ("f3_hz", "F3", "Hz"),
    ("f4_hz", "F4", "Hz"),
]
SOLO_HZ = {"f0_mean", "f1_hz", "f2_hz", "f3_hz", "f4_hz"}


def _es_anagraf(fila: dict) -> bool:
    cc = fila.get("cross_check") or {}
    return isinstance(cc, dict) and cc.get("origen_externo") == "ANAGRAF"


def comparar(inicial: dict, final: dict):
    """Valores del análisis inicial y final, lado a lado (solo los que están en los dos)."""
    if not inicial or not final:
        return None
    filas, nota = [], ""
    if _es_anagraf(inicial) and _es_anagraf(final):
        from anagraf import CAMPOS
        a, b = inicial["cross_check"].get("anagraf") or {}, final["cross_check"].get("anagraf") or {}
        for clave, etiqueta, unidad, *_ in CAMPOS:
            va, vb = (a.get(clave) or {}).get("valor"), (b.get(clave) or {}).get("valor")
            if va is not None and vb is not None:
                filas.append({"clave": clave, "nombre": etiqueta, "unidad": unidad, "inicial": va, "final": vb,
                              "referencia": (b.get(clave) or {}).get("referencia") or ""})
        programa = "ANAGRAF"
    else:
        distintos = _es_anagraf(inicial) != _es_anagraf(final)
        for col, nombre, unidad in COLUMNAS_COMPARABLES:
            if distintos and col not in SOLO_HZ:
                continue
            va, vb = inicial.get(col), final.get(col)
            if va is not None and vb is not None:
                filas.append({"clave": col, "nombre": nombre, "unidad": unidad, "inicial": va, "final": vb,
                              "referencia": ""})
        programa = ""
        if distintos:
            nota = "Los dos análisis son de programas distintos: solo se comparan F0 y formantes."
    return {"inicial_fecha": str(inicial.get("fecha") or "")[:10], "final_fecha": str(final.get("fecha") or "")[:10],
            "programa": programa, "filas": filas, "nota": nota}


CAMPOS_ANALISIS = ("id, fecha, modo, cross_check, f0_mean, jitter_local_pct, shimmer_local_pct, hnr_db, "
                   "cpps_db, avqi, f1_hz, f2_hz, f3_hz, f4_hz")


def datos_app(pid: str, desde=None, sb=None, corte=None) -> dict:
    """Lo que la app ve sola. `desde` = fecha de la evaluación del tratamiento en curso;
    `corte` = fecha de la sesión 5 (separa el análisis inicial del final)."""
    sb = sb or _sb()
    anam = _filas(sb, "anamnesis", pid, "id, fecha, diagnostico_orl")
    acus = _filas(sb, "analisis_acusticos", pid, CAMPOS_ANALISIS)
    arch = _filas(sb, "archivos_paciente", pid, "id, tipo, titulo, notas, fecha")
    orl = _filas(sb, "informes_orl", pid, "id, estado")
    estudios = [a for a in arch if a.get("tipo") == "estudio"
                and re.search(r"acust", _norm(f"{a.get('titulo')} {a.get('notas')}"))]
    ini, fin = clasificar_analisis(acus + estudios, desde, corte)
    ini_acus = [f for f in ini if f in acus]
    fin_acus = [f for f in fin if f in acus]
    return {
        "anamnesis": bool(anam),
        "analisis_inicial": bool(ini),
        "analisis": bool(fin),
        "comparacion": comparar(ini_acus[0] if ini_acus else None, fin_acus[-1] if fin_acus else None),
        "orl": bool([o for o in orl if o.get("estado") != "descartado"])
        or any(a.get("tipo") == "informe_orl" for a in arch)
        or any((a.get("diagnostico_orl") or "").strip() for a in anam),
    }


def _fecha_sesion(tr: dict, numero: int):
    """Fecha de la sesión `numero` del tratamiento en curso (después de su evaluación)."""
    eval_id = tr["actual"].get("evaluacion_turno_id")
    ses = tr.get("sesiones") or []
    i0 = next((i for i, x in enumerate(ses) if eval_id and x.get("turno_id") == eval_id), None)
    if i0 is None:
        return None
    for x in ses[i0 + 1:]:
        if x.get("es_evaluacion"):
            break
        if x.get("numero") == numero and x.get("fecha_hora"):
            return x["fecha_hora"]
    return None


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
    datos = datos_app(pid, actual.get("evaluacion_fecha"), sb, _fecha_sesion(tr, 5))
    est = evaluar(prot, numero, datos, marcas, actual["plan"])
    est["paciente_id"] = pid
    est["comparacion"] = datos.get("comparacion")
    return est


def marcar(pid: str, paso: str, hecho: bool = True, sb=None) -> dict:
    """Marca (o desmarca) un paso que pasa en papel, en el tratamiento en curso."""
    from asistente import config_guardar
    validos = {p["id"] for prot in PROTOCOLOS.values() for p in prot["pasos"]} | set(PEDIDOS)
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
