"""Sugerencia de ejercicios por diagnóstico para el asistente de Telegram.

Dos modos:
- Paciente cargado en VocalisLab: se leen ficha, anamnesis, informe ORL, última
  evaluación y acústica desde la base.
- Caso libre: Matías describe el cuadro en el mensaje (no hace falta cargar al
  paciente).

Cuidados (pedidos por Matías):
- Al modelo NO van nombre, DNI, teléfono, mail, obra social ni derivador: solo
  edad en años, sexo, ocupación, demanda vocal, diagnóstico y mediciones. En
  los textos libres se borran el nombre del paciente y datos de contacto.
- Solo Claude: si no está disponible, se arma una sugerencia por reglas (sin
  modelo), nunca se pasa a otro proveedor.
- El modelo elige y justifica SOLO entre ejercicios del banco que el código
  ya filtró por contraindicaciones; la fuente, la dosis y las precauciones
  salen del banco y de las fichas clínicas, nunca del modelo.
- No se registran prompts ni respuestas en los logs.
"""
import json
import os
import re
import unicodedata

MAX_SUGERENCIAS = 6
MIN_SUGERENCIAS = 4
LIMITE_TELEGRAM = 3900
SIN_FUENTE = "sin fuente cargada"

# Diagnóstico (texto) → presets del Cuadernillo. Se busca sin tildes.
PATRONES_PRESET = [
    ("nodo_cordial", [r"nodul", r"lesion(es)? exof"]),
    ("polipo_vocal", [r"polip"]),
    ("quiste_cuerda", [r"quiste"]),
    ("edema_reinke", [r"reinke", r"degeneracion polipoidea"]),
    ("laringitis_cronica", [r"laringitis cronica", r"laringitis irritativa"]),
    ("granuloma_contacto", [r"granuloma", r"ulcera de contacto"]),
    ("papilomatosis_postqx", [r"papiloma"]),
    ("paralisis_cordal", [r"paralisis", r"paresia", r"inmovilidad cordal", r"incompetencia glotica"]),
    ("presbifonia", [r"presbifon", r"presbilaring", r"atrofia cordal"]),
    ("sulcus_vergeture", [r"sulcus", r"vergeture"]),
    ("sinequia_puente", [r"sinequia", r"puente mucoso"]),
    ("ectasias_varices", [r"ectasia", r"varice"]),
    ("anomalias_congenitas", [r"congenit"]),
    ("fonastenia", [r"fonastenia", r"fatiga vocal"]),
    ("rlf", [r"reflujo", r"\brlf\b", r"\brfl\b"]),
    ("disfonia_espasmodica", [r"espasmodica"]),
    ("puberfonia", [r"puberfon", r"mutacional", r"muda vocal"]),
    ("disfonia_funcional", [r"disfonia funcional", r"psicogena", r"hipofuncion"]),
    ("dmt_1", [r"\bdmt\b", r"tension muscular", r"musculo ?tensional", r"hiperfuncion"]),
    ("dmt_2", [r"\bdmt\b ?(tipo )?(2|ii)\b", r"supraglotic"]),
    ("dmt_3_4", [r"\bdmt\b ?(tipo )?(3|4|iii|iv)\b", r"contraccion (global|anteroposterior)"]),
    ("cantante_tvso", [r"cantante", r"voz cantada", r"\bcanta\b"]),
]

# Preset → etiquetas de indicación del banco que suman candidatos fuera del protocolo.
ETIQUETAS_PRESET = {
    "nodo_cordial": ["nodo_cordial", "nodulo", "fonotrauma"], "polipo_vocal": ["nodulo", "fonotrauma"],
    "edema_reinke": ["edema_reinke"], "laringitis_cronica": ["laringitis_cronica"], "rlf": ["rlf"],
    "paralisis_cordal": ["paralisis", "incompetencia_glotica", "hipofuncion"],
    "presbifonia": ["presbifonia", "incompetencia_glotica"], "fonastenia": ["fonastenia", "docentes"],
    "puberfonia": ["puberfonia"], "disfonia_funcional": ["hipofuncion"], "cantante_tvso": ["cantante"],
    "dmt_1": ["dmt", "hiperfuncion", "tension_muscular"], "dmt_2": ["dmt", "hiperfuncion", "tension_muscular"],
    "dmt_3_4": ["dmt", "hiperfuncion", "tension_muscular"],
}
MAX_CANDIDATOS = 24

