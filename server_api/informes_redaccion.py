"""Redacción de informes fonoaudiológicos de voz: creador con datos, párrafos por
área y pronóstico, e IA para redactar, reescribir, dictar y revisar.

Cómo arma un informe:
1. Borrador por reglas fijas con los datos guardados del paciente (anamnesis,
   evaluaciones, análisis acústicos confirmados, sesiones numeradas). Lo que la
   app no sabe queda marcado «[completar …]», «[revisar …]» o «[elegir …]».
2. Párrafos preseteados por área (calidad de la voz, respiración,
   autopercepción, cuidado de la voz, compromiso, voz cantada) con tres
   pronósticos: bueno, intermedio o malo. La app sugiere el pronóstico de cada
   área con los datos y el profesional lo cambia con un toque. El texto se
   adapta al destinatario (técnico para ORL y colegas, llano para escuela o
   academia, en segunda persona para el paciente). Los párrafos se pueden
   reescribir y quedan guardados como propios.
3. IA (Gemini y, de respaldo, Groq) para redactar todo, reescribir una
   sección con una indicación o con lo que se dictó, y revisar el informe con
   sugerencias para aceptar o descartar.
   · A la IA nunca va el nombre, DNI, teléfono, mail, obra social ni fecha de
     nacimiento: va la edad, el sexo, la ocupación y los datos clínicos, con
     los textos libres limpiados (ejercicios_bot.limpiar_texto). El nombre se
     vuelve a poner acá, después.
   · Todo número que la IA escriba y no esté en los datos queda marcado
     «[revisar: …]», y el PDF no se arma mientras quede una marca.
   · Si la IA no responde, el informe sigue como estaba.

- GET    /api/redaccion-informes/tipos
- GET    /api/redaccion-informes/parrafos               banco de párrafos (con los propios)
- PUT    /api/redaccion-informes/parrafos               {area, pronostico, registro, texto} ("" vuelve al original)
- POST   /api/redaccion-informes/areas-texto            {destinatario, areas, sexo}
- GET    /api/redaccion-informes/{pid}                  informes guardados
- POST   /api/redaccion-informes/{pid}/borrador         {tipo, destinatario}
- POST   /api/redaccion-informes/{pid}/ia/redactar      informe actual + instrucción → secciones
- POST   /api/redaccion-informes/{pid}/ia/seccion       una sección + instrucción o dictado → texto
- POST   /api/redaccion-informes/{pid}/ia/marca         completa SOLO una marca con datos de la ficha
- POST   /api/redaccion-informes/{pid}/revisar          sugerencias (reglas fijas + IA)
- PUT    /api/redaccion-informes/{pid}/{iid}            guarda (iid = "nuevo" crea)
- DELETE /api/redaccion-informes/{pid}/{iid}
- POST   /api/redaccion-informes/{pid}/pdf              {titulo, destinatario, secciones, fecha, firmar}

Los informes y los párrafos propios viven en asistente_config
(«informes_redactados:<pid>», «informes_parrafos»), sin tablas nuevas.
"""
import io
import json
import re
import uuid
from datetime import date, datetime
from xml.sax.saxutils import escape

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

router = APIRouter()

MARCA = re.compile(r"\[(completar|revisar|elegir)[^\]]*\]", re.I)
MAX_INFORMES = 60
MAX_TEXTO = 6000
MAX_FILAS_TABLA = 12

TITULOS_SECCION = {
    "apertura": "",
    "motivo": "Motivo de consulta",
    "antecedentes": "Antecedentes",
    "hallazgos": "Hallazgos de la evaluación",
    "impresion": "Impresión fonoaudiológica",
    "tratamiento": "Tratamiento realizado",
    "evolucion": "Evolución",
    "comparacion": "Comparación entre la evaluación inicial y la última",
    "areas": "Desempeño por área",
    "estado_actual": "Estado actual",
    "pronostico": "Pronóstico",
    "indicaciones": "Indicaciones y sugerencias",
    "sugerencias_institucion": "Sugerencias para la institución",
    "sugerencias_canto": "Sugerencias para las clases de canto",
    "plan": "Plan de trabajo",
    "solicitud": "Se solicita",
    "constancia": "",
    "cuerpo": "Informe",
}

# Estructura de cada tipo: secciones en orden y áreas con párrafos por pronóstico.
TIPOS = {
    "fin_tratamiento": {
        "nombre": "Finalización de tratamiento (alta)",
        "titulo": "Informe de finalización de tratamiento fonoaudiológico",
        "secciones": ["apertura", "motivo", "tratamiento", "evolucion", "comparacion", "areas",
                      "pronostico", "indicaciones"],
        "areas": ["calidad", "respiracion", "autopercepcion", "uso", "adherencia"],
        "para": "ORL u otro médico que pidió el informe al terminar las sesiones",
    },
    "evolucion": {
        "nombre": "Evolución",
        "titulo": "Informe de evolución fonoaudiológica",
        "secciones": ["apertura", "motivo", "tratamiento", "evolucion", "comparacion", "areas",
                      "pronostico", "plan"],
        "areas": ["calidad", "respiracion", "autopercepcion", "uso", "adherencia"],
        "para": "ORL, médico o colega que quiere saber cómo va el tratamiento",
    },
    "evaluacion": {
        "nombre": "Evaluación inicial",
        "titulo": "Informe de evaluación fonoaudiológica",
        "secciones": ["apertura", "motivo", "antecedentes", "hallazgos", "impresion", "pronostico", "plan"],
        "areas": [],
        "para": "ORL o médico derivante, después de la primera evaluación",
    },
    "derivacion": {
        "nombre": "Derivación o interconsulta",
        "titulo": "Nota de interconsulta",
        "secciones": ["apertura", "motivo", "hallazgos", "solicitud"],
        "areas": [],
        "para": "pedir una evaluación o estudio a otro profesional",
    },
    "escolar": {
        "nombre": "Escuela o institución",
        "titulo": "Informe fonoaudiológico",
        "secciones": ["apertura", "motivo", "tratamiento", "areas", "sugerencias_institucion", "pronostico"],
        "areas": ["calidad", "respiracion", "uso", "adherencia"],
        "para": "escuela, trabajo u otra institución, en lenguaje claro",
    },
    "academia_canto": {
        "nombre": "Profesor/a o academia de canto",
        "titulo": "Informe fonoaudiológico para la práctica de canto",
        "secciones": ["apertura", "motivo", "areas", "sugerencias_canto", "pronostico"],
        "areas": ["calidad", "respiracion", "uso", "canto"],
        "para": "profesor/a de canto, coro o academia",
    },
    "constancia": {
        "nombre": "Constancia de tratamiento",
        "titulo": "Constancia",
        "secciones": ["constancia"],
        "areas": [],
        "para": "trabajo, escuela u obra social que pide constancia de que hace tratamiento",
    },
    "libre": {
        "nombre": "Libre",
        "titulo": "Informe fonoaudiológico",
        "secciones": ["cuerpo"],
        "areas": [],
        "para": "cualquier otro pedido",
    },
}

DESTINATARIOS = {
    "orl": "Otorrinolaringología",
    "medico": "Otro profesional de la salud",
    "colega": "Colega fonoaudiólogo/a",
    "institucion": "Escuela o institución",
    "canto": "Profesor/a de canto",
    "paciente": "Paciente",
}
# Registro del texto según quién lo lee.
REGISTRO = {"orl": "tecnico", "medico": "tecnico", "colega": "tecnico",
            "institucion": "llano", "canto": "llano", "paciente": "paciente"}
DESTINATARIO_DE_TIPO = {"escolar": "institucion", "academia_canto": "canto"}

PRONOSTICOS = ["bueno", "intermedio", "malo"]
PRONOSTICO_NOMBRE = {"bueno": "Bueno", "intermedio": "Intermedio", "malo": "Malo"}

AREAS = {
    "calidad": "Calidad de la voz",
    "respiracion": "Respiración y coordinación con la voz",
    "autopercepcion": "Cómo percibe su voz",
    "uso": "Uso y cuidado de la voz",
    "adherencia": "Compromiso con el tratamiento",
    "canto": "Voz cantada",
}

# Banco de párrafos: área → pronóstico → registro. {quien} = «el paciente»,
# «la paciente» o «el/la paciente» según el sexo cargado. Sin adjetivos con género.
PARRAFOS = {
    "calidad": {
        "bueno": {
            "tecnico": "Calidad vocal: voz eufónica o con alteraciones mínimas, estable durante el habla y sin signos relevantes de esfuerzo fonatorio.",
            "llano": "Voz: la voz se escucha clara y estable, y {quien} puede hablar durante la jornada sin forzar ni cansarse.",
            "paciente": "Tu voz: hoy suena clara y estable, y podés usarla en tu día sin esfuerzo.",
        },
        "intermedio": {
            "tecnico": "Calidad vocal: persiste una disfonía de grado leve a moderado, con signos de esfuerzo que se acentúan ante la demanda vocal sostenida.",
            "llano": "Voz: la voz mejoró, aunque todavía puede escucharse ronca o cansada después de hablar mucho o en lugares con ruido.",
            "paciente": "Tu voz: mejoró, pero todavía se cansa o se pone ronca cuando la usás mucho.",
        },
        "malo": {
            "tecnico": "Calidad vocal: persiste una disfonía de grado moderado a severo, con esfuerzo fonatorio marcado y escasa respuesta a las estrategias trabajadas.",
            "llano": "Voz: la voz todavía se escucha ronca o forzada y se cansa con facilidad, por eso necesita cuidados especiales en las actividades en las que tiene que hablar mucho.",
            "paciente": "Tu voz: todavía suena forzada y se cansa rápido, así que es importante seguir con los cuidados y los ejercicios.",
        },
    },
    "respiracion": {
        "bueno": {
            "tecnico": "Coordinación fonorrespiratoria: adecuada, con buen sostén del aire durante el habla y tiempos de fonación dentro de lo esperado.",
            "llano": "Respiración: respira y habla de forma coordinada, sin quedarse sin aire al hablar.",
            "paciente": "Respiración: coordinás bien el aire con la voz y no te quedás sin aire al hablar.",
        },
        "intermedio": {
            "tecnico": "Coordinación fonorrespiratoria: en proceso de adquisición; logra sostener el aire en tareas dirigidas, con dificultad para generalizarlo al habla espontánea.",
            "llano": "Respiración: aprendió a coordinar la respiración con la voz en los ejercicios, y todavía le cuesta sostenerlo al hablar de corrido.",
            "paciente": "Respiración: en los ejercicios ya coordinás el aire con la voz; el paso que falta es hacerlo también cuando hablás de corrido.",
        },
        "malo": {
            "tecnico": "Coordinación fonorrespiratoria: alterada, con tiempos de fonación reducidos y pausas respiratorias insuficientes durante el habla.",
            "llano": "Respiración: todavía se queda sin aire al hablar y necesita hacer pausas seguido.",
            "paciente": "Respiración: todavía te quedás sin aire al hablar, así que vamos a seguir trabajando las pausas y el apoyo.",
        },
    },
    "autopercepcion": {
        "bueno": {
            "tecnico": "Autopercepción: refiere escaso o nulo impacto de la voz en su vida diaria, en concordancia con lo observado en sesión.",
            "llano": "Cómo siente su voz: siente que la voz ya no le limita en sus actividades.",
            "paciente": "Cómo sentís tu voz: me contás que ya no te limita en tus actividades.",
        },
        "intermedio": {
            "tecnico": "Autopercepción: refiere un impacto leve a moderado de la voz en sus actividades, con tendencia a la mejoría.",
            "llano": "Cómo siente su voz: siente que mejoró, aunque todavía le molesta en algunas situaciones.",
            "paciente": "Cómo sentís tu voz: notás la mejoría, aunque todavía te molesta en algunas situaciones.",
        },
        "malo": {
            "tecnico": "Autopercepción: refiere un impacto marcado de la voz en su vida diaria, social y laboral.",
            "llano": "Cómo siente su voz: siente que la voz le limita en varias actividades del día.",
            "paciente": "Cómo sentís tu voz: todavía te limita en varias actividades, y eso es algo que vamos a seguir trabajando.",
        },
    },
    "uso": {
        "bueno": {
            "tecnico": "Conducta vocal: incorporó las pautas de higiene vocal y regula la intensidad y el tiempo de uso según la demanda.",
            "llano": "Cuidado de la voz: aprendió a cuidarla: evita gritar, toma agua y hace pausas cuando habla mucho.",
            "paciente": "Cuidado de la voz: incorporaste los cuidados: evitás gritar, tomás agua y hacés pausas cuando hablás mucho.",
        },
        "intermedio": {
            "tecnico": "Conducta vocal: conoce las pautas de higiene vocal y las aplica de forma parcial; persisten conductas de abuso o mal uso en situaciones de alta demanda.",
            "llano": "Cuidado de la voz: conoce los cuidados de la voz, pero todavía le cuesta aplicarlos cuando hay mucho ruido o tiene que hablar fuerte.",
            "paciente": "Cuidado de la voz: conocés los cuidados, y todavía te cuesta aplicarlos cuando hay ruido o tenés que hablar fuerte.",
        },
        "malo": {
            "tecnico": "Conducta vocal: persisten conductas de abuso y mal uso vocal, con escasa incorporación de las pautas de higiene vocal.",
            "llano": "Cuidado de la voz: todavía grita o fuerza la voz con frecuencia, y necesita ayuda de su entorno para cuidarla.",
            "paciente": "Cuidado de la voz: todavía forzás o gritás seguido, así que este es el punto más importante para trabajar.",
        },
    },
    "adherencia": {
        "bueno": {
            "tecnico": "Adherencia: asistencia regular a las sesiones y práctica sostenida de los ejercicios indicados.",
            "llano": "Compromiso: asiste con regularidad y practica los ejercicios en casa.",
            "paciente": "Compromiso: viniste con regularidad y practicaste en casa, y eso se nota.",
        },
        "intermedio": {
            "tecnico": "Adherencia: asistencia y práctica domiciliaria irregulares, lo que enlentece la evolución.",
            "llano": "Compromiso: la asistencia y la práctica en casa fueron irregulares, y eso hace que la mejoría sea más lenta.",
            "paciente": "Compromiso: faltaste a algunas sesiones o practicaste poco en casa, y eso hace que la mejoría sea más lenta.",
        },
        "malo": {
            "tecnico": "Adherencia: inasistencias reiteradas y escasa práctica domiciliaria, lo que limita los resultados del tratamiento.",
            "llano": "Compromiso: faltó varias veces y practicó poco en casa, lo que limita los resultados.",
            "paciente": "Compromiso: hubo muchas faltas y poca práctica en casa, y eso limita lo que podemos lograr.",
        },
    },
    "canto": {
        "bueno": {
            "tecnico": "Voz cantada: en condiciones de retomar la práctica de canto con su carga habitual, con precalentamiento y enfriamiento vocal.",
            "llano": "Canto: puede retomar las clases con su carga habitual, siempre con precalentamiento y enfriamiento de la voz.",
            "paciente": "Canto: podés volver a cantar con tu carga de siempre, con precalentamiento y enfriamiento.",
        },
        "intermedio": {
            "tecnico": "Voz cantada: puede retomar el canto de forma gradual, con sesiones breves, tesitura cómoda y sin exigir los extremos del registro.",
            "llano": "Canto: puede retomar las clases de a poco: clases cortas, en un registro cómodo y sin forzar agudos ni volumen.",
            "paciente": "Canto: podés volver de a poco, con prácticas cortas, en un registro cómodo y sin forzar agudos ni volumen.",
        },
        "malo": {
            "tecnico": "Voz cantada: se sugiere suspender por el momento la práctica de canto exigente hasta una nueva evaluación.",
            "llano": "Canto: por ahora conviene suspender el canto exigente hasta una nueva evaluación.",
            "paciente": "Canto: por ahora conviene que no cantes con exigencia hasta que te vuelva a evaluar.",
        },
    },
}

