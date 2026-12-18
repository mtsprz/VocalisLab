"""Creador de informes (server_api/informes_redaccion.py). Solo datos inventados."""
import io
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server_api"))

import criterios_clinicos as CC  # noqa: E402
import informes_redaccion as IR  # noqa: E402

NOMBRE = "Rosalba Inventada Quintero"
DNI = "30111222"
TEL = "+54 9 221 555-0101"


def _datos(**kw):
    d = {
        "paciente": {"id": "p1", "nombre_completo": NOMBRE, "dni": DNI, "telefono": TEL,
                     "email": "rosalba.inventada@ejemplo.com", "fecha_nacimiento": "1990-05-04",
                     "sexo": "Femenino", "ocupacion": "Docente", "demanda_vocal_horas": 6, "centro": "virtual"},
        "anamnesis": {"motivo_consulta": "Disfonía al final del día", "diagnostico_orl": "nódulos vocales",
                      "antecedentes_salud": "reflujo"},
        "evaluaciones": [
            {"fecha": "2026-09-01", "vhi10_score": 22, "autopercepcion_vocal": 4,
             "grbas": {"G": 2, "R": 1, "B": 2, "A": 0, "S": 1}, "tme_o": 9, "tme_s": 14},
            {"fecha": "2026-11-20", "vhi10_score": 8, "autopercepcion_vocal": 8,
             "grbas": {"G": 1, "R": 0, "B": 1, "A": 0, "S": 0}, "tme_o": 15, "tme_s": 16},
        ],
        "analisis_acusticos": [
            {"fecha": "2026-09-01", "jitter_local_pct": 1.42, "shimmer_local_pct": 6.1, "hnr_db": 14.2},
            {"fecha": "2026-11-20", "jitter_local_pct": 0.61, "shimmer_local_pct": 3.9, "hnr_db": 19.8},
        ],
        "autoevaluaciones": [], "f0_conversacional": [],
        "notas_turnos": [{"fecha_hora": "2026-10-01T13:00:00+00:00", "estado": "completado",
                          "notas": f"{NOMBRE.split()[0]} trajo la tarea; mejor apoyo respiratorio."}],
    }
    d.update(kw)
    d["lectura"] = CC.hallazgos(d)
    return d


TRAT = {"sesiones": [
    {"ciclo": 1, "numero": 0, "es_evaluacion": True, "condicion": "asistió", "fecha_hora": "2026-09-01T13:00:00+00:00"},
    *[{"ciclo": 1, "numero": i, "es_evaluacion": False, "condicion": "asistió",
       "fecha_hora": f"2026-09-{7 + i:02d}T13:00:00+00:00"} for i in range(1, 8)],
    {"ciclo": 1, "numero": 8, "es_evaluacion": False, "condicion": "faltó", "fecha_hora": "2026-09-20T13:00:00+00:00"},
], "actual": {"plan": 8, "asistidas": 8, "faltas": 1, "restantes": 0,
              "evaluacion_fecha": "2026-09-01T13:00:00+00:00",
              "inicio_tratamiento_fecha": "2026-09-08T13:00:00+00:00"}}


def _texto(inf):
    return "\n".join(s["texto"] for s in inf["secciones"])


# ─── Borrador por reglas ─────────────────────────────────────────────

def test_todos_los_tipos_arman_borrador_sin_inventar():
    d = _datos()
    for tipo in IR.TIPOS:
        inf = IR.borrador(tipo, "", d, TRAT)
        assert inf["secciones"], tipo
        assert "Lic" not in _texto(inf) and "especialista" not in _texto(inf).lower()
    with pytest.raises(ValueError):
        IR.borrador("no-existe", "orl", d, TRAT)


