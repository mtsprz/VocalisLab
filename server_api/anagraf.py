"""VocalisLab Pro — Lector de informes ANAGRAF (sin IA).

Los informes de análisis acústico hechos con el programa ANAGRAF (LIS, CONICET)
salen siempre con el mismo formato: un encabezado, el análisis cualitativo, una
tabla de valores medidos con sus valores de referencia, LTAS, rango tonal,
fonetograma y observaciones. Este módulo los lee con reglas fijas, sin mandar
el archivo ni el texto a ningún modelo.

Reglas para que no haya errores silenciosos:
- Cada valor se guarda tal cual está impreso, con su unidad y su referencia.
- Cada campo lleva un estado: "leido", "dudoso" o "no_leido".
    leído    → la etiqueta aparece una sola vez, con la unidad esperada y un
               valor dentro de un rango posible.
    dudoso   → unidad distinta, valor fuera de rango posible, etiqueta repetida
               o los dos lectores de PDF no coinciden. Hay que confirmarlo.
    no leído → la etiqueta no aparece o no tiene número. No se infiere nada.
- El nombre del paciente del informe solo se usa para comprobar que coincide
  con el paciente elegido. Nunca se devuelve ni se guarda.
"""
import io
import re
import unicodedata
from datetime import date, datetime

LEIDO, DUDOSO, NO_LEIDO = "leido", "dudoso", "no_leido"

# (clave, etiqueta en el informe, unidad esperada, mínimo y máximo posibles)
CAMPOS = [
    ("f0", "F0", "Hz", 50, 600),
    ("et", "Et", "dB", 0, 120),
    ("f1", "F1", "Hz", 150, 1500),
    ("f2", "F2", "Hz", 500, 3500),
    ("f3", "F3", "Hz", 1500, 4500),
    ("f4", "F4", "Hz", 2500, 6000),
    ("b1", "B1", "Hz", 10, 1000),
    ("b2", "B2", "Hz", 10, 1000),
    ("b3", "B3", "Hz", 10, 1000),
    ("b4", "B4", "Hz", 10, 1000),
    ("jitter", "Jitter", "cc", 0, 20),
    ("shimmer", "Shimmer", "%", 0, 50),
    ("hn", "H/N", "dB", -10, 60),
]
NOMBRES = {
    "f0": "Frecuencia fundamental", "et": "Energía total",
    "f1": "Primer formante", "f2": "Segundo formante",
    "f3": "Tercer formante", "f4": "Cuarto formante",
    "b1": "Ancho de banda F1", "b2": "Ancho de banda F2",
    "b3": "Ancho de banda F3", "b4": "Ancho de banda F4",
    "jitter": "Jitter", "shimmer": "Shimmer", "hn": "Relación armónicos/ruido",
}
# Solo los valores en Hz se pueden comparar con las columnas de Praat. Jitter
# (cc), Shimmer y H/N de ANAGRAF usan otra escala: van aparte con su referencia.
A_COLUMNAS = {"f0": "f0_mean", "f1": "f1_hz", "f2": "f2_hz", "f3": "f3_hz", "f4": "f4_hz"}

_UNIDADES = r"Hz|dB|cc|%"
_NUM = r"-?\d+(?:[.,]\d+)?"


def _etiqueta_re(etiqueta: str) -> str:
    if etiqueta == "H/N":
        return r"H\s*/\s*N"
    return re.escape(etiqueta)


def _patron_etiqueta(etiqueta: str) -> str:
    # La etiqueta tiene que estar sola (no dentro de otra palabra ni número).
    return r"(?<![A-Za-z0-9/])" + _etiqueta_re(etiqueta) + r"(?![A-Za-z0-9])"


def normalizar(texto: str) -> str:
    """Texto plano en una línea: sin caracteres invisibles ni saltos."""
    t = (texto or "").replace("\u200b", " ").replace("\u00a0", " ").replace("\ufeff", " ")
    t = t.replace("\u2010", "-").replace("\u2011", "-").replace("\u2013", "-").replace("\u2212", "-")
    return re.sub(r"\s+", " ", t).strip()


