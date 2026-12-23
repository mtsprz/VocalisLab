"""Vocalis Companion — vinculación con Google y lista de pacientes.

- GET /api/companion/google/start?return_to=...  → redirige al login de Google
  (solo openid/email/profile). Al volver, /api/auth/callback/google (mismo
  redirect_uri registrado) delega en `google_callback_companion`, que genera un
  código de un solo uso en companion_pairing_codes y redirige a la app
  (`return_to?code=...`). La app lo canjea con el POST /api/companion/pair
  existente → device_token. No se tocan los tokens de la web (usuarios_google).
- Solo se aceptan cuentas en COMPANION_GOOGLE_EMAILS (coma) o, si no está, la
  de PROFESIONAL_GOOGLE_ID. Sin ninguna de las dos: se rechaza a todos (los
  pacientes son de un solo consultorio).
- GET /api/companion/pacientes (Bearer device_token) → lista mínima para la
  caché offline (sin DNI, email, teléfono ni notas).
"""
import html
import re
import secrets
import time
import traceback
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

import google_auth as ga
from companion import _device_from_bearer, _env, _pairing_code, _profesional_env, _sb

router = APIRouter()

# state -> (return_to, vence_epoch). Una sola instancia en Render: alcanza.
_PENDIENTES: dict = {}
# google_id -> email que Google confirmó en este proceso. Respaldo para entrar a
# la web si la base no pudo guardar la cuenta (ver _registrar_cuenta).
_EMAIL_CONFIRMADO: dict = {}
_TTL = 600
_RETURN_OK = re.compile(r"^(vocaliscompanion://auth|http://(localhost|127\.0\.0\.1):\d{2,5}(/[\w/-]*)?)$")


def _emails_habilitados() -> set:
    return {e.strip().lower() for e in _env("COMPANION_GOOGLE_EMAILS", "").split(",") if e.strip()}


def _volver(return_to: str, **params) -> HTMLResponse:
    """Redirección a la app (esquema propio o localhost) con enlace de respaldo."""
    url = f"{return_to}?{urlencode(params)}"
    u = html.escape(url, quote=True)
    return HTMLResponse(content=(
        f'<html><head><meta http-equiv="refresh" content="0;url={u}"></head>'
        f'<body style="font-family:sans-serif;font-size:20px;padding:24px">'
        f'<p>Volviendo a Vocalis Companion…</p><p><a href="{u}">Tocá acá si no vuelve sola</a></p>'
        f'<script>window.location.href={url!r};</script></body></html>'))


@router.get("/api/companion/google/start")
async def google_start(return_to: str = "vocaliscompanion://auth"):
    if not _RETURN_OK.match(return_to):
        raise HTTPException(status_code=400, detail="return_to no permitido")
    if not ga.GOOGLE_CLIENT_ID:
        raise HTTPException(status_code=500, detail="GOOGLE_CLIENT_ID no configurado")
    ahora = time.time()
    for k in [k for k, (_, v) in _PENDIENTES.items() if v < ahora]:
        _PENDIENTES.pop(k, None)
    state = "companion:" + secrets.token_urlsafe(24)
    _PENDIENTES[state] = (return_to, ahora + _TTL)
    q = urlencode({
        "client_id": ga.GOOGLE_CLIENT_ID,
        "redirect_uri": ga.GOOGLE_REDIRECT_URI,
        "response_type": "code",
        "scope": "openid email profile",
        "prompt": "select_account",
        "state": state,
    })
    return RedirectResponse(url=f"{ga.GOOGLE_AUTH_URL}?{q}", status_code=302)


async def google_callback_companion(code: str, state: str) -> HTMLResponse:
    pend = _PENDIENTES.pop(state, None)
    if not pend or pend[1] < time.time():
        return HTMLResponse(content="<p>El inicio de sesión venció. Volvé a la app y tocá "
                                    "'Entrar con Google' otra vez.</p>", status_code=400)
    return_to = pend[0]
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            tr = await client.post(ga.GOOGLE_TOKEN_URL, data={
                "code": code, "client_id": ga.GOOGLE_CLIENT_ID,
                "client_secret": ga.GOOGLE_CLIENT_SECRET,
                "redirect_uri": ga.GOOGLE_REDIRECT_URI, "grant_type": "authorization_code"})
            if tr.status_code != 200:
                return _volver(return_to, error="google_token")
            ur = await client.get(ga.GOOGLE_USERINFO_URL, headers={
                "Authorization": f"Bearer {tr.json().get('access_token', '')}"})
        info = ur.json() if ur.status_code == 200 else {}
        gid = str(info.get("id", "")).strip()
        email = str(info.get("email", "")).strip().lower()
        if not gid or not email or info.get("verified_email") is False:
            return _volver(return_to, error="cuenta_invalida")
        emails = _emails_habilitados()
        unico = _profesional_env()
        if emails:
            permitido = email in emails
        elif unico:
            permitido = gid == unico
        else:
            permitido = False
        if not permitido:
            return _volver(return_to, error="no_habilitado", email=email)
        sb = _sb()
        if not sb:
            return _volver(return_to, error="sin_base")
        _EMAIL_CONFIRMADO[gid] = email
        _registrar_cuenta(sb, gid, email, str(info.get("name", "") or ""))
        codigo = _codigo_google()
        exp = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
        sb.table("companion_pairing_codes").insert({
            "code": codigo, "profesional_google_id": gid, "expires_at": exp}).execute()
        return _volver(return_to, code=codigo)
    except Exception as e:
        traceback.print_exc()
        # Sin secretos: tipo + mensaje corto (ej. error de RLS de Supabase).
        return _volver(return_to, error="servidor", detalle=f"{type(e).__name__}: {str(e)[:160]}")