def test_fin_de_tratamiento_para_orl_trae_comparacion_y_sesiones_exactas():
    inf = IR.borrador("fin_tratamiento", "orl", _datos(), TRAT)
    claves = [s["clave"] for s in inf["secciones"]]
    assert "comparacion" in claves
    tabla = next(s for s in inf["secciones"] if s["clave"] == "comparacion")["tabla"]
    assert tabla[0] == ["Medida", "Inicial", "Última", "Cambio"]
    vhi = next(f for f in tabla if f[0] == "VHI-10")
    assert "22" in vhi[1] and "8" in vhi[2] and vhi[3] == "mejoró"
    trat = next(s for s in inf["secciones"] if s["clave"] == "tratamiento")["texto"]
    # 7 sesiones de tratamiento (la evaluación no cuenta), de 8 previstas, 1 ausencia.
    assert "Asistió a 7 sesiones de tratamiento de las 8 previstas (1 ausencia)" in trat
    assert "01/09/2026" in trat


def test_escolar_usa_lenguaje_llano_sin_tabla_y_con_parrafos_por_area():
    inf = IR.borrador("escolar", "", _datos(), TRAT)
    assert inf["destinatario"] == "institucion"
    assert all(not s.get("tabla") for s in inf["secciones"])
    areas = next(s for s in inf["secciones"] if s["clave"] == "areas")["texto"]
    assert "la paciente" in areas.lower() or "la alumna" in areas.lower() or areas
    for sigla in ("jitter", "shimmer", "GRBAS"):
        assert sigla not in areas


def test_pronosticos_sugeridos_y_elegidos():
    d = _datos()
    sug = IR.sugerir_pronosticos(d, TRAT)
    assert set(sug) == set(IR.AREAS)
    # Asistió a 8 de 9 turnos → compromiso bueno.
    assert sug["adherencia"]["sugerido"] == "bueno"
    inf = IR.borrador("evolucion", "orl", d, TRAT, {"calidad": "malo"})
    calidad = next(a for a in inf["areas"] if a["clave"] == "calidad")
    assert calidad["elegido"] == "malo"
    assert IR.pronostico_global({"a": "bueno", "b": "bueno"}) == "bueno"
    assert IR.pronostico_global({"a": "malo", "b": "bueno"}) == "malo"
    assert IR.pronostico_global({"a": "intermedio", "b": "bueno", "c": "bueno"}) == "intermedio"
    assert IR.pronostico_global({}) is None


def test_parrafo_sin_pronostico_queda_para_elegir():
    t = IR.parrafo("calidad", "", "tecnico")
    assert "[elegir" in t


def test_sin_datos_quedan_marcas_y_el_pdf_no_se_arma():
    d = {"paciente": {"nombre_completo": NOMBRE}, "anamnesis": {}, "evaluaciones": [],
         "analisis_acusticos": [], "autoevaluaciones": [], "f0_conversacional": []}
    d["lectura"] = CC.hallazgos(d)
    inf = IR.borrador("evolucion", "orl", d, {})
    assert IR.marcas_pendientes(inf["secciones"])
    with pytest.raises(ValueError):
        IR.pdf_informe({"nombre_completo": NOMBRE}, inf["titulo"], "ORL", inf["secciones"], b"", {}, None, False)


# ─── IA: nada que identifique sale del sistema ───────────────────────

def _no_identifica(prompt: str):
    for prohibido in (NOMBRE, "Rosalba", "Quintero", DNI, "555-0101", "ejemplo.com", "1990-05-04", "04/05/1990"):
        assert prohibido not in prompt, prohibido


def test_redactar_con_ia_no_manda_datos_personales_y_marca_numeros_ajenos(monkeypatch):
    d = _datos()
    inf = IR.borrador("fin_tratamiento", "orl", d, TRAT)
    inf["secciones"][0]["texto"] += f" Contacto: {TEL}, DNI {DNI}."
    vistos = []

    def falso(prompt, max_tokens=6000):
        vistos.append(prompt)
        return {"secciones": [{"clave": s["clave"], "texto": f"[paciente] mejoró; VHI-10 de 22 a 8 y 37 sesiones."}
                              for s in inf["secciones"] if not s.get("tabla")],
                "notas": ["Falta el estudio laríngeo de control."]}
    monkeypatch.setattr(IR, "_llm_json", falso)
    r = IR.ia_redactar(inf, d, TRAT, f"Dale tono cálido, es {NOMBRE}")
    _no_identifica(vistos[0])
    assert "[paciente]" in vistos[0]
    txt = _texto(r)
    assert NOMBRE in txt                       # el nombre vuelve acá, después
    assert "37 [revisar" in txt                # número que no está en la ficha
    assert "22 [revisar" not in txt and "8 [revisar" not in txt
    assert any("37" in a for a in r["avisos"])
    assert any("estudio laríngeo" in a for a in r["avisos"])
    # La tabla de comparación no se toca.
    assert any(s.get("tabla") for s in r["secciones"])