def es_anagraf(texto: str) -> bool:
    t = normalizar(texto)
    return bool(re.search(r"ANAGRAF", t, re.I)) and bool(re.search(r"valores de referencia", t, re.I))


def _entre(t: str, desde: str, hasta_opciones, flags=re.I) -> str:
    m = re.search(desde, t, flags)
    if not m:
        return ""
    resto = t[m.end():]
    fin = len(resto)
    for h in hasta_opciones:
        m2 = re.search(h, resto, flags)
        if m2 and m2.start() < fin:
            fin = m2.start()
    return resto[:fin].strip(" :.-")


def _a_numero(s: str):
    try:
        return float(s.replace(",", "."))
    except Exception:
        return None


def _fuera_de_referencia(valor, referencia: str):
    """Solo para referencias simples "<x" o ">x"; en otro caso None."""
    if valor is None:
        return None
    m = re.fullmatch(r"\s*([<>])\s*(" + _NUM + r")\s*", referencia or "")
    if not m:
        return None
    lim = _a_numero(m.group(2))
    if lim is None:
        return None
    return valor >= lim if m.group(1) == "<" else valor <= lim


def _seccion_tabla(t: str) -> str:
    m = re.search(r"valores de referencia", t, re.I)
    if not m:
        return ""
    resto = t[m.end():]
    fin = re.search(r"Referencias\s*:", resto)
    return resto[:fin.start()] if fin else resto


def _leer_tabla(t: str) -> dict:
    sec = _seccion_tabla(t)
    # Posiciones de todas las etiquetas, para cortar cada referencia en la siguiente.
    inicios = []
    for _, etiqueta, *_ in CAMPOS:
        for m in re.finditer(_patron_etiqueta(etiqueta), sec):
            inicios.append(m.start())
    inicios.sort()

    metricas = {}
    for clave, etiqueta, unidad, vmin, vmax in CAMPOS:
        campo = {"clave": clave, "etiqueta": etiqueta, "nombre": NOMBRES[clave],
                 "valor": None, "valor_texto": None, "unidad": None,
                 "unidad_esperada": unidad, "referencia": None, "texto": None,
                 "estado": NO_LEIDO, "motivo": "", "fuera_de_referencia": None}
        apariciones = list(re.finditer(_patron_etiqueta(etiqueta), sec))
        if not sec:
            campo["motivo"] = "no se encontró la tabla de valores del informe"
            metricas[clave] = campo
            continue
        if not apariciones:
            campo["motivo"] = "no figura en la tabla"
            metricas[clave] = campo
            continue
        m_eti = apariciones[0]
        resto = sec[m_eti.end():]
        m_val = re.match(r"\s*(" + _NUM + r")\s*(" + _UNIDADES + r")?", resto)
        siguientes = [i for i in inicios if i > m_eti.start()]
        fin_fila = siguientes[0] if siguientes else len(sec)
        fila = sec[m_eti.start():fin_fila].strip()
        campo["texto"] = fila
        if not m_val:
            campo["motivo"] = "la etiqueta aparece pero sin número"
            metricas[clave] = campo
            continue
        campo["valor_texto"] = m_val.group(1)
        campo["valor"] = _a_numero(m_val.group(1))
        campo["unidad"] = m_val.group(2)
        ref = sec[m_eti.end() + m_val.end():fin_fila].strip()
        campo["referencia"] = ref or None
        motivos = []
        if len(apariciones) > 1:
            motivos.append("la etiqueta aparece más de una vez")
        if campo["unidad"] != unidad:
            motivos.append(f"unidad {campo['unidad'] or 'ausente'} en lugar de {unidad}")
        if campo["valor"] is None or not (vmin <= campo["valor"] <= vmax):
            motivos.append(f"valor fuera de lo posible ({vmin}–{vmax} {unidad}); "
                           "puede ser un error de tipeo en el informe")
        if motivos:
            campo["estado"] = DUDOSO
            campo["motivo"] = "; ".join(motivos)
        else:
            campo["estado"] = LEIDO
            campo["fuera_de_referencia"] = _fuera_de_referencia(campo["valor"], ref)
        metricas[clave] = campo
    return metricas


