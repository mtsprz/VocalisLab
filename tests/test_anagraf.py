"""Lector de informes ANAGRAF (server_api/anagraf.py).

Todos los informes de estas pruebas son INVENTADOS: mismo formato que un
informe ANAGRAF real, con nombres y valores ficticios. Se prueba campo por
campo que cada valor leído sea exactamente el impreso, en los tres formatos de
texto que dan los lectores de PDF (pypdf, pymupdf y una fila por línea).
"""
import os
import re
import sys
from datetime import date

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server_api"))

import anagraf as A  # noqa: E402

HOY = date(2026, 12, 17)
PACIENTE = "Lucía Prueba Inventada"

# (etiqueta, valor impreso, unidad, referencia impresa)
TABLA = [
    ("F0", "212", "Hz", "100/150 (masc) 200/250 (fem)"),
    ("Et", "41", "dB", "> 20"),
    ("F1", "812", "Hz", "700/800"),
    ("F2", "1502", "Hz", "1100/1400"),
    ("F3", "2911", "Hz", "2300/2400"),
    ("F4", "3720", "Hz", "3000/4000"),
    ("B1", "143", "Hz", "<100"),
    ("B2", "96", "Hz", "<150"),
    ("B3", "188", "Hz", "<200"),
    ("B4", "301", "Hz", "<250"),
    ("Jitter", "0.84", "cc", "<1"),
    ("Shimmer", "0.41", "%", "<0.30"),
    ("H/N", "5.02", "dB", ">4"),
]
CLAVE = {"F0": "f0", "Et": "et", "F1": "f1", "F2": "f2", "F3": "f3", "F4": "f4",
         "B1": "b1", "B2": "b2", "B3": "b3", "B4": "b4", "Jitter": "jitter",
         "Shimmer": "shimmer", "H/N": "hn"}


def _filas(tabla=TABLA, solicitado=True, fecha="03-12-26", nombre="Prueba Inventada Lucía"):
    """El informe como lista de filas (una por línea, como pdftotext -layout)."""
    cab = ["Análisis acústico de la voz",
           f"Apellido y nombre: {nombre}",
           f"Fecha del estudio: {fecha}"]
    if solicitado:
        cab.append("Solicitado por: Lic. Profesional Ficticia")
    cab += ["Análisis realizado en cabina sonoamortiguada, con el programa ANAGRAF",
            "Análisis Acústico de Señales de Habla",
            "vocal A sostenida",
            "Análisis cualitativo:",
            "a- Espectrograma: Se observa energía armónica estable en zona media.",
            "b- Forma de onda: Se observa amplitud regular.",
            "c- Contorno de amplitud: Estable.",
            "d- Contorno de F0: Levemente inestable.",
            "Análisis cuantitativo",
            "valores medidos valores de referencia"]
    cuerpo = [f"{e} {v} {u} {r}".replace("  ", " ") for e, v, u, r in tabla]
    pie = ["Referencias:",
           "F0 frecuencia fundamental", "Et Energía total", "F1 primer formante",
           "B1 ancho de banda del primer formante", "Jitter perturbación de la frecuencia",
           "Shimmer perturbación de la amplitud", "H/N relación de armónicos sobre ruido",
           "Sec- LTAS",
           "Se observa caída de armónicos altos.",
           "Glissando ascendente y descendente con A",
           "Rango tonal de 165 Hz a 410 Hz (adecuado)",
           "Se observa buena energía armónica en los agudos.",
           "Fonetograma de la voz hablada con frase fonéticamente balanceada",
           "Campo vocal: adecuado", "Rango vocal: adecuado", "Rango dinámico: disminuido",
           "CPPS: Adecuado", "F0 habitual: Adecuado",
           "Observaciones y sugerencia:",
           "Las señales analizadas muestran alteraciones leves. Se sugiere repetir el estudio.",
           "Ante cualquier consulta sobre el presente estudio no dude en comunicarse al 221 000-0000",
           "Lic. Profesional Ficticia"]
    return cab + cuerpo + pie


def estilo_layout(filas):
    return "\n".join(filas)