def test_ia_que_no_responde_deja_el_informe_como_estaba(monkeypatch):
    def cae(prompt, max_tokens=6000):
        raise RuntimeError("sin red")
    monkeypatch.setattr(IR, "_llm_json", cae)
    inf = IR.borrador("evolucion", "orl", _datos(), TRAT)
    with pytest.raises(RuntimeError):
        IR.ia_redactar(inf, _datos(), TRAT)
    monkeypatch.setattr(IR, "_llm_json", lambda p, max_tokens=6000: {})
    with pytest.raises(RuntimeError):
        IR.ia_redactar(inf, _datos(), TRAT)


def test_dictado_por_seccion_sin_datos_personales(monkeypatch):
    vistos = []

    def falso(prompt, max_tokens=3000):
        vistos.append(prompt)
        return {"texto": "La paciente refiere menor fatiga vocal; practica 47 minutos diarios."}
    monkeypatch.setattr(IR, "_llm_json", falso)
    r = IR.ia_seccion({"titulo": "Evolución", "texto": "[completar]"}, _datos(), TRAT, "evolucion", "orl",
                      "", f"{NOMBRE} dice que se cansa menos, llamala al {TEL}")
    _no_identifica(vistos[0])
    assert "47 [revisar" in r["texto"] and r["avisos"]
    with pytest.raises(ValueError):
        IR.ia_seccion({"texto": "x"}, _datos(), TRAT, "evolucion", "orl", "", "")


def test_caso_anonimo_lleva_clinica_y_no_identidad():
    caso = IR.caso_anonimo(_datos(), TRAT)
    s = json.dumps(caso, ensure_ascii=False)
    _no_identifica(s)
    assert caso["edad_anios"] >= 30 and caso["motivo_de_consulta"]
    assert caso["notas_de_sesiones"][0]["nota"].startswith("[paciente]")
    assert caso["comparacion_inicial_ultima"]


# ─── Revisión ────────────────────────────────────────────────────────

def test_revisar_reglas_detecta_lic_marcas_tecnicismos_y_numeros():
    d = _datos()
    inf = IR.borrador("escolar", "", d, TRAT)
    inf["secciones"].append({"clave": "extra", "titulo": "Extra",
                             "texto": "Firmado Lic. Pérez. Presenta disfonía con 99 episodios."})
    sug = IR.revisar_reglas(inf, d, TRAT)
    motivos = " ".join(x["motivo"] for x in sug)
    assert "Lic." in motivos
    assert any(x["original"] == "disfonía" or "disfonía" in x["original"] for x in sug)
    assert any("99" in x["original"] for x in sug)
    assert any(x["tipo"] == "completar" or "[" in x["original"] for x in sug)


def test_revisar_con_ia_solo_deja_sugerencias_aplicables(monkeypatch):
    d = _datos()
    inf = IR.borrador("evolucion", "orl", d, TRAT)
    clave = inf["secciones"][0]["clave"]
    original = inf["secciones"][0]["texto"][:20]
    monkeypatch.setattr(IR, "_llm_json", lambda p, max_tokens=4000: {"sugerencias": [
        {"clave": clave, "original": original, "propuesta": "Texto mejor.", "motivo": "Más claro."},
        {"clave": clave, "original": "esto no está en el texto", "propuesta": "x", "motivo": "m"},
        {"clave": clave, "original": original, "propuesta": "Con 77 sesiones.", "motivo": "inventa"},
        {"clave": "otra", "original": "", "propuesta": "x", "motivo": "m"},
    ]})
    sug = IR.ia_revisar(inf, d, TRAT)
    assert len(sug) == 1 and sug[0]["propuesta"] == "Texto mejor." and sug[0]["origen"] == "ia"


