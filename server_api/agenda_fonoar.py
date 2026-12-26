"""Centros de atención e importación de la agenda de Fonoar.

Fonoar manda cada martes (día previo a la atención) un mail a la cuenta del
consultorio con asunto "Fonoar: Turnos del DD/MM/AAAA Mat: NNNN" y una tabla:

    Hora | Paciente | O.Social | Telefono
    Estudios                                  ← fila de sección
    09:30 | MEDINA CARLA TTO | IOMA |
    10:00 | CLASE DE CANTO JUAN BERTOTTI | |
    14:30 | FERREYRA JAVIER EVAL | PARTICULAR |

El campo Paciente trae el nombre (APELLIDO NOMBRE) y códigos: TTO =
tratamiento, EVAL = evaluación, prefijo "CLASE DE CANTO" = clase.

Este módulo:
- parsea el mail (HTML que manda el script de Gmail, o el texto que se pega
  al copiar la tabla desde Gmail);
- crea o actualiza pacientes (centro Fonoar La Plata, obra social, teléfono)
  y crea los turnos sin duplicar (si ya hay un turno de ese paciente a esa
  hora, no se vuelve a crear).

Rutas:
- GET  /api/centros
- POST /api/agenda/importar-fonoar           (sesión de la web; simular=true
                                              muestra la vista previa)
- GET  /api/agenda/clave-script              (sesión: clave para el script)
- GET  /api/agenda/script-gmail              (sesión: script listo para pegar)
- POST /api/agenda/importar-fonoar/script    (script de Gmail, con clave)
"""
import hashlib
import hmac
import re
import traceback
import unicodedata
from html.parser import HTMLParser

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from tratamiento import MOTIVO_APTO

router = APIRouter()

# Centros de atención. cuadernillo_propio = el centro entrega su propio
# cuadernillo (Fonoar): la app no genera uno, solo hace el seguimiento.
CENTROS = [
    {"id": "fonoar_la_plata", "nombre": "Fonoar La Plata", "cuadernillo_propio": True},
    {"id": "due_brandsen", "nombre": "DUE Brandsen", "cuadernillo_propio": False},
    {"id": "virtual", "nombre": "Virtual particular", "cuadernillo_propio": False},
    {"id": "otro", "nombre": "Otro lugar", "cuadernillo_propio": False},
]
CENTRO_FONOAR = "fonoar_la_plata"

# Códigos del campo Paciente → tipo de turno (valores permitidos en la tabla).
CODIGOS_TIPO = {
    "TTO": "terapia", "TRAT": "terapia", "TRATAMIENTO": "terapia",
    "EVAL": "evaluacion", "EV": "evaluacion", "EVALUACION": "evaluacion",
    "CTRL": "control", "CONTROL": "control",
    "1RA": "primera_vez", "1ERA": "primera_vez", "1VEZ": "primera_vez",
}
TIPO_TEXTO = {"terapia": "Tratamiento", "evaluacion": "Evaluación",
              "control": "Control", "primera_vez": "Primera vez"}
# «CANTO» en cualquier lugar = alumno de canto («CANTO JUAN BERTOTTI», «BERTOTTI JUAN
# (CANTO)»). «DEL CANTO» es un apellido.
_CANTO = re.compile(r"[(\[]?\b(?<!\bdel )(?:(?:clases?|alumn[oa]s?)\s+)?(?:de\s+)?(?<!\bdel )canto\b[)\]]?", re.IGNORECASE)
# «APTO», «APTO FONO», «APTO FONOAUDIOLOGICO», «APTITUD VOCAL»: una sola sesión, no es tratamiento.
_APTO = re.compile(r"[(\[]?\b(?:aptos?|aptitud)\b(?:\s+(?:fono\w*|vocal|laboral|docente))?[.)\]]*", re.IGNORECASE)
OBRAS_CONOCIDAS = {
    "IOMA", "PAMI", "OSDE", "GALENO", "MEDIFE", "OSECAC", "IOSFA", "SWISS",
    "SANCOR", "OMINT", "UNION PERSONAL", "OSPE", "OSPRERA", "OSPACA", "OBSBA",
    "PARTICULAR", "PARTICU", "PART",
}
_HORA = re.compile(r"^\s*(\d{1,2})[:.](\d{2})\s*$")
_FECHA = re.compile(r"Turnos\s+del\s+(\d{1,2})/(\d{1,2})/(\d{4})", re.IGNORECASE)


