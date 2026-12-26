"""
VocalisLab Pro — API de Gestión Clínica
Endpoints para pacientes, evaluaciones, anamnesis, cuadernillos y turnos.
"""
import os
import sys
import json
import re
import traceback
from datetime import datetime, timedelta
from typing import Optional, List
from fastapi import APIRouter, UploadFile, File, Form, HTTPException, Query, Request
from fastapi.responses import JSONResponse, FileResponse

sys.path.insert(0, os.path.dirname(__file__))

supabase = None
_supabase_error = None
try:
    from supabase import create_client
    SUPABASE_URL = os.environ.get("SUPABASE_URL", "")
    SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_KEY", os.environ.get("SUPABASE_ANON_KEY", ""))
    if SUPABASE_URL and SUPABASE_KEY:
        supabase = create_client(SUPABASE_URL, SUPABASE_KEY)
    else:
        _supabase_error = "SUPABASE_URL o SUPABASE_KEY no configurados"
except Exception as e:
    _supabase_error = str(e)

router = APIRouter()

EXERCISE_BANK_PATH = os.path.join(os.path.dirname(__file__), "exercise_bank.json")
FICHAS_PATH = os.path.join(os.path.dirname(__file__), "fichas_clinicas.json")


def _get_supabase():
    """Devuelve el cliente Supabase compartido (o None si no está configurado)."""
    return supabase

def _load_exercise_bank():
    try:
        with open(EXERCISE_BANK_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"sections": [], "presets": []}


def _load_fichas_clinicas():
    try:
        with open(FICHAS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data.get("fichas", []) if isinstance(data, dict) else []
    except Exception:
        return []


def _db_insert(table: str, data: dict):
    if not supabase:
        return {"id": "local_" + str(hash(json.dumps(data, default=str)))[:12], **data}
    try:
        result = supabase.table(table).insert(data).execute()
        return result.data[0] if result.data else data
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Error insertando en {table}: {str(e)}")


def _db_upsert(table: str, data: dict, on_conflict: str = "id"):
    if not supabase:
        return data
    try:
        result = supabase.table(table).upsert(data, on_conflict=on_conflict).execute()
        return result.data[0] if result.data else data
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Error upsert en {table}: {str(e)}")


def _db_select(table: str, filters: dict = None, order: str = None, limit: int = 100):
    if not supabase:
        return []
    try:
        q = supabase.table(table).select("*")
        if filters:
            for k, v in filters.items():
                if v is not None:
                    q = q.eq(k, v)
        if order:
            q = q.order(order, desc=True)
        q = q.limit(limit)
        result = q.execute()
        return result.data or []
    except Exception as e:
        traceback.print_exc()
        print(f"[api_clinica] Error consultando {table}: {e}")
        return []


def _db_update(table: str, record_id: str, data: dict):
    if not supabase:
        return {**data, "id": record_id}
    try:
        result = supabase.table(table).update(data).eq("id", record_id).execute()
        return result.data[0] if result.data else {**data, "id": record_id}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Error actualizando {table}: {str(e)}")


def _db_delete(table: str, record_id: str):
    if not supabase:
        return True
    try:
        supabase.table(table).delete().eq("id", record_id).execute()
        return True
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Error eliminando de {table}: {str(e)}")


# ─── PACIENTES ──────────────────────────────────────────────

def _es_dni_duplicado(texto) -> bool:
    t = str(texto or "").lower()
    return "dni" in t and ("duplicate" in t or "23505" in t or "already exists" in t)


def _mensaje_paciente(texto) -> str:
    """Error de la base traducido a algo que se pueda corregir."""
    if _es_dni_duplicado(texto):
        return "Ya hay otro paciente con ese DNI. Revisá si es la misma persona."
    t = str(texto or "")
    if "date" in t.lower() and "invalid" in t.lower():
        return "La fecha de nacimiento no es válida."
    return f"No se pudo guardar el paciente: {t[:200]}"


@router.post("/api/pacientes")
async def crear_paciente(
    nombre_completo: str = Form(...),
    # DNI opcional: la agenda de Fonoar no lo trae (requiere la migración
    # supabase/migracion_2026_11_centros.sql que quita el NOT NULL).
    dni: str = Form(""),
    fecha_nacimiento: str = Form(""),
    sexo: str = Form(""),
    telefono: str = Form(""),
    email: str = Form(""),
    ocupacion: str = Form(""),
    demanda_vocal_horas: int = Form(0),
    derivador: str = Form(""),
    notas_iniciales: str = Form(""),
    centro: str = Form(""),
    obra_social: str = Form(""),
):
    data = {
        "nombre_completo": nombre_completo,
        # Columna legacy del schema v1 (NOT NULL): se mantiene sincronizada
        "nombre": nombre_completo,
        "dni": dni.strip() or None,
        "sexo": sexo,
        "telefono": telefono,
        "email": email,
        "ocupacion": ocupacion,
        "demanda_vocal_horas": demanda_vocal_horas,
        "derivador": derivador,
        "notas_iniciales": notas_iniciales,
    }
    if fecha_nacimiento:
        data["fecha_nacimiento"] = fecha_nacimiento
    if centro:
        data["centro"] = centro
    if obra_social:
        data["obra_social"] = obra_social
    if not supabase:
        return JSONResponse(content=_db_insert("pacientes", data))
    # Tolera una base sin la migración de centros (ver agenda_fonoar).
    from agenda_fonoar import _insertar_paciente
    try:
        result, avisos = _insertar_paciente(supabase, data)
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=409 if _es_dni_duplicado(str(e)) else 500,
                            detail=_mensaje_paciente(str(e)))
    from borrar_errores import volver_a_aceptar
    volver_a_aceptar(nombre_completo)  # si antes se había borrado ese nombre por error
    if avisos:
        result = {**result, "avisos": avisos}
    return JSONResponse(content=result)


@router.get("/api/pacientes")
async def listar_pacientes(
    buscar: str = Query("", description="Buscar por nombre o DNI"),
    activo: bool = Query(True),
    limit: int = Query(100),
):
    if not supabase:
        return JSONResponse(content=[])
    try:
        q = supabase.table("pacientes").select("*").eq("activo", activo).order("nombre_completo")
        if buscar:
            q = q.or_(f"nombre_completo.ilike.%{buscar}%,dni.ilike.%{buscar}%")
        q = q.limit(limit)
        result = q.execute()
        return JSONResponse(content=result.data or [])
    except Exception as e:
        traceback.print_exc()
        print(f"[api_clinica] Error en listar_pacientes: {e}")
        return JSONResponse(content=[])


@router.get("/api/pacientes/{paciente_id}")
async def obtener_paciente(paciente_id: str):
    if not supabase:
        raise HTTPException(status_code=404, detail="Paciente no encontrado (Supabase no configurado)")
    try:
        result = supabase.table("pacientes").select("*").eq("id", paciente_id).execute()
        if result.data:
            return JSONResponse(content=result.data[0])
    except Exception as e:
        traceback.print_exc()
    raise HTTPException(status_code=404, detail="Paciente no encontrado")


@router.put("/api/pacientes/{paciente_id}")
async def actualizar_paciente(
    paciente_id: str,
    nombre_completo: str = Form(None),
    dni: str = Form(None),
    fecha_nacimiento: str = Form(None),
    sexo: str = Form(None),
    telefono: str = Form(None),
    email: str = Form(None),
    ocupacion: str = Form(None),
    derivador: str = Form(None),
    notas_iniciales: str = Form(None),
    demanda_vocal_horas: str = Form(None),
    centro: str = Form(None),
    obra_social: str = Form(None),
):
    data = {}
    if nombre_completo is not None:
        data["nombre_completo"] = nombre_completo
        data["nombre"] = nombre_completo  # columna legacy v1, mantener sincronizada
    if dni is not None: data["dni"] = dni.strip() or None
    # Fecha vacía → NULL (antes se mandaba "" y la base rechazaba toda la
    # edición: pacientes de la agenda de Fonoar, que no traen fecha, no se
    # podían editar).
    if fecha_nacimiento is not None: data["fecha_nacimiento"] = fecha_nacimiento.strip() or None
    if sexo is not None: data["sexo"] = sexo
    if telefono is not None: data["telefono"] = telefono
    if email is not None: data["email"] = email.strip()
    if ocupacion is not None: data["ocupacion"] = ocupacion
    if derivador is not None: data["derivador"] = derivador
    if notas_iniciales is not None: data["notas_iniciales"] = notas_iniciales
    if demanda_vocal_horas is not None and str(demanda_vocal_horas).strip() != "":
        try:
            data["demanda_vocal_horas"] = int(float(demanda_vocal_horas))
        except Exception:
            pass
    nuevos = {}
    if centro is not None: nuevos["centro"] = centro or None
    if obra_social is not None: nuevos["obra_social"] = obra_social or None
    try:
        result = _db_update("pacientes", paciente_id, data) if data else {"id": paciente_id}
    except HTTPException as e:
        raise HTTPException(status_code=409 if _es_dni_duplicado(e.detail) else 500,
                            detail=_mensaje_paciente(e.detail))
    if nuevos and supabase:
        from agenda_fonoar import _actualizar_paciente
        avisos = _actualizar_paciente(supabase, paciente_id, nuevos)
        result = {**result, **({} if avisos else nuevos), **({"avisos": avisos} if avisos else {})}
    return JSONResponse(content=result)