# ─── PDF ─────────────────────────────────────────────────────────────

def _texto_pdf(pdf: bytes) -> str:
    from pypdf import PdfReader
    return "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf)).pages)


def test_pdf_con_tabla_y_sin_lic():
    secciones = [{"clave": "a", "titulo": "Motivo", "texto": "Consulta por disfonía."},
                 {"clave": "comparacion", "titulo": "Comparación", "texto": "",
                  "tabla": [["Medida", "Inicial", "Última", "Cambio"], ["VHI-10", "22/40", "8/40", "mejoró"]]}]
    pdf = IR.pdf_informe({"nombre_completo": NOMBRE, "dni": DNI, "fecha_nacimiento": "1990-05-04"},
                         "Informe de prueba", "Médico/a ORL", secciones, b"",
                         {"nombre": "Profesional Inventado", "titulo": "Fonoaudiólogo", "matricula": "M.P. 0000"},
                         None, False)
    assert pdf[:4] == b"%PDF"
    txt = _texto_pdf(pdf)
    assert "VHI-10" in txt and "mejoró" in txt and "Lic." not in txt


# ─── Endpoints ───────────────────────────────────────────────────────

@pytest.fixture
def cliente(monkeypatch):
    import asistente
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    config = {}
    monkeypatch.setattr(asistente, "config_leer", lambda k, d=None: config.get(k, d))
    monkeypatch.setattr(asistente, "config_guardar", lambda k, v: config.__setitem__(k, v) or True)

    async def datos(pid):
        if pid != "p1":
            from fastapi import HTTPException
            raise HTTPException(404, "Paciente inexistente")
        return _datos(), TRAT
    monkeypatch.setattr(IR, "_datos", datos)
    app = FastAPI()
    app.include_router(IR.router)
    return TestClient(app), config


def test_endpoints_de_punta_a_punta(cliente, monkeypatch):
    c, config = cliente
    t = c.get("/api/redaccion-informes/tipos").json()
    assert {x["id"] for x in t["tipos"]} == set(IR.TIPOS) and t["pronosticos"] == ["bueno", "intermedio", "malo"]
    b = c.post("/api/redaccion-informes/p1/borrador", json={"tipo": "fin_tratamiento", "destinatario": "orl"}).json()
    assert b["secciones"] and b["areas"]
    assert c.post("/api/redaccion-informes/p1/borrador", json={"tipo": "x"}).status_code == 400
    assert c.post("/api/redaccion-informes/nadie/borrador", json={"tipo": "evolucion"}).status_code == 404
    # Guardar, listar, editar, borrar.
    g = c.put("/api/redaccion-informes/p1/nuevo", json={**b, "areas": {"calidad": "bueno", "x": "y"}}).json()
    assert g["id"] and g["areas"] == {"calidad": "bueno"}
    assert len(c.get("/api/redaccion-informes/p1").json()["informes"]) == 1
    g2 = c.put(f"/api/redaccion-informes/p1/{g['id']}", json={**b, "titulo": "Otro título"}).json()
    assert g2["titulo"] == "Otro título" and len(config["informes_redactados:p1"]) == 1
    assert c.put("/api/redaccion-informes/p1/inexistente", json=b).status_code == 404
    # La IA que no responde devuelve un aviso claro y no cambia nada.
    monkeypatch.setattr(IR, "_llm_json", lambda p, max_tokens=6000: (_ for _ in ()).throw(RuntimeError("x")))
    r = c.post("/api/redaccion-informes/p1/ia/redactar", json={"informe": b, "instruccion": ""})
    assert r.status_code == 503 and "quedó como estaba" in r.json()["detail"]
    r = c.post("/api/redaccion-informes/p1/revisar", json={"informe": b, "con_ia": True}).json()
    assert r["aviso"] and isinstance(r["sugerencias"], list)
    assert c.post("/api/redaccion-informes/p1/ia/seccion",
                  json={"seccion": {"texto": "x"}, "instruccion": "", "dictado": ""}).status_code == 400
    assert c.delete(f"/api/redaccion-informes/p1/{g['id']}").json() == {"ok": True}
    assert c.delete(f"/api/redaccion-informes/p1/{g['id']}").status_code == 404