def _sin_tildes(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", t or "")
                   if unicodedata.category(c) != "Mn")


def clave_nombre(nombre: str) -> frozenset:
    """Nombre normalizado como conjunto de palabras (sin tildes ni orden)."""
    return frozenset(w for w in re.split(r"[^a-z0-9ñ]+", _sin_tildes(nombre).lower()) if len(w) > 1)


def _titulo(texto: str) -> str:
    return " ".join(w.capitalize() for w in texto.split())


def _obra_social(texto: str) -> str:
    t = (texto or "").strip()
    if not t:
        return ""
    if t.upper().startswith("PART"):
        return "Particular"
    return t.upper() if len(t) <= 6 else _titulo(t)


_FLECHAS = " -–—=<>→➜➔➡►▶»*•|()[]:,./"
# Cada secretaria escribe distinto. Palabras que acompañan al nombre y no son parte de él:
_RUIDO = set("""hoy viene vino paciente pac turno sobreturno horario hs hora horas reprogramado reprogramada reprog
    reprograma cambio cambia cambiado cambiada trasladado trasladada adelantado adelantada confirmado confirmada conf
    confirma recupera recuperacion reservado reservada nuevo nueva virtual presencial sesion bloqueado bloqueada
    bloq bloqueo
    """.split())
# Palabras que muestran que es un comentario y no un nombre: se pregunta.
_COMENTARIO = set("""lugar por con para ver llamar avisar aviso consultar cancelado cancelada cancela cancelo suspendido
    suspendida suspende ausente falta falto no""".split())
_BLOQUEADO = re.compile(r"\bbloq\w*", re.IGNORECASE)
_NO_SE_TOMA = re.compile(
    r"\bno\s+(?:se\s+)?(?:dar|tomar|toma|agendar|atender|atiende|disponible|citar)\b|\b(?:ocupad|reservad|cerrad)[oa]\b"
    r"|\b(?:almuerzo|feriado|reunion|receso|descanso|licencia|vacaciones|pausa)\b", re.IGNORECASE)
_HORA_SUELTA = re.compile(r"\b\d{1,2}(?:[:.]\d{2})?\s*(?:hs?|horas)\b|\b\d{1,2}[:.]\d{2}\b", re.IGNORECASE)


def _palabras(texto: str) -> list:
    """Palabras del nombre, sin horas sueltas ni aclaraciones de la secretaria."""
    return [w for w in (p.strip(_FLECHAS) for p in _HORA_SUELTA.sub(" ", texto or "").split())
            if w and _sin_tildes(w).lower() not in _RUIDO]


def es_bloqueado(texto: str) -> bool:
    """«→ BLOQUEADO», «NO DAR TURNO», «ALMUERZO»: el horario no se toma. No es un paciente."""
    t = _sin_tildes(texto)
    return bool(_BLOQUEADO.search(t)) or (
        bool(_NO_SE_TOMA.search(t)) and not clave_nombre(" ".join(_palabras(_NO_SE_TOMA.sub(" ", t)))))


_LIBRE = re.compile(r"l+i+b+r+e+s*|disponibles?|vaci[oa]s?")
_RELLENO_LIBRE = set("""por x para hoy manana tarde este esta semana dia miercoles horario horarios hora horas hs h a de
    turno turnos lugar espacio clase canto""".split())


def es_libre(texto: str) -> bool:
    """«LIBRE X HOY», «Libreeeeee», «HORARIO DISPONIBLE», «---»: nadie tomó el horario.
    Si además queda un nombre («LIBRE JUAN PEREZ», «LIBRERO ANA») no lo es."""
    palabras = re.findall(r"[a-z]+", _sin_tildes(texto or "").lower())
    if not palabras:
        return bool(re.fullmatch(r"\s*[-–—_.]+\s*", texto or ""))
    return (any(_LIBRE.fullmatch(w) for w in palabras)
            and all(_LIBRE.fullmatch(w) or w in _RELLENO_LIBRE for w in palabras))


def nombre_incompleto(nombre: str) -> bool:
    """Falta el nombre o el apellido («Hoy Javier»): no alcanza para saber quién es."""
    return len(clave_nombre(" ".join(_palabras(nombre)))) < 2


def _es_comentario(nombre: str) -> bool:
    palabras = nombre.split()
    return (len(palabras) > 5 or bool(re.search(r"\d", nombre))
            or any(_sin_tildes(w).lower() in _COMENTARIO for w in palabras))