@router.delete("/api/pacientes/{paciente_id}")
async def eliminar_paciente(paciente_id: str):
    _db_update("pacientes", paciente_id, {"activo": False})
    return JSONResponse(content={"ok": True})


# ─── EVALUACIONES CLÍNICAS ──────────────────────────────────

def _to_int(v):
    try:
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        return int(float(v))
    except Exception:
        return None


def _to_float(v):
    try:
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        return float(v)
    except Exception:
        return None


@router.post("/api/evaluaciones")
async def crear_evaluacion(
    paciente_id: str = Form(...),
    grbas: str = Form("{}"),
    rasati: str = Form("{}"),
    vhi10_score: str = Form(None),
    vhi10_detalle: str = Form("{}"),
    riesgo_vocal_score: str = Form(None),
    riesgo_vocal_detalle: str = Form("{}"),
    tme_o: str = Form(None),
    tme_s: str = Form(None),
    f0_conversacional_hz: str = Form(None),
    extension_vocal_min: str = Form(""),
    extension_vocal_max: str = Form(""),
    autopercepcion_vocal: str = Form(None),
    autopercepcion_momentos: str = Form("{}"),
    observaciones: str = Form(""),
):
    try:
        g = json.loads(grbas) if grbas.startswith("{") else {}
        r = json.loads(rasati) if rasati.startswith("{") else {}
    except Exception:
        g, r = {}, {}
    try:
        vhi_det = json.loads(vhi10_detalle) if vhi10_detalle.startswith("{") else {}
    except Exception:
        vhi_det = {}
    try:
        rv_det = json.loads(riesgo_vocal_detalle) if riesgo_vocal_detalle.startswith("{") else {}
    except Exception:
        rv_det = {}
    try:
        ap_mom = json.loads(autopercepcion_momentos) if autopercepcion_momentos.startswith("{") else {}
    except Exception:
        ap_mom = {}

    tme_o_f = _to_float(tme_o)
    tme_s_f = _to_float(tme_s)
    indice_so = None
    if tme_o_f and tme_s_f and tme_o_f > 0:
        indice_so = round(tme_s_f / tme_o_f, 2)

    data = {
        "paciente_id": paciente_id,
        "grbas": g,
        "rasati": r,
        "vhi10_score": _to_int(vhi10_score),
        "vhi10_detalle": vhi_det,
        "riesgo_vocal_score": _to_int(riesgo_vocal_score),
        "riesgo_vocal_detalle": rv_det,
        "tme_o": tme_o_f,
        "tme_s": tme_s_f,
        "indice_so": indice_so,
        "f0_conversacional_hz": _to_float(f0_conversacional_hz),
        "extension_vocal_min": extension_vocal_min,
        "extension_vocal_max": extension_vocal_max,
        "autopercepcion_vocal": _to_int(autopercepcion_vocal),
        "autopercepcion_momentos": ap_mom,
        "observaciones": observaciones,
    }
    result = _db_insert("evaluaciones_clinicas", data)
    return JSONResponse(content=result)


# ─── ANAMNESIS (una ficha vigente por paciente: actualiza la última o crea) ──

def _parse_json_field(v, default):
    try:
        if isinstance(v, (dict, list)):
            return v
        if isinstance(v, str) and v.strip().startswith(("{", "[")):
            return json.loads(v)
    except Exception:
        pass
    return default


@router.post("/api/anamnesis")
async def guardar_anamnesis(
    paciente_id: str = Form(...),
    motivo_consulta: str = Form(""),
    diagnostico_orl: str = Form(""),
    metodo_exploracion: str = Form(""),
    sintomas: str = Form("{}"),
    factores_riesgo: str = Form("{}"),
    resumen_clinico: str = Form(""),
    transcripcion_audio: str = Form(""),
    demanda_vocal_horas: str = Form(""),
    autopercepcion_voz: str = Form(None),
    antecedentes_salud: str = Form(""),
):
    data = {
        "paciente_id": paciente_id,
        "motivo_consulta": motivo_consulta,
        "diagnostico_orl": diagnostico_orl,
        "metodo_exploracion": metodo_exploracion,
        "sintomas": _parse_json_field(sintomas, {}),
        "factores_riesgo": _parse_json_field(factores_riesgo, {}),
        "resumen_clinico": resumen_clinico,
        "transcripcion_audio": transcripcion_audio,
        "antecedentes_salud": antecedentes_salud,
    }
    try:
        ap = int(float(autopercepcion_voz)) if autopercepcion_voz not in (None, "") else None
    except Exception:
        ap = None
    if ap is not None:
        data["autopercepcion_voz"] = ap
    if not supabase:
        return JSONResponse(content={"id": "local", **data})
    # Upsert manual: actualizar la ficha más reciente del paciente, o insertar
    try:
        existing = supabase.table("anamnesis").select("id").eq("paciente_id", paciente_id)\
            .order("fecha", desc=True).limit(1).execute()
        if existing.data:
            rid = existing.data[0]["id"]
            # Reintento tolerante: si alguna columna no existe en la DB, quitarla y reintentar
            for _ in range(4):
                try:
                    upd = supabase.table("anamnesis").update(data).eq("id", rid).execute()
                    return JSONResponse(content=(upd.data[0] if upd.data else {"id": rid, **data}))
                except Exception as e:
                    col = _missing_column(str(e))
                    if col and col in data:
                        data.pop(col, None)
                        continue
                    raise
        for _ in range(4):
            try:
                return JSONResponse(content=_db_insert("anamnesis", data))
            except Exception as e:
                col = _missing_column(str(e))
                if col and col in data:
                    data.pop(col, None)
                    continue
                raise
    except HTTPException:
        raise
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Error guardando anamnesis: {str(e)[:300]}")


def _missing_column(err_msg: str):
    """Extrae la columna faltante de un error PGRST204, o None."""
    import re
    m = re.search(r"Could not find the '([^']+)' column", err_msg)
    return m.group(1) if m else None


@router.get("/api/anamnesis")
async def obtener_anamnesis(paciente_id: str = Query(...)):
    if not supabase:
        return JSONResponse(content={})
    try:
        result = supabase.table("anamnesis").select("*").eq("paciente_id", paciente_id)\
            .order("fecha", desc=True).limit(1).execute()
        if result.data:
            return JSONResponse(content=result.data[0])
    except Exception as e:
        traceback.print_exc()
        print(f"[api_clinica] Error en obtener_anamnesis: {e}")
    return JSONResponse(content={})


@router.get("/api/evaluaciones")
async def listar_evaluaciones(
    paciente_id: str = Query(None),
    limit: int = Query(50),
):
    filters = {}
    if paciente_id:
        filters["paciente_id"] = paciente_id
    data = _db_select("evaluaciones_clinicas", filters=filters, order="fecha", limit=limit)
    return JSONResponse(content=data)


@router.get("/api/evaluaciones/{evaluacion_id}")
async def obtener_evaluacion(evaluacion_id: str):
    if supabase:
        result = supabase.table("evaluaciones_clinicas").select("*").eq("id", evaluacion_id).execute()
        if result.data:
            return JSONResponse(content=result.data[0])
    raise HTTPException(status_code=404, detail="Evaluación no encontrada")


# ─── ANÁLISIS ACÚSTICOS ─────────────────────────────────────

@router.post("/api/analisis_acusticos")
async def guardar_analisis(
    paciente_id: str = Form(...),
    evaluacion_id: str = Form(""),
    metrics_json: str = Form("{}"),
    cross_check_json: str = Form("{}"),
    charts_json: str = Form("{}"),
    modo: str = Form("clinico"),
    fecha: str = Form(""),
):
    # Fecha del estudio (YYYY-MM-DD) cuando se carga un informe externo: así
    # queda con el día en que se hizo y no con el día en que se cargó.
    fecha_estudio = None
    if fecha.strip():
        try:
            from datetime import date as _date
            fecha_estudio = _date.fromisoformat(fecha.strip()[:10]).isoformat() + "T12:00:00-03:00"
        except ValueError:
            raise HTTPException(status_code=400, detail="Fecha del estudio inválida (usá AAAA-MM-DD)")
    try:
        metrics = json.loads(metrics_json) if metrics_json.startswith("{") else {}
        cross_check = json.loads(cross_check_json) if cross_check_json.startswith("{") else {}
        charts = json.loads(charts_json) if charts_json.startswith("{") else {}
    except Exception:
        metrics, cross_check, charts = {}, {}, {}

    data = {
        "paciente_id": paciente_id,
        "evaluacion_id": evaluacion_id if evaluacion_id else None,
        "f0_mean": metrics.get("f0_mean"),
        "f0_min": metrics.get("f0_min"),
        "f0_max": metrics.get("f0_max"),
        "f0_sd": metrics.get("f0_sd"),
        "f0_range": metrics.get("f0_range"),
        "jitter_local_pct": metrics.get("jitter_local_pct"),
        "jitter_rap_pct": metrics.get("jitter_rap_pct"),
        "jitter_ppq5_pct": metrics.get("jitter_ppq5_pct"),
        "shimmer_local_pct": metrics.get("shimmer_local_pct"),
        "shimmer_apq3_pct": metrics.get("shimmer_apq3_pct"),
        "shimmer_apq5_pct": metrics.get("shimmer_apq5_pct"),
        "hnr_db": metrics.get("hnr_db"),
        "cpps_db": metrics.get("cpps_db"),
        "nhr": metrics.get("nhr"),
        "nne_db": metrics.get("nne_db"),
        "avqi": metrics.get("avqi"),
        "f1_hz": metrics.get("f1_hz"),
        "f2_hz": metrics.get("f2_hz"),
        "f3_hz": metrics.get("f3_hz"),
        "f4_hz": metrics.get("f4_hz"),
        "intensity_mean_db": metrics.get("intensity_mean_db"),
        "spectral_tilt_slope": metrics.get("spectral_tilt_slope"),
        "cross_check": cross_check,
        "graficos_json": charts,
        "modo": modo,
    }
    if fecha_estudio:
        data["fecha"] = fecha_estudio
    result = _db_insert("analisis_acusticos", data)
    return JSONResponse(content=result)