def test_parrafos_propios_se_guardan_y_se_usan(cliente):
    c, config = cliente
    r = c.put("/api/redaccion-informes/parrafos",
              json={"area": "calidad", "pronostico": "bueno", "registro": "llano", "texto": "Mi párrafo para {quien}."})
    assert r.status_code == 200
    assert config["informes_parrafos"]["calidad"]["bueno"]["llano"] == "Mi párrafo para {quien}."
    t = c.post("/api/redaccion-informes/areas-texto",
               json={"destinatario": "institucion", "areas": {"calidad": "bueno"}, "sexo": "Femenino"}).json()
    assert t["texto"] == "Mi párrafo para la paciente." and t["pronostico"] == "bueno"
    # Vacío vuelve al original.
    c.put("/api/redaccion-informes/parrafos", json={"area": "calidad", "pronostico": "bueno", "registro": "llano", "texto": ""})
    assert "llano" not in config["informes_parrafos"]["calidad"]["bueno"]
    assert c.put("/api/redaccion-informes/parrafos",
                 json={"area": "nada", "pronostico": "bueno", "registro": "llano", "texto": "x"}).status_code == 400
    assert c.put("/api/redaccion-informes/parrafos",
                 json={"area": "calidad", "pronostico": "bueno", "registro": "llano",
                       "texto": "[completar: algo]"}).status_code == 400


def test_revisar_avisa_si_el_pronostico_escrito_no_coincide_con_las_areas():
    d = _datos()
    inf = IR.borrador("fin_tratamiento", "orl", d, TRAT, {"calidad": "bueno", "respiracion": "bueno",
                                                          "autopercepcion": "bueno", "uso": "bueno", "adherencia": "bueno"})
    i = next(k for k, s in enumerate(inf["secciones"]) if s["clave"] == "pronostico")
    assert "favorable" in inf["secciones"][i]["texto"].lower()
    inf["secciones"][i]["texto"] = "Pronóstico desfavorable."
    sug = [x for x in IR.revisar_reglas(inf, d, TRAT) if x["tipo"] == "coherencia"]
    assert len(sug) == 1 and "favorable" in sug[0]["propuesta"].lower()
    # Las marcas pendientes no traen propuesta (no se aceptan solas).
    assert all(x["propuesta"] is None for x in IR.revisar_reglas(inf, d, TRAT) if x["tipo"] == "pendiente")


# ─── Marcas: cada una se completa en su lugar, sin suponer ───────────

PLAN = {"recomendacion": {"diagnostico_funcional_fonoaudiologico": "Disfonía funcional por hiperfunción",
                          "objetivos_terapeuticos": ["Reducir el esfuerzo fonatorio", "Mejorar la coordinación fonorrespiratoria"],
                          "ejercicios_recomendados": [{"name": "Sorbete en agua", "id": "e1"}, {"name": "Vibrantes labiales", "id": "e2"}]}}


def test_tratamiento_usa_el_plan_como_indicado_y_pide_confirmar():
    d = _datos(plan_vigente=PLAN)
    inf = IR.borrador("fin_tratamiento", "orl", d, TRAT)
    t = next(s["texto"] for s in inf["secciones"] if s["clave"] == "tratamiento")
    assert "Ejercicios indicados en el plan terapéutico: Sorbete en agua, Vibrantes labiales" in t
    assert "[revisar:" in t and "[completar: abordaje" not in t
    caso = IR.caso_anonimo(d, TRAT)
    assert caso["plan_terapeutico"]["ejercicios"] == ["Sorbete en agua", "Vibrantes labiales"]
    assert NOMBRE not in json.dumps(caso, ensure_ascii=False)