def interpretar_paciente(campo: str) -> dict:
    """'MEDINA CARLA TTO' → nombre, tipo y motivo."""
    texto = re.sub(r"\s+", " ", (campo or "").strip()).strip(_FLECHAS)
    motivo = ""
    if _CANTO.search(texto):
        motivo = "Clase de canto"
        texto = re.sub(r"\s+", " ", _CANTO.sub(" ", texto)).strip(_FLECHAS + ":,.")
    apto = not motivo and bool(_APTO.search(texto))
    if apto:
        texto = re.sub(r"\s+", " ", _APTO.sub(" ", texto)).strip(_FLECHAS)
    palabras = _palabras(texto)
    tipo = ""
    while palabras and palabras[-1].upper().strip(".") in CODIGOS_TIPO:
        tipo = tipo or CODIGOS_TIPO[palabras.pop().upper().strip(".")]
    while palabras and palabras[0].upper().strip(".") in CODIGOS_TIPO:
        tipo = tipo or CODIGOS_TIPO[palabras.pop(0).upper().strip(".")]
    if apto:
        tipo, motivo = "evaluacion", MOTIVO_APTO
    tipo_claro = bool(tipo)
    tipo = tipo or "control"
    if not motivo:
        motivo = TIPO_TEXTO.get(tipo, "Consulta de voz")
    nombre = _titulo(" ".join(palabras)) or ("Canto" if motivo == "Clase de canto" else "")
    return {"nombre": nombre, "tipo": tipo, "motivo": motivo,
            "tipo_claro": tipo_claro or bool(motivo and motivo != TIPO_TEXTO.get(tipo)),
            "dudoso": nombre_incompleto(nombre) or _es_comentario(nombre),
            "codigo_original": (campo or "").strip()}


def _mas(hora: str, minutos: int) -> str:
    total = int(hora[:2]) * 60 + int(hora[3:]) + minutos
    return f"{total // 60:02d}:{total % 60:02d}"


def _unir_clases(turnos: list, bloqueados: list) -> None:
    """La clase de canto dura una hora y Fonoar la escribe en dos filas de media: la aclaración
    en una y «bloqueado» (o la misma clase) en la otra. 11:00 bloqueado + 11:30 canto = 11 a 12."""
    for t in list(turnos):
        t["duracion_min"] = 30
        if t["motivo"] != "Clase de canto" or t not in turnos:
            continue
        antes, despues = _mas(t["hora"], -30), _mas(t["hora"], 30)
        misma = next((x for x in turnos if x is not t and x["hora"] == despues and x["motivo"] == t["motivo"]
                      and (x["nombre"] == t["nombre"] or "Canto" in (x["nombre"], t["nombre"]))), None)
        if misma:
            if t["nombre"] == "Canto":
                t.update({k: misma[k] for k in ("nombre", "dudoso", "codigo_original", "telefono", "obra_social")})
            turnos[:] = [x for x in turnos if x is not misma]
        elif antes in bloqueados:
            bloqueados.remove(antes)
            t["hora"] = antes
        elif despues in bloqueados:
            bloqueados.remove(despues)
        elif any(x["hora"] == despues for x in turnos):
            continue  # la media hora siguiente es de otra persona
        t["duracion_min"] = 60


MARCA_SIN_CODIGO = "Sin código EVAL/TTO"
_ORIGINAL = re.compile(r"Original:\s*([^\n·]*)")


def tipo_sin_codigo(notas: str) -> bool:
    """El turno vino de la agenda de Fonoar sin EVAL ni TTO (ni otro código): no se sabe si es
    evaluación o tratamiento y hay que preguntarle a Matías."""
    n = notas or ""
    if "Importado de la agenda de Fonoar" not in n:
        return False
    if MARCA_SIN_CODIGO in n:
        return True
    m = _ORIGINAL.search(n)
    return bool(m and m.group(1).strip()) and not interpretar_paciente(m.group(1))["tipo_claro"]


class _Tabla(HTMLParser):
    """Filas de las tablas de un HTML como listas de textos de celda."""

    def __init__(self):
        super().__init__()
        self.filas, self._fila, self._celda = [], None, None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._fila = []
        elif tag in ("td", "th") and self._fila is not None:
            self._celda = []

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._celda is not None and self._fila is not None:
            self._fila.append(re.sub(r"\s+", " ", "".join(self._celda)).strip())
            self._celda = None
        elif tag == "tr" and self._fila is not None:
            self.filas.append(self._fila)
            self._fila = None

    def handle_data(self, data):
        if self._celda is not None:
            self._celda.append(data)


