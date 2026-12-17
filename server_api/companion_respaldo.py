"""Copia en la nube mientras se graba (Vocalis Companion).

El teléfono o la compu suben cada bloque de 30 s apenas se cierra, comprimido
(m4a ~32 kbps), a `vault/respaldo/<dispositivo>/<sesión>/`. Si el equipo se
pierde o se rompe antes de terminar, lo grabado está en la nube y se puede
bajar entero desde Vocalis Lab. Cuando llega el audio completo de la sesión
(confirm), el respaldo se borra solo.

Rutas:
- POST /api/companion/respaldo/firmar      (dispositivo) firma la subida de un bloque o de meta.json
- GET  /api/companion/respaldos            (web o dispositivo) grabaciones con respaldo sin audio completo
- POST /api/companion/respaldos/{dsid}/audio (web o dispositivo) une los bloques y da un link de descarga
"""
import json
import os
import re
import shutil
import subprocess
import tempfile

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

import companion as C

router = APIRouter()

RESPALDO_MAX_BYTES = 8 * 1024 * 1024   # un bloque de 30 s comprimido pesa ~120 KB
MAX_BLOQUES = 2000                      # ~16 horas
_ID_OK = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
_BLOQUE = re.compile(r"^b(\d{4})\.m4a$")
# Sesiones cuyo audio completo ya llegó: el respaldo ya no hace falta.
_CON_AUDIO = ("uploaded", "processing", "processed")


def carpeta_respaldo(device_id: str, dsid: str) -> str:
    return f"vault/respaldo/{device_id}/{dsid}"


def _listar(sb, carpeta: str) -> list:
    st = sb.storage.from_(C.BUCKET)
    try:
        items = st.list(carpeta, {"limit": 1000})
    except TypeError:
        items = st.list(carpeta)
    return [it for it in (items or []) if isinstance(it, dict) and it.get("name")]


def borrar_respaldo(sb, device_id: str, dsid: str) -> int:
    """Borra el respaldo de una sesión (cuando ya llegó su audio completo).
    Nunca lanza: si falla, queda para la próxima."""
    if not device_id or not dsid or not _ID_OK.match(str(dsid)):
        return 0
    try:
        carpeta = carpeta_respaldo(device_id, dsid)
        nombres = [f"{carpeta}/{it['name']}" for it in _listar(sb, carpeta)]
        if nombres:
            sb.storage.from_(C.BUCKET).remove(nombres)
        return len(nombres)
    except Exception as e:
        print(f"[respaldo] no se pudo borrar {dsid}: {e}")
        return 0


@router.post("/api/companion/respaldo/firmar")
async def firmar_respaldo(request: Request):
    dev = C._device_from_bearer(request)
    try:
        body = await request.json()
    except Exception:
        body = {}
    dsid = str(body.get("device_session_id", "")).strip()
    if not _ID_OK.match(dsid):
        raise HTTPException(status_code=400, detail="device_session_id inválido")
    pieza = body.get("pieza")
    mime = str(body.get("mime", "")).strip().lower()
    try:
        size = int(body.get("size_bytes") or 0)
    except Exception:
        size = 0
    if size <= 0 or size > RESPALDO_MAX_BYTES:
        raise HTTPException(status_code=413, detail="Tamaño inválido para un bloque de respaldo")
    if pieza == "meta":
        if mime != "application/json":
            raise HTTPException(status_code=400, detail="meta debe ser application/json")
        if size > 16 * 1024:
            raise HTTPException(status_code=413, detail="meta demasiado grande")
        nombre = "meta.json"
    else:
        try:
            i = int(pieza)
        except Exception:
            raise HTTPException(status_code=400, detail="pieza inválida")
        if isinstance(pieza, bool) or i < 0 or i >= MAX_BLOQUES:
            raise HTTPException(status_code=400, detail="pieza fuera de rango")
        if mime not in ("audio/mp4", "audio/x-m4a"):
            raise HTTPException(status_code=400, detail="el bloque debe ser m4a (audio/mp4)")
        nombre = f"b{i:04d}.m4a"
    sb = C._sb()
    # Si el audio completo de esa sesión ya llegó, no hace falta respaldo.
    try:
        q = sb.table("companion_sessions").select("status, profesional_google_id")\
            .eq("device_session_id", dsid).execute()
        filas = q.data or []
    except Exception:
        filas = []
    if filas and filas[0].get("profesional_google_id") != dev.get("profesional_google_id"):
        raise HTTPException(status_code=403, detail="Sesión de otro profesional")
    if filas and filas[0].get("status") in _CON_AUDIO:
        raise HTTPException(status_code=409, detail="La sesión ya tiene su audio completo")
    ok_quota, usado, quota = C._cuota_ok(sb, size)
    if not ok_quota:
        raise HTTPException(status_code=507, detail=f"Cuota excedida ({usado}/{quota} bytes)")
    full = f"{carpeta_respaldo(dev['id'], dsid)}/{nombre}"
    try:
        signed = sb.storage.from_(C.BUCKET).create_signed_upload_url(full)
        url = signed.get("signedURL") or signed.get("signedUrl") or signed.get("signed_url") or ""
        url = re.sub(r"(?<!:)//+", "/", url)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"No se pudo firmar: {e}")
    return JSONResponse(content={"ok": True, "upload_url": url, "path": full,
                                 "token": signed.get("token") or "", "expires_in": 3600})