@router.get("/api/analisis_acusticos")
async def listar_analisis(
    paciente_id: str = Query(None),
    limit: int = Query(50),
):
    filters = {}
    if paciente_id:
        filters["paciente_id"] = paciente_id
    data = _db_select("analisis_acusticos", filters=filters, order="fecha", limit=limit)
    return JSONResponse(content=data)


# ─── CUADERNILLOS TERAPÉUTICOS ──────────────────────────────

@router.get("/api/ejercicios")
async def obtener_banco_ejercicios():
    bank = banco_ejercicios_completo()
    # Fichas clínicas del manual (Farías/Cobeta/Pinho/Guzmán/Boone/Smith/Mura):
    # fundamento, dosificación, precauciones, efecto y fuente por ejercicio.
    bank["fichas_clinicas"] = _load_fichas_clinicas()
    return JSONResponse(content=bank)


def banco_ejercicios_completo() -> dict:
    """Banco del cuadernillo + ejercicios aprobados por el profesional. Lo usan
    el cuadernillo, el motor terapéutico y la práctica guiada (mismo banco)."""
    import copy
    bank = copy.deepcopy(_load_exercise_bank())
    # Fusionar ejercicios IA aprobados con el catálogo base
    try:
        if supabase:
            res = supabase.table("ejercicios_ia").select("*").eq("estado", "aprobado").execute()
            for row in (res.data or []):
                ex = {
                    "id": row.get("exercise_key"),
                    "name": row.get("name"),
                    "description": row.get("description", ""),
                    "steps": row.get("steps") or [],
                    "duration_min": row.get("duration_min", 5),
                    "difficulty": row.get("difficulty", "basico"),
                    "indications": row.get("indications") or [],
                    "contraindications": row.get("contraindications") or [],
                    "origen_ia": True,
                }
                placed = False
                for sec in bank.get("sections", []):
                    if sec.get("id") == row.get("seccion_id"):
                        if all(e.get("id") != ex["id"] for e in sec.get("exercises", [])):
                            sec.setdefault("exercises", []).append(ex)
                        placed = True
                        break
                if not placed:
                    secs = bank.setdefault("sections", [])
                    ia_sec = next((s for s in secs if s.get("id") == "aporte_ia"), None)
                    if not ia_sec:
                        ia_sec = {"id": "aporte_ia", "name": "Aporte del profesional (validados)",
                                  "description": "Ejercicios nuevos aprobados por el profesional",
                                  "exercises": []}
                        secs.append(ia_sec)
                    if all(e.get("id") != ex["id"] for e in ia_sec["exercises"]):
                        ia_sec["exercises"].append(ex)
    except Exception as e:
        print(f"[api_clinica] Merge ejercicios IA omitido: {e}")
    return bank


# ─── BANCO DE IMÁGENES (Supabase Storage bucket "ejercicios" + tabla ejercicio_imagenes) ───
# El profesional sube sus ilustraciones y asigna una a cada ejercicio desde el
# menú. El PDF usa la imagen asignada (ver _build_exercise_card); sin
# asignación se usa el dibujo vectorial interno.

_IMAGEN_EXTS = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
                "webp": "image/webp"}
_IMAGEN_MAX_BYTES = 8 * 1024 * 1024


def _imagen_public_url(sb, path: str) -> str:
    try:
        return sb.storage.from_("ejercicios").get_public_url(path) or ""
    except Exception:
        return ""


def _galeria_db(ex_id: str) -> list:
    """Filas de la galería de un ejercicio ordenadas ([{...orden, epigrafe}])."""
    res = supabase.table("ejercicio_imagenes").select(
        "exercise_id, image_url, storage_path, orden, epigrafe")\
        .eq("exercise_id", ex_id).order("orden").execute()
    return res.data or []


def _referencias_archivo(path: str, excluir_ex: str = "") -> int:
    """Cuántas filas usan un archivo (para no borrarlo si está compartido)."""
    q = supabase.table("ejercicio_imagenes").select("exercise_id").eq("storage_path", path)
    if excluir_ex:
        q = q.neq("exercise_id", excluir_ex)
    return len((q.execute().data or []))


def _borrar_archivo_storage(path: str):
    try:
        supabase.storage.from_("ejercicios").remove([path])
    except Exception as e:
        print(f"[api_clinica] no se pudo borrar {path} de Storage: {e}")


@router.get("/api/ejercicios/imagenes/banco")
async def banco_imagenes():
    """Banco compartido + galería ordenada (con epígrafes) por ejercicio."""
    if not supabase:
        return JSONResponse(content={"ok": False, "archivos": [], "galerias": {},
                                     "asignadas": {}, "error": "Supabase no configurado"})
    try:
        try:
            items = supabase.storage.from_("ejercicios").list(limit=1000) or []
        except TypeError:
            items = supabase.storage.from_("ejercicios").list() or []
        archivos = []
        for it in items:
            name = it.get("name", "") if isinstance(it, dict) else ""
            if not name or name.startswith("."):
                continue
            archivos.append({"path": name,
                             "url": _imagen_public_url(supabase, name)})
        archivos.sort(key=lambda a: a["path"])
    except Exception as e:
        return JSONResponse(content={"ok": False, "archivos": [], "galerias": {},
                                     "asignadas": {},
                                     "error": f"No se pudo listar el banco: {e}"})
    galerias, asignadas = {}, {}
    try:
        try:
            res = supabase.table("ejercicio_imagenes").select(
                "exercise_id, image_url, storage_path, orden, epigrafe")\
                .order("orden").execute()
            cols_ok = True
        except Exception:
            res = supabase.table("ejercicio_imagenes").select(
                "exercise_id, image_url, storage_path").execute()
            cols_ok = False
        for row in (res.data or []):
            eid = str(row.get("exercise_id", "")).strip().lower()
            if not eid or not row.get("image_url"):
                continue
            item = {"image_url": row["image_url"],
                    "storage_path": row.get("storage_path", ""),
                    "orden": int(row.get("orden", 0) or 0) if cols_ok else 0,
                    "epigrafe": str(row.get("epigrafe", "") or "") if cols_ok else ""}
            galerias.setdefault(eid, []).append(item)
        for eid, items in galerias.items():
            asignadas[eid] = items[0]["image_url"]
    except Exception as e:
        print(f"[api_clinica] banco: sin galerías ({e})")
    return JSONResponse(content={"ok": True, "archivos": archivos,
                                 "galerias": galerias, "asignadas": asignadas})


@router.post("/api/ejercicios/imagen")
async def subir_imagen_ejercicio(
    exercise_id: str = Form(...),
    archivo: UploadFile = File(...),
    epigrafe: str = Form(""),
):
    """Sube una ilustración al banco y la AGREGA a la galería del ejercicio."""
    ex_id = (exercise_id or "").strip().lower()
    if not ex_id:
        raise HTTPException(status_code=400, detail="exercise_id requerido")
    if not supabase:
        raise HTTPException(status_code=503, detail="Supabase no configurado")
    try:
        data = await archivo.read()
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Error leyendo archivo: {e}")
    if not data or len(data) < 500:
        raise HTTPException(status_code=400, detail="Archivo vacío o demasiado pequeño")
    if len(data) > _IMAGEN_MAX_BYTES:
        raise HTTPException(status_code=400, detail="Archivo mayor a 8 MB")
    orig = (archivo.filename or "").strip()
    ext = orig.rsplit(".", 1)[-1].lower() if "." in orig else ""
    if ext not in _IMAGEN_EXTS:
        raise HTTPException(status_code=400, detail="Formato no soportado (usá PNG, JPG o WebP)")
    if data[:2] == b"\xff\xd8" and ext == "png":
        ext = "jpg"  # contenido real manda sobre la extensión
    try:
        actual = _galeria_db(ex_id)
        siguiente = max([int(r.get("orden", 0) or 0) for r in actual] + [-1]) + 1
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"No se pudo leer la galería: {e}")
    storage_path = f"{ex_id}-{siguiente}.{ext}"
    try:
        supabase.storage.from_("ejercicios").upload(
            storage_path, data,
            {"content-type": _IMAGEN_EXTS[ext], "upsert": "true"})
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Error subiendo a Storage: {e}")
    url = _imagen_public_url(supabase, storage_path)
    try:
        supabase.table("ejercicio_imagenes").upsert({
            "exercise_id": ex_id,
            "image_url": url,
            "storage_path": storage_path,
            "orden": siguiente,
            "epigrafe": (epigrafe or "").strip()[:140],
            "proveedor": "profesional",
        }, on_conflict="exercise_id,orden").execute()
    except Exception:
        # DB sin migrar a galería (v1): fallback a PK simple
        try:
            supabase.table("ejercicio_imagenes").upsert({
                "exercise_id": ex_id,
                "image_url": url,
                "storage_path": storage_path,
                "proveedor": "profesional",
            }, on_conflict="exercise_id").execute()
            siguiente = 0
        except Exception as e2:
            raise HTTPException(status_code=502, detail=f"Subida OK pero no se pudo asignar: {e2}")
    return JSONResponse(content={"ok": True, "exercise_id": ex_id,
                                 "image_url": url, "storage_path": storage_path,
                                 "orden": siguiente})