def _filas_desde_texto(texto: str) -> list:
    """Texto pegado desde Gmail: celdas separadas por tabulador (o por 2+
    espacios). Sin separadores, se deduce obra social y teléfono del final."""
    filas = []
    for linea in (texto or "").splitlines():
        if not linea.strip():
            continue
        if "\t" in linea:
            celdas = [c.strip() for c in linea.split("\t")]
        elif re.search(r"\S\s{2,}\S", linea):
            celdas = [c.strip() for c in re.split(r"\s{2,}", linea.strip())]
        else:
            m = re.match(r"^\s*(\d{1,2}[:.]\d{2})\s+(.*)$", linea)
            if not m:
                filas.append([linea.strip()])
                continue
            resto = m.group(2).strip()
            tel = ""
            mt = re.search(r"\s((?:\+?\d[\d\s-]{6,}\d))\s*$", resto)
            if mt:
                tel, resto = mt.group(1).strip(), resto[:mt.start()].strip()
            obra = ""
            palabras = resto.split()
            for n in (2, 1):
                if len(palabras) > n and " ".join(palabras[-n:]).upper() in OBRAS_CONOCIDAS:
                    obra, palabras = " ".join(palabras[-n:]), palabras[:-n]
                    break
            celdas = [m.group(1), " ".join(palabras), obra, tel]
        filas.append(celdas)
    return filas


def parsear_agenda(contenido: str, asunto: str = "") -> dict:
    """{'fecha': 'AAAA-MM-DD' | '', 'turnos': [...], 'bloqueados': ['HH:MM'], 'avisos': [...]}."""
    contenido = contenido or ""
    m = _FECHA.search(asunto or "") or _FECHA.search(re.sub(r"<[^>]+>", " ", contenido))
    fecha = f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}" if m else ""
    if "<td" in contenido.lower():
        p = _Tabla()
        p.feed(contenido)
        filas = p.filas
    else:
        filas = _filas_desde_texto(contenido)
    turnos, bloqueados, avisos, seccion = [], [], [], ""
    for celdas in filas:
        celdas = [c for c in celdas]
        if not celdas or not any(celdas):
            continue
        mh = _HORA.match(celdas[0] or "")
        if not mh:
            texto = " ".join(c for c in celdas if c).strip()
            # Encabezado de la tabla o fila de sección ("Estudios").
            if texto and not re.search(r"\bhora\b|\bpaciente\b", texto, re.IGNORECASE) \
                    and len([c for c in celdas if c]) == 1 and len(texto) <= 40:
                seccion = texto
            continue
        hora = f"{int(mh.group(1)):02d}:{mh.group(2)}"
        campo = celdas[1] if len(celdas) > 1 else ""
        if es_bloqueado(" ".join(celdas[1:])) and not _CANTO.search(campo):
            bloqueados.append(hora)
            continue
        if not campo.strip():
            avisos.append(f"{hora}: fila sin paciente, se omitió.")
            continue
        if es_libre(campo):
            continue  # horario libre, no es un paciente
        datos = interpretar_paciente(campo)
        if not datos["nombre"]:
            avisos.append(f"{hora}: no se pudo leer el nombre en «{campo}».")
            continue
        if _APTO.search(" ".join([seccion, *celdas[2:]])) and datos["motivo"] != "Clase de canto":
            datos.update(tipo="evaluacion", motivo=MOTIVO_APTO, tipo_claro=True)  # aclarado en otra columna
            celdas = celdas[:2] + [_APTO.sub(" ", c).strip() for c in celdas[2:]]
        tel = re.sub(r"[^\d+]", "", celdas[3]) if len(celdas) > 3 else ""
        turnos.append({
            "hora": hora, **datos,
            "obra_social": _obra_social(celdas[2] if len(celdas) > 2 else ""),
            "telefono": tel, "seccion": seccion,
        })
    if not fecha:
        avisos.append("No se encontró la fecha («Turnos del DD/MM/AAAA»): indicála a mano.")
    _unir_clases(turnos, bloqueados)
    if bloqueados:
        avisos.append(f"Horarios bloqueados por Fonoar (no son pacientes): {', '.join(bloqueados)}.")
    elif not turnos:
        avisos.append("No se encontraron turnos en el texto.")
    return {"fecha": fecha, "turnos": turnos, "bloqueados": bloqueados, "avisos": avisos}