def _registrar_cuenta(sb, gid: str, email: str, nombre: str) -> None:
    """Deja constancia gid→email en usuarios_google si la cuenta no existe
    (login solo desde la app). Nunca pisa una fila de la web (tokens)."""
    try:
        r = sb.table("usuarios_google").select("google_id").eq("google_id", gid).execute()
        if not (r.data or []):
            fila = {"google_id": gid, "email": email}
            try:
                sb.table("usuarios_google").insert({**fila, "name": nombre}).execute()
            except Exception:
                # Base con un esquema anterior, sin «name»: alcanza con el email.
                traceback.print_exc()
                sb.table("usuarios_google").insert(fila).execute()
    except Exception:
        traceback.print_exc()


def _codigo_google() -> str:
    """Código de vinculación emitido SOLO tras un login de Google autorizado.
    Formato propio (G + 15 caracteres) que /pairing-code (6) no puede generar."""
    return "G" + _pairing_code(15)


def _es_codigo_google(code: str) -> bool:
    return len(code or "") == 16 and code.startswith("G")


def _cuenta_autorizada(sb, gid: str, device_id: str = "") -> bool:
    """El dispositivo se vinculó con un código de Google (lista blanca
    verificada en el login), o su cuenta es PROFESIONAL_GOOGLE_ID, o figura en
    usuarios_google con un email de COMPANION_GOOGLE_EMAILS. Evita que un
    dispositivo vinculado con un user_id inventado (POST /pairing-code) lea
    pacientes."""
    unico = _profesional_env()
    if unico and gid == unico:
        return True
    if device_id:
        try:
            r = sb.table("companion_pairing_codes").select("code")                .eq("used_by_device_id", device_id).execute()
            if any(_es_codigo_google(str(x.get("code", ""))) for x in (r.data or [])):
                return True
        except Exception:
            traceback.print_exc()
    emails = _emails_habilitados()
    if not emails or not gid:
        return False
    try:
        r = sb.table("usuarios_google").select("email").eq("google_id", gid).execute()
    except Exception:
        return False
    return any(str(x.get("email", "")).strip().lower() in emails for x in (r.data or []))


def _abreviar(nombre: str) -> str:
    p = [x for x in (nombre or "").split(" ") if x]
    if not p:
        return "—"
    return p[0] if len(p) == 1 else f"{p[0]} {p[-1][0]}."


@router.get("/api/companion/pacientes")
async def pacientes_companion(request: Request, q: str = "", limit: int = 200):
    dev = _device_from_bearer(request)
    sb = _sb()
    if not sb:
        raise HTTPException(status_code=503, detail="Supabase no configurado")
    if not _cuenta_autorizada(sb, str(dev.get("profesional_google_id", "")), str(dev.get("id", "") or "")):
        raise HTTPException(status_code=403, detail="Cuenta no habilitada para la lista de pacientes")
    limit = max(1, min(int(limit or 200), 1000))
    try:
        r = sb.table("pacientes").select("*").limit(limit).execute()
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Error de base: {e}")
    qq = (q or "").strip().lower()
    out = []
    for p in r.data or []:
        nombre = p.get("nombre_completo") or p.get("nombre") or ""
        if qq and qq not in nombre.lower():
            continue
        out.append({
            "id": p.get("id"),
            "nombre_abreviado": _abreviar(nombre),
            "sexo_referencia": p.get("sexo_referencia") or p.get("sexo") or p.get("genero") or "",
            "fecha_nacimiento": p.get("fecha_nacimiento") or "",
            "updated_at": p.get("updated_at") or "",
            "activo": p.get("activo", True) is not False,
        })
    out.sort(key=lambda x: x["nombre_abreviado"].lower())
    return JSONResponse(content={"ok": True, "pacientes": out})


# ─── Paciente del turno de ahora (al empezar a grabar) ─────────────────
# Pedido de Matías (22/12/2026): Companion propone el paciente del turno de esa
# hora y él confirma con un toque, elige otro o marca que no vino. La agenda de
# Fonoar puede cambiar, así que es solo una sugerencia. Se saltean los horarios
# «bloqueados» y las clases de canto. La atención clínica es de media hora.

ATENCION_MIN = 30
ANTES_MIN, DESPUES_MIN = 15, 10