@router.post("/api/ejercicios/imagen/asignar")
async def asignar_imagen_banco(request: Request):
    """Agrega a la galería una imagen ya existente en el banco compartido."""
    try:
        body = await request.json()
    except Exception:
        body = {}
    ex_id = str(body.get("exercise_id", "")).strip().lower()
    path = str(body.get("storage_path", "")).strip().lstrip("/")
    epigrafe = str(body.get("epigrafe", "") or "").strip()[:140]
    if not ex_id or not path:
        raise HTTPException(status_code=400, detail="exercise_id y storage_path requeridos")
    if not supabase:
        raise HTTPException(status_code=503, detail="Supabase no configurado")
    url = _imagen_public_url(supabase, path)
    if not url:
        raise HTTPException(status_code=502, detail="No se pudo resolver la URL pública")
    try:
        actual = _galeria_db(ex_id)
        siguiente = max([int(r.get("orden", 0) or 0) for r in actual] + [-1]) + 1
        supabase.table("ejercicio_imagenes").upsert({
            "exercise_id": ex_id,
            "image_url": url,
            "storage_path": path,
            "orden": siguiente,
            "epigrafe": epigrafe,
            "proveedor": "profesional",
        }, on_conflict="exercise_id,orden").execute()
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"No se pudo asignar: {e}")
    return JSONResponse(content={"ok": True, "exercise_id": ex_id,
                                 "image_url": url, "orden": siguiente})


@router.put("/api/ejercicios/imagen/orden")
async def reordenar_galeria(request: Request):
    """Reescribe la galería en el orden dado: {exercise_id, items:[{storage_path, epigrafe?, image_url?}]}."""
    try:
        body = await request.json()
    except Exception:
        body = {}
    ex_id = str(body.get("exercise_id", "")).strip().lower()
    items = body.get("items", []) or []
    if not ex_id:
        raise HTTPException(status_code=400, detail="exercise_id requerido")
    if not supabase:
        raise HTTPException(status_code=503, detail="Supabase no configurado")
    if not isinstance(items, list) or len(items) > 20:
        raise HTTPException(status_code=400, detail="items inválidos (máx 20)")
    nuevos = []
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            continue
        path = str(it.get("storage_path", "")).strip().lstrip("/")
        if not path:
            continue
        url = str(it.get("image_url", "")).strip() or _imagen_public_url(supabase, path)
        nuevos.append({"exercise_id": ex_id, "image_url": url, "storage_path": path,
                       "orden": i, "epigrafe": str(it.get("epigrafe", "") or "").strip()[:140],
                       "proveedor": "profesional"})
    try:
        supabase.table("ejercicio_imagenes").delete().eq("exercise_id", ex_id).execute()
        for row in nuevos:
            supabase.table("ejercicio_imagenes").upsert(row, on_conflict="exercise_id,orden").execute()
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"No se pudo reordenar: {e}")
    return JSONResponse(content={"ok": True, "exercise_id": ex_id, "total": len(nuevos)})


@router.put("/api/ejercicios/imagen/epigrafe")
async def editar_epigrafe(request: Request):
    """Edita el epígrafe de una imagen: {exercise_id, orden, epigrafe}."""
    try:
        body = await request.json()
    except Exception:
        body = {}
    ex_id = str(body.get("exercise_id", "")).strip().lower()
    try:
        orden = int(body.get("orden", -1))
    except Exception:
        orden = -1
    epigrafe = str(body.get("epigrafe", "") or "").strip()[:140]
    if not ex_id or orden < 0:
        raise HTTPException(status_code=400, detail="exercise_id y orden requeridos")
    if not supabase:
        raise HTTPException(status_code=503, detail="Supabase no configurado")
    try:
        supabase.table("ejercicio_imagenes").update({"epigrafe": epigrafe})\
            .eq("exercise_id", ex_id).eq("orden", orden).execute()
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"No se pudo guardar el epígrafe: {e}")
    return JSONResponse(content={"ok": True, "exercise_id": ex_id, "orden": orden})


@router.delete("/api/ejercicios/imagen/{exercise_id}/{orden}")
async def quitar_imagen_posicion(exercise_id: str, orden: int):
    """Quita UNA imagen de la galería y borra su archivo si nadie más lo usa."""
    ex_id = (exercise_id or "").strip().lower()
    if not supabase:
        raise HTTPException(status_code=503, detail="Supabase no configurado")
    try:
        actual = _galeria_db(ex_id)
        fila = next((r for r in actual if int(r.get("orden", -1) or -1) == int(orden)), None)
        if not fila:
            raise HTTPException(status_code=404, detail="Imagen no encontrada en la galería")
        path = fila.get("storage_path", "")
        supabase.table("ejercicio_imagenes").delete()\
            .eq("exercise_id", ex_id).eq("orden", int(orden)).execute()
        # Renumerar 0..n para que el orden quede compacto
        resto = [r for r in actual if int(r.get("orden", -1) or -1) != int(orden)]
        for i, r in enumerate(sorted(resto, key=lambda x: int(x.get("orden", 0) or 0))):
            try:
                supabase.table("ejercicio_imagenes").update({"orden": i})\
                    .eq("exercise_id", ex_id).eq("orden", int(r.get("orden", 0) or 0)).execute()
            except Exception:
                pass
        if path and _referencias_archivo(path) == 0:
            _borrar_archivo_storage(path)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"No se pudo quitar: {e}")
    return JSONResponse(content={"ok": True, "exercise_id": ex_id, "orden": int(orden)})


@router.delete("/api/ejercicios/imagen/{exercise_id}")
async def quitar_imagen_ejercicio(exercise_id: str):
    """Vacía la galería del ejercicio y borra sus archivos si nadie más los usa."""
    ex_id = (exercise_id or "").strip().lower()
    if not supabase:
        raise HTTPException(status_code=503, detail="Supabase no configurado")
    try:
        actual = _galeria_db(ex_id)
        paths = [r.get("storage_path", "") for r in actual if r.get("storage_path")]
        supabase.table("ejercicio_imagenes").delete().eq("exercise_id", ex_id).execute()
        for path in set(paths):
            if _referencias_archivo(path) == 0:
                _borrar_archivo_storage(path)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"No se pudo quitar: {e}")
    return JSONResponse(content={"ok": True, "exercise_id": ex_id})


@router.delete("/api/ejercicios/imagenes/banco/{nombre}")
async def borrar_archivo_banco(nombre: str):
    """Borra un archivo del banco compartido y lo desasigna donde esté usado."""
    path = (nombre or "").strip().lstrip("/")
    if not path or "/" in path:
        raise HTTPException(status_code=400, detail="Nombre de archivo inválido")
    if not supabase:
        raise HTTPException(status_code=503, detail="Supabase no configurado")
    try:
        supabase.table("ejercicio_imagenes").delete().eq("storage_path", path).execute()
        _borrar_archivo_storage(path)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"No se pudo borrar: {e}")
    return JSONResponse(content={"ok": True, "storage_path": path})


PROMPT_EXPANDIR_BANCO = """Sos un fonoaudiólogo experto en voz. Tu marco teórico EXCLUSIVO:
- Farías, P. (2012). Ejercicios que restauran la función vocal.
- Farías, P. (2016). Guía clínica para el especialista en laringe y voz.
- Le Huche, F. — fisiología y relajación diferencial.
- Titze, I. — tracto vocal semiocluido (SOVTE).

Generá ejercicios terapéuticos vocales NUEVOS (no repitas los existentes listados abajo),
adecuados a la sección y patología indicadas, con consignas en lenguaje claro para el paciente.

Devolvé EXCLUSIVAMENTE JSON válido con esta forma:
{"ejercicios": [{"id": "snake_case_unico", "name": "...", "description": "...",
"steps": ["paso 1 (4 a 8 pasos)", "..."], "duration_min": 5,
"difficulty": "basico|intermedio|avanzado",
"indications": ["..."], "contraindications": ["..."],
"fundamento_farias": "qué principio de Farías/Le Huche/Titze aplica"}]}"""