def estilo_pypdf(filas):
    # Casi una palabra por línea y "H/ N" partido, como sale de pypdf.
    t = "\n".join(w for f in filas for w in f.split(" "))
    return t.replace("H/N", "H/ N")


def estilo_pymupdf(filas):
    # Valor y referencia en líneas separadas, con espacios de ancho cero.
    out = []
    for f in filas:
        m = re.match(r"^(F0|Et|F[1-4]|B[1-4]|Jitter|Shimmer|H/N) (\S+ \S+) (.*)$", f)
        if m:
            out += ["\u200b" + m.group(1), m.group(2) + "\u200b", "\u200b" + m.group(3)]
        else:
            out.append(f + "\u200b")
    return "\n".join(out)


ESTILOS = {"layout": estilo_layout, "pypdf": estilo_pypdf, "pymupdf": estilo_pymupdf}


# ─── Campo por campo ────────────────────────────────────────────────────

@pytest.mark.parametrize("estilo", list(ESTILOS))
def test_cada_valor_es_exactamente_el_impreso(estilo):
    texto = ESTILOS[estilo](_filas())
    r = A.leer_anagraf(texto, PACIENTE, hoy=HOY)
    assert r["es_anagraf"] is True
    assert len(r["metricas"]) == len(TABLA)
    for etiqueta, valor, unidad, ref in TABLA:
        c = r["metricas"][CLAVE[etiqueta]]
        assert c["estado"] == A.LEIDO, (etiqueta, c["motivo"])
        assert c["valor_texto"] == valor
        assert c["valor"] == float(valor)
        assert c["unidad"] == unidad
        assert c["referencia"] == ref
        # El valor sale del texto fuente, junto a su etiqueta.
        plano = A.normalizar(texto)
        assert re.search(A._patron_etiqueta(etiqueta) + r"\s*" + re.escape(valor) + r"\s*" + re.escape(unidad), plano)
    assert r["avisos"] == []


@pytest.mark.parametrize("estilo", list(ESTILOS))
def test_encabezado_y_textos(estilo):
    r = A.leer_anagraf(ESTILOS[estilo](_filas()), PACIENTE, hoy=HOY)
    assert r["fecha"] == {"valor": "2026-12-03", "texto": "03-12-26", "estado": A.LEIDO, "motivo": ""}
    assert r["coincide_paciente"] == "coincide"
    assert r["solicitado_por"] == "Lic. Profesional Ficticia"
    assert r["cualitativo"] == {
        "espectrograma": "Se observa energía armónica estable en zona media",
        "forma_de_onda": "Se observa amplitud regular",
        "contorno_amplitud": "Estable",
        "contorno_f0": "Levemente inestable",
    }
    assert r["ltas"] == "Se observa caída de armónicos altos"
    assert r["rango_tonal"]["min_hz"] == 165 and r["rango_tonal"]["max_hz"] == 410
    assert r["rango_tonal"]["calificacion"] == "adecuado" and r["rango_tonal"]["estado"] == A.LEIDO
    assert r["glissando"] == "Se observa buena energía armónica en los agudos"
    assert r["fonetograma"] == {"campo_vocal": "adecuado", "rango_vocal": "adecuado",
                                "rango_dinamico": "disminuido", "cpps": "Adecuado",
                                "f0_habitual": "Adecuado"}
    assert r["conclusion"] == ("Las señales analizadas muestran alteraciones leves. "
                               "Se sugiere repetir el estudio")


def test_nunca_devuelve_el_nombre_del_paciente():
    r = A.leer_anagraf(estilo_layout(_filas()), PACIENTE, hoy=HOY)
    plano = repr(r)
    for parte in ("Lucía", "Lucia", "Inventada"):
        assert parte not in plano
    metrics, cross = A.para_guardar(r)
    assert "Inventada" not in repr(metrics) + repr(cross)