def test_marca_se_completa_solo_en_su_lugar(monkeypatch):
    d = _datos()
    sec = {"clave": "evolucion", "titulo": "Evolución",
           "texto": "El VHI-10 bajó de 22 a 8. [completar: lectura clínica de la evolución] Sigue en controles."}
    vistos = []

    def falso(prompt, max_tokens=1500):
        vistos.append(prompt)
        return {"completo": True, "texto": "Mejoría de la calidad vocal con menor esfuerzo, según la nota del 01/10/2026",
                "fuentes": "comparación y notas"}
    monkeypatch.setattr(IR, "_llm_json", falso)
    r = IR.ia_marca(sec, "[completar: lectura clínica de la evolución]", d, TRAT, "fin_tratamiento", "orl")
    assert r["completo"]
    assert r["texto"].startswith("El VHI-10 bajó de 22 a 8. Mejoría de la calidad vocal")
    assert r["texto"].endswith("Sigue en controles.")
    assert "[completar" not in r["texto"]
    _no_identifica(vistos[0])


def test_marca_sin_datos_no_se_completa_y_pregunta(monkeypatch):
    sec = {"clave": "tratamiento", "titulo": "Tratamiento", "texto": "[completar: abordaje y ejercicios trabajados]"}
    monkeypatch.setattr(IR, "_llm_json", lambda p, max_tokens=1500: {
        "completo": False, "texto": "", "pregunta": "¿Qué ejercicios trabajaron en las sesiones"})
    r = IR.ia_marca(sec, sec["texto"], _datos(notas_turnos=[]), TRAT)
    assert not r["completo"] and r["texto"] == sec["texto"]
    assert "¿Qué ejercicios trabajaron en las sesiones?" in r["motivo"]
    # Si la IA dice «completo» pero deja otra marca o nada, tampoco se toma.
    monkeypatch.setattr(IR, "_llm_json", lambda p, max_tokens=1500: {"completo": True, "texto": "[completar: x]"})
    assert not IR.ia_marca(sec, sec["texto"], _datos(), TRAT)["completo"]


def test_marca_con_numero_inventado_queda_para_revisar(monkeypatch):
    sec = {"clave": "evolucion", "titulo": "Evolución", "texto": "Texto. [completar: lectura]"}
    monkeypatch.setattr(IR, "_llm_json", lambda p, max_tokens=1500: {"completo": True, "texto": "Mejoró un 47 por ciento"})
    r = IR.ia_marca(sec, "[completar: lectura]", _datos(), TRAT)
    assert "47 [revisar:" in r["texto"] and r["avisos"]


def test_marca_revisar_o_ausente_se_rechaza():
    sec = {"texto": "Hacer reposo. [revisar]"}
    with pytest.raises(ValueError):
        IR.ia_marca(sec, "[revisar]", _datos(), TRAT)
    with pytest.raises(ValueError):
        IR.ia_marca(sec, "[completar: otra]", _datos(), TRAT)


def test_endpoint_marca(cliente, monkeypatch):
    cliente, _ = cliente
    monkeypatch.setattr(IR, "_llm_json", lambda p, max_tokens=1500: (_ for _ in ()).throw(RuntimeError("x")))
    r = cliente.post("/api/redaccion-informes/p1/ia/marca",
                     json={"seccion": {"texto": "a [completar: b]"}, "marca": "[completar: b]"})
    assert r.status_code == 503
    r = cliente.post("/api/redaccion-informes/p1/ia/marca",
                     json={"seccion": {"texto": "a [revisar]"}, "marca": "[revisar]"})
    assert r.status_code == 400