@router.post("/api/ejercicios/expandir")
async def expandir_banco(request: Request):
    """Genera ejercicios nuevos con IA (quedan pendientes de aprobación)."""
    try:
        body = await request.json()
    except Exception:
        body = {}
    seccion_id = (body.get("seccion_id") or "sovte").strip()
    patologia_id = (body.get("patologia_id") or "").strip()
    try:
        cantidad = max(1, min(6, int(body.get("cantidad", 3))))
    except Exception:
        cantidad = 3

    bank = _load_exercise_bank()
    existentes = []
    for sec in bank.get("sections", []):
        if not seccion_id or sec.get("id") == seccion_id:
            existentes.extend([e.get("name", "") for e in sec.get("exercises", [])])

    prompt = (f"{PROMPT_EXPANDIR_BANCO}\n\nSECCIÓN DESTINO: {seccion_id}\n"
              f"PATOLOGÍA OBJETIVO: {patologia_id or 'general'}\n"
              f"CANTIDAD A GENERAR: {cantidad}\n"
              f"EJERCICIOS EXISTENTES (no repetir): {', '.join(existentes[:40])}")
    try:
        from llm_client import groq_chat
        texto, _model = groq_chat(
            messages=[{"role": "user", "content": prompt}],
            temperature=0.6, max_tokens=2500,
            response_format={"type": "json_object"},
        )
        start, end = texto.find("{"), texto.rfind("}") + 1
        parsed = json.loads(texto[start:end])
        candidatos = parsed.get("ejercicios", []) if isinstance(parsed, dict) else []
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"La IA no devolvió ejercicios válidos: {str(e)[:200]}")

    creados = []
    for c in candidatos[:cantidad]:
        try:
            key = re.sub(r"[^a-z0-9_]", "", str(c.get("id", "")).lower().replace(" ", "_"))[:60]
            if not key:
                continue
            row = {
                "seccion_id": seccion_id,
                "exercise_key": key,
                "name": str(c.get("name", ""))[:200] or key,
                "description": str(c.get("description", ""))[:2000],
                "steps": c.get("steps") if isinstance(c.get("steps"), list) else [],
                "duration_min": int(c.get("duration_min") or 5),
                "difficulty": str(c.get("difficulty", "basico"))[:20],
                "indications": c.get("indications") if isinstance(c.get("indications"), list) else [],
                "contraindications": c.get("contraindications") if isinstance(c.get("contraindications"), list) else [],
                "fundamento": str(c.get("fundamento_farias", ""))[:2000],
                "estado": "pendiente",
            }
            if supabase:
                ins = supabase.table("ejercicios_ia").upsert(row, on_conflict="exercise_key").execute()
                if ins.data:
                    creados.append(ins.data[0])
            else:
                creados.append({**row, "id": f"local_{key}"})
        except Exception as e:
            print(f"[api_clinica] Candidato descartado: {e}")
            continue
    return JSONResponse(content={"ok": True, "creados": creados})


@router.get("/api/ejercicios/ia")
async def listar_ejercicios_ia(estado: str = Query("pendiente")):
    if not supabase:
        return JSONResponse(content=[])
    try:
        q = supabase.table("ejercicios_ia").select("*").order("created_at", desc=True)
        if estado and estado != "todos":
            q = q.eq("estado", estado)
        return JSONResponse(content=q.limit(100).execute().data or [])
    except Exception as e:
        traceback.print_exc()
        return JSONResponse(content=[])


@router.put("/api/ejercicios/ia/{row_id}")
async def moderar_ejercicio_ia(row_id: str, estado: str = Form(...)):
    if estado not in ("aprobado", "descartado", "pendiente"):
        raise HTTPException(status_code=400, detail="estado inválido")
    result = _db_update("ejercicios_ia", row_id, {"estado": estado})
    return JSONResponse(content=result)


@router.delete("/api/ejercicios/ia/{row_id}")
async def eliminar_ejercicio_ia(row_id: str):
    _db_delete("ejercicios_ia", row_id)
    return JSONResponse(content={"ok": True})


@router.post("/api/cuadernillos")
async def crear_cuadernillo(
    paciente_id: str = Form(...),
    titulo: str = Form("Cuadernillo Terapéutico Vocal"),
    cantidad_sesiones: int = Form(8),
    ejercicios_ids: str = Form("[]"),
    preset: str = Form(""),
    notas: str = Form(""),
):
    bank = _load_exercise_bank()

    if preset:
        preset_data = next((p for p in bank.get("presets", []) if p["id"] == preset), None)
        if preset_data:
            ejercicios_ids = json.dumps(preset_data.get("exercise_ids", []))
            titulo = f"Cuadernillo — {preset_data['name']}"
            cantidad_sesiones = preset_data.get("sesiones_recomendadas", cantidad_sesiones)

    try:
        ex_ids = json.loads(ejercicios_ids) if isinstance(ejercicios_ids, str) else ejercicios_ids
    except Exception:
        ex_ids = []

    all_exercises = {}
    for section in bank.get("sections", []):
        for ex in section.get("exercises", []):
            all_exercises[ex["id"]] = ex

    selected = [all_exercises[eid] for eid in ex_ids if eid in all_exercises]

    contrato = {
        "frecuencia": "2 veces por semana",
        "duracion_sesion": "30 minutos",
        "pautas_ausencias": "Avisar con 24h de anticipación. Las sesiones canceladas se reprograman.",
    }

    data = {
        "paciente_id": paciente_id,
        "titulo": titulo,
        "cantidad_sesiones": cantidad_sesiones,
        "ejercicios_seleccionados": selected,
        "preset_usado": preset,
        "contrato_terapeutico": contrato,
        "notas_profesional": notas,
    }
    result = _db_insert("cuadernillos_paciente", data)
    result["ejercicios_detalles"] = selected
    return JSONResponse(content=result)


@router.get("/api/cuadernillos")
async def listar_cuadernillos(
    paciente_id: str = Query(None),
    limit: int = Query(50),
):
    filters = {}
    if paciente_id:
        filters["paciente_id"] = paciente_id
    data = _db_select("cuadernillos_paciente", filters=filters, order="fecha_creacion", limit=limit)
    return JSONResponse(content=data)


# ─── MOTOR DE PLANTILLAS Y VARIABLES (Figma / Canva / HTML Headless) ───

@router.post("/api/cuadernillo/variables-plantilla")
async def variables_plantilla_cuadernillo(request: Request):
    """Devuelve las variables estructuradas del cuadernillo ({{paciente_nombre}},
    {{vhi10_score}}, {{ejercicios}}, etc.) para inyectar en Figma, Canva o HTML.
    """
    try:
        body = await request.json()
    except Exception:
        body = {}
    paciente_id = body.get("paciente_id", "")
    titulo = body.get("titulo", "Cuadernillo Terapéutico Vocal")
    sesiones = int(body.get("cantidad_sesiones", 8))
    ejercicios = body.get("ejercicios", [])
    contrato = body.get("contrato", {})
    notas = body.get("notas", "")
    profesional = body.get("profesional", {})

    paciente_nombre = "Paciente Sin Especificar"
    evaluacion_dict = {}

    if paciente_id and supabase:
        try:
            p_res = supabase.table("pacientes").select("nombre_completo").eq("id", paciente_id).execute()
            if p_res.data and p_res.data[0].get("nombre_completo"):
                paciente_nombre = p_res.data[0]["nombre_completo"]
            
            # Obtener última evaluación para métricas
            e_res = supabase.table("evaluaciones_clinicas").select("*").eq("paciente_id", paciente_id).order("fecha", desc=True).limit(1).execute()
            if e_res.data:
                evaluacion_dict = e_res.data[0]
        except Exception as e:
            print(f"[api_clinica] Error leyendo paciente/evaluación para variables: {e}")

    from plantillas_engine import extraer_variables_cuadernillo
    vars_dict = extraer_variables_cuadernillo(
        paciente_nombre=paciente_nombre,
        titulo=titulo,
        sesiones=sesiones,
        ejercicios=ejercicios,
        contrato=contrato,
        notas=notas,
        profesional=profesional,
        evaluacion=evaluacion_dict,
    )
    return JSONResponse(content={"ok": True, "variables": vars_dict})