# ─── Importación a la base ─────────────────────────────────────────────

def _sb():
    from api_clinica import supabase
    return supabase


# Columnas de las migraciones de centros y de canto (pueden faltar en la base).
_CAMPOS_NUEVOS = ("centro", "obra_social", "origen", "tipo_atencion", "datos_canto")


def _insertar_paciente(sb, datos: dict) -> tuple:
    """Inserta tolerando una base sin migrar: sin columnas nuevas o con DNI
    obligatorio. Devuelve (fila, avisos)."""
    avisos = []
    fila = dict(datos)
    for _ in range(3):
        try:
            return (sb.table("pacientes").insert(fila).execute().data or [fila])[0], avisos
        except Exception as e:
            msg = str(e).lower()
            if any(c in msg for c in _CAMPOS_NUEVOS) and ("column" in msg or "pgrst204" in msg):
                fila = {k: v for k, v in fila.items() if k not in _CAMPOS_NUEVOS}
                avisos.append("Falta correr la migración SQL: centro y obra social no se guardaron.")
                continue
            if "dni" in msg and ("null" in msg or "not-null" in msg):
                fila["dni"] = "SD-" + hashlib.sha1(fila["nombre_completo"].encode()).hexdigest()[:8]
                avisos.append("Falta correr la migración SQL: se cargó un DNI provisorio (SD-…).")
                continue
            raise
    raise RuntimeError("No se pudo crear el paciente")


def _actualizar_paciente(sb, pid: str, cambios: dict) -> list:
    if not cambios:
        return []
    try:
        sb.table("pacientes").update(cambios).eq("id", pid).execute()
        return []
    except Exception:
        base = {k: v for k, v in cambios.items() if k not in _CAMPOS_NUEVOS}
        if base:
            sb.table("pacientes").update(base).eq("id", pid).execute()
        return ["Falta correr la migración SQL: centro y obra social no se guardaron."]


def _hora_ar(turno: dict) -> str:
    from fechas import a_ar
    dt = a_ar(turno.get("fecha_hora"))
    return f"{dt:%H:%M}" if dt else ""


MOTIVO_BLOQUEO = "Bloqueado en la agenda de Fonoar"


def _guardar_bloqueos(fecha: str, horas: list) -> None:
    """Los horarios bloqueados del mail pasan a ser bloqueos de la agenda. Si el mail del
    mismo día vuelve a llegar, reemplazan a los anteriores de Fonoar."""
    from asistente import config_guardar, config_leer
    from datetime import datetime, timedelta
    previos = config_leer("bloqueos") or []
    prefijo = f"fonoar-{fecha}-"
    lista = [b for b in previos if not str(b.get("id", "")).startswith(prefijo)]
    for h in dict.fromkeys(horas):
        ini = datetime.fromisoformat(f"{fecha}T{h}:00-03:00")
        lista.append({"id": prefijo + h.replace(":", ""), "inicio": ini.isoformat(),
                      "fin": (ini + timedelta(minutes=30)).isoformat(), "motivo": MOTIVO_BLOQUEO})
    if lista != previos:
        config_guardar("bloqueos", lista)


def _guardar_sin_identificar(fecha: str, items: list) -> None:
    from asistente import config_guardar, config_leer
    previos = config_leer("fonoar_sin_identificar") or []
    lista = [x for x in previos if x.get("fecha") != fecha][-40:] + [dict(x, fecha=fecha) for x in items]
    if lista != previos:
        config_guardar("fonoar_sin_identificar", lista)


def nota_movida(notas: str) -> str:
    """Una clase de la planilla movida deja de seguir a la planilla: si no, la lectura de
    cada hora la devolvería al horario anterior."""
    from planilla_canto import NOTA_PLANILLA
    return (notas or "").replace(NOTA_PLANILLA, "Clase de canto de la planilla, con el horario cambiado")