def test_fuera_de_referencia_solo_con_limites_simples():
    r = A.leer_anagraf(estilo_layout(_filas()), hoy=HOY)
    m = r["metricas"]
    assert m["et"]["fuera_de_referencia"] is False      # 41 con "> 20"
    assert m["b1"]["fuera_de_referencia"] is True       # 143 con "<100"
    assert m["b2"]["fuera_de_referencia"] is False      # 96 con "<150"
    assert m["jitter"]["fuera_de_referencia"] is False  # 0.84 con "<1"
    assert m["shimmer"]["fuera_de_referencia"] is True  # 0.41 con "<0.30"
    assert m["hn"]["fuera_de_referencia"] is False      # 5.02 con ">4"
    for k in ("f0", "f1", "f2", "f3", "f4"):            # referencias con rangos o por sexo
        assert m[k]["fuera_de_referencia"] is None


# ─── Casos dudosos y no leídos ──────────────────────────────────────────

def _con(etiqueta, valor=None, unidad=None, ref=None):
    t = []
    for e, v, u, r in TABLA:
        if e == etiqueta:
            t.append((e, v if valor is None else valor, u if unidad is None else unidad, r if ref is None else ref))
        else:
            t.append((e, v, u, r))
    return t


@pytest.mark.parametrize("estilo", list(ESTILOS))
def test_valor_imposible_queda_dudoso_y_no_se_guarda(estilo):
    r = A.leer_anagraf(ESTILOS[estilo](_filas(_con("B3", valor="1987"))), hoy=HOY)
    c = r["metricas"]["b3"]
    assert c["estado"] == A.DUDOSO and c["valor_texto"] == "1987"
    assert "fuera de lo posible" in c["motivo"]
    assert c["fuera_de_referencia"] is None
    assert any(a.startswith("B3 dudoso") for a in r["avisos"])
    _, cross = A.para_guardar(r)
    assert "valor" not in cross["anagraf"]["b3"]
    # Confirmado o corregido por el profesional, sí se guarda.
    _, cross = A.para_guardar(r, {"b3": 224})
    assert cross["anagraf"]["b3"]["valor"] == 224 and cross["anagraf"]["b3"]["estado"] == "corregido"
    assert cross["anagraf"]["b3"]["valor_impreso"] == "1987"
    _, cross = A.para_guardar(r, {"b3": 1987})
    assert cross["anagraf"]["b3"]["estado"] == "confirmado"


def test_unidad_distinta_queda_dudosa():
    r = A.leer_anagraf(estilo_layout(_filas(_con("Jitter", unidad="%"))), hoy=HOY)
    c = r["metricas"]["jitter"]
    assert c["estado"] == A.DUDOSO and "unidad % en lugar de cc" in c["motivo"]


def test_falta_unidad_queda_dudosa():
    tabla = [(e, v, "" if e == "F2" else u, r) for e, v, u, r in TABLA]
    r = A.leer_anagraf(estilo_layout(_filas(tabla)), hoy=HOY)
    assert r["metricas"]["f2"]["estado"] == A.DUDOSO
    assert "unidad ausente" in r["metricas"]["f2"]["motivo"]


def test_etiqueta_repetida_queda_dudosa():
    tabla = list(TABLA) + [("F1", "640", "Hz", "700/800")]
    r = A.leer_anagraf(estilo_layout(_filas(tabla)), hoy=HOY)
    assert r["metricas"]["f1"]["estado"] == A.DUDOSO
    assert "más de una vez" in r["metricas"]["f1"]["motivo"]


@pytest.mark.parametrize("estilo", list(ESTILOS))
def test_fila_faltante_no_se_lee_ni_se_inventa(estilo):
    tabla = [f for f in TABLA if f[0] != "Shimmer"]
    r = A.leer_anagraf(ESTILOS[estilo](_filas(tabla)), hoy=HOY)
    c = r["metricas"]["shimmer"]
    assert c["estado"] == A.NO_LEIDO and c["valor"] is None
    # La fila vecina sigue leyéndose bien, con su referencia completa.
    assert r["metricas"]["jitter"]["referencia"] == "<1"
    assert r["metricas"]["hn"]["valor_texto"] == "5.02"
    metrics, cross = A.para_guardar(r)
    assert cross["anagraf"]["shimmer"] == {"etiqueta": "Shimmer", "estado": A.NO_LEIDO, "motivo": "no figura en la tabla"}
    # Cargado a mano por el profesional.
    _, cross = A.para_guardar(r, {"shimmer": 0.33})
    assert cross["anagraf"]["shimmer"]["estado"] == "cargado_a_mano"