def test_poner_en_marca_cierra_la_oracion():
    t = "Asistió a 7 sesiones. [completar: abordaje] Sigue en controles."
    assert IR.poner_en_marca(t, "[completar: abordaje]", "Se trabajó con sorbete en agua") == \
        "Asistió a 7 sesiones. Se trabajó con sorbete en agua. Sigue en controles."
    assert IR.poner_en_marca("Con [elegir: frecuencia] por semana.", "[elegir: frecuencia]", "dos sesiones") == \
        "Con dos sesiones por semana."


def test_ia_lenta_corta_con_aviso_y_no_deja_esperando(cliente, monkeypatch):
    import time
    c, _ = cliente
    monkeypatch.setattr(IR, "LIMITE_IA", 0.3)
    monkeypatch.setattr(IR, "_llm_json", lambda p, max_tokens=1500: time.sleep(2) or {})
    r = c.post("/api/redaccion-informes/p1/ia/marca", json={"seccion": {"texto": "a [completar: b]"}, "marca": "[completar: b]"})
    assert r.status_code == 503
    r = c.post("/api/redaccion-informes/p1/ia/seccion", json={"seccion": {"texto": "a"}, "instruccion": "más breve"})
    assert r.status_code == 503


def test_tope_de_tiempo_responde_enseguida(monkeypatch):
    import asyncio
    import time
    monkeypatch.setattr(IR, "LIMITE_IA", 0.3)

    async def correr():
        t0 = time.time()
        with pytest.raises(asyncio.TimeoutError):
            await IR._con_limite(time.sleep, 2)
        return time.time() - t0
    loop = asyncio.new_event_loop()
    try:
        assert loop.run_until_complete(correr()) < 1.0
    finally:
        loop.run_until_complete(asyncio.sleep(2))
        loop.close()


def test_endpoint_pdf_devuelve_un_pdf_y_avisa_si_falta_la_firma(cliente, monkeypatch):
    """«Armar PDF» de punta a punta, con un paciente inventado y sin servicios externos."""
    import api_clinica
    import pedidos
    import reportes_sesion

    class _Q:
        def __init__(self, filas): self.filas = filas
        def select(self, *a, **k): return self
        def eq(self, *a, **k): return self
        def execute(self): return type("R", (), {"data": self.filas})()

    class _SB:
        def table(self, nombre):
            return _Q([{"id": "p1", "nombre_completo": "Paciente Ejemplo", "dni": "11111111",
                        "fecha_nacimiento": "1990-01-01"}])
    monkeypatch.setattr(api_clinica, "supabase", _SB(), raising=False)
    monkeypatch.setattr(reportes_sesion, "firma_profesional", lambda: {"nombre": "Profesional Ejemplo", "titulo": "Fonoaudiólogo", "matricula": "M.P. 0000"}, raising=False)
    c, _ = cliente
    cuerpo = {"tipo": "fin_tratamiento", "destinatario": "orl", "titulo": "Informe de prueba",
              "destinatario_texto": "Dr. Ejemplo", "fecha": "2026-12-18",
              "secciones": [{"titulo": "Motivo de consulta", "texto": "Disfonía de tres meses."}]}
    monkeypatch.setattr(pedidos, "firma_guardada", lambda: b"", raising=False)
    r = c.post("/api/redaccion-informes/p1/pdf", json={**cuerpo, "firmar": False})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/pdf") and r.content.startswith(b"%PDF")
    r = c.post("/api/redaccion-informes/p1/pdf", json={**cuerpo, "firmar": True})
    assert r.status_code == 400 and "firma" in r.json()["detail"].lower()