def importar_agenda(agenda: dict, centro: str = CENTRO_FONOAR, simular: bool = False,
                    sb=None) -> dict:
    """Crea/actualiza pacientes y turnos de la agenda parseada."""
    sb = sb or _sb()
    if not sb:
        raise HTTPException(status_code=503, detail="Supabase no configurado")
    fecha = agenda.get("fecha") or ""
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", fecha):
        raise HTTPException(status_code=400, detail="Falta la fecha de la agenda (AAAA-MM-DD).")
    try:
        existentes = sb.table("pacientes").select("*").limit(5000).execute().data or []
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"No se pudo leer pacientes: {e}")
    indice = {}
    for p in existentes:
        indice.setdefault(clave_nombre(p.get("nombre_completo") or p.get("nombre") or ""), []).append(p)

    def buscar(nombre):
        k = clave_nombre(nombre)
        if k in indice:
            return indice[k]
        # Coincidencia parcial (ej. falta un segundo nombre), mínimo 2 palabras.
        return [p for kk, ps in indice.items() for p in ps
                if len(k) >= 2 and len(kk) >= 2 and (k <= kk or kk <= k)]

    def turnos_del_dia(p) -> list:
        """Turnos activos del paciente ese día."""
        from fechas import dia_ar
        return [x for x in sb.table("turnos").select("*").eq("paciente_id", p["id"]).execute().data or []
                if dia_ar(x.get("fecha_hora")) == fecha and x.get("estado") != "cancelado"]

    def para_mover(p, horas_mail=()) -> list:
        """Los que siguen pendientes, presenciales, y a una hora que el mail no trae para esa persona."""
        return [x for x in turnos_del_dia(p) if (x.get("estado") or "programado") in ("programado", "confirmado", "tentativo")
                and str(x.get("modalidad") or "").upper() != "VIRTUAL" and "Evolución" not in (x.get("notas") or "")
                and _hora_ar(x) not in horas_mail]

    en_mail = [clave_nombre(x["nombre"]) for x in agenda.get("turnos") or [] if not x.get("dudoso")]

    def posibles_de(t) -> list:
        """Quién puede ser «Javier» o «clase de canto»: nunca alguien que ya está en el mail."""
        clave, canto = clave_nombre(t["nombre"]), t.get("motivo") == "Clase de canto"
        if _es_comentario(t["nombre"]) or not nombre_incompleto(t["nombre"]):
            return []
        out = [p for kk, ps in indice.items() for p in ps
               if p.get("activo") is not False and (p.get("tipo_atencion") == "canto" or not canto)
               and not any(kk <= m or m <= kk for m in en_mail)
               and (clave == {"canto"} or (clave and clave <= kk and (canto or not nombre_incompleto(
                   p.get("nombre_completo") or p.get("nombre") or ""))))]
        return [p for p in out if para_mover(p)] if clave == {"canto"} else out

    resultado = {"fecha": fecha, "centro": centro, "simulacion": simular,
                 "pacientes_nuevos": 0, "pacientes_actualizados": 0,
                 "turnos_nuevos": 0, "turnos_existentes": 0, "turnos_movidos": 0, "detalle": [],
                 "bloqueados": list(agenda.get("bloqueados") or []), "sin_identificar": [],
                 "avisos": list(agenda.get("avisos") or [])}
    from borrar_errores import _lista, es_olvidado
    try:
        olvidados = _lista()
    except Exception:
        olvidados = []
    for t in agenda.get("turnos") or []:
        if olvidados and es_olvidado(t["nombre"], olvidados):
            resultado["avisos"].append(f"{t['hora']} «{t['nombre']}»: lo borraste como «no es un paciente», no lo "
                                       "cargué. Si ahora sí lo es, cargalo desde la app o pedímelo.")
            continue
        item = {"hora": t["hora"], "paciente": t["nombre"], "tipo": t["tipo"], "motivo": t.get("motivo", ""),
                "obra_social": t.get("obra_social", ""), "telefono": t.get("telefono", "")}
        fecha_hora = f"{fecha}T{t['hora']}:00-03:00"
        duracion = t.get("duracion_min") or 30
        candidatos = [] if t.get("dudoso") else buscar(t["nombre"])
        if t.get("dudoso") and t.get("motivo") == "Clase de canto":
            # Alumno que en la planilla figura solo con el nombre de pila.
            exactos = [p for p in indice.get(clave_nombre(t["nombre"]), []) if p.get("tipo_atencion") == "canto"]
            candidatos = exactos if len(exactos) == 1 else []
        sin_datos = not (t.get("tipo_claro", True) or t.get("obra_social") or t.get("telefono"))
        if not candidatos and (t.get("dudoso") or sin_datos):
            # «Hoy Javier», un comentario o alguien desconocido sin ningún dato: no se crea un
            # paciente ni se adivina; se propone y Matías confirma.
            posibles = posibles_de(t)
            ids = {p["id"] for p in posibles}
            en_hora = sb.table("turnos").select("*").eq("fecha_hora", fecha_hora).execute().data or []
            if any(x.get("paciente_id") in ids and x.get("estado") != "cancelado" for x in en_hora):
                resultado["turnos_existentes"] += 1  # ya se aclaró quién era
                continue
            # Si uno solo tenía turno ese día a otra hora, lo más probable es que lo hayan cambiado.
            movibles = [(p, m) for p, m in ((p, para_mover(p)) for p in posibles) if len(m) == 1]
            propuesta = {}
            if len(movibles) == 1:
                posibles = [movibles[0][0]]
                propuesta = {"paciente_id": posibles[0]["id"], "turno_id": movibles[0][1][0]["id"]}
            elif len(posibles) == 1:
                propuesta = {"paciente_id": posibles[0]["id"]}
            nombres = [p.get("nombre_completo") or p.get("nombre") for p in posibles][:5]
            original = t.get("codigo_original") or t["nombre"]
            resultado["sin_identificar"].append(dict(item, posibles=nombres, original=original,
                                                     propuesta=propuesta, duracion_min=duracion))
            resultado["avisos"].append(
                f"{t['hora']} «{original}»: no queda claro qué paciente es, no se agendó."
                + (f" ¿Es {' o '.join(nombres)}?" if nombres else ""))
            continue
        if len(candidatos) > 1:
            resultado["avisos"].append(
                f"{t['hora']} {t['nombre']}: hay {len(candidatos)} pacientes parecidos; se usó el primero, revisalo.")
        paciente = candidatos[0] if candidatos else None
        if paciente:
            item["accion_paciente"] = "existente"
            cambios = {}
            if t.get("telefono") and not paciente.get("telefono"):
                cambios["telefono"] = t["telefono"]
            if t.get("obra_social") and not paciente.get("obra_social"):
                cambios["obra_social"] = t["obra_social"]
            if not paciente.get("centro"):
                cambios["centro"] = centro
            if t.get("motivo") == "Clase de canto" and paciente.get("tipo_atencion") != "canto":
                cambios["tipo_atencion"] = "canto"
            if cambios:
                item["accion_paciente"] = "actualizado"
                if not simular:
                    resultado["avisos"] += _actualizar_paciente(sb, paciente["id"], cambios)
                resultado["pacientes_actualizados"] += 1
        else:
            item["accion_paciente"] = "nuevo"
            resultado["pacientes_nuevos"] += 1
            if not simular:
                paciente, avisos = _insertar_paciente(sb, {
                    "nombre_completo": t["nombre"], "nombre": t["nombre"], "dni": None,
                    "telefono": t.get("telefono", ""), "centro": centro,
                    "obra_social": t.get("obra_social", ""), "origen": "agenda_fonoar",
                    "tipo_atencion": "canto" if t.get("motivo") == "Clase de canto" else "voz",
                    "notas_iniciales": f"Alta automática desde la agenda de Fonoar ({fecha}).",
                })
                resultado["avisos"] += avisos
                indice.setdefault(clave_nombre(t["nombre"]), []).append(paciente)
        ya, mover = False, []
        if paciente and paciente.get("id"):
            horas_mail = {x["hora"] for x in agenda.get("turnos") or []
                          if clave_nombre(x["nombre"]) == clave_nombre(t["nombre"])}
            ya = any(_hora_ar(x) == t["hora"] for x in turnos_del_dia(paciente))
            mover = [] if ya else para_mover(paciente, horas_mail)
        if ya:
            item["accion_turno"] = "existente"
            resultado["turnos_existentes"] += 1
            for x in turnos_del_dia(paciente):
                if x.get("estado") == "tentativo" and _hora_ar(x) == t["hora"] and not simular:
                    sb.table("turnos").update({"estado": "programado"}).eq("id", x["id"]).execute()  # Fonoar lo confirmó
        elif len(mover) == 1:
            # Ya tenía turno ese día a otra hora: se lo cambiaron, no es uno más.
            item.update(accion_turno="movido", antes=_hora_ar(mover[0]))
            resultado["turnos_movidos"] += 1
            if mover[0].get("google_event_id"):
                resultado["avisos"].append(f"{t['nombre']}: el evento de Google Calendar quedó a las {item['antes']}.")
            if not simular:
                sb.table("turnos").update({
                    "fecha_hora": fecha_hora,
                    **({"estado": "programado"} if mover[0].get("estado") == "tentativo" else {}),
                    "notas": f"{nota_movida(mover[0].get('notas'))} · Fonoar lo pasó de {item['antes']} a {t['hora']}",
                }).eq("id", mover[0]["id"]).execute()
        else:
            item["accion_turno"] = "nuevo"
            resultado["turnos_nuevos"] += 1
            if not simular:
                notas = "Importado de la agenda de Fonoar"
                if not t.get("tipo_claro", True):
                    notas += f" · {MARCA_SIN_CODIGO}"
                if t.get("seccion"):
                    notas += f" · Sección: {t['seccion']}"
                if t.get("obra_social"):
                    notas += f" · O. social: {t['obra_social']}"
                notas += f" · Original: {t.get('codigo_original', '')}"
                sb.table("turnos").insert({
                    "paciente_id": paciente["id"], "fecha_hora": fecha_hora,
                    "duracion_min": duracion, "tipo": t["tipo"], "estado": "programado",
                    "modalidad": "PRESENCIAL", "motivo": t["motivo"], "notas": notas,
                }).execute()
        resultado["detalle"].append(item)
    resultado["avisos"] = list(dict.fromkeys(resultado["avisos"]))
    if not simular:
        try:
            _guardar_bloqueos(fecha, resultado["bloqueados"])
            _guardar_sin_identificar(fecha, resultado["sin_identificar"])
        except Exception:
            traceback.print_exc()
            resultado["avisos"].append("No se pudieron guardar los horarios bloqueados o sin identificar.")
        # El asistente avisa por Telegram (no interrumpe si falla).
        try:
            from asistente import aviso_agenda_importada, config_guardar
            config_guardar("ultima_agenda_fonoar", fecha)
            aviso_agenda_importada(resultado)
        except Exception:
            traceback.print_exc()
    return resultado