@router.post("/api/cuadernillo/exportar-plantilla")
async def exportar_plantilla_cuadernillo(request: Request):
    """Exporta el cuadernillo usando el motor especificado en 'motor':
    - 'figma': Exporta frame vectorial de Figma
    - 'html_headless': Devuelve HTML/CSS vectorial ultra-rápido para impresión
    - 'reportlab_vector' (default): Motor vectorial interno
    (Motor 'canva': discontinuado — responde 410.)
    """
    try:
        body = await request.json()
    except Exception:
        body = {}
    motor = str(body.get("motor", "reportlab_vector")).strip().lower()
    paciente_id = body.get("paciente_id", "")
    paciente_nombre = str(body.get("paciente_nombre", "")).strip()
    titulo = body.get("titulo", "Cuadernillo Terapéutico Vocal")
    sesiones = int(body.get("cantidad_sesiones", 8))
    ejercicios = body.get("ejercicios", [])
    contrato = body.get("contrato", {})
    notas = body.get("notas", "")
    profesional = body.get("profesional", {})
    advertencias = body.get("advertencias", []) or []
    fecha_inicio = str(body.get("fecha_inicio", "")).strip()

    if not paciente_nombre:
        raise HTTPException(status_code=400, detail="Completá el nombre del paciente antes de generar el cuadernillo.")

    from plantillas_engine import (
        extraer_variables_cuadernillo,
        FigmaRESTEngine,
        HTMLTemplateEngine,
    )

    vars_dict = extraer_variables_cuadernillo(
        paciente_nombre=paciente_nombre,
        titulo=titulo,
        sesiones=sesiones,
        ejercicios=ejercicios,
        contrato=contrato,
        notas=notas,
        profesional=profesional,
        advertencias=advertencias,
        fecha_inicio=fecha_inicio,
    )

    if motor == "canva":
        raise HTTPException(status_code=410, detail="Motor Canva discontinuado: exige cuenta Enterprise y rompía el flujo. Usá 'reportlab_vector' (vector interno) o 'html_pdf' (PDF editorial).")

    elif motor == "figma":
        figma = FigmaRESTEngine()
        node_id = body.get("figma_node_id", os.environ.get("FIGMA_NODE_ID", ""))
        if not figma.esta_configurado() or not node_id:
            raise HTTPException(status_code=400, detail="Figma REST API no configurado: faltan FIGMA_ACCESS_TOKEN, FIGMA_FILE_KEY o node_id")
        pdf_url = await figma.exportar_frame_pdf(node_id)
        if not pdf_url:
            raise HTTPException(status_code=502, detail="Error exportando frame de Figma")
        return JSONResponse(content={"ok": True, "motor": "figma", "pdf_url": pdf_url})

    elif motor == "html_headless":
        html_code = HTMLTemplateEngine.renderizar_html_clinico(vars_dict)
        return JSONResponse(content={"ok": True, "motor": "html_headless", "html_code": html_code})

    elif motor == "html_pdf":
        # PDF editorial 100% automático y open-source (WeasyPrint, sin APIs ni cuotas)
        from plantillas_engine import HTMLTemplateEngine as _HTE, html_a_pdf_bytes
        import tempfile as _tf
        html_code = _HTE.renderizar_html_clinico(vars_dict)
        pdf_bytes = html_a_pdf_bytes(html_code)
        if not pdf_bytes:
            return JSONResponse(content={"ok": True, "motor": "html_headless",
                                         "html_code": html_code,
                                         "aviso": "WeasyPrint no disponible: se devuelve HTML para impresión manual"})
        tmp = _tf.NamedTemporaryFile(suffix=".pdf", delete=False)
        tmp.write(pdf_bytes)
        tmp.close()
        return FileResponse(tmp.name, media_type="application/pdf",
                            filename=f"Cuadernillo_{paciente_nombre.replace(' ', '_')}.pdf")

    else:
        # Fallback predeterminado: Motor vectorial interno de 19 páginas (cuadernillo_pdf.py)
        from cuadernillo_pdf import generar_cuadernillo_pdf
        pdf_path = generar_cuadernillo_pdf(
            paciente_nombre=paciente_nombre,
            titulo=titulo,
            sesiones=sesiones,
            ejercicios=ejercicios,
            contrato=contrato,
            notas=notas,
            profesional=profesional,
            advertencias=advertencias,
            fecha_inicio=fecha_inicio,
        )
        return FileResponse(
            pdf_path,
            media_type="application/pdf",
            filename=f"Cuadernillo_{paciente_nombre.replace(' ', '_')}.pdf",
        )


# ─── AGENDA / TURNOS ────────────────────────────────────────

def _falta_tentativo(error) -> None:
    if "turnos_estado_check" in str(getattr(error, "detail", error)):
        raise HTTPException(status_code=409, detail="Falta activar «Tentativo» en la base: hay que correr en Supabase "
                                                    "supabase/migracion_2026_12_tentativo.sql.")


@router.post("/api/turnos")
async def crear_turno(
    paciente_id: str = Form(...),
    fecha_hora: str = Form(...),
    duracion_min: int = Form(45),
    tipo: str = Form("control"),
    modalidad: str = Form("PRESENCIAL"),
    motivo: str = Form("Consulta de Voz"),
    notas: str = Form(""),
    user_id: Optional[str] = Form(None),
    sincronizar_google: bool = Form(False),
    estado: str = Form("programado"),
):
    estado = "tentativo" if estado == "tentativo" else "programado"  # (también se llama sin pasar por la web)
    meet_link = None
    google_event_id = None
    google_sync: dict = {"intentado": bool(sincronizar_google and user_id), "ok": False, "detalle": ""}

    # Si se solicita sincronización con Google Calendar y se proporciona user_id
    if sincronizar_google and user_id:
        try:
            # Obtener datos del paciente
            paciente_nombre = "Paciente"
            paciente_email = ""
            if supabase:
                p_res = supabase.table("pacientes").select("nombre_completo, email").eq("id", paciente_id).execute()
                if p_res.data:
                    paciente_nombre = p_res.data[0].get("nombre_completo", "Paciente")
                    paciente_email = p_res.data[0].get("email", "")

            # Calcular fecha fin
            start_dt = datetime.fromisoformat(fecha_hora.replace("Z", "+00:00"))
            end_dt = start_dt + timedelta(minutes=duracion_min)

            from google_calendar import create_calendar_event
            g_resp = await create_calendar_event(
                user_id=user_id,
                summary=f"{'(Tentativo) ' if estado == 'tentativo' else ''}Atención Vocal: {paciente_nombre}",
                description=f"Consulta Fonoaudiológica — Consultorio de Voz.\nModalidad: {modalidad}\nMotivo: {motivo}\n{notas}".strip(),
                start_datetime=start_dt.isoformat(),
                end_datetime=end_dt.isoformat(),
                attendee_email=paciente_email,
                modalidad=modalidad,
                motivo=motivo,
            )
            g_data = json.loads(g_resp.body.decode()) if hasattr(g_resp, "body") else {}
            if g_data.get("ok"):
                google_event_id = g_data.get("google_event_id")
                meet_link = g_data.get("meet_link")
                google_sync.update(ok=True, detalle="Evento creado en Google Calendar.")
            else:
                error_msg = g_data.get("error") or "Google Calendar error desconocido"
                google_sync.update(ok=False, detalle=str(error_msg)[:200])
        except HTTPException as e:
            google_sync.update(ok=False, detalle=f"Google auth: {e.detail} (re-logueate con Google).")
            print(f"[api_clinica] No se pudo sincronizar turno con Google: {e}")
        except Exception as e:
            google_sync.update(ok=False, detalle=str(e)[:200])
            print(f"[api_clinica] No se pudo sincronizar turno con Google: {e}")

    if not supabase:
        raise HTTPException(status_code=503, detail="Supabase no configurado en el servidor: la cita NO se guardó.")
    data = {
        "paciente_id": paciente_id,
        "fecha_hora": fecha_hora,
        "duracion_min": duracion_min,
        "tipo": tipo,
        "modalidad": modalidad.upper(),
        "motivo": motivo,
        "notas": notas,
        "meet_link": meet_link,
        "google_event_id": google_event_id,
        "estado": estado,
    }
    # Insert tolerante: si la DB no tiene aún meet_link/google_event_id,
    # quitarlas y reintentar (la cita se guarda igual, sin link).
    for _ in range(4):
        try:
            result = _db_insert("turnos", data)
            if isinstance(result, dict):
                result["google_sync"] = google_sync
            return JSONResponse(content=result)
        except Exception as e_ins:
            if google_event_id and "turnos_estado_check" in str(getattr(e_ins, "detail", e_ins)):
                try:  # el turno no se guardó: que no quede suelto en Google
                    from google_calendar import delete_calendar_event
                    await delete_calendar_event(google_event_id, user_id)
                except Exception as e_g:
                    print(f"[api_clinica] Quedó un evento suelto en Google: {e_g}")
            _falta_tentativo(e_ins)
            col = _missing_column(str(e_ins))
            if col and col in data:
                data.pop(col, None)
                continue
            raise


@router.get("/api/turnos")
async def listar_turnos(
    fecha_desde: str = Query(None),
    fecha_hasta: str = Query(None),
    estado: str = Query(None),
    modalidad: str = Query(None),
    paciente_id: str = Query(None),
    limit: int = Query(200),
    con_sesion: bool = Query(False),
):
    if not supabase:
        return JSONResponse(content=[])
    if con_sesion:  # agenda: número de sesión del tratamiento en cada turno clínico
        filas = await listar_turnos(fecha_desde, fecha_hasta, estado, modalidad, paciente_id, limit, False)
        datos = json.loads(filas.body)
        try:
            from tratamiento import es_canto, etiqueta, sesiones_por_turno
            ses = sesiones_por_turno([t.get("paciente_id") for t in datos if not es_canto(t)], supabase)
            for t in datos:
                s = None if es_canto(t) else ses.get(t.get("id"))
                t["sesion"] = etiqueta(s, s.get("plan") or 8) if s else ""
                t["atencion"] = "canto" if es_canto(t) else "clinica"
        except Exception as e:
            print(f"[api_clinica] sin número de sesión: {e}")
        return JSONResponse(content=datos)
    # Una fecha sola es el día argentino completo (sin zona, Postgres la toma como UTC).
    if fecha_desde and len(fecha_desde) == 10:
        fecha_desde += "T00:00:00-03:00"
    if fecha_hasta and len(fecha_hasta) == 10:
        fecha_hasta += "T23:59:59-03:00"
    def _armar(join: str):
        q = supabase.table("turnos").select(f"*, pacientes({join})")
        if fecha_desde:
            q = q.gte("fecha_hora", fecha_desde)
        if fecha_hasta:
            q = q.lte("fecha_hora", fecha_hasta)
        if estado:
            q = q.eq("estado", estado)
        if modalidad:
            q = q.eq("modalidad", modalidad.upper())
        if paciente_id:
            q = q.eq("paciente_id", paciente_id)
        return q.order("fecha_hora").limit(limit)

    try:
        # Join con centro y obra social (agenda filtrada por centro); si la
        # base aún no tiene esas columnas (migración de centros), sin ellas.
        try:
            result = _armar("nombre_completo, dni, telefono, email, centro, obra_social, tipo_atencion").execute()
        except Exception as e_centro:
            if not any(c in str(e_centro) for c in ("centro", "obra_social", "tipo_atencion")):
                raise
            result = _armar("nombre_completo, dni, telefono, email").execute()
        return JSONResponse(content=result.data or [])
    except Exception as e:
        print(f"[api_clinica] Error con join relacional en listar_turnos: {e}. Probando consulta simple...")
        try:
            # Fallback seguro sin join relacional en caso de que la FK no esté en Supabase
            q2 = supabase.table("turnos").select("*")
            if fecha_desde: q2 = q2.gte("fecha_hora", fecha_desde)
            if fecha_hasta: q2 = q2.lte("fecha_hora", fecha_hasta)
            if estado: q2 = q2.eq("estado", estado)
            if modalidad: q2 = q2.eq("modalidad", modalidad.upper())
            if paciente_id: q2 = q2.eq("paciente_id", paciente_id)
            q2 = q2.order("fecha_hora").limit(limit)
            turnos_data = q2.execute().data or []

            # Mapear pacientes manualmente
            p_ids = list({t.get("paciente_id") for t in turnos_data if t.get("paciente_id")})
            if p_ids:
                p_map = {}
                p_rows = supabase.table("pacientes").select("id, nombre_completo, dni, telefono, email").in_("id", p_ids).execute().data or []
                for p in p_rows:
                    p_map[p["id"]] = p
                for t in turnos_data:
                    t["pacientes"] = p_map.get(t.get("paciente_id"))
            return JSONResponse(content=turnos_data)
        except Exception as e2:
            print(f"[api_clinica] Error en fallback listar_turnos: {e2}")
            return JSONResponse(content=[])