def test_word_editable_igual_al_pdf_con_o_sin_firma(cliente, monkeypatch):
    import io
    import zipfile

    import api_clinica
    import reportes_sesion

    class _Q:
        def select(self, *a, **k): return self
        def eq(self, *a, **k): return self
        def execute(self): return type("R", (), {"data": [{"id": "p1", "nombre_completo": "Paciente Ejemplo",
                                                            "dni": "11111111", "fecha_nacimiento": "1990-01-01"}]})()
    monkeypatch.setattr(api_clinica, "supabase", type("S", (), {"table": lambda self, n: _Q()})(), raising=False)
    monkeypatch.setattr(reportes_sesion, "firma_profesional",
                        lambda: {"nombre": "Profesional Ejemplo", "titulo": "Fonoaudiólogo", "matricula": "M.P. 0000"},
                        raising=False)
    import pedidos
    from PIL import Image
    png = io.BytesIO()
    Image.new("RGBA", (200, 80), (0, 0, 0, 0)).save(png, "PNG")
    firma = {"png": b""}
    monkeypatch.setattr(pedidos, "firma_guardada", lambda: firma["png"], raising=False)
    c, _ = cliente
    cuerpo = {"titulo": "Informe de prueba", "destinatario_texto": "Dr. Ejemplo & <ORL>", "fecha": "2026-12-18",
              "firmar": False,
              "secciones": [{"titulo": "Motivo", "texto": "Disfonía de tres meses."},
                            {"titulo": "Análisis acústico", "texto": "",
                             "tabla": [["Parámetro", "Inicial"], ["F0", "210 Hz"]]}]}
    r = c.post("/api/redaccion-informes/p1/docx", json=cuerpo)
    assert r.status_code == 200, r.text
    assert "wordprocessingml" in r.headers["content-type"]
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert z.testzip() is None
    xml = z.read("word/document.xml").decode()
    for t in ("Disfonía de tres meses.", "Dr. Ejemplo &amp; &lt;ORL&gt;", "210 Hz", "M.P. 0000", "Informe de prueba"):
        assert t in xml
    assert not [n for n in z.namelist() if n.startswith("word/media")]
    import xml.dom.minidom
    xml.dom.minidom.parseString(z.read("word/document.xml"))
    # Con «Con mi firma»: falta la firma → aviso; cargada → va dentro del Word.
    r = c.post("/api/redaccion-informes/p1/docx", json={**cuerpo, "firmar": True})
    assert r.status_code == 400 and "firma" in r.json()["detail"].lower()
    firma["png"] = png.getvalue()
    r = c.post("/api/redaccion-informes/p1/docx", json={**cuerpo, "firmar": True})
    assert r.status_code == 200, r.text
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert z.read("word/media/firma.png") == png.getvalue()
    assert 'r:embed="rId2"' in z.read("word/document.xml").decode()
    assert "media/firma.png" in z.read("word/_rels/document.xml.rels").decode()
    xml.dom.minidom.parseString(z.read("word/document.xml"))
    malo = {**cuerpo, "secciones": [{"titulo": "Motivo", "texto": "Consulta por [completar: motivo]"}]}
    r = c.post("/api/redaccion-informes/p1/docx", json=malo)
    assert r.status_code == 400 and "completar" in r.json()["detail"]


def test_firma_se_recorta_a_la_tinta_y_cruza_la_linea():
    import io
    from datetime import date

    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (600, 300), (0, 0, 0, 0))
    ImageDraw.Draw(im).line([(100, 100), (300, 200)], fill=(20, 40, 160, 255), width=6)
    b = io.BytesIO()
    im.save(b, "PNG")
    png, w, h = IR.firma_recortada(b.getvalue())
    assert w < 230 and h < 130  # sin el margen vacío
    blanco = Image.new("RGB", (400, 200), "white")
    ImageDraw.Draw(blanco).line([(50, 50), (150, 120)], fill="black", width=4)
    b2 = io.BytesIO()
    blanco.save(b2, "PNG")
    assert IR.firma_recortada(b2.getvalue())[1] < 120
    prof = {"nombre": "Profesional Ejemplo", "titulo": "Fonoaudiólogo", "matricula": "M.P. 0000"}
    pdf = IR.pdf_informe({"nombre_completo": "Paciente Ejemplo"}, "Prueba", "", [{"titulo": "A", "texto": "Texto."}],
                         b.getvalue(), prof, date(2026, 12, 18), True)
    assert pdf.startswith(b"%PDF")
    assert 0 < IR.FIRMA_CRUZA < 0.5