def test_etiqueta_sin_numero_no_se_lee():
    tabla = [(e, "--" if e == "F4" else v, u, r) for e, v, u, r in TABLA]
    r = A.leer_anagraf(estilo_layout(_filas(tabla)), hoy=HOY)
    assert r["metricas"]["f4"]["estado"] == A.NO_LEIDO
    assert r["metricas"]["f4"]["motivo"] == "la etiqueta aparece pero sin número"


def test_coma_decimal():
    r = A.leer_anagraf(estilo_layout(_filas(_con("Shimmer", valor="0,41"))), hoy=HOY)
    c = r["metricas"]["shimmer"]
    assert c["estado"] == A.LEIDO and c["valor"] == 0.41 and c["valor_texto"] == "0,41"


def test_punto_de_miles_no_pasa_como_valor():
    r = A.leer_anagraf(estilo_layout(_filas(_con("F2", valor="1.502"))), hoy=HOY)
    assert r["metricas"]["f2"]["estado"] == A.DUDOSO


def test_glosario_sin_tabla_no_da_valores():
    filas = [f for f in _filas() if not re.match(r"^(F0|Et|F[1-4]|B[1-4]|Jitter|Shimmer|H/N) \d", f)]
    r = A.leer_anagraf(estilo_layout(filas), hoy=HOY)
    assert all(c["estado"] == A.NO_LEIDO for c in r["metricas"].values())


def test_sin_solicitado_por():
    r = A.leer_anagraf(estilo_pymupdf(_filas(solicitado=False)), PACIENTE, hoy=HOY)
    assert r["solicitado_por"] is None
    assert r["fecha"]["valor"] == "2026-12-03"
    assert all(c["estado"] == A.LEIDO for c in r["metricas"].values())


@pytest.mark.parametrize("fecha,estado", [("31-02-26", A.NO_LEIDO), ("", A.NO_LEIDO),
                                          ("03-01-27", A.DUDOSO), ("03/12/2026", A.LEIDO)])
def test_fecha(fecha, estado):
    r = A.leer_anagraf(estilo_layout(_filas(fecha=fecha)), hoy=HOY)
    assert r["fecha"]["estado"] == estado
    if estado == A.NO_LEIDO:
        assert r["fecha"]["valor"] is None
        assert any(a.startswith("Fecha del estudio") for a in r["avisos"])


@pytest.mark.parametrize("nombre,esperado", [
    ("Prueba Inventada Lucía", "coincide"),
    ("PRUEBA, Lucia", "coincide"),
    ("Otra Persona", "no_coincide"),
    ("Prueba Mario", "dudoso"),
])
def test_comparar_nombre(nombre, esperado):
    r = A.leer_anagraf(estilo_layout(_filas(nombre=nombre)), PACIENTE, hoy=HOY)
    assert r["coincide_paciente"] == esperado


def test_sin_paciente_no_compara():
    assert A.leer_anagraf(estilo_layout(_filas()), None, hoy=HOY)["coincide_paciente"] is None


def test_otro_informe_no_es_anagraf():
    r = A.leer_anagraf("Informe Praat\nF0 210 Hz\nJitter 0.5 %", hoy=HOY)
    assert r["es_anagraf"] is False


# ─── Dos lectores que no coinciden ──────────────────────────────────────

def test_lectores_que_no_coinciden_dejan_dudoso():
    a = A.leer_anagraf(estilo_layout(_filas()), hoy=HOY)
    b = A.leer_anagraf(estilo_pypdf(_filas(_con("F0", valor="213"))), hoy=HOY)
    r = A.combinar([a, b])
    assert r["metricas"]["f0"]["estado"] == A.DUDOSO
    assert "no coinciden" in r["metricas"]["f0"]["motivo"]
    assert r["metricas"]["f1"]["estado"] == A.LEIDO