PRONOSTICO_TEXTO = {
    "bueno": {
        "tecnico": "Pronóstico favorable. Se espera sostener los logros alcanzados con la continuidad de las pautas indicadas.",
        "llano": "Se espera que siga bien, siempre que mantenga los cuidados de la voz.",
        "paciente": "Lo que esperamos: que sigas bien, manteniendo los cuidados de tu voz.",
    },
    "intermedio": {
        "tecnico": "Pronóstico reservado, sujeto a la continuidad del tratamiento y a la incorporación de las pautas de cuidado vocal.",
        "llano": "Se espera que siga mejorando, siempre que continúe con el tratamiento y los cuidados indicados.",
        "paciente": "Lo que esperamos: que sigas mejorando si seguís con el tratamiento y los cuidados.",
    },
    "malo": {
        "tecnico": "Pronóstico desfavorable en las condiciones actuales. Se sugiere reevaluación otorrinolaringológica.",
        "llano": "Por ahora la mejoría es limitada: necesita seguir en tratamiento y con controles médicos.",
        "paciente": "Lo que esperamos: por ahora la mejoría es limitada, así que conviene seguir el tratamiento y hacer un control con el otorrino.",
    },
}

SUGERENCIAS_INSTITUCION = (
    "• Permitir que tenga agua a mano y tome pequeños sorbos durante el día.\n"
    "• Evitar que tenga que hablar por encima del ruido: pedir silencio antes de que hable o, si hace falta, usar un micrófono.\n"
    "• Favorecer pausas de voz entre las actividades que exigen hablar mucho.\n"
    "• Avisar a la familia o al profesional si la ronquera dura más de dos semanas, si aparece dolor o si pierde la voz.\n"
    "[revisar: sugerencias para este caso]")

SUGERENCIAS_CANTO = (
    "• Precalentamiento vocal antes de cada clase y enfriamiento al terminar.\n"
    "• Trabajar en un registro cómodo, sin forzar agudos ni volumen.\n"
    "• Clases cortas al principio, aumentando el tiempo de a poco.\n"
    "• Suspender el ejercicio si aparece ronquera, dolor o cansancio de la voz.\n"
    "[revisar: sugerencias para este caso]")


# ─── Utilidades ──────────────────────────────────────────────────────

def _fecha(v) -> str:
    """dd/mm/aaaa desde ISO o date; '' si no hay."""
    if not v:
        return ""
    from fechas import a_ar
    dt = a_ar(v)
    if dt:
        return dt.strftime("%d/%m/%Y")
    s = str(v)[:10]
    try:
        return datetime.strptime(s, "%Y-%m-%d").strftime("%d/%m/%Y")
    except ValueError:
        return s


def _num(v):
    try:
        if v is None or v == "" or isinstance(v, bool):
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def _f(v, nd=1) -> str:
    n = _num(v)
    if n is None:
        return "—"
    t = f"{n:.{nd}f}".rstrip("0").rstrip(".") if nd else str(int(round(n)))
    return t.replace(".", ",")


def _limpio(s) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip().rstrip(".")


def quien(sexo) -> str:
    s = str(sexo or "").strip().lower()
    if s.startswith(("f", "mu")):
        return "la paciente"
    if s.startswith(("m", "v", "h")):
        return "el paciente"
    return "el/la paciente"


def registro_de(destinatario: str) -> str:
    return REGISTRO.get(destinatario, "tecnico")


def marcas_pendientes(secciones: list) -> list:
    """Marcas «[completar …]» que quedan en el texto, con su sección."""
    out = []
    for s in secciones or []:
        for m in MARCA.finditer(str(s.get("texto") or "")):
            out.append(f"{s.get('titulo') or 'Texto'}: {m.group(0)}")
    return out


def _tabla_limpia(t) -> list:
    if not isinstance(t, list):
        return []
    filas = []
    for fila in t[:MAX_FILAS_TABLA + 1]:
        if isinstance(fila, list) and fila:
            filas.append([str(c if c is not None else "")[:80] for c in fila[:5]])
    return filas if len(filas) >= 2 else []


def limpiar_secciones(secciones) -> list:
    out = []
    for s in (secciones or [])[:24]:
        if not isinstance(s, dict):
            continue
        titulo = _limpio(s.get("titulo"))[:120]
        texto = str(s.get("texto") or "").replace("\r\n", "\n").strip()[:MAX_TEXTO]
        tabla = _tabla_limpia(s.get("tabla"))
        if titulo or texto or tabla:
            item = {"clave": str(s.get("clave") or "")[:30], "titulo": titulo, "texto": texto}
            if tabla:
                item["tabla"] = tabla
            out.append(item)
    return out


# ─── Párrafos por área y pronóstico ──────────────────────────────────

def _cfg():
    from asistente import config_guardar, config_leer
    return config_leer, config_guardar


def parrafos_propios() -> dict:
    """{area: {pronostico: {registro: texto}}} que el profesional reescribió."""
    try:
        leer, _ = _cfg()
        v = leer("informes_parrafos") or {}
        return v if isinstance(v, dict) else {}
    except Exception:
        return {}


def banco(propios: dict = None) -> dict:
    """Banco completo con los párrafos propios encima de los originales."""
    propios = parrafos_propios() if propios is None else propios
    out = {}
    for area, por_pron in PARRAFOS.items():
        out[area] = {}
        for pron, por_reg in por_pron.items():
            out[area][pron] = {}
            for reg, texto in por_reg.items():
                propio = (((propios.get(area) or {}).get(pron) or {}).get(reg) or "").strip()
                out[area][pron][reg] = propio or texto
    return out


def parrafo(area: str, pronostico: str, registro: str, sexo=None, propios: dict = None) -> str:
    if area not in PARRAFOS:
        return ""
    if pronostico not in PRONOSTICOS:
        return f"{AREAS[area]}: [elegir: pronóstico bueno, intermedio o malo]"
    texto = banco(propios)[area][pronostico].get(registro) or PARRAFOS[area][pronostico]["tecnico"]
    q = quien(sexo)
    texto = texto.replace("{quien}", q).replace("{Quien}", q[:1].upper() + q[1:])
    return texto


def texto_areas(areas: dict, registro: str, sexo=None, orden: list = None, propios: dict = None) -> str:
    propios = parrafos_propios() if propios is None else propios
    claves = [a for a in (orden or list(areas.keys())) if a in AREAS]
    return "\n".join(parrafo(a, (areas or {}).get(a) or "", registro, sexo, propios) for a in claves)


def areas_dict(v) -> dict:
    """{area: pronóstico} desde un dict o desde la lista [{clave, elegido}] del borrador."""
    if isinstance(v, list):
        v = {str((x or {}).get("clave")): (x or {}).get("elegido") for x in v if isinstance(x, dict)}
    if not isinstance(v, dict):
        return {}
    return {a: p for a, p in v.items() if a in AREAS and p in PRONOSTICOS}


def pronostico_global(areas: dict):
    """Pronóstico general sugerido a partir de las áreas elegidas."""
    vals = [v for v in (areas or {}).values() if v in PRONOSTICOS]
    if not vals:
        return None
    malos = vals.count("malo")
    if malos and malos * 2 >= len(vals):
        return "malo"
    if all(v == "bueno" for v in vals):
        return "bueno"
    return "intermedio"


def texto_pronostico(pron, registro: str) -> str:
    if pron not in PRONOSTICOS:
        return "[elegir: pronóstico bueno, intermedio o malo]"
    return PRONOSTICO_TEXTO[pron][registro]


# Cuál es "mejor" en cada medida (para sugerir y para la tabla).
MEDIDAS = [
    # (etiqueta, fuente, campo, unidad, decimales, dirección: +1 más alto es mejor, -1 más bajo es mejor, 0 sin dirección)
    ("VHI-10", "evaluaciones", "vhi10_score", "/40", 0, -1),
    ("Autopercepción de la voz", "evaluaciones", "autopercepcion_vocal", "/10", 0, +1),
    ("Grado general GRBAS (G)", "evaluaciones", "grbas.G", "", 0, -1),
    ("TMF vocal sostenida", "evaluaciones", "tme_o", "s", 1, +1),
    ("Jitter local", "analisis_acusticos", "jitter_local_pct", "%", 2, -1),
    ("Shimmer local", "analisis_acusticos", "shimmer_local_pct", "%", 2, -1),
    ("HNR", "analisis_acusticos", "hnr_db", "dB", 1, +1),
    ("CPPS", "analisis_acusticos", "cpps_db", "dB", 1, +1),
    ("AVQI", "analisis_acusticos", "avqi", "", 2, -1),
]


def _valor(fila: dict, campo: str):
    if "." in campo:
        a, b = campo.split(".", 1)
        sub = fila.get(a)
        return _num(sub.get(b)) if isinstance(sub, dict) else None
    return _num(fila.get(campo))


def serie(datos: dict, fuente: str, campo: str) -> list:
    filas = sorted(datos.get(fuente) or [], key=lambda e: str(e.get("fecha") or ""))
    return [(x.get("fecha"), _valor(x, campo)) for x in filas if _valor(x, campo) is not None]


def comparaciones(datos: dict) -> list:
    """Medidas con al menos dos registros: primera y última, con su cambio."""
    out = []
    for etiqueta, fuente, campo, unidad, nd, direccion in MEDIDAS:
        pts = serie(datos, fuente, campo)
        if len(pts) < 2:
            continue
        (f1, a), (f2, b) = pts[0], pts[-1]
        if direccion == 0 or a == b:
            cambio = "sin cambios" if a == b else ""
        else:
            cambio = "mejoró" if (b - a) * direccion > 0 else "empeoró"
        out.append({"medida": etiqueta, "unidad": unidad, "inicial": a, "final": b,
                    "fecha_inicial": f1, "fecha_final": f2, "nd": nd, "cambio": cambio})
    return out


