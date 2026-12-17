"""Pedido firmado (server_api/pedidos.py). Solo datos y una firma inventados."""
import io
import os
import sys
from datetime import date

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server_api"))

import pedidos as PD  # noqa: E402


def _firma_inventada(fondo=(255, 255, 255, 255)) -> bytes:
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (1600, 600), fondo)
    d = ImageDraw.Draw(im)
    d.line([(300, 400), (600, 150), (900, 420), (1200, 180)], fill=(20, 40, 160, 255), width=14)
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


def test_firma_queda_sin_fondo_recortada_y_chica():
    from PIL import Image
    png = PD.limpiar_firma(_firma_inventada())
    im = Image.open(io.BytesIO(png))
    assert im.mode == "RGBA"
    assert im.width <= PD.ANCHO_FIRMA_PX
    # Recortada al trazo: mucho menos alta que la original.
    assert im.height < 400
    # Las esquinas (fondo) quedan transparentes y el trazo no.
    assert im.getpixel((0, 0))[3] == 0
    assert im.getchannel("A").getextrema()[1] == 255


def test_firma_en_jpg_sin_transparencia_tambien():
    from PIL import Image
    buf = io.BytesIO()
    Image.open(io.BytesIO(_firma_inventada())).convert("RGB").save(buf, "JPEG")
    im = Image.open(io.BytesIO(PD.limpiar_firma(buf.getvalue())))
    assert im.getpixel((0, 0))[3] == 0


def test_firma_invalida_se_rechaza():
    from PIL import Image
    blanco = io.BytesIO()
    Image.new("RGB", (200, 100), (255, 255, 255)).save(blanco, "PNG")
    for malo in (b"", b"no es una imagen", blanco.getvalue()):
        with pytest.raises(ValueError):
            PD.limpiar_firma(malo)


def test_motivo_sale_de_la_anamnesis_tal_cual():
    assert PD.motivo_propuesto({"motivo_consulta": "Disfonía", "diagnostico_orl": "hiperfunción."}) == \
        "Motivo de consulta: Disfonía. Diagnóstico ORL: hiperfunción."
    assert PD.motivo_propuesto({"motivo_consulta": "Fatiga vocal"}) == "Motivo de consulta: Fatiga vocal."
    assert PD.motivo_propuesto({}) == ""
    assert PD.motivo_propuesto(None) == ""


def test_lineas_del_pedido():
    assert PD.limpiar_items(["  Solicitar:   análisis ", "", None, "Solicitar: análisis"]) == ["Solicitar: análisis"]
    assert len(PD.limpiar_items([f"línea {i}" for i in range(20)])) == 8
    assert [p["texto"] for p in PD.PRESETS][0] == "Solicitar: análisis acústico de la voz / laboratorio de la voz"


def test_fonoar_va_en_papel():
    assert PD.es_fonoar("fonoar_la_plata")
    for c in ("due_brandsen", "virtual", "otro", None):
        assert not PD.es_fonoar(c)


PROF = {"nombre": "Lic. Matias Perez", "titulo": "Lic. en Fonoaudiología", "matricula": "M.P. 7276"}


def _texto_pdf(pdf: bytes) -> str:
    import fitz
    d = fitz.open(stream=pdf, filetype="pdf")
    return "\n".join(p.get_text() for p in d), sum(len(p.get_images()) for p in d)


def test_pdf_lleva_lo_pedido_firma_y_sello():
    firma = PD.limpiar_firma(_firma_inventada())
    pdf = PD.pdf_pedido({"nombre": "Paciente Inventado", "dni": "99888777"},
                        ["Solicitar: análisis acústico de la voz / laboratorio de la voz",
                         "Solicitar: 8 sesiones de fonoaudiología"],
                        "Motivo de consulta: disfonía.", firma, PROF, date(2026, 12, 17))
    assert pdf.startswith(b"%PDF")
    txt, imagenes = _texto_pdf(pdf)
    for esperado in ("Fecha: 17/12/2026", "Paciente: Paciente Inventado · DNI 99888777",
                     "Solicitar: análisis acústico de la voz / laboratorio de la voz",
                     "Solicitar: 8 sesiones de fonoaudiología", "Motivo de consulta: disfonía.",
                     "Fonoaudiólogo", "M.P. 7276"):
        assert esperado in txt, esperado
    assert imagenes >= 1  # la firma
    # Nunca «Lic.»: todavía no es licenciado.
    assert "Lic" not in txt