def test_lectores_iguales_no_cambian_nada():
    a = A.leer_anagraf(estilo_layout(_filas()), hoy=HOY)
    b = A.leer_anagraf(estilo_pymupdf(_filas()), hoy=HOY)
    r = A.combinar([a, b])
    assert all(c["estado"] == A.LEIDO for c in r["metricas"].values())
    assert r["lectores"] == 2


# ─── Lo que se guarda ───────────────────────────────────────────────────

def test_para_guardar_solo_hz_en_columnas_de_praat():
    r = A.leer_anagraf(estilo_layout(_filas()), hoy=HOY)
    metrics, cross = A.para_guardar(r)
    assert metrics == {"f0_mean": 212.0, "f1_hz": 812.0, "f2_hz": 1502.0, "f3_hz": 2911.0, "f4_hz": 3720.0}
    assert cross["origen_externo"] == "ANAGRAF"
    assert cross["fecha_estudio"] == "2026-12-03"
    assert cross["anagraf"]["jitter"] == {"etiqueta": "Jitter", "valor": 0.84, "unidad": "cc", "referencia": "<1",
                                          "estado": A.LEIDO, "valor_impreso": "0.84", "fuera_de_referencia": False}
    assert cross["anagraf"]["hn"]["valor"] == 5.02


# ─── PDF real armado en la prueba (sin datos de nadie) ──────────────────

def test_pdf_de_punta_a_punta():
    fitz = pytest.importorskip("fitz")
    doc = fitz.open()
    pag = doc.new_page()
    y = 40
    for fila in _filas():
        pag.insert_text((40, y), fila, fontsize=8)
        y += 11
    data = doc.tobytes()
    r = A.leer_anagraf_pdf(data, PACIENTE, hoy=HOY)
    assert r["es_anagraf"] is True
    for etiqueta, valor, unidad, ref in TABLA:
        c = r["metricas"][CLAVE[etiqueta]]
        assert (c["estado"], c["valor_texto"], c["unidad"], c["referencia"]) == (A.LEIDO, valor, unidad, ref)
    assert r["fecha"]["valor"] == "2026-12-03"


# ─── Endpoints ──────────────────────────────────────────────────────────

def _pdf_inventado():
    fitz = pytest.importorskip("fitz")
    doc = fitz.open()
    pag = doc.new_page()
    y = 40
    for fila in _filas():
        pag.insert_text((40, y), fila, fontsize=8)
        y += 11
    return doc.tobytes()


def _cliente(router):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_endpoint_anagraf_compara_nombre_sin_devolverlo(monkeypatch):
    import io
    data = _pdf_inventado()
    monkeypatch.setattr(A, "_nombre_paciente", lambda pid: PACIENTE if pid == "p1" else "")
    d = _cliente(A.router).post("/api/analisis-externo/anagraf", data={"paciente_id": "p1"},
                                files={"archivo": ("x.pdf", io.BytesIO(data), "application/pdf")}).json()
    assert d["ok"] is True and d["coincide_paciente"] == "coincide"
    assert d["metricas"]["jitter"]["valor_texto"] == "0.84"
    assert "Inventada" not in repr(d)


def test_ocr_nunca_manda_un_anagraf_al_modelo(monkeypatch):
    import io
    import externo_ocr as EO
    monkeypatch.setenv("GEMINI_API_KEY", "clave")

    def no_llamar(*a, **k):
        raise AssertionError("un informe ANAGRAF no se manda a ningún modelo")
    monkeypatch.setattr(EO, "_gemini_extract", no_llamar)
    monkeypatch.setattr(EO, "_vision_extract", no_llamar)
    d = _cliente(EO.router).post("/api/analisis-externo/ocr",
                                 files={"archivo": ("x.pdf", io.BytesIO(_pdf_inventado()), "application/pdf")}).json()
    assert d["ok"] is False and d["es_anagraf"] is True