def tabla_comparacion(datos: dict) -> list:
    comp = comparaciones(datos)
    if not comp:
        return []
    filas = [["Medida", "Inicial", "Última", "Cambio"]]
    for c in comp:
        u = f" {c['unidad']}" if c["unidad"] and not c["unidad"].startswith("/") else (c["unidad"] or "")
        filas.append([c["medida"],
                      f"{_f(c['inicial'], c['nd'])}{u} ({_fecha(c['fecha_inicial'])})",
                      f"{_f(c['final'], c['nd'])}{u} ({_fecha(c['fecha_final'])})",
                      c["cambio"] or "—"])
    return filas[:MAX_FILAS_TABLA + 1]


def _ultimos_niveles(datos: dict, areas_criterio: set, parametros: set = None) -> list:
    h = ((datos.get("lectura") or {}).get("hallazgos")) or []
    return [x.get("nivel") for x in h
            if x.get("area") in areas_criterio and (not parametros or x.get("parametro") in parametros)
            and x.get("nivel") in ("normal", "leve", "moderado", "alterado", "severo")]


def _por_niveles(niveles: list, tendencia: int = 0):
    """bueno / intermedio / malo según la lectura de los datos (y si mejora)."""
    if not niveles:
        return None
    if all(n == "normal" for n in niveles):
        return "bueno"
    graves = sum(n in ("alterado", "severo") for n in niveles)
    if graves and graves * 2 >= len(niveles) and tendencia <= 0:
        return "malo"
    if all(n in ("normal", "leve") for n in niveles) and tendencia >= 0:
        return "bueno" if tendencia > 0 else "intermedio"
    return "intermedio"


def _tendencia(datos: dict, medidas: set) -> int:
    """+1 si las medidas repetidas mejoraron en su mayoría, -1 si empeoraron."""
    comp = [c for c in comparaciones(datos) if c["medida"] in medidas and c["cambio"] in ("mejoró", "empeoró")]
    if not comp:
        return 0
    mej = sum(c["cambio"] == "mejoró" for c in comp)
    emp = len(comp) - mej
    return 1 if mej > emp else (-1 if emp > mej else 0)


def sugerir_pronosticos(datos: dict, trat: dict = None) -> dict:
    """{area: {"sugerido": bueno|intermedio|malo|None, "motivo": texto}} con reglas fijas.

    Es una sugerencia para arrancar: el profesional la cambia con un toque."""
    out = {}
    acus = {"Jitter local", "Shimmer local", "HNR", "CPPS", "AVQI", "Grado general GRBAS (G)"}
    niv = _ultimos_niveles(datos, {"Percepción", "Acústica"})
    out["calidad"] = (_por_niveles(niv, _tendencia(datos, acus)),
                      "según la percepción (GRBAS o RASATI) y el análisis acústico" if niv else "")
    niv = _ultimos_niveles(datos, {"Aerodinámica"})
    out["respiracion"] = (_por_niveles(niv, _tendencia(datos, {"TMF vocal sostenida"})),
                          "según el TMF y el cociente /s/ ÷ vocal" if niv else "")
    niv = _ultimos_niveles(datos, {"Autovaloración"})
    out["autopercepcion"] = (_por_niveles(niv, _tendencia(datos, {"VHI-10", "Autopercepción de la voz"})),
                             "según el VHI-10 y la autopercepción" if niv else "")
    niv = _ultimos_niveles(datos, {"Riesgo y uso vocal"}, {"Riesgo vocal"})
    out["uso"] = (_por_niveles(niv), "según la ficha de riesgo vocal" if niv else "")
    act = (trat or {}).get("actual") or {}
    asis, faltas = act.get("asistidas") or 0, act.get("faltas") or 0
    if asis + faltas >= 3:
        prop = asis / (asis + faltas)
        sug = "bueno" if prop >= 0.85 else ("intermedio" if prop >= 0.6 else "malo")
        out["adherencia"] = (sug, f"asistió a {asis} de {asis + faltas} turnos")
    else:
        out["adherencia"] = (None, "")
    out["canto"] = (out["calidad"][0], "igual que la calidad de la voz; revisalo" if out["calidad"][0] else "")
    return {a: {"sugerido": s, "motivo": m or "sin datos para sugerir: elegilo vos"} for a, (s, m) in out.items()}


# ─── Borrador por reglas fijas ───────────────────────────────────────

def _apertura(dest: str, nombre: str, tipo: str) -> str:
    # (para un profesional o institución, con el nombre; para la persona, en segunda persona)
    que = {
        "fin_tratamiento": ("la finalización del tratamiento fonoaudiológico de la voz de {n}",
                            "la finalización de tu tratamiento de la voz"),
        "evolucion": ("la evolución de {n} en el tratamiento fonoaudiológico de la voz",
                      "cómo evolucionó tu voz en el tratamiento"),
        "evaluacion": ("la evaluación fonoaudiológica de la voz realizada a {n}",
                       "la evaluación de tu voz"),
        "derivacion": ("el caso de {n}, que consulta por su voz", "tu consulta por la voz"),
        "escolar": ("el tratamiento fonoaudiológico de la voz que realiza {n}", "tu tratamiento de la voz"),
        "academia_canto": ("la voz de {n} y su práctica de canto", "tu voz y tu práctica de canto"),
    }.get(tipo, ("el tratamiento fonoaudiológico de {n}", "tu tratamiento de la voz"))
    if dest == "paciente":
        return f"Te dejo por escrito un resumen sobre {que[1]}."
    texto = que[0].format(n=nombre)
    if dest in ("institucion", "canto"):
        return f"Por medio del presente se informa sobre {texto}."
    return f"Me dirijo a usted para informarle sobre {texto}."


def _motivo(an: dict, registro: str) -> str:
    partes = []
    m = _limpio(an.get("motivo_consulta"))
    d = _limpio(an.get("diagnostico_orl"))
    if registro == "tecnico":
        if m:
            partes.append(f"Consulta por: {m}.")
        if d:
            partes.append(f"Diagnóstico otorrinolaringológico: {d}.")
    else:
        if m:
            partes.append(f"Consultó por: {m}.")
        if d:
            partes.append(f"Diagnóstico del médico otorrinolaringólogo: {d}. [revisar: decirlo en palabras simples]")
    return " ".join(partes) or "[completar: motivo de consulta y diagnóstico ORL]"


def _antecedentes(p: dict, an: dict) -> str:
    partes = []
    if _limpio(p.get("ocupacion")):
        partes.append(f"Ocupación: {_limpio(p.get('ocupacion'))}.")
    if _num(p.get("demanda_vocal_horas")):
        partes.append(f"Uso de la voz: {_f(p.get('demanda_vocal_horas'))} h por día.")
    a = _limpio(an.get("antecedentes_salud"))
    if a:
        partes.append(f"Antecedentes de salud: {a}.")
    return " ".join(partes) or "[completar: antecedentes]"


def _ya_paso(v) -> bool:
    from fechas import a_ar, ahora_ar
    dt = a_ar(v)
    return bool(dt) and dt <= ahora_ar()


def sesiones_tratamiento(trat: dict) -> int:
    """Sesiones de tratamiento a las que asistió en el ciclo actual (sin contar la evaluación)."""
    ses = (trat or {}).get("sesiones") or []
    if not ses:
        act = (trat or {}).get("actual") or {}
        return act.get("asistidas") or 0
    ciclo = max((x.get("ciclo") or 0) for x in ses)
    return sum(1 for x in ses if (x.get("ciclo") or 0) == ciclo and x.get("numero")
               and not x.get("es_evaluacion") and x.get("condicion") == "asistió")


def _textos(v, n=8) -> list:
    """Lista de textos cortos desde una lista de str o dicts, o un str."""
    if isinstance(v, str):
        v = [x for x in re.split(r"[\n;]+", v) if x.strip()]
    out = []
    for x in (v or [])[:n]:
        if isinstance(x, dict):
            x = x.get("name") or x.get("nombre") or x.get("objetivo") or x.get("descripcion") or x.get("texto") or x.get("id")
        x = _limpio(x)
        if x:
            out.append(x)
    return out


def plan_vigente(datos: dict) -> dict:
    """Ejercicios, objetivos y diagnóstico funcional del último plan del Motor Terapéutico."""
    rec = ((datos or {}).get("plan_vigente") or {}).get("recomendacion") or {}
    if not isinstance(rec, dict):
        return {}
    out = {"ejercicios": _textos(rec.get("ejercicios_recomendados"), 10),
           "objetivos": _textos(rec.get("objetivos_terapeuticos"), 6),
           "diagnostico_funcional": _limpio(rec.get("diagnostico_funcional_fonoaudiologico"))[:400]}
    return {k: v for k, v in out.items() if v}


def _tratamiento(trat: dict, fonoar: bool, plan_t: dict = None) -> str:
    act = (trat or {}).get("actual") or {}
    partes = []
    if act.get("evaluacion_fecha"):
        f = _fecha(act["evaluacion_fecha"])
        partes.append(f"Realizó la evaluación fonoaudiológica el {f}." if _ya_paso(act["evaluacion_fecha"])
                      else f"Tiene la evaluación fonoaudiológica agendada para el {f}.")
    elif act.get("evaluada_por"):
        partes.append(f"La evaluación fonoaudiológica la realizó {act['evaluada_por']}.")
    if act.get("inicio_tratamiento_fecha"):
        f = _fecha(act["inicio_tratamiento_fecha"])
        partes.append(f"Inició el tratamiento el {f}." if _ya_paso(act["inicio_tratamiento_fecha"])
                      else f"Tiene previsto iniciar el tratamiento el {f}.")
    asis = sesiones_tratamiento(trat)
    if asis:
        plan = act.get("plan")
        txt = (f"Asistió a {asis} {'sesión' if asis == 1 else 'sesiones'} de tratamiento"
               + (f" de las {plan} previstas" if plan else ""))
        if act.get("faltas"):
            txt += f" ({act['faltas']} {'ausencia' if act['faltas'] == 1 else 'ausencias'})"
        partes.append(txt + ".")
    plan_t = plan_t or {}
    if fonoar:
        partes.append("Se trabajó con el cuadernillo terapéutico vocal y ejercicios de tracto vocal semiocluido.")
    if plan_t.get("objetivos"):
        partes.append("Objetivos planteados en el plan terapéutico: " + "; ".join(plan_t["objetivos"]) + ".")
    if plan_t.get("ejercicios"):
        partes.append("Ejercicios indicados en el plan terapéutico: " + ", ".join(plan_t["ejercicios"])
                      + ". [revisar: ¿se trabajaron todos? Sacá los que no]")
    elif fonoar:
        partes.append("[revisar: ¿qué ejercicios y objetivos se trabajaron?]")
    else:
        partes.append("[completar: abordaje y ejercicios trabajados]")
    return " ".join(partes)


def _evolucion(datos: dict, registro: str) -> str:
    comp = comparaciones(datos)
    n_notas = len([n for n in (datos.get("notas_turnos") or []) if str(n.get("notas") or "").strip()])
    pista = (f"; hay {n_notas} {'nota' if n_notas == 1 else 'notas'} de sesión {'guardada' if n_notas == 1 else 'guardadas'} y «Redactar con IA» "
             "las resume" if n_notas else "")
    if not comp:
        return f"[completar: evolución observada; no hay mediciones repetidas guardadas para comparar{pista}]"
    if registro == "tecnico":
        mej = [c["medida"] for c in comp if c["cambio"] == "mejoró"]
        emp = [c["medida"] for c in comp if c["cambio"] == "empeoró"]
        partes = []
        if mej:
            partes.append("Entre la evaluación inicial y la última se registra mejoría en: " + ", ".join(mej) + ".")
        if emp:
            partes.append("Se registra empeoramiento en: " + ", ".join(emp) + ".")
        partes.append(f"[completar: lectura clínica de la evolución{pista}]")
        return " ".join(partes)
    return f"[completar: cómo evolucionó, en palabras simples{pista}]"


def _hallazgos(datos: dict) -> str:
    h = ((datos.get("lectura") or {}).get("hallazgos")) or []
    lineas = []
    for x in h:
        fecha = f" ({_fecha(x.get('fecha'))})" if x.get("fecha") else ""
        lineas.append(f"• {x.get('parametro')}{fecha}: {x.get('lectura')}.")
    return "\n".join(lineas) if lineas else "[completar: hallazgos de la evaluación]"