_NEGACION = re.compile(r"\b(sin|no|niega|descart\w*|ausencia de|libre de)\b[^.;,]*$")


def _plano(texto: str) -> str:
    t = unicodedata.normalize("NFD", str(texto or "").lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def _menciona(patron: str, texto: str) -> bool:
    """Como en las contraindicaciones: «sin nódulos» o «descarta pólipo» no cuentan."""
    for m in re.finditer(patron, texto):
        if not _NEGACION.search(texto[max(0, m.start() - 30):m.start()]):
            return True
    return False


# ─── Banco y fichas ────────────────────────────────────────────────────

def _banco() -> dict:
    from recomendar_motor import _load_bank
    return _load_bank()


_FICHAS = None


def _fichas_por_bank_id() -> dict:
    """bank_id → {fuente, dosificacion, precauciones} de fichas_clinicas.json."""
    global _FICHAS
    if _FICHAS is None:
        _FICHAS = {}
        try:
            with open(os.path.join(os.path.dirname(__file__), "fichas_clinicas.json"), encoding="utf-8") as f:
                raw = json.load(f)
            for fc in (raw.get("fichas", raw) if isinstance(raw, dict) else raw) or []:
                bid = str(fc.get("bank_id") or "").strip().lower()
                if bid and bid not in _FICHAS:
                    _FICHAS[bid] = fc
        except Exception as e:
            print(f"[ejercicios_bot] fichas no disponibles: {type(e).__name__}")
    return _FICHAS


def _texto_fuente(fuente) -> str:
    if isinstance(fuente, dict):
        partes = [str(fuente.get(k) or "").strip() for k in ("autores", "libro", "capitulo")]
        return ". ".join(p for p in partes if p)
    return str(fuente or "").strip()


def _ficha_ejercicio(eid: str, ejercicio: dict) -> dict:
    """Nombre, fuente, dosis y precaución del ejercicio, sacados del banco y las fichas."""
    fc = _fichas_por_bank_id().get(eid.lower(), {})
    fuente = _texto_fuente(fc.get("fuente")) or _texto_fuente(ejercicio.get("fuente")) or SIN_FUENTE
    dosis = str(fc.get("dosificacion") or "").strip()
    if not dosis and ejercicio.get("duration_min"):
        dosis = f"unos {ejercicio['duration_min']} min por práctica (duración del Cuadernillo)"
    precaucion = str(fc.get("precauciones") or ejercicio.get("precaucion") or "").strip()
    return {"id": eid, "nombre": ejercicio.get("name") or eid, "fuente": fuente,
            "dosis": dosis or "sin dosis cargada", "precaucion": precaucion}


# ─── Datos del caso (seudonimizados) ───────────────────────────────────

_MAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
_NUMERO_LARGO = re.compile(r"\+?\d[\d\s().-]{6,}\d")


def _tapar_numero(m) -> str:
    # Teléfonos y DNI; los valores clínicos seguidos («TMF 12 23 15 10») quedan.
    t = m.group(0)
    personal = len(re.sub(r"\D", "", t)) >= 8 and (re.search(r"\d{4}", t) or re.search(r"\d\.\d{3}\.\d{3}", t))
    return "[número]" if personal else t


def limpiar_texto(texto: str, nombre: str = "") -> str:
    """Saca mails, teléfonos/DNI y el nombre del paciente de un texto libre."""
    t = str(texto or "")
    t = _NUMERO_LARGO.sub(_tapar_numero, _MAIL.sub("[mail]", t))
    for parte in sorted({p for p in re.split(r"\s+", nombre or "") if len(p) > 2}, key=len, reverse=True):
        t = re.sub(rf"\b{re.escape(parte)}\b", "[paciente]", t, flags=re.IGNORECASE)
    return t.strip()


def iniciales(nombre: str, sexo: str = "") -> str:
    try:
        from telegram_notify import iniciales_paciente
        return iniciales_paciente(nombre, sexo)
    except Exception:
        return "".join(p[0].upper() for p in (nombre or "").split()[:3] if p) or "Paciente"


def _ultima(sb, tabla: str, pid: str, orden: str = "fecha"):
    try:
        filas = (sb.table(tabla).select("*").eq("paciente_id", pid)
                 .order(orden, desc=True).limit(1).execute().data or [])
        return filas[0] if filas else None
    except Exception:
        return None


def datos_paciente(sb, pid: str) -> dict:
    """Caso armado desde la base, sin datos identificatorios.

    Devuelve {"caso": dict para el modelo, "diagnostico": texto para buscar,
    "fuentes": textos por origen para las contraindicaciones, "faltan": [...],
    "etiqueta": iniciales para Telegram, "nombre": solo para limpiar textos}.
    """
    from recomendaciones import hidratar_desde_db
    paciente, escalas, riesgo, acustica = {}, {}, {}, {}
    usados = hidratar_desde_db(sb, pid, paciente, escalas, riesgo, acustica)
    nombre = str(paciente.pop("nombre_completo", "") or "")
    if not usados.get("ficha"):
        return {"error": "No encontré ese paciente."}
    anam = _ultima(sb, "anamnesis", pid) or {}
    orl = _ultima(sb, "informes_orl", pid) or {}
    fuentes = {
        "anamnesis (diagnóstico ORL)": anam.get("diagnostico_orl"),
        "anamnesis (motivo)": anam.get("motivo_consulta"),
        "anamnesis (resumen)": (anam.get("resumen_clinico") or "")[:800],
        "informe ORL": orl.get("diagnostico_principal"),
    }
    fuentes = {k: limpiar_texto(v, nombre) for k, v in fuentes.items() if str(v or "").strip()}
    faltan = list(usados.get("faltan") or [])
    if not anam:
        faltan.append("anamnesis")
    if not (anam.get("diagnostico_orl") or orl.get("diagnostico_principal")):
        faltan.append("diagnóstico ORL")
    caso = {
        "edad_anios": paciente.get("edad"),
        "sexo": paciente.get("sexo"),
        "ocupacion": paciente.get("ocupacion"),
        "demanda_vocal_horas_dia": paciente.get("demanda_vocal_horas"),
        "tipo_atencion": paciente.get("tipo_atencion"),
        "textos_clinicos": fuentes,
        "escalas": escalas or None,
        "riesgo_vocal": riesgo or None,
        "acustica": acustica or None,
    }
    caso = {k: v for k, v in caso.items() if v not in (None, "", {}, [])}
    return {"caso": caso, "diagnostico": " . ".join(fuentes.values()), "fuentes": fuentes,
            "faltan": faltan, "etiqueta": iniciales(nombre, paciente.get("sexo") or ""),
            "paciente_id": pid}


def datos_caso_libre(texto: str) -> dict:
    limpio = limpiar_texto(texto)
    return {"caso": {"descripcion_del_caso": limpio}, "diagnostico": limpio,
            "fuentes": {"tu mensaje": limpio}, "faltan": [], "etiqueta": "el caso que describiste"}


# ─── Candidatos ────────────────────────────────────────────────────────

def candidatos(diagnostico: str, fuentes: dict, banco: dict = None) -> dict:
    """Ejercicios posibles según los presets que coinciden con el diagnóstico,
    ya filtrados por contraindicaciones. Todo con código, sin modelo."""
    from recomendar_motor import verificar_contraindicaciones
    banco = banco or _banco()
    indice = {e["id"]: e for s in banco.get("sections", []) for e in s.get("exercises", []) if e.get("id")}
    presets = {p["id"]: p for p in banco.get("presets", []) if p.get("id")}
    texto = _plano(diagnostico)
    elegidos = [pid for pid, pats in PATRONES_PRESET
                if pid in presets and any(_menciona(p, texto) for p in pats)]
    if "dmt_2" in elegidos or "dmt_3_4" in elegidos:
        if not any(_menciona(p, texto) for p in (r"hiperfuncion", r"isometric", r"\bdmt\b ?(tipo )?(1|i)\b")):
            elegidos = [p for p in elegidos if p != "dmt_1"]
    general = not elegidos
    if general:
        elegidos = [p for p in ("preparacion_vocal",) if p in presets]
    ids, origen = [], {}
    for pid in elegidos:
        for eid in presets[pid].get("exercise_ids", []):
            if eid in indice and eid not in origen:
                ids.append(eid)
                origen[eid] = presets[pid].get("name") or pid
    etiquetas = [t for pid in elegidos for t in ETIQUETAS_PRESET.get(pid, [])]
    for t in dict.fromkeys(etiquetas):
        for eid, e in indice.items():
            if t in (e.get("indications") or []) and eid not in origen and len(ids) < MAX_CANDIDATOS:
                ids.append(eid)
                origen[eid] = f"indicado en el banco para {t.replace('_', ' ')}"
    seguros, excluidos = verificar_contraindicaciones(ids, diagnostico, fuentes)
    return {"presets": [presets[p].get("name") or p for p in elegidos], "general": general,
            "seguros": [{"id": e, "nombre": indice[e].get("name") or e, "protocolo": origen[e],
                         "descripcion": (indice[e].get("description") or "")[:240],
                         "indicaciones": indice[e].get("indications") or []} for e in seguros],
            "excluidos": excluidos, "indice": indice}


# ─── Modelo (solo Claude) ──────────────────────────────────────────────

SISTEMA = (
    "Ayudás a Matías Pérez, fonoaudiólogo de voz, a elegir ejercicios para un caso. Recibís el caso (sin datos "
    "identificatorios) y una lista cerrada de ejercicios candidatos de su Cuadernillo, ya filtrados por "
    "contraindicaciones. Elegí entre {minimo} y {maximo} ejercicios SOLO de esa lista (por su id) y ordenalos "
    "por prioridad. Para cada uno escribí una justificación breve (una o dos oraciones, español rioplatense) "
    "que lo vincule con datos concretos del caso (diagnóstico, escalas, acústica, ocupación, demanda). "
    "Reglas: no diagnostiques ni contradigas el diagnóstico; no inventes datos ni números que no estén en el "
    "caso; no cites autores, libros ni dosis (eso lo agrega el sistema desde el banco); si un dato importante "
    "falta, decilo en 'a_tener_en_cuenta'. Son sugerencias para que el profesional evalúe.\n"
    "Respondé solo un objeto JSON: {{\"sugerencias\": [{{\"id\": \"...\", \"justificacion\": \"...\"}}], "
    "\"a_tener_en_cuenta\": \"...\"}}"
)


def _claude_elegir(caso: dict, lista: list) -> dict:
    """Llama a Claude (no a otro proveedor). Lanza excepción si no está disponible."""
    if not os.environ.get("ANTHROPIC_API_KEY", "").strip():
        raise RuntimeError("sin clave de Claude")
    import anthropic
    contenido = json.dumps({"caso": caso, "candidatos": lista}, ensure_ascii=False, default=str)
    cliente = anthropic.Anthropic(timeout=90.0, max_retries=1)
    resp = cliente.beta.messages.create(
        model=os.environ.get("ASISTENTE_MODELO", "claude-opus-5-5"),
        max_tokens=8000,
        system=SISTEMA.format(minimo=MIN_SUGERENCIAS, maximo=MAX_SUGERENCIAS),
        messages=[{"role": "user", "content": contenido}],
        output_config={"effort": os.environ.get("ASISTENTE_ESFUERZO", "medium")},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError("el modelo no quiso responder")
    texto = "".join(b.text for b in resp.content if b.type == "text")
    return json.loads(re.search(r"\{.*\}", texto, re.DOTALL).group(0))


def _validar(respuesta: dict, permitidos: dict, caso: dict) -> tuple:
    """Se quedan solo ids de la lista; se quitan oraciones con números que no están en el caso."""
    try:
        from criterios_clinicos import numeros_permitidos, verificar_texto
        nums = numeros_permitidos({}, {"paciente": caso})
    except Exception:
        nums, verificar_texto = None, None
    elegidas, vistos = [], set()
    for s in (respuesta or {}).get("sugerencias") or []:
        eid = str((s or {}).get("id") or "").strip()
        if eid not in permitidos or eid in vistos:
            continue
        vistos.add(eid)
        just = str(s.get("justificacion") or "").strip()[:400]
        if nums is not None and just:
            just, _quitadas = verificar_texto(just, nums)
        elegidas.append({"id": eid, "justificacion": just})
        if len(elegidas) >= MAX_SUGERENCIAS:
            break
    nota = str((respuesta or {}).get("a_tener_en_cuenta") or "").strip()[:400]
    if nums is not None and nota:
        nota, _q = verificar_texto(nota, nums)
    return elegidas, nota


def _por_reglas(seguros: list) -> list:
    """Sin modelo: los primeros del protocolo del Cuadernillo, con justificación honesta."""
    return [{"id": c["id"], "justificacion": f"Está en el protocolo «{c['protocolo']}» del Cuadernillo."}
            for c in seguros[:MIN_SUGERENCIAS + 1]]


# ─── Armado ────────────────────────────────────────────────────────────

def sugerir(datos: dict, elegir=None) -> dict:
    """Arma las sugerencias. `elegir(caso, lista)` reemplaza a Claude en las pruebas."""
    if datos.get("error"):
        return {"texto": datos["error"]}
    banco = _banco()
    cand = candidatos(datos.get("diagnostico") or "", datos.get("fuentes") or {}, banco)
    seguros = cand["seguros"]
    if not seguros:
        return {"texto": "No encontré ejercicios del banco para ese cuadro sin contraindicaciones. "
                         "Revisalo en la app.", "excluidos": cand["excluidos"]}
    lista = [{k: c[k] for k in ("id", "nombre", "protocolo", "descripcion", "indicaciones")} for c in seguros]
    con_modelo = True
    try:
        elegidas, nota = _validar((elegir or _claude_elegir)(datos["caso"], lista),
                                  {c["id"] for c in seguros}, datos["caso"])
    except Exception as e:
        print(f"[ejercicios_bot] sin modelo, uso reglas: {type(e).__name__}")
        elegidas, nota = [], ""
    if len(elegidas) < 2:
        con_modelo = False
        elegidas, nota = _por_reglas(seguros), ""
    items = []
    for s in elegidas:
        f = _ficha_ejercicio(s["id"], cand["indice"].get(s["id"], {}))
        f["justificacion"] = s["justificacion"]
        items.append(f)
    res = {"items": items, "excluidos": cand["excluidos"], "faltan": datos.get("faltan") or [],
           "presets": cand["presets"], "general": cand["general"], "con_modelo": con_modelo, "nota": nota,
           "etiqueta": datos.get("etiqueta") or ""}
    res["texto"] = formatear(res, datos.get("paciente_id"))
    return res


def _ficha_url(pid: str) -> str:
    try:
        from telegram_notify import ficha_url
        return ficha_url(pid)
    except Exception:
        return ""


def formatear(res: dict, paciente_id: str = "") -> str:
    """Texto plano para Telegram (sin Markdown)."""
    lineas = [f"Ejercicios sugeridos para {res['etiqueta']} (sugerencias para que evalúes vos):"]
    if res.get("presets") and not res.get("general"):
        lineas.append("Protocolos del Cuadernillo: " + ", ".join(res["presets"]) + ".")
    elif res.get("general"):
        lineas.append("No reconocí un diagnóstico del Cuadernillo, así que parto del acondicionamiento vocal general.")
    for i, it in enumerate(res["items"], 1):
        lineas.append("")
        lineas.append(f"{i}. {it['nombre']}")
        if it.get("justificacion"):
            lineas.append(f"• Por qué: {it['justificacion']}")
        lineas.append(f"• Dosis indicativa: {it['dosis']}")
        if it.get("precaucion"):
            lineas.append(f"• Precaución: {it['precaucion']}")
        lineas.append(f"• Fuente: {it['fuente']}")
    if res.get("excluidos"):
        lineas.append("")
        lineas.append("Descartados por contraindicación:")
        lineas += [f"• {x.get('name')}: {x.get('motivo')}" for x in res["excluidos"]]
    if res.get("nota"):
        lineas.append("")
        lineas.append(f"A tener en cuenta: {res['nota']}")
    if res.get("faltan"):
        lineas.append("")
        lineas.append("Faltan datos en la ficha: " + ", ".join(res["faltan"]) + ".")
    if not res.get("con_modelo"):
        lineas.append("")
        lineas.append("(Armado por reglas del Cuadernillo, sin la justificación por caso: el modelo no estuvo disponible.)")
    url = _ficha_url(paciente_id) if paciente_id else ""
    if url:
        lineas.append("")
        lineas.append(f"Ficha: {url}")
    texto = "\n".join(lineas)
    return texto if len(texto) <= LIMITE_TELEGRAM else texto[:LIMITE_TELEGRAM - 40] + "\n…(recortado; seguí en la app)"
