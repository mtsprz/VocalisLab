"""Pedido firmado para pacientes particulares (virtuales o fuera de Fonoar).

En Fonoar, Matías escribe el pedido a mano en un papelito con firma y sello.
Con un paciente virtual particular no hay papel: la app arma el mismo pedido en
PDF, con la imagen de su firma y un bloque de sello (nombre, «Fonoaudiólogo»,
matrícula), y él lo manda al paciente con un botón. Nunca se envía solo.

- Las líneas («Solicitar: …») vienen preseteadas y él las edita.
- El motivo lo propone la app con reglas fijas (motivo de consulta y
  diagnóstico ORL de la anamnesis) y él lo revisa. Nada pasa por un modelo.
- La firma es una imagen privada: se sube una vez desde la app y queda en la
  base (asistente_config), nunca en el repositorio, que es público.
"""
import base64
import io
import re
from datetime import date
from xml.sax.saxutils import escape

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

router = APIRouter()

CLAVE_FIRMA = "firma_imagen"
MAX_FIRMA_BYTES = 8 * 1024 * 1024
ANCHO_FIRMA_PX = 900

# Lo que más pide. Las mismas palabras que escribe en el papel.
PRESETS = [
    {"id": "analisis", "texto": "Solicitar: análisis acústico de la voz / laboratorio de la voz"},
    {"id": "sesiones", "texto": "Solicitar: 8 sesiones de fonoaudiología"},
    {"id": "orl", "texto": "Solicitar: consulta con otorrinolaringología"},
    {"id": "videolaringo", "texto": "Solicitar: videolaringoscopía / estroboscopía laríngea"},
]


# ─── Firma ───────────────────────────────────────────────────────────

def limpiar_firma(data: bytes) -> bytes:
    """Imagen de la firma → PNG con fondo transparente, recortado a la tinta y achicado.
    El blanco (y casi blanco) pasa a transparente para que quede limpia sobre el pedido."""
    from PIL import Image
    if not data or len(data) > MAX_FIRMA_BYTES:
        raise ValueError("La imagen de la firma está vacía o es muy grande (máximo 8 MB).")
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception:
        raise ValueError("No pude abrir la imagen de la firma (usá PNG o JPG).")
    im = im.convert("RGBA")
    # Primero se achica (una foto de 6000 px tarda y ocupa memoria en el servidor).
    im.thumbnail((ANCHO_FIRMA_PX * 2, ANCHO_FIRMA_PX * 2), Image.LANCZOS)
    from PIL import ImageChops
    r, g, b, a = im.split()
    claro = ImageChops.darker(ImageChops.darker(r, g), b)  # el canal más oscuro de cada punto
    # ≥235 transparente; 200–235 se desvanece (borde suave); <200 tinta.
    opacidad = claro.point(lambda v: 0 if v >= 235 else (255 if v < 200 else int(255 * (235 - v) / 35)))
    im.putalpha(ImageChops.multiply(a, opacidad))
    caja = im.getchannel("A").point(lambda v: 255 if v > 20 else 0).getbbox()
    if not caja:
        raise ValueError("La imagen no tiene trazo de firma (está en blanco).")
    im = im.crop(caja)
    if im.width > ANCHO_FIRMA_PX:
        im = im.resize((ANCHO_FIRMA_PX, max(1, round(im.height * ANCHO_FIRMA_PX / im.width))), Image.LANCZOS)
    out = io.BytesIO()
    im.save(out, "PNG", optimize=True)
    return out.getvalue()


def _cfg():
    from asistente import config_guardar, config_leer
    return config_leer, config_guardar


def firma_guardada() -> bytes:
    leer, _ = _cfg()
    v = leer(CLAVE_FIRMA) or {}
    try:
        return base64.b64decode(v.get("png_b64") or "") if isinstance(v, dict) else b""
    except Exception:
        return b""


# ─── Contenido del pedido ────────────────────────────────────────────

def motivo_propuesto(anamnesis: dict) -> str:
    """Motivo por reglas fijas: lo que dice la anamnesis, sin interpretar."""
    a = anamnesis or {}
    partes = []
    m = (a.get("motivo_consulta") or a.get("motivo") or "").strip().rstrip(".")
    if m:
        partes.append(f"Motivo de consulta: {m}")
    d = (a.get("diagnostico_orl") or "").strip().rstrip(".")
    if d:
        partes.append(f"Diagnóstico ORL: {d}")
    return ". ".join(partes) + ("." if partes else "")


def limpiar_items(items) -> list:
    """Líneas del pedido: sin vacías ni repetidas, máximo 8, 200 caracteres cada una."""
    out = []
    for x in items or []:
        t = re.sub(r"\s+", " ", str(x or "")).strip()[:200]
        if t and t not in out:
            out.append(t)
    return out[:8]


def es_fonoar(centro) -> bool:
    return (centro or "").startswith("fonoar")