# ─── Clave del script de Gmail ─────────────────────────────────────────

def clave_script() -> str:
    from sesion_web import _secreto
    return hmac.new(_secreto(), b"agenda-fonoar-script", hashlib.sha256).hexdigest()[:40]


# ─── Rutas ─────────────────────────────────────────────────────────────

@router.get("/api/centros")
async def listar_centros():
    return {"centros": CENTROS}


@router.post("/api/agenda/importar-fonoar")
async def importar_fonoar(request: Request):
    """Body: {contenido (texto pegado o HTML), asunto?, fecha? (AAAA-MM-DD),
    centro?, simular?}. Con simular=true no escribe nada (vista previa)."""
    body = await request.json()
    agenda = parsear_agenda(body.get("contenido") or "", body.get("asunto") or "")
    if body.get("fecha"):
        agenda["fecha"] = str(body["fecha"])[:10]
        agenda["avisos"] = [a for a in agenda["avisos"] if "fecha" not in a.lower()]
    try:
        return JSONResponse(content={"ok": True, **importar_agenda(
            agenda, centro=body.get("centro") or CENTRO_FONOAR,
            simular=bool(body.get("simular")))})
    except HTTPException:
        raise
    except Exception as e:
        traceback.print_exc()
        return JSONResponse(content={"ok": False, "error": f"No se pudo importar: {str(e)[:200]}"})