def test_guardar_analisis_con_fecha_del_estudio(monkeypatch):
    import api_clinica as AC
    guardado = {}
    monkeypatch.setattr(AC, "_db_insert", lambda tabla, data: guardado.update(data) or data)
    c = _cliente(AC.router)
    r = c.post("/api/analisis_acusticos", data={"paciente_id": "p1", "metrics_json": '{"f0_mean": 212}',
                                                 "modo": "externo", "fecha": "2026-12-03"})
    assert r.status_code == 200 and guardado["fecha"] == "2026-12-03T12:00:00-03:00"
    guardado.clear()
    c.post("/api/analisis_acusticos", data={"paciente_id": "p1"})
    assert "fecha" not in guardado
    assert c.post("/api/analisis_acusticos", data={"paciente_id": "p1", "fecha": "03-12-26"}).status_code == 400


def _guardar(monkeypatch, **form):
    import io
    import api_clinica as AC
    guardado = {}
    monkeypatch.setattr(AC, "_db_insert", lambda tabla, data: guardado.update(data) or data)
    monkeypatch.setattr(A, "_nombre_paciente", lambda pid: form.pop("_nombre", PACIENTE))
    data = form.pop("_pdf", None) or _pdf_inventado()
    r = _cliente(A.router).post("/api/analisis-externo/anagraf/guardar", data=dict({"paciente_id": "p1"}, **form),
                                files={"archivo": ("x.pdf", io.BytesIO(data), "application/pdf")})
    return r, guardado


def test_guardar_anagraf_revisado(monkeypatch):
    r, g = _guardar(monkeypatch, confirmados_json='{"f2": "1500"}')
    assert r.status_code == 200, r.text
    assert g["modo"] == "externo" and g["fecha"] == "2026-12-03T12:00:00-03:00"
    assert g["f0_mean"] == 212.0 and g["f2_hz"] == 1500.0 and g["jitter_local_pct"] is None
    cc = g["cross_check"]
    assert cc["origen_externo"] == "ANAGRAF" and cc["lector"] == "reglas fijas, sin IA"
    assert cc["anagraf"]["f2"]["estado"] == "corregido" and cc["anagraf"]["f2"]["valor_impreso"] == "1502"
    assert cc["anagraf"]["jitter"]["valor"] == 0.84 and cc["anagraf"]["jitter"]["unidad"] == "cc"
    assert "Inventada" not in repr(g)


def _pdf_de(filas):
    fitz = pytest.importorskip("fitz")
    doc = fitz.open()
    pag = doc.new_page()
    y = 40
    for fila in filas:
        pag.insert_text((40, y), fila, fontsize=8)
        y += 11
    return doc.tobytes()


def test_guardar_se_niega_con_dudosos_sin_revisar(monkeypatch):
    pdf = _pdf_de(_filas(_con("B3", valor="1987"), fecha=""))
    r, g = _guardar(monkeypatch, _pdf=pdf)
    assert r.status_code == 400 and g == {}
    assert "la fecha del estudio" in r.json()["detail"] and "confirmar o corregir B3" in r.json()["detail"]
    # Revisado: B3 corregido y fecha cargada a mano.
    r, g = _guardar(monkeypatch, _pdf=pdf, confirmados_json='{"b3": 224}', fecha="2026-12-03")
    assert r.status_code == 200 and g["cross_check"]["anagraf"]["b3"]["valor"] == 224.0
    assert g["cross_check"]["anagraf"]["b3"]["estado"] == "corregido"
    # O dejado afuera a propósito.
    r, g = _guardar(monkeypatch, _pdf=pdf, confirmados_json='{"b3": null}', fecha="2026-12-03")
    assert r.status_code == 200 and g["cross_check"]["anagraf"]["b3"]["estado"] == "omitido"
    assert "valor" not in g["cross_check"]["anagraf"]["b3"]


def test_guardar_pide_confirmar_paciente_si_no_coincide(monkeypatch):
    r, g = _guardar(monkeypatch, _nombre="Otra Persona")
    assert r.status_code == 400 and "este paciente" in r.json()["detail"] and g == {}
    r, g = _guardar(monkeypatch, _nombre="Otra Persona", paciente_confirmado="si")
    assert r.status_code == 200


def test_guardar_rechaza_valor_que_no_es_numero(monkeypatch):
    r, g = _guardar(monkeypatch, confirmados_json='{"f0": "doscientos"}')
    assert r.status_code == 400 and g == {}