def _leer_fecha(t: str, hoy: date = None) -> dict:
    hoy = hoy or date.today()
    campo = {"valor": None, "texto": None, "estado": NO_LEIDO, "motivo": ""}
    ms = list(re.finditer(r"Fecha del estudio\s*:\s*(\d{1,2})\s*[-/.]\s*(\d{1,2})\s*[-/.]\s*(\d{2,4})\b", t, re.I))
    if not ms:
        campo["motivo"] = "no figura la fecha del estudio"
        return campo
    m = ms[0]
    campo["texto"] = m.group(0).split(":", 1)[1].strip()
    d, mes, a = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if a < 100:
        a += 2000
    try:
        f = date(a, mes, d)
    except ValueError:
        campo["motivo"] = "la fecha impresa no es válida"
        return campo
    campo["valor"] = f.isoformat()
    motivos = []
    if len(ms) > 1:
        motivos.append("la fecha aparece más de una vez")
    if f > hoy:
        motivos.append("la fecha es posterior a hoy")
    if f.year < 2000:
        motivos.append("la fecha es muy antigua")
    if motivos:
        campo["estado"] = DUDOSO
        campo["motivo"] = "; ".join(motivos)
    else:
        campo["estado"] = LEIDO
    return campo


def _sin_tildes(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    return "".join(c for c in s if not unicodedata.combining(c)).lower()


def _tokens(s: str) -> set:
    return {w for w in re.findall(r"[a-z]+", _sin_tildes(s)) if len(w) >= 2}


def comparar_nombre(nombre_informe: str, nombre_paciente: str):
    """'coincide', 'no_coincide', 'dudoso' o None si falta alguno.
    No devuelve el nombre: solo el resultado de la comparación."""
    a, b = _tokens(nombre_informe), _tokens(nombre_paciente)
    if not a or not b:
        return None
    comunes = a & b
    if not comunes:
        return "no_coincide"
    menor = a if len(a) <= len(b) else b
    if menor <= comunes and len(comunes) >= 2:
        return "coincide"
    return "dudoso"


def _leer_textos(t: str) -> dict:
    cuali = _entre(t, r"An[aá]lisis cualitativo\s*:", [r"An[aá]lisis cuantitativo"])
    partes = {}
    for clave, rotulo in (("espectrograma", r"a\s*-\s*Espectrograma\s*:"),
                          ("forma_de_onda", r"b\s*-\s*Forma de onda\s*:"),
                          ("contorno_amplitud", r"c\s*-\s*Contorno de amplitud\s*:"),
                          ("contorno_f0", r"d\s*-\s*Contorno de F0\s*:")):
        partes[clave] = _entre(cuali, rotulo, [r"\b[a-d]\s*-\s*[A-Z]"], flags=0) or None
    ltas = _entre(t, r"\bLTAS\b", [r"Glissando", r"Rango tonal", r"Fonetograma", r"Observaciones"])
    rango = {"min_hz": None, "max_hz": None, "calificacion": None, "texto": None,
             "estado": NO_LEIDO, "motivo": "no figura el rango tonal"}
    mr = re.search(r"Rango tonal de\s*(" + _NUM + r")\s*Hz\s*a\s*(" + _NUM + r")\s*Hz(?:\s*\(([^)]*)\))?", t, re.I)
    if mr:
        mn, mx = _a_numero(mr.group(1)), _a_numero(mr.group(2))
        rango.update({"min_hz": mn, "max_hz": mx, "calificacion": (mr.group(3) or "").strip() or None,
                      "texto": mr.group(0)})
        if mn is not None and mx is not None and 30 <= mn < mx <= 2500:
            rango.update({"estado": LEIDO, "motivo": ""})
        else:
            rango.update({"estado": DUDOSO, "motivo": "valores del rango tonal fuera de lo posible"})
    glissando = _entre(t, r"Rango tonal de[^)]*\)", [r"Fonetograma", r"Observaciones"]) if mr and mr.group(3) else ""
    fono_txt = _entre(t, r"Fonetograma", [r"Observaciones"])
    fonetograma = {}
    rotulos = [("campo_vocal", r"Campo vocal\s*:"), ("rango_vocal", r"Rango vocal\s*:"),
               ("rango_dinamico", r"Rango din[aá]mico\s*:"), ("cpps", r"CPPS\s*:"),
               ("f0_habitual", r"F0 habitual\s*:")]
    for clave, rotulo in rotulos:
        otros = [r for c, r in rotulos if c != clave]
        v = _entre(fono_txt, rotulo, otros)
        fonetograma[clave] = v or None
    conclusion = _entre(t, r"Observaciones y sugerencias?\s*:",
                        [r"Ante cualquier consulta", r"\+?\d[\d\s-]{7,}\d", r"\bLic\.", r"\bM\.\s*P\b"])
    solicitado = _entre(t, r"Solicitado por\s*:", [r"An[aá]lisis realizado", r"ANAGRAF", r"vocal\b",
                                                    r"An[aá]lisis cualitativo"])
    return {"cualitativo": partes, "ltas": ltas or None, "rango_tonal": rango,
            "glissando": glissando or None, "fonetograma": fonetograma,
            "conclusion": conclusion or None, "solicitado_por": solicitado or None}


def leer_anagraf(texto: str, nombre_paciente: str = None, hoy: date = None) -> dict:
    """Lee el texto de un informe ANAGRAF. No llama a ningún modelo."""
    t = normalizar(texto)
    if not es_anagraf(t):
        return {"es_anagraf": False, "error": "El archivo no tiene el formato de un informe ANAGRAF."}
    nombre_informe = _entre(t, r"Apellido y nombre\s*:", [r"Fecha del estudio"])
    res = {"es_anagraf": True, "origen": "ANAGRAF", "fecha": _leer_fecha(t, hoy),
           "metricas": _leer_tabla(t),
           "coincide_paciente": comparar_nombre(nombre_informe, nombre_paciente or "")}
    res.update(_leer_textos(t))
    res["avisos"] = avisos(res)
    return res


def avisos(res: dict) -> list:
    out = []
    if res["fecha"]["estado"] != LEIDO:
        out.append(f"Fecha del estudio: {res['fecha']['motivo']}. Cargala a mano antes de guardar.")
    for c in res["metricas"].values():
        if c["estado"] == DUDOSO:
            out.append(f"{c['etiqueta']} dudoso: {c['motivo']}. Confirmalo o corregilo mirando el PDF.")
        elif c["estado"] == NO_LEIDO:
            out.append(f"{c['etiqueta']} no leído: {c['motivo']}.")
    cp = res.get("coincide_paciente")
    if cp == "no_coincide":
        out.append("El nombre del informe no coincide con el paciente elegido. Revisá que sea el informe correcto.")
    elif cp == "dudoso":
        out.append("El nombre del informe coincide solo en parte con el paciente elegido. Revisalo.")
    return out


# ─── PDF ───────────────────────────────────────────────────────────────

def textos_de_pdf(data: bytes) -> list:
    """Texto del PDF con cada lector disponible: [(lector, texto), ...]."""
    out = []
    try:
        from pypdf import PdfReader
        r = PdfReader(io.BytesIO(data))
        out.append(("pypdf", "\n".join((p.extract_text() or "") for p in r.pages[:6])))
    except Exception as e:
        print(f"[anagraf] pypdf no pudo leer: {str(e)[:120]}")
    try:
        import fitz  # pymupdf
        doc = fitz.open(stream=data, filetype="pdf")
        out.append(("pymupdf", "\n".join(p.get_text() for p in list(doc)[:6])))
    except Exception as e:
        print(f"[anagraf] pymupdf no pudo leer: {str(e)[:120]}")
    return [(n, t) for n, t in out if t and t.strip()]


def combinar(lecturas: list) -> dict:
    """Une lo leído por varios lectores de PDF. Si no coinciden en un valor o
    en la fecha, ese campo queda dudoso."""
    validas = [r for r in lecturas if r.get("es_anagraf")]
    if not validas:
        return lecturas[0] if lecturas else {"es_anagraf": False, "error": "El PDF no tiene texto legible."}
    base = validas[0]
    for otra in validas[1:]:
        for clave, c in base["metricas"].items():
            o = otra["metricas"].get(clave) or {}
            if c["valor_texto"] != o.get("valor_texto") or c["unidad"] != o.get("unidad"):
                if c["estado"] == LEIDO or o.get("estado") == LEIDO:
                    c["estado"] = DUDOSO
                    c["fuera_de_referencia"] = None
                    c["motivo"] = "los dos lectores del PDF no coinciden en este valor"
        if base["fecha"]["valor"] != otra["fecha"]["valor"] and base["fecha"]["estado"] == LEIDO:
            base["fecha"]["estado"] = DUDOSO
            base["fecha"]["motivo"] = "los dos lectores del PDF no coinciden en la fecha"
        if base.get("coincide_paciente") != otra.get("coincide_paciente"):
            base["coincide_paciente"] = "dudoso"
    base["lectores"] = len(validas)
    base["avisos"] = avisos(base)
    return base


def leer_anagraf_pdf(data: bytes, nombre_paciente: str = None, hoy: date = None) -> dict:
    textos = textos_de_pdf(data)
    if not textos:
        return {"es_anagraf": False, "error": "El PDF no tiene texto legible (puede ser escaneado)."}
    return combinar([leer_anagraf(t, nombre_paciente, hoy) for _, t in textos])


def para_guardar(res: dict, confirmados: dict = None) -> tuple:
    """Arma (metrics, cross_check) para /api/analisis_acusticos a partir de lo
    que el profesional revisó. `confirmados` es {clave: valor} con los valores
    que confirmó o cargó a mano; un dudoso sin confirmar no se guarda."""
    confirmados = confirmados or {}
    metrics, anagraf = {}, {}
    for clave, c in res["metricas"].items():
        if clave in confirmados and confirmados[clave] is None:
            anagraf[clave] = {"etiqueta": c["etiqueta"], "estado": "omitido", "motivo": c["motivo"] or "lo dejaste afuera",
                              "valor_impreso": c["valor_texto"]}
            continue
        if clave in confirmados:
            valor = float(confirmados[clave])
            if c["estado"] == NO_LEIDO:
                estado = "cargado_a_mano"
            elif c["valor"] is not None and valor == c["valor"]:
                estado = "confirmado" if c["estado"] == DUDOSO else LEIDO
            else:
                estado = "corregido"
        elif c["estado"] == LEIDO:
            valor, estado = c["valor"], LEIDO
        else:
            anagraf[clave] = {"etiqueta": c["etiqueta"], "estado": c["estado"], "motivo": c["motivo"]}
            continue
        anagraf[clave] = {"etiqueta": c["etiqueta"], "valor": valor, "unidad": c["unidad_esperada"],
                          "referencia": c["referencia"], "estado": estado,
                          "valor_impreso": c["valor_texto"],
                          "fuera_de_referencia": _fuera_de_referencia(valor, c["referencia"] or "")}
        if clave in A_COLUMNAS:
            metrics[A_COLUMNAS[clave]] = valor
    cross = {"origen_externo": "ANAGRAF", "lector": "reglas fijas, sin IA",
             "anagraf": anagraf, "fecha_estudio": res["fecha"]["valor"],
             "solicitado_por": res.get("solicitado_por"),
             "cualitativo": res.get("cualitativo"), "ltas": res.get("ltas"),
             "rango_tonal": res.get("rango_tonal"), "glissando": res.get("glissando"),
             "fonetograma": res.get("fonetograma"), "conclusion": res.get("conclusion")}
    return metrics, cross


# ─── Endpoint ──────────────────────────────────────────────────────────

from fastapi import APIRouter, File, Form, HTTPException, UploadFile  # noqa: E402

router = APIRouter()


def _nombre_paciente(pid: str) -> str:
    if not pid:
        return ""
    try:
        from api_clinica import supabase
        filas = supabase.table("pacientes").select("nombre_completo,nombre").eq("id", pid).execute().data or []
        if filas:
            return filas[0].get("nombre_completo") or filas[0].get("nombre") or ""
    except Exception as e:
        print(f"[anagraf] no pude leer el paciente: {str(e)[:120]}")
    return ""


@router.post("/api/analisis-externo/anagraf")
async def leer_informe_anagraf(archivo: UploadFile = File(...), paciente_id: str = Form("")):
    data = await archivo.read()
    if not data or len(data) < 100:
        raise HTTPException(status_code=400, detail="Archivo vacío o demasiado pequeño")
    if len(data) > 12 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Archivo mayor a 12 MB")
    res = leer_anagraf_pdf(data, _nombre_paciente(paciente_id))
    res["ok"] = bool(res.get("es_anagraf"))
    return res


def pendientes(res: dict, confirmados: dict, fecha: str, paciente_confirmado: bool) -> list:
    """Lo que falta revisar antes de guardar. Vacío = se puede guardar."""
    falta = []
    if not fecha and res["fecha"]["estado"] != LEIDO:
        falta.append("la fecha del estudio")
    for clave, c in res["metricas"].items():
        if c["estado"] == DUDOSO and clave not in confirmados:
            falta.append(f"confirmar o corregir {c['etiqueta']}")
    if res.get("coincide_paciente") in ("no_coincide", "dudoso") and not paciente_confirmado:
        falta.append("confirmar que el informe es de este paciente")
    return falta


@router.post("/api/analisis-externo/anagraf/guardar")
async def guardar_informe_anagraf(archivo: UploadFile = File(...), paciente_id: str = Form(...),
                                  confirmados_json: str = Form("{}"), fecha: str = Form(""),
                                  paciente_confirmado: str = Form("")):
    """Vuelve a leer el PDF (mismo resultado, sin IA), aplica lo que revisó el
    profesional y guarda. Se niega si quedó algo dudoso sin revisar."""
    import json
    data = await archivo.read()
    if not data or len(data) < 100:
        raise HTTPException(status_code=400, detail="Archivo vacío o demasiado pequeño")
    res = leer_anagraf_pdf(data, _nombre_paciente(paciente_id))
    if not res.get("es_anagraf"):
        raise HTTPException(status_code=400, detail=res.get("error") or "No es un informe ANAGRAF")
    try:
        crudo = json.loads(confirmados_json or "{}")
        confirmados = {k: (None if v is None or v == "" else float(str(v).replace(",", ".")))
                       for k, v in crudo.items() if k in res["metricas"]}
    except (ValueError, AttributeError):
        raise HTTPException(status_code=400, detail="Algún valor cargado no es un número")
    falta = pendientes(res, confirmados, fecha.strip(), paciente_confirmado == "si")
    if falta:
        raise HTTPException(status_code=400, detail="Antes de guardar falta: " + "; ".join(falta) + ".")
    fecha_final = fecha.strip()[:10] or res["fecha"]["valor"]
    metrics, cross = para_guardar(res, confirmados)
    cross["fecha_estudio"] = fecha_final
    cross["fecha_corregida"] = bool(fecha.strip()) and fecha_final != res["fecha"]["valor"]
    from api_clinica import guardar_analisis
    resp = await guardar_analisis(paciente_id=paciente_id, evaluacion_id="",
                                  metrics_json=json.dumps(metrics), cross_check_json=json.dumps(cross),
                                  charts_json="{}", modo="externo", fecha=fecha_final)
    return {"ok": True, "metrics": metrics, "anagraf": cross["anagraf"], "fecha": fecha_final,
            "guardado": json.loads(resp.body)}