def _patrones(datos: dict) -> str:
    pats = ((datos.get("lectura") or {}).get("patrones")) or []
    if not pats:
        return "[completar: impresión fonoaudiológica]"
    lineas = [f"• {p.get('patron')} ({', '.join(p.get('evidencia') or [])})." for p in pats if p.get("patron")]
    return "\n".join(lineas) + "\n[revisar: impresión fonoaudiológica]"


def _indicaciones(dest: str) -> str:
    base = "Sostener las pautas de higiene vocal y los ejercicios indicados."
    if dest in ("orl", "medico"):
        return base + " Se sugiere control otorrinolaringológico. [revisar]"
    return base + " [revisar]"


def _plan(trat: dict) -> str:
    act = (trat or {}).get("actual") or {}
    if act.get("restantes"):
        return (f"Continuar con el tratamiento: quedan {act['restantes']} sesiones del plan. "
                "[completar: objetivos de las próximas sesiones]")
    return "[completar: plan de trabajo]"


def _solicitud(dest: str) -> str:
    if dest == "orl":
        return ("Evaluación otorrinolaringológica con videolaringoscopía / estroboscopía laríngea. "
                "[revisar]")
    return "[completar: qué se solicita]"


def _constancia(p: dict, trat: dict) -> str:
    nombre = _limpio(p.get("nombre_completo") or p.get("nombre")) or "[completar: nombre]"
    dni = f", DNI {p['dni']}," if p.get("dni") else ""
    act = (trat or {}).get("actual") or {}
    desde = act.get("inicio_tratamiento_fecha") or act.get("evaluacion_fecha")
    desde_txt = f" desde el {_fecha(desde)}" if desde else " [completar: desde cuándo]"
    return (f"Se deja constancia de que {nombre}{dni} realiza tratamiento fonoaudiológico de la voz"
            f"{desde_txt}, con una frecuencia de [completar: por ejemplo, una sesión semanal].\n"
            "Se extiende la presente a pedido de la persona interesada, para ser presentada ante quien corresponda.")


def borrador(tipo: str, destinatario: str, datos: dict, trat: dict = None, areas: dict = None) -> dict:
    """Borrador editable. No inventa: lo que falta queda marcado para completar."""
    if tipo not in TIPOS:
        raise ValueError("Tipo de informe desconocido.")
    dest = destinatario if destinatario in DESTINATARIOS else DESTINATARIO_DE_TIPO.get(tipo, "orl")
    reg = registro_de(dest)
    p = datos.get("paciente") or {}
    an = datos.get("anamnesis") or {}
    nombre = _limpio(p.get("nombre_completo") or p.get("nombre")) or "el/la paciente"
    fonoar = str(p.get("centro") or "").startswith("fonoar")
    sexo = p.get("sexo")
    areas_tipo = TIPOS[tipo]["areas"]
    sugeridos = sugerir_pronosticos(datos, trat)
    elegidas = {a: ((areas or {}).get(a) if (areas or {}).get(a) in PRONOSTICOS else sugeridos[a]["sugerido"])
                for a in areas_tipo}
    pron = pronostico_global(elegidas) if areas_tipo else None
    propios = parrafos_propios()
    tabla = tabla_comparacion(datos) if reg == "tecnico" else []
    texto = {
        "apertura": lambda: _apertura(dest, nombre, tipo),
        "motivo": lambda: _motivo(an, reg),
        "antecedentes": lambda: _antecedentes(p, an),
        "hallazgos": lambda: _hallazgos(datos),
        "impresion": lambda: _patrones(datos),
        "tratamiento": lambda: _tratamiento(trat, fonoar, plan_vigente(datos)),
        "evolucion": lambda: _evolucion(datos, reg),
        "comparacion": lambda: "",
        "areas": lambda: texto_areas(elegidas, reg, sexo, areas_tipo, propios),
        "estado_actual": lambda: _hallazgos(datos),
        "pronostico": lambda: texto_pronostico(pron, reg),
        "indicaciones": lambda: _indicaciones(dest),
        "sugerencias_institucion": lambda: SUGERENCIAS_INSTITUCION,
        "sugerencias_canto": lambda: SUGERENCIAS_CANTO,
        "plan": lambda: _plan(trat),
        "solicitud": lambda: _solicitud(dest),
        "constancia": lambda: _constancia(p, trat),
        "cuerpo": lambda: "[completar]",
    }
    secciones = []
    for c in TIPOS[tipo]["secciones"]:
        if c == "comparacion":
            if tabla:
                secciones.append({"clave": c, "titulo": TITULOS_SECCION[c], "texto": "", "tabla": tabla})
            continue
        secciones.append({"clave": c, "titulo": TITULOS_SECCION[c], "texto": texto[c]()})
    return {
        "tipo": tipo,
        "destinatario": dest,
        "destinatario_texto": "" if dest == "paciente" else DESTINATARIOS[dest],
        "titulo": TIPOS[tipo]["titulo"],
        "sexo": sexo or "",
        "areas": [{"clave": a, "nombre": AREAS[a], "elegido": elegidas[a],
                   "sugerido": sugeridos[a]["sugerido"], "motivo": sugeridos[a]["motivo"]}
                  for a in areas_tipo],
        "pronostico": pron,
        "secciones": secciones,
    }




# ─── Datos para la IA, sin datos que identifiquen ────────────────────

_MAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_TEL = re.compile(r"\+?\d[\d\s().-]{6,}\d")
_FECHA_DMA = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{2,4})\b")
_FECHA_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})")
_TS = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?")
_NUM = re.compile(r"(?<![\w/-])(\d+(?:[.,]\d+)?)(?![\w/])")


class Seudonimos:
    """Tapa nombre, DNI, mails y teléfonos antes de mandar texto a la IA, y
    los vuelve a poner en la respuesta. Nada de eso sale de acá."""

    def __init__(self, paciente: dict):
        self.nombre = _limpio((paciente or {}).get("nombre_completo") or (paciente or {}).get("nombre"))
        self.dni = re.sub(r"\D", "", str((paciente or {}).get("dni") or ""))
        self.mapa = {}

    def _guardar(self, valor: str, base: str) -> str:
        for k, v in self.mapa.items():
            if v == valor:
                return k
        clave = f"[{base}{len(self.mapa) + 1}]"
        self.mapa[clave] = valor
        return clave

    def tapar(self, texto: str) -> str:
        t = str(texto or "")
        if self.nombre:
            t = re.sub(re.escape(self.nombre), "[paciente]", t, flags=re.I)
            for parte in sorted({p for p in self.nombre.split() if len(p) > 2}, key=len, reverse=True):
                t = re.sub(rf"(?<!\w){re.escape(parte)}(?!\w)", "[paciente]", t, flags=re.I)
            t = re.sub(r"\[paciente\](\s+\[paciente\])+", "[paciente]", t)
        if self.dni and len(self.dni) >= 6:
            patron = r"\.?".join(re.escape(c) for c in self.dni)
            t = re.sub(patron, lambda m: self._guardar(m.group(0), "dni"), t)
        t = _MAIL.sub(lambda m: self._guardar(m.group(0), "mail"), t)

        def tel(m):
            s = m.group(0)
            if _FECHA_DMA.fullmatch(s.strip()) or len(re.sub(r"\D", "", s)) < 8:
                return s
            return self._guardar(s, "tel")
        return _TEL.sub(tel, t)

    def reponer(self, texto: str) -> str:
        t = str(texto or "")
        for k, v in self.mapa.items():
            t = t.replace(k, v)
        if self.nombre:
            t = re.sub(r"\[paciente\]", self.nombre, t, flags=re.I)
        return t


def caso_anonimo(datos: dict, trat: dict = None) -> dict:
    """Lo que la IA puede saber del caso: edad, sexo, ocupación y datos clínicos.
    Nunca nombre, DNI, fecha de nacimiento, contacto, dirección ni obra social."""
    p = datos.get("paciente") or {}
    an = datos.get("anamnesis") or {}
    s = Seudonimos(p)
    edad = None
    try:
        n = datetime.strptime(str(p.get("fecha_nacimiento"))[:10], "%Y-%m-%d").date()
        hoy = date.today()
        edad = hoy.year - n.year - ((hoy.month, hoy.day) < (n.month, n.day))
    except (TypeError, ValueError):
        pass
    act = (trat or {}).get("actual") or {}
    lectura = datos.get("lectura") or {}
    caso = {
        "edad_anios": edad,
        "sexo": p.get("sexo"),
        "ocupacion": s.tapar(p.get("ocupacion")),
        "uso_de_la_voz_horas_por_dia": p.get("demanda_vocal_horas"),
        "lugar_de_atencion": "Fonoar (centro con protocolo: evaluación, 8 sesiones, cuadernillo y ejercicios de tracto vocal semiocluido)"
        if str(p.get("centro") or "").startswith("fonoar") else "consultorio particular",
        "motivo_de_consulta": s.tapar(an.get("motivo_consulta")),
        "diagnostico_orl": s.tapar(an.get("diagnostico_orl")),
        "antecedentes": s.tapar(an.get("antecedentes_salud")),
        "resumen_clinico": s.tapar(str(an.get("resumen_clinico") or "")[:1500]),
        "sesiones": {k: act.get(k) for k in ("plan", "asistidas", "faltas", "restantes",
                                               "evaluacion_fecha", "inicio_tratamiento_fecha") if act.get(k)},
        "hallazgos": [{k: h.get(k) for k in ("area", "parametro", "valor", "unidad", "fecha", "lectura", "nivel")}
                      for h in (lectura.get("hallazgos") or [])],
        "plan_terapeutico": {k: (s.tapar(v) if isinstance(v, str) else [s.tapar(x) for x in v])
                             for k, v in plan_vigente(datos).items()},
        "observaciones_de_evaluaciones": [{"fecha": _fecha(e.get("fecha")), "observaciones": s.tapar(str(e.get("observaciones"))[:400])}
                                          for e in (datos.get("evaluaciones") or []) if str(e.get("observaciones") or "").strip()][-4:],
        "notas_de_sesiones": [{"fecha": _fecha(n.get("fecha_hora")), "nota": s.tapar(str(n.get("notas") or "")[:500])}
                              for n in reversed((datos.get("notas_turnos") or [])[:20])
                              if str(n.get("notas") or "").strip()],
        "patrones": [{"patron": x.get("patron"), "evidencia": x.get("evidencia")}
                     for x in (lectura.get("patrones") or [])],
        "comparacion_inicial_ultima": [
            {"medida": c["medida"], "unidad": c["unidad"], "inicial": c["inicial"], "fecha_inicial": c["fecha_inicial"],
             "ultima": c["final"], "fecha_ultima": c["fecha_final"], "cambio": c["cambio"]}
            for c in comparaciones(datos)],
    }
    return {k: v for k, v in caso.items() if v not in (None, "", {}, [])}


def _variantes(n: str) -> set:
    out = {n.replace(",", ".")}
    try:
        f = float(n.replace(",", "."))
    except ValueError:
        return out
    for nd in (0, 1, 2, 3):
        t = f"{f:.{nd}f}"
        out.add(t)
        out.add(t.rstrip("0").rstrip(".") if "." in t else t)
    if f == int(f):
        out.add(str(int(f)))
    return out


def numeros_permitidos(*fuentes) -> tuple:
    """(números, fechas dd/mm/aaaa) que aparecen en las fuentes."""
    texto = " ".join(json.dumps(f, ensure_ascii=False, default=str) if not isinstance(f, str) else f
                     for f in fuentes)
    fechas = set()
    for a, m, d in _FECHA_ISO.findall(texto):
        fechas.add(f"{int(d):02d}/{int(m):02d}/{a}")
    for ts in _TS.findall(texto):
        fechas.add(_fecha(ts))
    for d, m, a in _FECHA_DMA.findall(texto):
        a = a if len(a) == 4 else f"20{a}"
        fechas.add(f"{int(d):02d}/{int(m):02d}/{a}")
    sin_fechas = _FECHA_DMA.sub(" ", _FECHA_ISO.sub(" ", texto))
    nums = set()
    for n in _NUM.findall(sin_fechas):
        nums |= _variantes(n)
    nums |= {"0", "1", "2", "3"}   # grados 0–3 de GRBAS/RASATI y ordinales cortos
    return nums, fechas