@router.put("/api/turnos/{turno_id}")
async def actualizar_turno(
    turno_id: str,
    estado: str = Form(None),
    notas: str = Form(None),
    modalidad: str = Form(None),
    meet_link: str = Form(None),
    motivo: str = Form(None),
    fecha_hora: str = Form(None),
    duracion_min: int = Form(None),
    tipo: str = Form(None),
    user_id: str = Form(None),
    sincronizar_google: bool = Form(False),
    zoom_meeting_id: str = Form(None),
    zoom_password: str = Form(None),
    zoom_join_url: str = Form(None),
):
    data = {}
    if estado is not None: data["estado"] = estado
    if notas is not None: data["notas"] = notas
    if modalidad is not None: data["modalidad"] = modalidad.upper()
    if meet_link is not None: data["meet_link"] = meet_link
    if motivo is not None: data["motivo"] = motivo
    if fecha_hora is not None: data["fecha_hora"] = fecha_hora
    if duracion_min is not None: data["duracion_min"] = duracion_min
    if tipo is not None: data["tipo"] = tipo
    if zoom_meeting_id is not None: data["zoom_meeting_id"] = zoom_meeting_id
    if zoom_password is not None: data["zoom_password"] = zoom_password
    if zoom_join_url is not None: data["zoom_join_url"] = zoom_join_url

    if estado == "tentativo" and supabase:  # si la base no lo admite, se corta antes de tocar Google
        try:
            _db_update("turnos", turno_id, {"estado": estado})
        except Exception as e_est:
            _falta_tentativo(e_est)
            raise

    # Sincronizar cambios con Google Calendar (patch o creación con Meet)
    if sincronizar_google and user_id and supabase:
        try:
            cur = supabase.table("turnos").select("*").eq("id", turno_id).execute()
            row = (cur.data or [{}])[0]
            merged = {**row, **data}
            google_event_id = merged.get("google_event_id")
            mod = (merged.get("modalidad") or "PRESENCIAL").upper()
            fh = merged.get("fecha_hora", "")
            try:
                s_dt = datetime.fromisoformat(str(fh).replace("Z", "+00:00"))
                e_dt = s_dt + timedelta(minutes=int(merged.get("duracion_min") or 45))
            except Exception:
                s_dt = e_dt = None
            p_nombre, p_email = "Paciente", ""
            if merged.get("paciente_id"):
                pr = supabase.table("pacientes").select("nombre_completo, email")\
                    .eq("id", merged["paciente_id"]).execute()
                if pr.data:
                    p_nombre = pr.data[0].get("nombre_completo", "Paciente")
                    p_email = pr.data[0].get("email", "")
            summary = f"{'(Tentativo) ' if merged.get('estado') == 'tentativo' else ''}Atención Vocal: {p_nombre}"
            desc = (f"Consulta Fonoaudiológica — Consultorio de Voz.\n"
                    f"Modalidad: {mod}\nMotivo: {merged.get('motivo', '')}\n"
                    f"{merged.get('notas', '')}").strip()
            from google_calendar import update_calendar_event, create_calendar_event
            if google_event_id and s_dt:
                g_resp = await update_calendar_event(
                    event_id=google_event_id, user_id=user_id,
                    summary=summary, description=desc,
                    start_datetime=s_dt.isoformat(), end_datetime=e_dt.isoformat(),
                )
                g_data = json.loads(g_resp.body.decode()) if hasattr(g_resp, "body") else {}
                if not g_data.get("ok"):
                    print(f"[api_clinica] Patch Google falló, se recrea evento: {g_data}")
                    google_event_id = None
            if not google_event_id and s_dt:
                g_resp = await create_calendar_event(
                    user_id=user_id, summary=summary, description=desc,
                    start_datetime=s_dt.isoformat(), end_datetime=e_dt.isoformat(),
                    attendee_email=p_email, modalidad=mod,
                    motivo=merged.get("motivo", ""),
                )
                g_data = json.loads(g_resp.body.decode()) if hasattr(g_resp, "body") else {}
                if g_data.get("ok"):
                    data["google_event_id"] = g_data.get("google_event_id")
                    if g_data.get("meet_link"):
                        data["meet_link"] = g_data.get("meet_link")
        except Exception as e:
            print(f"[api_clinica] No se pudo sincronizar edición con Google: {e}")

    # Sincronizar Zoom: reprogramación (PATCH) o cancelación (DELETE)
    if user_id and supabase:
        try:
            cur2 = supabase.table("turnos").select("id, zoom_meeting_id, fecha_hora, duracion_min").eq("id", turno_id).execute()
            zrow = (cur2.data or [{}])[0]
            zmid = zrow.get("zoom_meeting_id")
            if zmid:
                # Llamada interna a los endpoints Zoom (misma app)
                from teleconsulta_zoom import zoom_update as _zupd, zoom_delete as _zdel

                class _FakeReq:
                    def __init__(self, payload):
                        self._payload = payload
                        self.query_params = {}
                    async def json(self):
                        return self._payload

                if data.get("estado") == "cancelado":
                    try:
                        await _zdel(zmid, _FakeReq({"user_id": user_id, "turno_id": turno_id}))
                    except Exception as e_z:
                        print(f"[api_clinica] Cancelación Zoom tolerada: {e_z}")
                elif ("fecha_hora" in data or "duracion_min" in data):
                    try:
                        await _zupd(zmid, _FakeReq({
                            "user_id": user_id, "turno_id": turno_id,
                            "fecha_hora": data.get("fecha_hora", zrow.get("fecha_hora")),
                            "duracion_min": data.get("duracion_min", zrow.get("duracion_min")),
                        }))
                    except Exception as e_z:
                        print(f"[api_clinica] Reprogramación Zoom tolerada: {e_z}")
        except Exception as e:
            print(f"[api_clinica] Sync Zoom omitido: {e}")

    # Update tolerante: si las columnas zoom_* aún no existen en Supabase, quitarlas y reintentar
    for _ in range(4):
        try:
            result = _db_update("turnos", turno_id, data)
            return JSONResponse(content=result)
        except Exception as e_upd:
            _falta_tentativo(e_upd)
            col = _missing_column(str(e_upd))
            if col and col in data:
                data.pop(col, None)
                continue
            raise


@router.delete("/api/turnos/{turno_id}")
def eliminar_turno(turno_id: str):
    """Solo turnos cargados por error: con notas o realizados no se borran (se cancelan)."""
    if supabase:
        from borrar_errores import borrar_turno
        try:
            borrar_turno(turno_id, supabase)
        except ValueError as e:
            raise HTTPException(status_code=409, detail=str(e))
    return JSONResponse(content={"ok": True})


# ─── DASHBOARD / ESTADÍSTICAS ───────────────────────────────