@router.get("/api/agenda/clave-script")
async def ver_clave_script():
    return {"clave": clave_script()}


@router.get("/api/agenda/script-gmail")
async def script_gmail():
    """Script de Google listo para pegar, con la clave ya incluida."""
    import os
    from fastapi.responses import PlainTextResponse
    ruta = os.path.join(os.path.dirname(__file__), "recursos", "apps_script_agenda_fonoar.gs")
    with open(ruta, encoding="utf-8") as f:
        return PlainTextResponse(f.read().replace("__CLAVE_AGENDA__", clave_script()))


@router.post("/api/agenda/importar-fonoar/script")
async def importar_fonoar_script(request: Request):
    """Lo llama el script de Google en el Gmail del consultorio, con la
    clave en el header X-Clave-Agenda. Body: {html, asunto}."""
    clave = request.headers.get("x-clave-agenda", "")
    if not clave or not hmac.compare_digest(clave, clave_script()):
        raise HTTPException(status_code=401, detail="Clave de agenda inválida")
    body = await request.json()
    agenda = parsear_agenda(body.get("html") or body.get("contenido") or "", body.get("asunto") or "")
    try:
        return JSONResponse(content={"ok": True, **importar_agenda(agenda)})
    except HTTPException:
        raise
    except Exception as e:
        traceback.print_exc()
        return JSONResponse(content={"ok": False, "error": str(e)[:200]})