def marcar_ajenos(texto: str, permitidos: tuple) -> tuple:
    """Marca «[revisar: …]» cada número o fecha que no está en los datos.
    Devuelve (texto, lista de valores marcados)."""
    nums, fechas = permitidos
    marcados = []

    def fecha(m):
        d, mm, a = m.groups()
        a = a if len(a) == 4 else f"20{a}"
        clave = f"{int(d):02d}/{int(mm):02d}/{a}"
        if clave in fechas:
            return m.group(0)
        marcados.append(m.group(0))
        return f"{m.group(0)} [revisar: esta fecha no está en la ficha]"

    t = _FECHA_DMA.sub(fecha, str(texto or ""))
    partes = re.split(r"(\[[^\]]*\]|\b\d{1,2}/\d{1,2}/\d{2,4}\b)", t)
    out = []
    for parte in partes:
        if parte.startswith("[") or _FECHA_DMA.fullmatch(parte or ""):
            out.append(parte)
            continue

        def num(m):
            n = m.group(1)
            if n.replace(",", ".") in nums or re.fullmatch(r"(19|20)\d\d", n):
                return n
            marcados.append(n)
            return f"{n} [revisar: este número no está en la ficha]"
        out.append(_NUM.sub(num, parte))
    return "".join(out), marcados


def _llm_json(prompt: str, max_tokens: int = 6000) -> dict:
    """JSON de la IA (Gemini y, de respaldo, Groq). Separado para las pruebas."""
    import companion_voz
    return companion_voz.llm_json(prompt, max_tokens=max_tokens)


REGLAS_IA = (
    "Sos un fonoaudiólogo con formación en voz que redacta informes clínicos en español rioplatense, "
    "con registro profesional.\n"
    "Reglas que no se rompen:\n"
    "1. Usá SOLO los datos del CASO y lo que ya está escrito en el informe. No inventes valores, fechas, "
    "estudios, diagnósticos, ejercicios, cantidades de sesiones ni frecuencias.\n"
    "2. Copiá cada número exactamente como está (con coma decimal). Si falta un dato o dudás, NO completes "
    "con suposiciones: dejá una marca con una pregunta concreta para el profesional, por ejemplo "
    "«[completar: ¿qué ejercicios se trabajaron en las sesiones?]».\n"
    "2b. Las marcas [completar…] y [elegir…] son huecos: reemplazalas por texto SOLO si el CASO trae datos que "
    "lo sostienen (la lectura de la evolución sale de comparacion_inicial_ultima, hallazgos y notas_de_sesiones; "
    "el abordaje y los ejercicios, de notas_de_sesiones y plan_terapeutico, aclarando que el plan es lo indicado "
    "y las notas lo trabajado). Si el CASO no alcanza, dejá la marca como pregunta. Las marcas [revisar…] dejalas "
    "tal cual: las confirma el profesional.\n"
    "3. A la persona atendida nombrala solo como [paciente] (o «el paciente» / «la paciente» según el sexo). "
    "No escribas nombres propios de personas. Dejá igual cualquier marcador entre corchetes como [dni1] o [tel1].\n"
    "4. No pongas saludo final ni firma (la firma la agrega el sistema). No uses «Lic.» ni «especialista».\n"
    "5. Las afirmaciones clínicas tienen que poder sostenerse con los datos. Si algo es una impresión, "
    "decilo como impresión.\n"
)

REGISTRO_IA = {
    "tecnico": "Destinatario profesional de la salud: terminología fonoaudiológica precisa, impersonal, "
               "frases claras y concisas.",
    "llano": "Destinatario no médico (escuela, institución o profesor de canto): sin tecnicismos ni siglas, "
             "frases cortas, centrado en qué puede hacer la persona y cómo acompañarla.",
    "paciente": "Destinatario: la propia persona atendida. Segunda persona con voseo («vos»), cálido, claro y "
                "sin tecnicismos.",
}


def _contexto_informe(tipo: str, destinatario: str) -> str:
    t = TIPOS.get(tipo) or TIPOS["libre"]
    return (f"Tipo de informe: {t['nombre']} (para {t['para']}). Destinatario: "
            f"{DESTINATARIOS.get(destinatario, destinatario)}. {REGISTRO_IA[registro_de(destinatario)]}\n")


def ia_redactar(informe: dict, datos: dict, trat: dict = None, instruccion: str = "") -> dict:
    """Redacta (o mejora) todas las secciones del informe. Devuelve
    {"secciones": [...], "avisos": [...]}. Las secciones con tabla no se tocan."""
    p = datos.get("paciente") or {}
    seud = Seudonimos(p)
    caso = caso_anonimo(datos, trat)
    secciones = limpiar_secciones(informe.get("secciones"))
    for i, s in enumerate(secciones):
        s["clave"] = s["clave"] or f"s{i}"
    editables = [s for s in secciones if not s.get("tabla")]
    if not editables:
        return {"secciones": secciones, "avisos": ["No hay texto para redactar."]}
    entrada = [{"clave": s["clave"], "titulo": s["titulo"], "texto": seud.tapar(s["texto"])} for s in editables]
    areas = areas_dict(informe.get("areas"))
    areas_txt = ", ".join(f"{AREAS.get(a, a)}: {v}" for a, v in areas.items() if v in PRONOSTICOS)
    prompt = (REGLAS_IA + _contexto_informe(informe.get("tipo"), informe.get("destinatario")) +
              ("Pronósticos por área elegidos por el profesional (respetalos): " + areas_txt + "\n" if areas_txt else "") +
              "Tarea: reescribí cada sección del INFORME como un texto profesional fluido, integrando los datos del "
              "CASO que correspondan a esa sección. Mantené las mismas secciones, en el mismo orden y con la misma "
              "«clave». Si una sección ya está bien, podés dejarla casi igual.\n" +
              (f"Indicación del profesional: {seud.tapar(instruccion)[:800]}\n" if instruccion.strip() else "") +
              "Respondé SOLO JSON: {\"secciones\": [{\"clave\": \"...\", \"texto\": \"...\"}], "
              "\"notas\": [\"datos que faltan o que conviene revisar\"]}\n\n"
              "CASO:\n" + json.dumps(caso, ensure_ascii=False, default=str) +
              "\n\nINFORME:\n" + json.dumps(entrada, ensure_ascii=False))
    data = _llm_json(prompt) or {}
    nuevos = {str(x.get("clave")): str(x.get("texto") or "")
              for x in (data.get("secciones") or []) if isinstance(x, dict)}
    if not any(v.strip() for v in nuevos.values()):
        raise RuntimeError("La IA no devolvió el informe.")
    permitidos = numeros_permitidos(caso, entrada, trat or {})
    avisos, salida = [], []
    for s in secciones:
        clave = s["clave"]
        if s.get("tabla") or not nuevos.get(clave, "").strip():
            if not s.get("tabla"):
                avisos.append(f"La IA no devolvió «{s['titulo'] or 'texto'}»: quedó como estaba.")
            salida.append(s)
            continue
        texto, ajenos = marcar_ajenos(seud.reponer(nuevos[clave]), permitidos)
        if ajenos:
            avisos.append(f"«{s['titulo'] or 'Texto'}»: marqué para revisar {', '.join(ajenos[:4])} "
                          "porque no está en la ficha.")
        salida.append({**s, "texto": texto.strip()[:MAX_TEXTO]})
    for n in (data.get("notas") or [])[:6]:
        if str(n or "").strip():
            avisos.append(seud.reponer(str(n))[:300])
    return {"secciones": salida, "avisos": avisos}


def ia_seccion(seccion: dict, datos: dict, trat: dict = None, tipo: str = "libre", destinatario: str = "orl",
               instruccion: str = "", dictado: str = "") -> dict:
    """Reescribe una sección con una indicación, o incorpora lo dictado."""
    if not (instruccion or "").strip() and not (dictado or "").strip():
        raise ValueError("Escribí o dictá qué querés cambiar.")
    p = datos.get("paciente") or {}
    seud = Seudonimos(p)
    caso = caso_anonimo(datos, trat)
    actual = seud.tapar(seccion.get("texto"))
    dict_t = seud.tapar(dictado)[:4000]
    tarea = []
    if dict_t.strip():
        tarea.append("El profesional dictó lo siguiente (puede tener errores del reconocimiento de voz: "
                     "corregilos sin cambiar el sentido). Pasalo a redacción profesional e incorporalo a la "
                     "sección; si la sección está vacía o solo tiene una marca, reemplazala.\nDICTADO: " + dict_t)
    if (instruccion or "").strip():
        tarea.append("Indicación del profesional para esta sección: " + seud.tapar(instruccion)[:800])
    prompt = (REGLAS_IA + _contexto_informe(tipo, destinatario) +
              f"Sección: {seccion.get('titulo') or 'Texto'}\n" + "\n".join(tarea) +
              "\nRespondé SOLO JSON: {\"texto\": \"...\"}\n\nCASO:\n" +
              json.dumps(caso, ensure_ascii=False, default=str) + "\n\nTEXTO ACTUAL DE LA SECCIÓN:\n" + actual)
    data = _llm_json(prompt, max_tokens=3000) or {}
    nuevo = str(data.get("texto") or "").strip()
    if not nuevo:
        raise RuntimeError("La IA no devolvió texto.")
    texto, ajenos = marcar_ajenos(seud.reponer(nuevo), numeros_permitidos(caso, actual, dict_t, instruccion, trat or {}))
    avisos = [f"Marqué para revisar {', '.join(ajenos[:4])}: no está en la ficha ni en lo que dictaste."] if ajenos else []
    return {"texto": texto[:MAX_TEXTO], "avisos": avisos}


def poner_en_marca(texto: str, marca: str, valor: str) -> str:
    """Pone el valor en lugar de la primera aparición de la marca. Si la marca cerraba
    una oración, el valor lleva su punto."""
    k = texto.index(marca)
    despues = texto[k + len(marca):]
    v = (valor or "").strip()
    if v and not re.search(r"[.!?:;,]$", v) and re.match(r"(\s*$|\s*\n|\s+[A-ZÁÉÍÓÚÑ¿«(])", despues):
        v += "."
    final = texto[:k] + v + despues
    final = re.sub(r"[ \t]{2,}", " ", final)
    return re.sub(r" +([.,;:])", r"\1", final).strip()


def ia_marca(seccion: dict, marca: str, datos: dict, trat: dict = None, tipo: str = "libre",
             destinatario: str = "orl") -> dict:
    """Completa SOLO una marca «[completar…]» o «[elegir…]» con lo que la ficha sostiene.

    El reemplazo lo hace el servidor dentro del texto, así la IA no puede tocar el resto
    de la sección. Si la ficha no alcanza, no se escribe nada y vuelve una pregunta.
    """
    texto = str(seccion.get("texto") or "")
    marca = str(marca or "")
    if not MARCA.fullmatch(marca.strip()) or marca not in texto:
        raise ValueError("Esa marca ya no está en la sección.")
    if marca.strip().lower().startswith("[revisar"):
        raise ValueError("Esa marca es para que la revises vos: tocá «Lo revisé, está bien» o corregí el texto.")
    p = datos.get("paciente") or {}
    seud = Seudonimos(p)
    caso = caso_anonimo(datos, trat)
    actual = seud.tapar(texto)
    prompt = (REGLAS_IA + _contexto_informe(tipo, destinatario) +
              f"Sección: {seccion.get('titulo') or 'Texto'}\n"
              "Tarea: escribí SOLO el texto que va en lugar de esta marca: " + seud.tapar(marca) + "\n"
              "Tiene que leerse bien en el lugar de la marca dentro del TEXTO ACTUAL. Usá únicamente datos que "
              "estén en el CASO (notas_de_sesiones, evaluaciones, comparacion_inicial_ultima, hallazgos, "
              "plan_terapeutico). Nada de generalidades ni de cosas que se suponen habituales. Si el CASO no "
              "alcanza para escribirlo con seguridad, devolvé completo=false y en «pregunta» una pregunta "
              "concreta para el profesional.\n"
              "Respondé SOLO JSON: {\"completo\": true|false, \"texto\": \"...\", \"fuentes\": \"qué datos del CASO usaste\", "
              "\"pregunta\": \"...\"}\n\nCASO:\n" + json.dumps(caso, ensure_ascii=False, default=str) +
              "\n\nTEXTO ACTUAL DE LA SECCIÓN:\n" + actual)
    data = _llm_json(prompt, max_tokens=3000) or {}
    nuevo = re.sub(r"\s+", " ", str(data.get("texto") or "")).strip().rstrip(".")
    if not data.get("completo") or not nuevo or MARCA.search(nuevo):
        pregunta = _limpio(seud.reponer(str(data.get("pregunta") or "")))[:300]
        return {"completo": False, "texto": texto,
                "motivo": ("En la ficha no hay datos suficientes para escribir esto sin suponer. "
                           + (f"Pregunta: {pregunta}? " if pregunta and not pregunta.endswith("?") else
                              (f"Pregunta: {pregunta} " if pregunta else ""))
                           + "Escribilo o dictalo vos en el recuadro amarillo.").strip(),
                "avisos": []}
    nuevo = seud.reponer(nuevo)
    nuevo, ajenos = marcar_ajenos(nuevo, numeros_permitidos(caso, actual, trat or {}))
    final = poner_en_marca(texto, marca, nuevo)
    final = re.sub(r"[ \t]{2,}", " ", final)
    final = re.sub(r" +([.,;:])", r"\1", final).strip()
    avisos = [f"Marqué para revisar {', '.join(ajenos[:4])}: no está en la ficha."] if ajenos else []
    return {"completo": True, "texto": final[:MAX_TEXTO], "relleno": nuevo, "avisos": avisos,
            "fuentes": _limpio(data.get("fuentes"))[:300]}