def pdf_pedido(paciente: dict, items: list, motivo: str, firma_png: bytes, profesional: dict,
               fecha: date = None) -> bytes:
    """PDF A5 del pedido, con la firma y el bloque de sello."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A5
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from firma_profesional import limpiar_nombre, limpiar_titulo
    items = limpiar_items(items)
    if not items:
        raise ValueError("El pedido no tiene ninguna línea.")
    if not firma_png:
        raise ValueError("Falta tu firma: cargala una vez y queda guardada.")
    fecha = fecha or date.today()
    nombre_prof = limpiar_nombre(profesional.get("nombre"))
    titulo = limpiar_titulo(profesional.get("titulo"))
    matricula = (profesional.get("matricula") or "").strip()

    st = {
        "enc": ParagraphStyle("enc", fontName="Helvetica-Bold", fontSize=12, leading=15),
        "sub": ParagraphStyle("sub", fontName="Helvetica", fontSize=9, leading=12, textColor=colors.HexColor("#475569")),
        "txt": ParagraphStyle("txt", fontName="Helvetica", fontSize=10.5, leading=14),
        "item": ParagraphStyle("item", fontName="Helvetica", fontSize=11, leading=16, leftIndent=4),
        "sello": ParagraphStyle("sello", fontName="Helvetica-Bold", fontSize=9, leading=11, alignment=1),
        "sello2": ParagraphStyle("sello2", fontName="Helvetica", fontSize=8.5, leading=10.5, alignment=1),
    }
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A5, leftMargin=14 * mm, rightMargin=14 * mm,
                            topMargin=14 * mm, bottomMargin=14 * mm,
                            title="Pedido", author=nombre_prof)
    story = [
        Paragraph(escape(nombre_prof), st["enc"]),
        Paragraph(escape(" · ".join(x for x in (titulo, matricula) if x)), st["sub"]),
        Spacer(1, 8 * mm),
        Paragraph(f"Fecha: {fecha.strftime('%d/%m/%Y')}", st["txt"]),
        Paragraph(f"Paciente: {escape(paciente.get('nombre') or '')}"
                  + (f" · DNI {escape(str(paciente['dni']))}" if paciente.get("dni") else ""), st["txt"]),
        Spacer(1, 6 * mm),
    ]
    story += [Paragraph(escape(x), st["item"]) for x in items]
    if (motivo or "").strip():
        story += [Spacer(1, 5 * mm), Paragraph(escape(motivo.strip()[:600]), st["txt"])]
    story.append(Spacer(1, 14 * mm))

    from PIL import Image as PILImage
    w_px, h_px = PILImage.open(io.BytesIO(firma_png)).size
    escala = min(42 * mm / max(w_px, 1), 22 * mm / max(h_px, 1))  # entra en 42 × 22 mm sin deformarse
    ancho, alto = w_px * escala, h_px * escala
    sello = Table([[Image(io.BytesIO(firma_png), width=ancho, height=alto)],
                   [Paragraph(escape(nombre_prof), st["sello"])],
                   [Paragraph(escape(titulo), st["sello2"])],
                   [Paragraph(escape(matricula), st["sello2"])]],
                  colWidths=[58 * mm], hAlign="RIGHT")
    sello.setStyle(TableStyle([
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("LINEABOVE", (0, 1), (-1, 1), 0.6, colors.HexColor("#1e3a8a")),
        ("BOX", (0, 1), (-1, -1), 0.8, colors.HexColor("#1e3a8a")),
        ("TOPPADDING", (0, 1), (-1, -1), 1.5), ("BOTTOMPADDING", (0, 1), (-1, -1), 1.5),
    ]))
    story.append(sello)
    doc.build(story)
    return buf.getvalue()


# ─── Endpoints ───────────────────────────────────────────────────────

def _paciente(pid: str) -> dict:
    from api_clinica import supabase
    filas = supabase.table("pacientes").select("id, nombre_completo, dni, centro, tipo_atencion") \
        .eq("id", pid).execute().data or []
    if not filas:
        raise HTTPException(404, "Paciente inexistente")
    return filas[0]


def _anamnesis(pid: str) -> dict:
    from api_clinica import supabase
    try:
        filas = supabase.table("anamnesis").select("motivo_consulta, diagnostico_orl, fecha") \
            .eq("paciente_id", pid).order("fecha", desc=True).limit(1).execute().data or []
    except Exception:
        filas = []
    return filas[0] if filas else {}


@router.get("/api/pedidos/firma")
def estado_firma():
    leer, _ = _cfg()
    v = leer(CLAVE_FIRMA) or {}
    return {"cargada": bool(isinstance(v, dict) and v.get("png_b64")),
            "actualizada": (v or {}).get("actualizada") if isinstance(v, dict) else None}


@router.post("/api/pedidos/firma")
async def subir_firma(archivo: UploadFile = File(...)):
    try:
        png = limpiar_firma(await archivo.read())
    except ValueError as e:
        raise HTTPException(400, str(e))
    _, guardar = _cfg()
    if not guardar(CLAVE_FIRMA, {"png_b64": base64.b64encode(png).decode(),
                                 "actualizada": date.today().isoformat()}):
        raise HTTPException(500, "No pude guardar la firma. Probá de nuevo.")
    return {"ok": True, "cargada": True}


@router.get("/api/pedidos/firma/vista")
def ver_firma():
    png = firma_guardada()
    if not png:
        raise HTTPException(404, "Sin firma cargada")
    return Response(png, media_type="image/png", headers={"Cache-Control": "no-store"})


@router.get("/api/pedidos/{pid}/sugerencia")
def sugerencia(pid: str):
    p = _paciente(pid)
    return {"presets": PRESETS, "motivo": motivo_propuesto(_anamnesis(pid)),
            "fonoar": es_fonoar(p.get("centro")), "firma_cargada": bool(firma_guardada())}


class Pedido(BaseModel):
    items: list = []
    motivo: str = ""
    fecha: str = ""


@router.post("/api/pedidos/{pid}/pdf")
def generar(pid: str, pedido: Pedido):
    p = _paciente(pid)
    try:
        f = date.fromisoformat(pedido.fecha) if pedido.fecha else None
    except ValueError:
        raise HTTPException(400, "Fecha inválida (usá AAAA-MM-DD)")
    from reportes_sesion import firma_profesional
    try:
        pdf = pdf_pedido({"nombre": p.get("nombre_completo"), "dni": p.get("dni")}, pedido.items,
                         pedido.motivo, firma_guardada(), firma_profesional(), f)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": 'inline; filename="pedido.pdf"', "Cache-Control": "no-store"})
