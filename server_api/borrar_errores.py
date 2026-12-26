"""Borrar lo que se cargó por error («eso no es un paciente», «ese turno está mal»).

Regla de Matías: la ficha, los registros, las transcripciones y las notas no se borran
nunca. Por eso solo se borra de verdad algo VACÍO: si tiene cualquier contenido clínico, o
si no se pudo revisar alguna parte, no se borra y queda la opción de archivar (que conserva
todo). Siempre lo confirma él.

El nombre borrado se recuerda (asistente_config, "no_son_pacientes") para que la agenda de
Fonoar no lo vuelva a crear; cargar a mano a alguien con ese nombre lo saca de la lista.
"""
import traceback

from fastapi import APIRouter, HTTPException

from fechas import ahora_ar

router = APIRouter()

CLAVE = "no_son_pacientes"
# tabla → (columna del paciente, cómo se le dice)
CONTENIDO = {
    "anamnesis": ("paciente_id", "anamnesis"),
    "evaluaciones_clinicas": ("paciente_id", "evaluaciones"),
    "analisis_acusticos": ("paciente_id", "análisis acústicos"),
    "companion_sessions": ("patient_id", "grabaciones"),
    "archivos_paciente": ("paciente_id", "archivos"),
    "informes_orl": ("paciente_id", "informes del otorrino"),
    "autoevaluaciones": ("paciente_id", "autoevaluaciones"),
    "recomendaciones_terapeuticas": ("paciente_id", "planes terapéuticos"),
    "cuadernillos_paciente": ("paciente_id", "cuadernillos"),
    "sala_sesiones": ("paciente_id", "sesiones de sala virtual"),
    "sesiones_teleconsulta": ("paciente_id", "teleconsultas"),
    "practicas": ("paciente_id", "prácticas en casa"),
    "practica_sesiones": ("paciente_id", "prácticas hechas"),
    "orientaciones_clinicas": ("paciente_id", "orientaciones clínicas"),
}
CANTO = {"repertorio": "repertorio", "rutina": "rutina", "bitacora": "bitácora de canto", "notas": "notas de canto",
         "objetivos": "objetivos de canto"}


def _sb():
    from api_clinica import supabase
    return supabase


def _config(clave: str, sb):
    """Como asistente.config_leer, pero si la lectura falla da error: acá «no pude leer» no
    puede confundirse con «está vacío»."""
    filas = sb.table("asistente_config").select("valor").eq("clave", clave).execute().data or []
    return filas[0]["valor"] if filas else None


def _no_existe(error) -> bool:
    """La tabla no está creada en esta base (migración opcional): no puede tener nada."""
    t = str(error)
    return "PGRST205" in t or "Could not find the table" in t or ("42P01" in t)


def notas_propias(notas: str) -> bool:
    """¿Hay alguna nota escrita o dictada por él (no por la importación)?"""
    from notas_sesion import separar
    for n in separar(notas):
        if n["origen"] != "agenda":
            return True
        t = n["texto"].lower()
        if t and ("\n" in t or not t.startswith(("importado de la agenda de fonoar", "importado de la planilla"))):
            return True
    return False


# ─── Pacientes ─────────────────────────────────────────────────────────

def revisar(pid: str, sb=None) -> dict:
    """Qué tiene cargado. `se_puede_borrar` solo si se revisó todo y está vacío."""
    sb = sb or _sb()
    filas = sb.table("pacientes").select("*").eq("id", pid).execute().data or []
    if not filas:
        raise HTTPException(status_code=404, detail="Paciente inexistente")
    p = filas[0]
    tiene, sin_revisar = [], []
    for tabla, (columna, nombre) in CONTENIDO.items():
        try:
            if sb.table(tabla).select("id").eq(columna, pid).limit(1).execute().data:
                tiene.append(nombre)
        except Exception as e:
            if not _no_existe(e):
                print(f"[borrar_errores] {tabla}: {str(e)[:150]}")
                sin_revisar.append(nombre)
    turnos = sb.table("turnos").select("id, fecha_hora, estado, notas").eq("paciente_id", pid).limit(1000).execute().data or []
    if any(t.get("estado") == "completado" for t in turnos):
        tiene.append("sesiones marcadas como realizadas")
    if any(notas_propias(t.get("notas")) for t in turnos):
        tiene.append("notas de sesión")
    inicial = str(p.get("notas_iniciales") or "").strip()
    if inicial and not inicial.startswith(("Alta automática", "Alumno/a de canto (planilla")):
        tiene.append("notas iniciales")
    for clave, nombre in ((f"informes_redactados:{pid}", "informes redactados"), ("protocolos", "protocolo clínico")):
        try:
            valor = _config(clave, sb)
            if valor.get(pid) if clave == "protocolos" and isinstance(valor, dict) else valor:
                tiene.append(nombre)
        except Exception as e:
            print(f"[borrar_errores] {nombre}: {str(e)[:150]}")
            sin_revisar.append(nombre)
    dc = p.get("datos_canto") or {}
    tiene += [n for c, n in CANTO.items() if dc.get(c)]
    dni = str(p.get("dni") or "")
    datos = [n for n, v in (("DNI", "" if dni.startswith("SD-") else dni), ("teléfono", p.get("telefono")),
                            ("email", p.get("email")), ("fecha de nacimiento", p.get("fecha_nacimiento"))) if v]
    return {"paciente_id": pid, "nombre": p.get("nombre_completo") or p.get("nombre") or "", "turnos": len(turnos),
            "tiene": tiene, "sin_revisar": sin_revisar, "datos": datos,
            "se_puede_borrar": not tiene and not sin_revisar, "archivado": p.get("activo") is False}