# ─── Revisión: reglas fijas + sugerencias de la IA ───────────────────

TECNICISMOS = {
    "disfonía": "alteración de la voz",
    "disfonia": "alteración de la voz",
    "fonación": "producción de la voz",
    "fonatorio": "de la voz",
    "fonatoria": "de la voz",
    "higiene vocal": "cuidados de la voz",
    "fonorrespiratoria": "de la respiración con la voz",
    "tracto vocal semiocluido": "ejercicios de voz con sorbete",
    "eufónica": "sin alteraciones",
    "pliegues vocales": "cuerdas vocales",
    "glótico": "de las cuerdas vocales",
    "glótica": "de las cuerdas vocales",
}
SIGLAS_TECNICAS = ["jitter", "shimmer", "HNR", "CPPS", "AVQI", "GRBAS", "RASATI", "VHI-10", "TMF", "F0"]


def revisar_reglas(informe: dict, datos: dict, trat: dict = None) -> list:
    """Sugerencias por reglas fijas. Cada una: {clave, titulo, tipo, original, propuesta, motivo}."""
    secciones = limpiar_secciones(informe.get("secciones"))
    reg = registro_de(informe.get("destinatario"))
    out = []

    def sug(s, tipo, motivo, original="", propuesta=None):
        out.append({"clave": s.get("clave", ""), "titulo": s.get("titulo") or "Texto", "tipo": tipo,
                    "original": original, "propuesta": propuesta, "motivo": motivo, "origen": "reglas"})

    permitidos = numeros_permitidos(caso_anonimo(datos, trat), datos.get("paciente") or {}, trat or {})
    for s in secciones:
        texto = s["texto"]
        for m in MARCA.finditer(texto):
            sug(s, "pendiente", "Falta completar esto antes de armar el PDF.", m.group(0))
        m = re.search(r"\bLic\.(?!\w)|\bLic(?!\w)|especialista en voz", texto, re.I)
        if m:
            sug(s, "corregir", "Tu firma va como «Fonoaudiólogo», sin «Lic.» ni «especialista en voz».",
                m.group(0), "")
        if reg != "tecnico":
            for termino, simple in TECNICISMOS.items():
                m = re.search(rf"(?<!\w){re.escape(termino)}(?!\w)", texto, re.I)
                if m:
                    sug(s, "estilo", "Para este destinatario conviene una palabra simple.", m.group(0), simple)
            for sigla in SIGLAS_TECNICAS:
                if re.search(rf"(?<!\w){re.escape(sigla)}(?!\w)", texto, re.I):
                    sug(s, "estilo", f"«{sigla}» no se entiende fuera del ámbito de la salud: "
                                     "conviene sacarlo o explicarlo.", sigla)
        _, ajenos = marcar_ajenos(MARCA.sub(" ", texto), permitidos)
        for n in dict.fromkeys(ajenos):
            sug(s, "dato", f"«{n}» no está en la ficha del paciente: confirmá que sea correcto.", n)
    tipo = informe.get("tipo")
    comp = comparaciones(datos)
    if tipo in ("fin_tratamiento", "evolucion") and comp:
        todo = " ".join(s["texto"] for s in secciones).lower()
        tiene_tabla = any(s.get("tabla") for s in secciones)
        no_dichas = [c["medida"] for c in comp if c["medida"].split(" (")[0].lower() not in todo]
        if no_dichas and not tiene_tabla:
            sug({"clave": "evolucion", "titulo": "Evolución"}, "agregar",
                "Hay mediciones repetidas que el informe no menciona: " + ", ".join(no_dichas[:5]) + ".")
    areas = areas_dict(informe.get("areas"))
    pron = pronostico_global(areas)
    sec_pron = next((s for s in secciones if s["clave"] == "pronostico"), None)
    if pron and sec_pron and reg == "tecnico":
        dice = sec_pron["texto"].lower()
        dicho = ("malo" if "desfavorable" in dice else "intermedio" if "reservado" in dice
                 else "bueno" if "favorable" in dice else None)
        if dicho and dicho != pron:
            sug(sec_pron, "coherencia", f"Las áreas elegidas dan un pronóstico general {PRONOSTICO_NOMBRE[pron].lower()}, "
                                         "y el texto dice otra cosa.", sec_pron["texto"], texto_pronostico(pron, reg))
    return out


def ia_revisar(informe: dict, datos: dict, trat: dict = None) -> list:
    """Sugerencias de la IA. Solo se devuelven las que se pueden aplicar con
    seguridad: el texto original tiene que estar tal cual en la sección y la
    propuesta no puede traer números que no estén en los datos."""
    p = datos.get("paciente") or {}
    seud = Seudonimos(p)
    caso = caso_anonimo(datos, trat)
    secciones = [s for s in limpiar_secciones(informe.get("secciones")) if not s.get("tabla")]
    entrada = [{"clave": s["clave"], "titulo": s["titulo"], "texto": seud.tapar(s["texto"])} for s in secciones]
    prompt = (REGLAS_IA + _contexto_informe(informe.get("tipo"), informe.get("destinatario")) +
              "Tarea: revisá el INFORME como lo haría un supervisor clínico. Buscá: afirmaciones que el CASO no "
              "sostiene, datos del CASO importantes que faltan, contradicciones, redacción confusa o poco "
              "profesional, y registro que no corresponde al destinatario. Máximo 8 sugerencias, las más útiles.\n"
              "Cada sugerencia: «clave» de la sección, «original» (fragmento EXACTO copiado del texto de esa sección; "
              "vacío si es para agregar al final), «propuesta» (texto nuevo; vacío si hay que quitarlo) y «motivo» "
              "(una oración).\n"
              "Respondé SOLO JSON: {\"sugerencias\": [{\"clave\": \"...\", \"original\": \"...\", "
              "\"propuesta\": \"...\", \"motivo\": \"...\"}]}\n\nCASO:\n" +
              json.dumps(caso, ensure_ascii=False, default=str) + "\n\nINFORME:\n" + json.dumps(entrada, ensure_ascii=False))
    data = _llm_json(prompt, max_tokens=4000) or {}
    permitidos = numeros_permitidos(caso, entrada, trat or {})
    por_clave = {e["clave"]: e for e in entrada}
    titulos = {s["clave"]: s["titulo"] for s in secciones}
    out = []
    for x in (data.get("sugerencias") or [])[:12]:
        if not isinstance(x, dict):
            continue
        clave = str(x.get("clave") or "")
        if clave not in por_clave:
            continue
        original = str(x.get("original") or "")
        propuesta = str(x.get("propuesta") or "")
        if original and original not in por_clave[clave]["texto"]:
            continue
        if not original and not propuesta:
            continue
        _, ajenos = marcar_ajenos(MARCA.sub(" ", propuesta), permitidos)
        if ajenos:
            continue
        out.append({"clave": clave, "titulo": titulos.get(clave) or "Texto",
                    "tipo": "agregar" if not original else ("quitar" if not propuesta else "corregir"),
                    "original": seud.reponer(original), "propuesta": seud.reponer(propuesta),
                    "motivo": seud.reponer(str(x.get("motivo") or ""))[:300], "origen": "ia"})
    return out[:8]




# ─── PDF ─────────────────────────────────────────────────────────────