def _dispositivos(sb, prof: str) -> list:
    r = sb.table("companion_devices").select("*").eq("profesional_google_id", prof).execute()
    return r.data or []


def _bloques(items: list) -> list:
    return sorted(it["name"] for it in items if _BLOQUE.match(it["name"]))


def _meta(sb, carpeta: str, items: list) -> dict:
    if not any(it["name"] == "meta.json" for it in items):
        return {}
    try:
        crudo = sb.storage.from_(C.BUCKET).download(f"{carpeta}/meta.json")
        m = json.loads(bytes(crudo).decode("utf-8"))
        return m if isinstance(m, dict) else {}
    except Exception:
        return {}


def _estado_sesion(sb, dsid: str) -> str:
    try:
        q = sb.table("companion_sessions").select("status").eq("device_session_id", dsid).execute()
        filas = q.data or []
        return str(filas[0].get("status") or "") if filas else ""
    except Exception:
        return ""


@router.get("/api/companion/respaldos")
async def listar_respaldos(request: Request, user_id: str = ""):
    """Grabaciones que tienen copia en la nube pero cuyo audio completo nunca
    llegó (equipo perdido, roto o sin conexión desde entonces)."""
    prof, _actor = C._auth_dual(request, user_id)
    sb = C._sb()
    out = []
    for dev in _dispositivos(sb, prof):
        base = f"vault/respaldo/{dev['id']}"
        try:
            sesiones = _listar(sb, base)
        except Exception:
            continue
        for s in sesiones:
            dsid = s["name"]
            if not _ID_OK.match(dsid):
                continue
            if _estado_sesion(sb, dsid) in _CON_AUDIO:
                borrar_respaldo(sb, dev["id"], dsid)  # limpieza atrasada
                continue
            carpeta = f"{base}/{dsid}"
            try:
                items = _listar(sb, carpeta)
            except Exception:
                continue
            bloques = _bloques(items)
            if not bloques:
                continue
            meta = _meta(sb, carpeta, items)
            out.append({
                "device_session_id": dsid,
                "dispositivo": dev.get("device_name") or "",
                "bloques": len(bloques),
                "minutos_aprox": round(len(bloques) * 0.5, 1),
                "patient_id": str(meta.get("patient_id") or ""),
                "grabada": str(meta.get("recorded_at") or ""),
            })
    out.sort(key=lambda x: x["grabada"] or x["device_session_id"], reverse=True)
    return JSONResponse(content={"ok": True, "respaldos": out})


def _unir_m4a(archivos: list, destino: str):
    """Une los bloques en un solo m4a (ffmpeg, sin recomprimir)."""
    exe = shutil.which("ffmpeg")
    if not exe:
        raise HTTPException(status_code=503, detail="El servidor no tiene ffmpeg para unir el audio")
    lista = destino + ".txt"
    with open(lista, "w", encoding="utf-8") as f:
        for a in archivos:
            f.write("file '" + a.replace("'", "'\\''") + "'\n")
    r = subprocess.run([exe, "-y", "-f", "concat", "-safe", "0", "-i", lista,
                        "-c", "copy", destino], capture_output=True, timeout=600)
    if r.returncode != 0 or not os.path.exists(destino):
        raise HTTPException(status_code=502, detail="No se pudo unir el audio del respaldo")


@router.post("/api/companion/respaldos/{dsid}/audio")
async def audio_respaldo(request: Request, dsid: str, user_id: str = ""):
    """Une los bloques del respaldo en un solo audio y devuelve un link de
    descarga (15 min)."""
    prof, actor = C._auth_dual(request, user_id)
    if not _ID_OK.match(dsid):
        raise HTTPException(status_code=400, detail="device_session_id inválido")
    sb = C._sb()
    for dev in _dispositivos(sb, prof):
        carpeta = carpeta_respaldo(dev["id"], dsid)
        try:
            items = _listar(sb, carpeta)
        except Exception:
            items = []
        bloques = _bloques(items)
        if not bloques:
            continue
        tmp = tempfile.mkdtemp(prefix="respaldo_")
        try:
            locales = []
            for n in bloques:
                data = sb.storage.from_(C.BUCKET).download(f"{carpeta}/{n}")
                ruta = os.path.join(tmp, n)
                with open(ruta, "wb") as f:
                    f.write(bytes(data))
                locales.append(ruta)
            unido = os.path.join(tmp, "unido.m4a")
            _unir_m4a(locales, unido)
            with open(unido, "rb") as f:
                sb.storage.from_(C.BUCKET).upload(
                    f"{carpeta}/unido.m4a", f.read(),
                    {"upsert": "true", "content-type": "audio/mp4"})
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        try:
            signed = sb.storage.from_(C.BUCKET).create_signed_url(f"{carpeta}/unido.m4a", 900)
            url = signed.get("signedURL") or signed.get("signedUrl") or signed.get("signed_url") or ""
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"No se pudo firmar: {e}")
        try:
            sb.table("audio_access_log").insert({
                "session_id": None, "actor": actor,
                "accion": f"respaldo_descargado:{dsid}"}).execute()
        except Exception:
            pass
        return JSONResponse(content={"ok": True, "url": url, "bloques": len(bloques),
                                     "expires_in": 900})
    raise HTTPException(status_code=404, detail="No hay respaldo de esa grabación")