def motivo_no(r: dict) -> str:
    if r["tiene"]:
        return f"No se puede borrar: tiene {', '.join(r['tiene'])}. Se puede archivar, que conserva todo."
    return f"No se puede borrar: no pude revisar {', '.join(r['sin_revisar'])}. Probá de nuevo en un rato."


def borrar_paciente(pid: str, sb=None) -> dict:
    sb = sb or _sb()
    r = revisar(pid, sb)  # se revisa otra vez: pudo cambiar desde que se propuso
    if not r["se_puede_borrar"]:
        raise ValueError(motivo_no(r))
    recordar(r["nombre"])
    sb.table("turnos").delete().eq("paciente_id", pid).execute()
    sb.table("pacientes").delete().eq("id", pid).execute()
    return r


# ─── Nombres que no son pacientes ──────────────────────────────────────

def _lista() -> list:
    return _config(CLAVE, _sb()) or []


def recordar(nombre: str) -> None:
    from agenda_fonoar import clave_nombre
    from asistente import config_guardar
    lista = _lista()  # si no se puede leer, da error y no se borra nada
    if clave_nombre(nombre) and not es_olvidado(nombre, lista):
        config_guardar(CLAVE, (lista + [{"nombre": nombre, "fecha": ahora_ar().date().isoformat()}])[-300:])


def es_olvidado(nombre: str, lista=None) -> bool:
    from agenda_fonoar import clave_nombre
    try:
        k = clave_nombre(nombre)
        return bool(k) and any(clave_nombre(x.get("nombre") or "") == k for x in (_lista() if lista is None else lista))
    except Exception:
        traceback.print_exc()
        return False


def volver_a_aceptar(nombre: str) -> None:
    from agenda_fonoar import clave_nombre
    from asistente import config_guardar
    try:
        lista = _lista()
        queda = [x for x in lista if clave_nombre(x.get("nombre") or "") != clave_nombre(nombre)]
        if len(queda) != len(lista):
            config_guardar(CLAVE, queda)
    except Exception:
        traceback.print_exc()


# ─── Turnos ────────────────────────────────────────────────────────────

def borrar_turno(turno_id: str, sb=None) -> None:
    sb = sb or _sb()
    filas = sb.table("turnos").select("id, estado, notas").eq("id", turno_id).execute().data or []
    if filas:
        motivo = turno_protegido(filas[0], sb)
        if motivo:
            raise ValueError(motivo)
    sb.table("turnos").delete().eq("id", turno_id).execute()


def turno_protegido(t: dict, sb) -> str:
    if notas_propias(t.get("notas")):
        return "Ese turno tiene notas de la sesión, que no se borran. Si no se hizo, marcalo como cancelado."
    if t.get("estado") == "completado":
        return "Ese turno está marcado como realizado. Si es un error, cancelalo: así queda registrado."
    try:
        if sb.table("sesiones_teleconsulta").select("id").eq("turno_id", t["id"]).limit(1).execute().data:
            return "Ese turno tiene una teleconsulta guardada, que no se borra. Podés cancelarlo."
    except Exception as e:
        if not _no_existe(e):
            return "No pude revisar si ese turno tiene algo guardado. Probá de nuevo en un rato."
    return ""


# ─── Rutas ─────────────────────────────────────────────────────────────

@router.get("/api/pacientes/{pid}/revision-borrado")
def ver_revision(pid: str):
    return revisar(pid)


@router.delete("/api/pacientes/{pid}/definitivo")
def borrar_definitivo(pid: str):
    try:
        return {"ok": True, "nombre": borrar_paciente(pid)["nombre"]}
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