def _edad(fnac):
    try:
        n = datetime.strptime(str(fnac)[:10], "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None
    hoy = date.today()
    return hoy.year - n.year - ((hoy.month, hoy.day) < (n.month, n.day))


# Firma montada sobre la línea (pedido de Matías, 18/12/2026): la parte de abajo de la firma
# cruza la línea, para que no se pueda recortar limpia, y debajo van nombre, título y matrícula.
FIRMA_ANCHO_MM, FIRMA_ALTO_MM, FIRMA_LINEA_MM = 46, 24, 62
FIRMA_CRUZA = 0.25  # parte de la altura de la firma que queda por debajo de la línea


def firma_recortada(firma_png: bytes) -> tuple:
    """Recorta el margen vacío de la firma para que la línea cruce la tinta, no el aire.
    Devuelve (png, ancho_px, alto_px)."""
    from PIL import Image as PILImage
    im = PILImage.open(io.BytesIO(firma_png))
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        im = im.convert("RGBA")
        caja = im.getchannel("A").point(lambda a: 255 if a > 20 else 0).getbbox()
    else:
        from PIL import ImageOps
        im = im.convert("RGB")
        caja = ImageOps.invert(im.convert("L")).point(lambda v: 255 if v > 40 else 0).getbbox()
    if caja:
        x0, y0, x1, y1 = caja
        m = 4
        im = im.crop((max(x0 - m, 0), max(y0 - m, 0), min(x1 + m, im.width), min(y1 + m, im.height)))
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue(), im.width, im.height


def medida_firma(w_px: int, h_px: int) -> float:
    """Escala (mm por píxel) para que la firma entre en 46 × 24 mm."""
    return min(FIRMA_ANCHO_MM / max(w_px, 1), FIRMA_ALTO_MM / max(h_px, 1))


def pdf_informe(paciente: dict, titulo: str, destinatario: str, secciones: list, firma_png: bytes,
                profesional: dict, fecha: date = None, firmar: bool = True) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import (HRFlowable, Image, KeepTogether, Paragraph, SimpleDocTemplate,
                                    Spacer, Table, TableStyle)

    from firma_profesional import limpiar_nombre, limpiar_titulo
    secciones = limpiar_secciones(secciones)
    if not any(s["texto"] or s.get("tabla") for s in secciones):
        raise ValueError("El informe está vacío.")
    pend = marcas_pendientes(secciones)
    if pend:
        raise ValueError("Quedan partes para completar: " + "; ".join(pend[:5]))
    if firmar and not firma_png:
        raise ValueError("Falta tu firma: cargala una vez en «Pedido firmado» de la ficha, "
                         "o armá el informe sin firma digital para firmarlo a mano.")
    fecha = fecha or date.today()
    nombre_prof = limpiar_nombre(profesional.get("nombre"))
    tit_prof = limpiar_titulo(profesional.get("titulo"))
    matricula = (profesional.get("matricula") or "").strip()
    azul = colors.HexColor("#1e3a8a")
    st = {
        "enc": ParagraphStyle("enc", fontName="Helvetica-Bold", fontSize=13, leading=16),
        "sub": ParagraphStyle("sub", fontName="Helvetica", fontSize=9.5, leading=12,
                              textColor=colors.HexColor("#475569")),
        "der": ParagraphStyle("der", fontName="Helvetica", fontSize=10, leading=13, alignment=2),
        "tit": ParagraphStyle("tit", fontName="Helvetica-Bold", fontSize=13, leading=17, alignment=1,
                              spaceBefore=4, spaceAfter=6),
        "h": ParagraphStyle("h", fontName="Helvetica-Bold", fontSize=10.5, leading=14, spaceBefore=7,
                            spaceAfter=2, textColor=azul),
        "txt": ParagraphStyle("txt", fontName="Helvetica", fontSize=10.5, leading=15, alignment=4),
        "celda": ParagraphStyle("celda", fontName="Helvetica", fontSize=9, leading=11),
        "celda_h": ParagraphStyle("celda_h", fontName="Helvetica-Bold", fontSize=9, leading=11),
        "sello": ParagraphStyle("sello", fontName="Helvetica-Bold", fontSize=9, leading=11, alignment=1),
        "sello2": ParagraphStyle("sello2", fontName="Helvetica", fontSize=8.5, leading=10.5, alignment=1),
    }
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=22 * mm, rightMargin=22 * mm,
                            topMargin=18 * mm, bottomMargin=18 * mm,
                            title=_limpio(titulo) or "Informe", author=nombre_prof)
    story = [
        Paragraph(escape(nombre_prof), st["enc"]),
        Paragraph(escape(" · ".join(x for x in (tit_prof, matricula) if x)), st["sub"]),
        HRFlowable(width="100%", color=azul, thickness=0.8, spaceBefore=4, spaceAfter=6),
        Paragraph(f"La Plata, {fecha.strftime('%d/%m/%Y')}", st["der"]),
    ]
    if _limpio(destinatario):
        story.append(Paragraph(f"<b>A:</b> {escape(_limpio(destinatario)[:200])}", st["txt"]))
    datos_p = [f"<b>Paciente:</b> {escape(_limpio(paciente.get('nombre_completo') or paciente.get('nombre')))}"]
    if paciente.get("dni"):
        datos_p.append(f"DNI {escape(str(paciente['dni']))}")
    e = _edad(paciente.get("fecha_nacimiento"))
    if e is not None:
        datos_p.append(f"{e} años")
    story += [Paragraph(" · ".join(datos_p), st["txt"]), Spacer(1, 4 * mm),
              Paragraph(escape(_limpio(titulo) or "Informe fonoaudiológico"), st["tit"])]
    for s in secciones:
        if s["titulo"]:
            story.append(Paragraph(escape(s["titulo"]), st["h"]))
        for parrafo in [x.strip() for x in s["texto"].split("\n") if x.strip()]:
            story.append(Paragraph(escape(parrafo), st["txt"]))
        if s.get("tabla"):
            celdas = [[Paragraph(escape(c), st["celda_h" if i == 0 else "celda"]) for c in fila]
                      for i, fila in enumerate(s["tabla"])]
            ancho = (A4[0] - 44 * mm)
            n = max(len(f) for f in celdas)
            celdas = [f + [""] * (n - len(f)) for f in celdas]
            cols = [ancho * 0.34] + [ancho * 0.66 / (n - 1)] * (n - 1) if n > 1 else [ancho]
            t = Table(celdas, colWidths=cols, repeatRows=1)
            t.setStyle(TableStyle([
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#94a3b8")),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e0e7ff")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]))
            story += [Spacer(1, 1.5 * mm), t, Spacer(1, 1.5 * mm)]
    story.append(Spacer(1, 14 * mm))

    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import Flowable

    class _FirmaSobreLinea(Flowable):
        """La línea de firma y, encima, la firma con su parte de abajo cruzándola."""
        def __init__(self, png, w, h):
            super().__init__()
            self.png, self.w, self.h = png, w, h
            self.width = FIRMA_LINEA_MM * mm
            self.linea = h * FIRMA_CRUZA if png else 0
            self.height = h if png else 22 * mm

        def draw(self):
            c = self.canv
            c.setStrokeColor(azul)
            c.setLineWidth(0.7)
            c.line(0, self.linea, self.width, self.linea)
            if self.png:
                c.drawImage(ImageReader(io.BytesIO(self.png)), (self.width - self.w) / 2, 0,
                            self.w, self.h, mask="auto")

    if firmar:
        png, w_px, h_px = firma_recortada(firma_png)
        esc = medida_firma(w_px, h_px) * mm
        trazo = _FirmaSobreLinea(png, w_px * esc, h_px * esc)
    else:
        trazo = _FirmaSobreLinea(b"", 0, 0)
    filas = [[trazo],
             [Paragraph(escape(nombre_prof), st["sello"])],
             [Paragraph(escape(tit_prof), st["sello2"])],
             [Paragraph(escape(matricula), st["sello2"])]]
    sello = Table(filas, colWidths=[FIRMA_LINEA_MM * mm], hAlign="RIGHT")
    sello.setStyle(TableStyle([
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (0, 0), 0), ("BOTTOMPADDING", (0, 0), (0, 0), 6),
        ("TOPPADDING", (0, 1), (-1, -1), 1), ("BOTTOMPADDING", (0, 1), (-1, -1), 1),
    ]))
    story.append(KeepTogether([sello]))
    doc.build(story)
    return buf.getvalue()


# ─── Versión editable (Word) ─────────────────────────────────────────
# Se arma con la biblioteca estándar (un .docx es un zip de XML), sin dependencias nuevas.
# Lleva el mismo contenido y orden que el PDF. Con «Con mi firma» marcado lleva la firma
# digital (lo pidió Matías el 18/12/2026); sin marcar, queda la línea para firmar a mano.

def _w_run(texto: str, negrita=False, tam=None, color=None) -> str:
    props = ""
    if negrita or tam or color:
        props = "<w:rPr>" + ("<w:b/>" if negrita else "") + \
                (f'<w:color w:val="{color}"/>' if color else "") + \
                (f'<w:sz w:val="{tam}"/><w:szCs w:val="{tam}"/>' if tam else "") + "</w:rPr>"
    return f'<w:r>{props}<w:t xml:space="preserve">{escape(texto)}</w:t></w:r>'


def _w_par(runs: str, alinear=None, antes=0, despues=120, borde_abajo=False) -> str:
    ppr = f'<w:spacing w:before="{antes}" w:after="{despues}"/>'
    if alinear:
        ppr += f'<w:jc w:val="{alinear}"/>'
    if borde_abajo:
        ppr = '<w:pBdr><w:bottom w:val="single" w:sz="6" w:space="4" w:color="1E3A8A"/></w:pBdr>' + ppr
    return f"<w:p><w:pPr>{ppr}</w:pPr>{runs}</w:p>"


def _w_tabla(filas: list) -> str:
    n = max(len(f) for f in filas)
    ancho = 9000
    cols = [int(ancho * 0.34)] + [int(ancho * 0.66 / (n - 1))] * (n - 1) if n > 1 else [ancho]
    xml = ['<w:tbl><w:tblPr><w:tblW w:w="0" w:type="auto"/><w:tblBorders>' +
           "".join(f'<w:{b} w:val="single" w:sz="4" w:color="94A3B8"/>'
                   for b in ("top", "left", "bottom", "right", "insideH", "insideV")) +
           "</w:tblBorders></w:tblPr><w:tblGrid>" +
           "".join(f'<w:gridCol w:w="{c}"/>' for c in cols) + "</w:tblGrid>"]
    for i, fila in enumerate(filas):
        fila = list(fila) + [""] * (n - len(fila))
        xml.append("<w:tr>")
        for j, c in enumerate(fila):
            sombra = '<w:shd w:val="clear" w:color="auto" w:fill="E0E7FF"/>' if i == 0 else ""
            xml.append(f'<w:tc><w:tcPr><w:tcW w:w="{cols[j]}" w:type="dxa"/>{sombra}</w:tcPr>' +
                       _w_par(_w_run(str(c), negrita=i == 0, tam=18), despues=0) + "</w:tc>")
        xml.append("</w:tr>")
    xml.append("</w:tbl>")
    return "".join(xml)


def _w_imagen(rid: str, ancho_emu: int, alto_emu: int, x_emu: int, y_emu: int) -> str:
    """Firma anclada (no en línea con el texto) para que pueda pisar la línea de firma."""
    return (
        '<w:r><w:drawing><wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="0" '
        'relativeHeight="251659264" behindDoc="0" locked="0" layoutInCell="1" allowOverlap="1">'
        '<wp:simplePos x="0" y="0"/>'
        f'<wp:positionH relativeFrom="margin"><wp:posOffset>{x_emu}</wp:posOffset></wp:positionH>'
        f'<wp:positionV relativeFrom="paragraph"><wp:posOffset>{y_emu}</wp:posOffset></wp:positionV>'
        f'<wp:extent cx="{ancho_emu}" cy="{alto_emu}"/><wp:effectExtent l="0" t="0" r="0" b="0"/>'
        '<wp:wrapNone/><wp:docPr id="1" name="Firma"/><wp:cNvGraphicFramePr/>'
        '<a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        '<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
        '<pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
        '<pic:nvPicPr><pic:cNvPr id="1" name="firma.png"/><pic:cNvPicPr/></pic:nvPicPr>'
        f'<pic:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
        f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{ancho_emu}" cy="{alto_emu}"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic>'
        '</a:graphicData></a:graphic></wp:anchor></w:drawing></w:r>')


def docx_informe(paciente: dict, titulo: str, destinatario: str, secciones: list,
                 profesional: dict, fecha: date = None, firma_png: bytes = b"", firmar: bool = False) -> bytes:
    import zipfile

    from firma_profesional import limpiar_nombre, limpiar_titulo
    secciones = limpiar_secciones(secciones)
    if not any(s["texto"] or s.get("tabla") for s in secciones):
        raise ValueError("El informe está vacío.")
    pend = marcas_pendientes(secciones)
    if pend:
        raise ValueError("Quedan partes para completar: " + "; ".join(pend[:5]))
    if firmar and not firma_png:
        raise ValueError("Falta tu firma: cargala una vez en «Pedido firmado» de la ficha, "
                         "o armá el informe sin firma digital para firmarlo a mano.")
    fecha = fecha or date.today()
    nombre_prof = limpiar_nombre(profesional.get("nombre"))
    tit_prof = limpiar_titulo(profesional.get("titulo"))
    matricula = (profesional.get("matricula") or "").strip()
    azul = "1E3A8A"
    # Bloque de firma: línea de 62 mm a la derecha (borde de un párrafo de altura fija),
    # la firma encima con su parte de abajo cruzándola, y debajo nombre, título y matrícula.
    emu_mm, emu_twip = 36000, 635
    ancho_texto = 11906 - 2 * 1247
    linea = int(FIRMA_LINEA_MM * emu_mm / emu_twip)
    sangria = ancho_texto - linea
    alto_par = 240  # twips
    if firmar:
        firma_png, w_px, h_px = firma_recortada(firma_png)
        esc = medida_firma(w_px, h_px) * emu_mm
        fw, fh = int(w_px * esc), int(h_px * esc)
        x = sangria * emu_twip + (linea * emu_twip - fw) // 2
        y = alto_par * emu_twip - int(fh * (1 - FIRMA_CRUZA))
        dibujo = _w_imagen("rId2", fw, fh, x, y)
        antes = int(fh * (1 - FIRMA_CRUZA) / emu_twip) + 120
        despues = int(fh * FIRMA_CRUZA / emu_twip) + 200
    else:
        dibujo, antes, despues = "", 1100, 60
    bloque_firma = [
        _w_par("", antes=antes, despues=0),
        f'<w:p><w:pPr><w:pBdr><w:bottom w:val="single" w:sz="6" w:space="0" w:color="1E3A8A"/></w:pBdr>'
        f'<w:spacing w:before="0" w:after="0" w:line="{alto_par}" w:lineRule="exact"/>'
        f'<w:ind w:left="{sangria}"/></w:pPr>{dibujo}</w:p>',
        f'<w:p><w:pPr><w:spacing w:before="{despues}" w:after="0"/><w:ind w:left="{sangria}"/><w:jc w:val="center"/></w:pPr>'
        f'{_w_run(nombre_prof, negrita=True, tam=18)}</w:p>',
        f'<w:p><w:pPr><w:spacing w:before="0" w:after="0"/><w:ind w:left="{sangria}"/><w:jc w:val="center"/></w:pPr>'
        f'{_w_run(tit_prof, tam=17)}</w:p>',
        f'<w:p><w:pPr><w:spacing w:before="0" w:after="0"/><w:ind w:left="{sangria}"/><w:jc w:val="center"/></w:pPr>'
        f'{_w_run(matricula, tam=17)}</w:p>',
    ]
    cuerpo = [
        _w_par(_w_run(nombre_prof, negrita=True, tam=26), despues=0),
        _w_par(_w_run(" · ".join(x for x in (tit_prof, matricula) if x), tam=19, color="475569"),
               despues=120, borde_abajo=True),
        _w_par(_w_run(f"La Plata, {fecha.strftime('%d/%m/%Y')}"), alinear="right"),
    ]
    if _limpio(destinatario):
        cuerpo.append(_w_par(_w_run("A: ", negrita=True) + _w_run(_limpio(destinatario)[:200])))
    datos = _w_run("Paciente: ", negrita=True) + \
        _w_run(_limpio(paciente.get("nombre_completo") or paciente.get("nombre")))
    if paciente.get("dni"):
        datos += _w_run(f" · DNI {paciente['dni']}")
    e = _edad(paciente.get("fecha_nacimiento"))
    if e is not None:
        datos += _w_run(f" · {e} años")
    cuerpo += [_w_par(datos, despues=240),
               _w_par(_w_run(_limpio(titulo) or "Informe fonoaudiológico", negrita=True, tam=26),
                      alinear="center", despues=160)]
    for sec in secciones:
        if sec["titulo"]:
            cuerpo.append(_w_par(_w_run(sec["titulo"], negrita=True, tam=21, color=azul), antes=140, despues=40))
        for parrafo in [x.strip() for x in sec["texto"].split("\n") if x.strip()]:
            cuerpo.append(_w_par(_w_run(parrafo), alinear="both"))
        if sec.get("tabla"):
            cuerpo += [_w_tabla(sec["tabla"]), _w_par("", despues=60)]
    cuerpo += bloque_firma
    documento = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing">'
        "<w:body>" + "".join(cuerpo) +
        '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
        '<w:pgMar w:top="1020" w:right="1247" w:bottom="1020" w:left="1247" w:header="708" w:footer="708" w:gutter="0"/>'
        "</w:sectPr></w:body></w:document>")
    estilos = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Arial" w:hAnsi="Arial" w:cs="Arial"/>'
        '<w:sz w:val="21"/><w:szCs w:val="21"/><w:lang w:val="es-AR"/></w:rPr></w:rPrDefault>'
        '<w:pPrDefault><w:pPr><w:spacing w:line="300" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
        '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
        "</w:styles>")
    tipos = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Default Extension="png" ContentType="image/png"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
        '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
        "</Types>")
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
        "</Relationships>")
    doc_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>' +
        ('<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
         'Target="media/firma.png"/>' if firmar else "") +
        "</Relationships>")
    core = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f"<dc:title>{escape(_limpio(titulo) or 'Informe')}</dc:title><dc:creator>{escape(nombre_prof)}</dc:creator>"
        "</cp:coreProperties>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", tipos)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", documento)
        z.writestr("word/_rels/document.xml.rels", doc_rels)
        z.writestr("word/styles.xml", estilos)
        z.writestr("docProps/core.xml", core)
        if firmar:
            z.writestr("word/media/firma.png", firma_png)
    return buf.getvalue()