@router.get("/api/dashboard")
async def dashboard():
    if not supabase:
        return JSONResponse(content={
            "total_pacientes": 0,
            "turnos_hoy": 0,
            "evaluaciones_mes": 0,
            "analisis_mes": 0,
        })

    try:
        # Hora de Argentina (el servidor corre en UTC: a la noche contaba el día siguiente).
        from datetime import timezone as _tz
        ahora_ar = datetime.now(_tz(timedelta(hours=-3)))
        hoy = ahora_ar.strftime("%Y-%m-%d")
        mes_inicio = ahora_ar.replace(day=1).strftime("%Y-%m-%d")

        # Pacientes clínicos y alumnos de canto se cuentan por separado.
        try:
            filas = supabase.table("pacientes").select("id, activo, tipo_atencion").limit(10000).execute().data or []
        except Exception:
            filas = supabase.table("pacientes").select("id, activo").limit(10000).execute().data or []
        activos = [p for p in filas if p.get("activo") is not False]
        alumnos = sum(1 for p in activos if (p.get("tipo_atencion") or "") == "canto")
        from tratamiento import es_canto
        de_hoy = supabase.table("turnos").select("id, estado, motivo, notas, pacientes(tipo_atencion)") \
            .gte("fecha_hora", hoy + "T00:00:00-03:00").lte("fecha_hora", hoy + "T23:59:59-03:00").execute().data or []
        de_hoy = [t for t in de_hoy if t.get("estado") != "cancelado"]
        evaluaciones = supabase.table("evaluaciones_clinicas").select("id", count="exact").gte("fecha", mes_inicio).execute()
        analisis = supabase.table("analisis_acusticos").select("id", count="exact").gte("fecha", mes_inicio).execute()

        return JSONResponse(content={
            "total_pacientes": len(activos) - alumnos,
            "alumnos_canto": alumnos,
            "turnos_hoy": sum(1 for t in de_hoy if not es_canto(t)),
            "clases_canto_hoy": sum(1 for t in de_hoy if es_canto(t)),
            "evaluaciones_mes": evaluaciones.count or 0,
            "analisis_mes": analisis.count or 0,
        })
    except Exception as e:
        traceback.print_exc()
        print(f"[api_clinica] Error en dashboard: {e}")
        return JSONResponse(content={
            "total_pacientes": 0, "turnos_hoy": 0,
            "evaluaciones_mes": 0, "analisis_mes": 0,
        })


# ─── DIAGNÓSTICO (sin secretos) ─────────────────────────────
def _supabase_key_role() -> str:
    """Devuelve el rol ('anon' o 'service_role') de la key configurada, sin exponerla."""
    try:
        import base64
        import json as _json
        key = os.environ.get("SUPABASE_SERVICE_KEY", "") or os.environ.get("SUPABASE_ANON_KEY", "")
        parts = key.split(".")
        if len(parts) != 3:
            return "desconocido"
        payload = parts[1] + "=" * (-len(parts[1]) % 4)
        return _json.loads(base64.urlsafe_b64decode(payload).decode()).get("role", "desconocido")
    except Exception:
        return "desconocido"


@router.get("/api/debug/status")
async def debug_status():
    """Indica si Supabase está configurado y qué tablas existen. No expone secretos."""
    info: dict = {
        "supabase_configured": bool(supabase),
        "supabase_key_role": _supabase_key_role(),
        "supabase_error": _supabase_error,
        "tables": {},
    }
    if not supabase:
        return JSONResponse(content=info)
    for tbl in ["pacientes", "turnos", "anamnesis", "evaluaciones_clinicas",
                "analisis_acusticos", "cuadernillos_paciente", "usuarios_google",
                "sesiones_teleconsulta", "ejercicio_imagenes", "ejercicios_ia"]:
        try:
            r = supabase.table(tbl).select("id", count="exact").limit(1).execute()
            info["tables"][tbl] = {"exists": True, "count": r.count}
        except Exception as e:
            info["tables"][tbl] = {"exists": False, "error": str(e)[:200]}
    # Prueba de escritura autolimpiante por tabla: inserta y borra una fila
    # centinela. Detecta RLS/constraints que bloquean writes aunque los reads pasen.
    probe_tests = {
        "pacientes": ({"nombre_completo": "DEBUG_PROBE", "dni": "DEBUG_PROBE_TMP"}, {"dni": "DEBUG_PROBE_TMP"}),
        "evaluaciones_clinicas": ({"observaciones": "DEBUG_PROBE"}, {"observaciones": "DEBUG_PROBE"}),
        "anamnesis": ({"motivo_consulta": "DEBUG_PROBE"}, {"motivo_consulta": "DEBUG_PROBE"}),
        "analisis_acusticos": ({"modo": "DEBUG_PROBE"}, {"modo": "DEBUG_PROBE"}),
        "turnos": ({"fecha_hora": "2030-01-01T00:00:00", "motivo": "DEBUG_PROBE"}, {"motivo": "DEBUG_PROBE"}),
        "usuarios_google": ({"google_id": "DEBUG_PROBE", "email": "debug@probe.local"}, {"google_id": "DEBUG_PROBE"}),
        "sesiones_teleconsulta": ({"notas": "DEBUG_PROBE"}, {"notas": "DEBUG_PROBE"}),
        "ejercicio_imagenes": ({"exercise_id": "DEBUG_PROBE", "image_url": "https://localhost/debug.png"}, {"exercise_id": "DEBUG_PROBE"}),
        "ejercicios_ia": ({"exercise_key": "DEBUG_PROBE", "name": "DEBUG"}, {"exercise_key": "DEBUG_PROBE"}),
    }
    probe: dict = {}
    for tbl, (payload, delfilter) in probe_tests.items():
        res: dict = {"insert_ok": False, "delete_ok": False}
        try:
            ins = supabase.table(tbl).insert(payload).execute()
            res["insert_ok"] = bool(ins.data)
            try:
                q = supabase.table(tbl).delete()
                for k, v in delfilter.items():
                    q = q.eq(k, v)
                q.execute()
                res["delete_ok"] = True
            except Exception as e_del:
                res["delete_error"] = str(e_del)[:200]
        except Exception as e_ins:
            res["insert_error"] = str(e_ins)[:300]
        probe[tbl] = res
    info["write_probe"] = probe
    return JSONResponse(content=info)


# ─── GENERACIÓN DE IMAGEN (Cloudflare Workers AI - endpoint seguro) ─────
@router.post("/api/generate-image")
async def generate_image(request: Request):
    """Endpoint seguro: recibe {prompt, style, categoria} y devuelve imagen
    base64 sin exponer claves CF en el cliente. style: '3d_vector' (default,
    ilustración médica 3D) o 'vector_2d' (diagrama clínico plano).
    Fotorrealismo prohibido (directiva 2026). categoria: MANUAL_THERAPY |
    TVSO | POSTURE | RESONANCE | ANATOMY (vacío = auto-detección). Todo prompt
    pasa por el motor de mediación clínica (4 capas + negative por categoría).
    Usa el modelo de CLOUDFLARE_MODEL (default: FLUX.1 Schnell)."""
    try:
        body = await request.json()
    except Exception:
        body = {}
    prompt = str(body.get("prompt", "")).strip()
    if not prompt:
        raise HTTPException(status_code=400, detail="prompt requerido")
    if len(prompt) > 4000:
        prompt = prompt[:4000]
    estilo_in = str(body.get("style", "") or os.environ.get("ESTILO_IMAGEN", "3d_vector"))
    account = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
    token = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
    if not (account and token):
        raise HTTPException(status_code=503, detail="Cloudflare no configurado: faltan CLOUDFLARE_ACCOUNT_ID / CLOUDFLARE_API_TOKEN en el servidor")
    try:
        import base64
        import httpx
        import sys as _sys
        _sys.path.insert(0, os.path.dirname(__file__))
        from imagen_terapeutica import (
            _cloudflare_model, NEGATIVO_CLINICO,
            _extraer_imagen_cf,
        )
        from mediacion_clinica import mediar_prompt, normalizar_estilo
        model = _cloudflare_model()
        # Mediación universal: 4 capas + negative por categoría (auto-detectada
        # o forzada por el cliente). Ningún texto libre llega a la API.
        # Estilo canónico: 3d_vector (default) o vector_2d. Fotorrealismo prohibido.
        estilo = normalizar_estilo(estilo_in)
        med = mediar_prompt(prompt, str(body.get("categoria", "")), estilo)
        final_prompt = med["prompt"]
        negativo = med["negative_prompt"]
        cf_body: dict = {"prompt": final_prompt}
        if "stable-diffusion" in model and "lightning" not in model:
            cf_body["negative_prompt"] = negativo or NEGATIVO_CLINICO
        r = httpx.post(
            f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{model}",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json=cf_body,
            timeout=180,
        )
        # Filtro NSFW de Cloudflare (8007): reintentar una vez con mediación
        # vectorial 2D ("diagram/illustration"), que el filtro acepta mejor.
        if r.status_code != 200 and "8007" in r.text:
            med_retry = mediar_prompt(prompt, med["categoria"], "vector_2d")
            cf_body["prompt"] = med_retry["prompt"]
            if "stable-diffusion" in model and "lightning" not in model:
                cf_body["negative_prompt"] = med_retry["negative_prompt"]
            r = httpx.post(
                f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{model}",
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                json=cf_body,
                timeout=180,
            )
        if r.status_code != 200:
            raise HTTPException(status_code=502, detail=f"Cloudflare {r.status_code}: {r.text[:300]}")
        ctype = r.headers.get("content-type", "")
        # Workers AI responde binario image/* (SDXL) o JSON con b64 anidado (FLUX)
        if "image" in ctype:
            ext, raw = _extraer_imagen_cf(r.content, ctype)
        else:
            try:
                ext, raw = _extraer_imagen_cf(r.json(), ctype)
            except Exception:
                ext, raw = None, None
        if not raw:
            raise HTTPException(status_code=502, detail=f"Cloudflare no devolvió imagen ({ctype}, {len(r.content)} bytes)")
        mime = "image/jpeg" if (ext or "png") == "jpg" else f"image/{ext or 'png'}"
        b64 = base64.b64encode(raw).decode()
        return JSONResponse(content={
            "ok": True, "modelo": model, "estilo": estilo,
            "categoria": med["categoria"], "categoria_label": med["categoria_label"],
            "image_base64": f"data:{mime};base64,{b64}",
        })
    except HTTPException:
        raise
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Error generando imagen: {str(e)[:300]}")