def test_pdf_sin_firma_o_sin_lineas_no_se_arma():
    firma = PD.limpiar_firma(_firma_inventada())
    with pytest.raises(ValueError, match="firma"):
        PD.pdf_pedido({"nombre": "X"}, ["Solicitar: algo"], "", b"", PROF)
    with pytest.raises(ValueError, match="línea"):
        PD.pdf_pedido({"nombre": "X"}, ["", "  "], "", firma, PROF)


# ─── Endpoints (base y configuración falsas) ────────────────────────

class _Q:
    def __init__(self, filas):
        self.filas = filas

    def select(self, *_):
        return self

    def eq(self, k, v):
        self.filas = [f for f in self.filas if f.get(k) == v]
        return self

    def order(self, *_, **__):
        return self

    def limit(self, _):
        return self

    def execute(self):
        return type("R", (), {"data": self.filas})()


class _SB:
    def __init__(self, tablas):
        self.tablas = tablas

    def table(self, t):
        return _Q(list(self.tablas.get(t, [])))


@pytest.fixture
def cliente(monkeypatch):
    import api_clinica
    import asistente
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    config = {}
    monkeypatch.setattr(asistente, "config_leer", lambda k, d=None: config.get(k, d))
    monkeypatch.setattr(asistente, "config_guardar", lambda k, v: config.__setitem__(k, v) or True)
    monkeypatch.setattr(api_clinica, "supabase", _SB({
        "pacientes": [{"id": "p1", "nombre_completo": "Paciente Inventado", "dni": "", "centro": "virtual"},
                      {"id": "p2", "nombre_completo": "Otro Inventado", "centro": "fonoar_la_plata"}],
        "anamnesis": [{"paciente_id": "p1", "motivo_consulta": "Disfonía", "diagnostico_orl": "hiperfunción"}],
    }))
    app = FastAPI()
    app.include_router(PD.router)
    return TestClient(app), config


def test_endpoints_de_punta_a_punta(cliente):
    c, config = cliente
    s = c.get("/api/pedidos/p1/sugerencia").json()
    assert s["fonoar"] is False and s["firma_cargada"] is False
    assert s["motivo"] == "Motivo de consulta: Disfonía. Diagnóstico ORL: hiperfunción."
    assert c.get("/api/pedidos/p2/sugerencia").json()["fonoar"] is True
    # Sin firma no hay pedido.
    r = c.post("/api/pedidos/p1/pdf", json={"items": ["Solicitar: algo"]})
    assert r.status_code == 400 and "firma" in r.json()["detail"]
    # Firma: se limpia y se guarda en la configuración privada.
    r = c.post("/api/pedidos/firma", files={"archivo": ("f.png", _firma_inventada(), "image/png")})
    assert r.json() == {"ok": True, "cargada": True}
    assert config[PD.CLAVE_FIRMA]["png_b64"]
    assert c.get("/api/pedidos/firma").json()["cargada"] is True
    assert c.get("/api/pedidos/firma/vista").headers["content-type"] == "image/png"
    r = c.post("/api/pedidos/p1/pdf", json={"items": ["Solicitar: análisis acústico de la voz / laboratorio de la voz"],
                                            "motivo": "Motivo de consulta: Disfonía.", "fecha": "2026-12-17"})
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    txt, _ = _texto_pdf(r.content)
    assert "Paciente: Paciente Inventado" in txt and "17/12/2026" in txt
    assert c.post("/api/pedidos/p1/pdf", json={"items": ["x"], "fecha": "17-12"}).status_code == 400
    assert c.get("/api/pedidos/nadie/sugerencia").status_code == 404


def test_firma_mala_devuelve_error_claro(cliente):
    c, config = cliente
    r = c.post("/api/pedidos/firma", files={"archivo": ("f.png", b"nada", "image/png")})
    assert r.status_code == 400 and "imagen" in r.json()["detail"]
    assert PD.CLAVE_FIRMA not in config