# ─── Guardado ────────────────────────────────────────────────────────

def _clave(pid: str) -> str:
    return f"informes_redactados:{pid}"


def informes_guardados(pid: str) -> list:
    leer, _ = _cfg()
    v = leer(_clave(pid)) or []
    return v if isinstance(v, list) else []


def guardar_informe(pid: str, iid: str, inf: dict) -> dict:
    leer, guardar = _cfg()
    lista = informes_guardados(pid)
    limpio = {
        "tipo": inf.get("tipo") if inf.get("tipo") in TIPOS else "libre",
        "destinatario": inf.get("destinatario") if inf.get("destinatario") in DESTINATARIOS else "orl",
        "destinatario_texto": _limpio(inf.get("destinatario_texto"))[:200],
        "titulo": _limpio(inf.get("titulo"))[:160] or "Informe fonoaudiológico",
        "secciones": limpiar_secciones(inf.get("secciones")),
        "areas": areas_dict(inf.get("areas")),
        "sexo": _limpio(inf.get("sexo"))[:20],
        "actualizado": datetime.now().isoformat(timespec="seconds"),
    }
    if iid and iid != "nuevo":
        previo = next((x for x in lista if x.get("id") == iid), None)
        if not previo:
            raise HTTPException(404, "Ese informe no existe.")
        previo.update(limpio)
        guardado = previo
    else:
        guardado = {"id": uuid.uuid4().hex[:12], "creado": limpio["actualizado"], **limpio}
        lista.insert(0, guardado)
        if len(lista) > MAX_INFORMES:
            raise HTTPException(400, f"Ya hay {MAX_INFORMES} informes guardados para este paciente: "
                                     "borrá alguno viejo antes de guardar otro.")
    if not guardar(_clave(pid), lista):
        raise HTTPException(500, "No se pudo guardar el informe. Probá de nuevo.")
    return guardado




# ─── Endpoints ───────────────────────────────────────────────────────

REGISTROS = ("tecnico", "llano", "paciente")
AVISO_IA = "La IA no respondió ahora. El informe quedó como estaba; probá de nuevo en un rato."


class PedidoBorrador(BaseModel):
    tipo: str = "evolucion"
    destinatario: str = ""
    areas: object = None


class Informe(BaseModel):
    tipo: str = "libre"
    destinatario: str = "orl"
    destinatario_texto: str = ""
    titulo: str = ""
    secciones: list = []
    areas: object = None
    sexo: str = ""
    fecha: str = ""
    firmar: bool = True


class PedidoIA(BaseModel):
    informe: Informe
    instruccion: str = ""


class PedidoSeccion(BaseModel):
    tipo: str = "libre"
    destinatario: str = "orl"
    seccion: dict = {}
    instruccion: str = ""
    dictado: str = ""


class PedidoMarca(BaseModel):
    tipo: str = "libre"
    destinatario: str = "orl"
    seccion: dict = {}
    marca: str = ""


class PedidoRevision(BaseModel):
    informe: Informe
    con_ia: bool = True


class PedidoAreas(BaseModel):
    destinatario: str = "orl"
    areas: object = None
    sexo: str = ""
    orden: list = []


class ParrafoPropio(BaseModel):
    area: str
    pronostico: str
    registro: str
    texto: str = ""


def _dict(m) -> dict:
    return m.model_dump() if hasattr(m, "model_dump") else m.dict()


async def _datos(pid: str) -> tuple:
    from ficha_integral import ficha
    datos = await ficha(pid)
    try:
        from tratamiento import tratamiento_paciente
        trat = tratamiento_paciente(pid) or {}
    except Exception:
        trat = {}
    return datos, trat


@router.get("/api/redaccion-informes/tipos")
def tipos():
    return {
        "tipos": [{"id": k, "nombre": v["nombre"], "para": v["para"], "destinatario": DESTINATARIO_DE_TIPO.get(k, "orl"),
                   "areas": v["areas"]} for k, v in TIPOS.items()],
        "destinatarios": [{"id": k, "nombre": v, "registro": registro_de(k)} for k, v in DESTINATARIOS.items()],
        "pronosticos": PRONOSTICOS,
        "areas": [{"id": k, "nombre": v} for k, v in AREAS.items()],
    }


@router.get("/api/redaccion-informes/parrafos")
def ver_parrafos():
    propios = parrafos_propios()
    return {"banco": banco(propios), "original": PARRAFOS, "propios": propios}


@router.put("/api/redaccion-informes/parrafos")
def guardar_parrafo(p: ParrafoPropio):
    if p.area not in PARRAFOS or p.pronostico not in PRONOSTICOS or p.registro not in REGISTROS:
        raise HTTPException(400, "Área, pronóstico o registro desconocido.")
    texto = re.sub(r"[ \t]+", " ", str(p.texto or "")).strip()[:2000]
    if MARCA.search(texto):
        raise HTTPException(400, "Sacá las marcas [completar…] del párrafo antes de guardarlo.")
    propios = parrafos_propios()
    por_area = propios.setdefault(p.area, {})
    por_pron = por_area.setdefault(p.pronostico, {})
    if texto and texto != PARRAFOS[p.area][p.pronostico][p.registro]:
        por_pron[p.registro] = texto
    else:
        por_pron.pop(p.registro, None)
    _, guardar = _cfg()
    if not guardar("informes_parrafos", propios):
        raise HTTPException(500, "No se pudo guardar el párrafo. Probá de nuevo.")
    return {"banco": banco(propios), "propios": propios}


@router.post("/api/redaccion-informes/areas-texto")
def areas_texto(p: PedidoAreas):
    reg = registro_de(p.destinatario)
    areas = areas_dict(p.areas)
    orden = [a for a in (p.orden or []) if a in AREAS] or list(areas.keys())
    pron = pronostico_global(areas)
    return {"texto": texto_areas(areas, reg, p.sexo or None, orden),
            "pronostico": pron, "pronostico_texto": texto_pronostico(pron, reg)}


@router.get("/api/redaccion-informes/{pid}")
def listar(pid: str):
    return {"informes": informes_guardados(pid)}


@router.post("/api/redaccion-informes/{pid}/borrador")
async def nuevo_borrador(pid: str, pedido: PedidoBorrador):
    datos, trat = await _datos(pid)
    try:
        return borrador(pedido.tipo, pedido.destinatario or DESTINATARIO_DE_TIPO.get(pedido.tipo, "orl"),
                        datos, trat, areas_dict(pedido.areas))
    except ValueError as e:
        raise HTTPException(400, str(e))


LIMITE_IA = 75  # segundos: más que eso, se avisa en vez de dejar la pantalla esperando


async def _con_limite(fn, *args):
    """Corre la IA en otro hilo con un tope de tiempo (si se pasa, lanza TimeoutError)."""
    import asyncio
    return await asyncio.wait_for(asyncio.to_thread(fn, *args), LIMITE_IA)


@router.post("/api/redaccion-informes/{pid}/ia/redactar")
async def redactar_ia(pid: str, pedido: PedidoIA):
    import asyncio
    datos, trat = await _datos(pid)
    try:
        return await _con_limite(ia_redactar, _dict(pedido.informe), datos, trat, pedido.instruccion)
    except Exception as e:
        print(f"[informes_redaccion] IA redactar: {e}")
        raise HTTPException(503, AVISO_IA)


@router.post("/api/redaccion-informes/{pid}/ia/seccion")
async def seccion_ia(pid: str, pedido: PedidoSeccion):
    import asyncio
    datos, trat = await _datos(pid)
    try:
        return await _con_limite(ia_seccion, pedido.seccion or {}, datos, trat, pedido.tipo,
                                       pedido.destinatario, pedido.instruccion, pedido.dictado)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        print(f"[informes_redaccion] IA sección: {e}")
        raise HTTPException(503, "La IA no respondió ahora. La sección quedó como estaba; probá de nuevo en un rato.")


@router.post("/api/redaccion-informes/{pid}/ia/marca")
async def marca_ia(pid: str, pedido: PedidoMarca):
    import asyncio
    datos, trat = await _datos(pid)
    try:
        return await _con_limite(ia_marca, pedido.seccion or {}, pedido.marca, datos, trat,
                                       pedido.tipo, pedido.destinatario)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        print(f"[informes_redaccion] IA marca: {e}")
        raise HTTPException(503, "La IA no respondió ahora. Escribilo o dictalo vos en el recuadro amarillo, o probá de nuevo en un rato.")


@router.post("/api/redaccion-informes/{pid}/revisar")
async def revisar(pid: str, pedido: PedidoRevision):
    import asyncio
    datos, trat = await _datos(pid)
    inf = _dict(pedido.informe)
    sugerencias = revisar_reglas(inf, datos, trat)
    aviso = ""
    if pedido.con_ia:
        try:
            vistas = {(s["clave"], s["original"]) for s in sugerencias}
            for s in await _con_limite(ia_revisar, inf, datos, trat):
                if (s["clave"], s["original"]) not in vistas:
                    sugerencias.append(s)
        except Exception as e:
            print(f"[informes_redaccion] IA revisar: {e}")
            aviso = "La IA no respondió ahora: te muestro solo las revisiones automáticas."
    return {"sugerencias": sugerencias, "aviso": aviso}


@router.put("/api/redaccion-informes/{pid}/{iid}")
def guardar(pid: str, iid: str, inf: Informe):
    return guardar_informe(pid, iid, _dict(inf))


@router.delete("/api/redaccion-informes/{pid}/{iid}")
def borrar(pid: str, iid: str):
    _, guardar_cfg = _cfg()
    lista = informes_guardados(pid)
    nueva = [x for x in lista if x.get("id") != iid]
    if len(nueva) == len(lista):
        raise HTTPException(404, "Ese informe no existe.")
    if not guardar_cfg(_clave(pid), nueva):
        raise HTTPException(500, "No se pudo borrar. Probá de nuevo.")
    return {"ok": True}


@router.post("/api/redaccion-informes/{pid}/pdf")
def generar_pdf(pid: str, inf: Informe):
    from api_clinica import supabase
    from pedidos import firma_guardada
    from reportes_sesion import firma_profesional
    filas = supabase.table("pacientes").select("id, nombre_completo, dni, fecha_nacimiento") \
        .eq("id", pid).execute().data or []
    if not filas:
        raise HTTPException(404, "Paciente inexistente")
    try:
        f = datetime.strptime(inf.fecha[:10], "%Y-%m-%d").date() if inf.fecha else date.today()
    except ValueError:
        f = date.today()
    try:
        pdf = pdf_informe(filas[0], inf.titulo, inf.destinatario_texto, inf.secciones,
                          firma_guardada() if inf.firmar else b"", firma_profesional(), f, inf.firmar)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": 'inline; filename="informe.pdf"'})


@router.post("/api/redaccion-informes/{pid}/docx")
def generar_docx(pid: str, inf: Informe):
    """El mismo informe en Word, para editarlo en Word, Google Docs o el teléfono."""
    from api_clinica import supabase
    from pedidos import firma_guardada
    from reportes_sesion import firma_profesional
    filas = supabase.table("pacientes").select("id, nombre_completo, dni, fecha_nacimiento") \
        .eq("id", pid).execute().data or []
    if not filas:
        raise HTTPException(404, "Paciente inexistente")
    try:
        f = datetime.strptime(inf.fecha[:10], "%Y-%m-%d").date() if inf.fecha else date.today()
    except ValueError:
        f = date.today()
    try:
        doc = docx_informe(filas[0], inf.titulo, inf.destinatario_texto, inf.secciones, firma_profesional(), f,
                           firma_guardada() if inf.firmar else b"", inf.firmar)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return Response(doc, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": 'attachment; filename="informe.docx"'})