def turno_para_proponer(turnos: list, ahora: datetime):
    """El turno clínico que cubre este momento (15 min antes del inicio hasta 10 min
    después del final), el de inicio más cercano; None si no hay."""
    from fechas import a_ar
    mejor, dist = None, None
    for t in turnos or []:
        if t.get("estado") in ("cancelado", "no_asistio") or not t.get("paciente_id"):
            continue
        if not str(t.get("atencion") or "paciente").startswith("paciente"):
            continue
        texto = " ".join(str(t.get(k) or "") for k in ("paciente", "motivo", "notas", "tipo")).lower()
        if "bloque" in texto:
            continue
        ini = a_ar(t.get("fecha_hora_iso"))
        if not ini:
            continue
        fin = ini + timedelta(minutes=ATENCION_MIN)
        if ini - timedelta(minutes=ANTES_MIN) <= ahora <= fin + timedelta(minutes=DESPUES_MIN):
            d = abs((ahora - ini).total_seconds())
            if dist is None or d < dist:
                mejor, dist = t, d
    return mejor


def _dev_autorizado(request: Request) -> dict:
    dev = _device_from_bearer(request)
    sb = _sb()
    if not sb:
        raise HTTPException(status_code=503, detail="Supabase no configurado")
    if not _cuenta_autorizada(sb, str(dev.get("profesional_google_id", "")), str(dev.get("id", "") or "")):
        raise HTTPException(status_code=403, detail="Cuenta no habilitada")
    return dev


@router.get("/api/companion/turno-actual")
async def turno_actual(request: Request):
    _dev_autorizado(request)
    import asistente
    ahora = asistente._ahora()
    dia = ahora.date().isoformat()
    try:
        ag = asistente.h_agenda(dia, dia)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"No se pudo leer la agenda: {str(e)[:120]}")
    t = turno_para_proponer(ag.get("turnos") or [], ahora)
    if not t:
        return JSONResponse(content={"ok": True, "turno": None})
    return JSONResponse(content={"ok": True, "turno": {
        "turno_id": t.get("turno_id"), "paciente_id": t.get("paciente_id"),
        "nombre_abreviado": _abreviar(t.get("paciente") or ""),
        "hora": str(t.get("cuando") or "")[-5:]}})


@router.post("/api/companion/turnos/{turno_id}/no-vino")
async def turno_no_vino(turno_id: str, request: Request):
    _dev_autorizado(request)
    if not re.fullmatch(r"[0-9a-f-]{8,40}", turno_id or ""):
        raise HTTPException(status_code=400, detail="Turno inválido")
    import asistente
    ahora = asistente._ahora()
    dia = ahora.date().isoformat()
    ag = asistente.h_agenda(dia, dia)
    if not any(t.get("turno_id") == turno_id for t in ag.get("turnos") or []):
        raise HTTPException(status_code=404, detail="Ese turno no es de hoy")
    texto = asistente.registrar_asistencia(turno_id, "f")
    return JSONResponse(content={"ok": True, "texto": texto})


# ─── Vocalis Lab como app: la web adentro, con un solo inicio de sesión ───

def _leer_cuenta(gid: str) -> dict:
    """Fila de la cuenta. Con «*» porque una base creada con un esquema anterior
    puede no tener name/picture, y pedirlas por nombre hace fallar todo. Reintenta
    una vez: la conexión con la base se corta si estuvo inactiva."""
    for intento in (1, 2):
        try:
            r = _sb().table("usuarios_google").select("*").eq("google_id", gid).execute()
            return (r.data or [{}])[0]
        except Exception as e:
            traceback.print_exc()
            if intento == 2:
                # Sin secretos: tipo y código del error de la base.
                raise HTTPException(status_code=502, detail=(
                    f"No se pudo leer la cuenta: {type(e).__name__} {getattr(e, 'code', '') or ''}").strip())


@router.post("/api/companion/sesion-web")
def sesion_web_para_app(request: Request):
    """Canjea el token del dispositivo por una sesión de la web, para que la
    app abra Vocalis Lab sin pedir el login otra vez (Google no permite su
    login dentro de una ventana embebida). Exige lo mismo que el login de la
    web: dispositivo vinculado con Google Y cuenta en EMAILS_PERMITIDOS o
    PROFESIONAL_GOOGLE_ID. Desvincular el dispositivo corta el canje."""
    from sesion_web import cuenta_autorizada, emitir_token
    dev = _dev_autorizado(request)
    gid = str(dev.get("profesional_google_id", "") or "")
    u = _leer_cuenta(gid)
    # El email sale de la base o del login de Google recién hecho; nunca de la app.
    email = str(u.get("email", "") or "") or _EMAIL_CONFIRMADO.get(gid, "")
    if not email and not cuenta_autorizada(gid, email):
        raise HTTPException(status_code=403, detail=(
            "Cuenta no autorizada para Vocalis Lab: falta confirmar el email. "
            "Entrá con Google otra vez"))
    if not gid or not cuenta_autorizada(gid, email):
        raise HTTPException(status_code=403, detail="Cuenta no autorizada para Vocalis Lab")
    return JSONResponse(content={"ok": True, "user": {
        "id": gid, "email": email, "name": u.get("name") or "",
        "picture": u.get("picture") or "", "access_token": "",
        "session_token": emitir_token(gid, email)}},
        headers={"Cache-Control": "no-store"})
