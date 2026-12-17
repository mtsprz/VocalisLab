"""Sugerencia de ejercicios por diagnóstico (server_api/ejercicios_bot.py) y su uso en el bot.

Se simulan la base, el modelo y Telegram: nada sale de la máquina.
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server_api"))

import asistente as A  # noqa: E402
import ejercicios_bot as EB  # noqa: E402

BANCO = json.load(open(os.path.join(os.path.dirname(__file__), "..", "server_api", "exercise_bank.json"),
                       encoding="utf-8"))


class _Q:
    def __init__(self, base, tabla):
        self.base, self.tabla, self.f, self.inn = base, tabla, {}, None

    def select(self, *_):
        return self

    def order(self, *_a, **_k):
        return self

    def limit(self, *_):
        return self

    def eq(self, k, v):
        self.f[k] = v
        return self

    def in_(self, k, vals):
        self.inn = (k, vals)
        return self

    def execute(self):
        class R:
            pass
        r = R()
        sel = [x for x in self.base.t.get(self.tabla, []) if all(x.get(k) == v for k, v in self.f.items())]
        if self.inn:
            sel = [x for x in sel if x.get(self.inn[0]) in self.inn[1]]
        r.data = sel
        return r


class _Base:
    def __init__(self):
        self.t = {
            "pacientes": [{"id": "p1", "nombre_completo": "Lucía Benítez", "sexo": "Femenino",
                           "fecha_nacimiento": "1988-03-02", "ocupacion": "Docente", "demanda_vocal_horas": 6,
                           "obra_social": "IOMA", "derivador": "Dr. Ramírez", "dni": "30123456",
                           "telefono": "221 4567890", "email": "lucia@correo.com"}],
            "anamnesis": [{"paciente_id": "p1", "fecha": "2026-11-01",
                           "motivo_consulta": "Lucía Benítez refiere disfonía de 6 meses; tel 221 4567890",
                           "diagnostico_orl": "Nódulos bilaterales en tercio medio",
                           "resumen_clinico": "Docente con mucho uso vocal."}],
            "informes_orl": [],
            "evaluaciones_clinicas": [{"paciente_id": "p1", "fecha": "2026-11-10", "grbas": {"G": 2, "R": 1},
                                       "vhi10_score": 18, "tme_o": 9}],
            "analisis_acusticos": [],
            "companion_sessions": [],
            "session_acoustics": [],
        }

    def table(self, t):
        return _Q(self, t)


@pytest.fixture(autouse=True)
def sin_red(monkeypatch):
    monkeypatch.setattr(EB, "_banco", lambda: json.loads(json.dumps(BANCO)))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("FRONTEND_URL", "https://vocalis-lab.vercel.app")

    def prohibido(*_a, **_k):
        raise AssertionError("Este camino no puede usar Groq ni Gemini")
    import llm_client
    monkeypatch.setattr(llm_client, "groq_chat", prohibido, raising=False)
    monkeypatch.setattr(llm_client, "gemini_generate", prohibido, raising=False)


def test_limpia_nombre_y_contacto_pero_no_los_valores_clinicos():
    t = EB.limpiar_texto("Lucía Benítez, DNI 30.123.456, tel +54 9 11 2666-2657, lucia@correo.com, "
                         "GRBAS 2 1 1 0 1, TMF 12 23 15 10", "Lucía Benítez")
    assert "Lucía" not in t and "Benítez" not in t and "30.123.456" not in t and "2666" not in t
    assert "@" not in t
    assert "GRBAS 2 1 1 0 1" in t and "TMF 12 23 15 10" in t


def test_al_modelo_no_va_nada_identificatorio():
    datos = EB.datos_paciente(_Base(), "p1")
    enviado = json.dumps(datos["caso"], ensure_ascii=False)
    for prohibido in ("Lucía", "Benítez", "IOMA", "Ramírez", "30123456", "4567890", "lucia@", "1988"):
        assert prohibido not in enviado
    assert datos["caso"]["edad_anios"] >= 38 and datos["caso"]["ocupacion"] == "Docente"
    assert datos["etiqueta"].startswith("LB")
    assert "análisis acústico" in datos["faltan"]


def test_candidatos_por_diagnostico_y_contraindicaciones():
    # La presbifonía suma «hablar fuerte» (LSVT), que con nódulos está contraindicado.
    dx = "Nódulos bilaterales. Presbifonía"
    c = EB.candidatos(dx, {"diagnóstico": dx})
    assert "Nódulos Cordales / Lesiones Exofíticas" in c["presets"]
    ids = [x["id"] for x in c["seguros"]]
    assert "le_huche" in ids
    excluidos = {x["id"] for x in c["excluidos"]}
    assert "lsvt_fuerte" in excluidos
    assert not ({"lsvt_fuerte", "pushing_terapeutico", "empuje_glotico"} & set(ids))


def test_negacion_no_activa_el_protocolo():
    c = EB.candidatos("Sin nódulos ni pólipos. Fatiga vocal", {})
    assert "Fonastenia / Fatiga Vocal Ocupacional" in c["presets"]
    assert not any("Nódulos" in p for p in c["presets"])


def test_sugerencias_validadas_con_fuente_del_banco():
    vistos = {}

    def falso(caso, lista):
        vistos["caso"], vistos["lista"] = caso, lista
        return {"sugerencias": [
            {"id": "laxvox_agua", "justificacion": "Por los nódulos y su GRBAS con G 2, baja el impacto."},
            {"id": "inventado", "justificacion": "No existe."},
            {"id": "le_huche", "justificacion": "Con 6 horas de uso vocal conviene. Mejora un 40% la voz."},
            {"id": "laxvox_agua", "justificacion": "Repetido."},
            {"id": "calentamiento", "justificacion": "Para antes de dar clase."},
        ], "a_tener_en_cuenta": "No hay análisis acústico cargado."}

    res = EB.sugerir(EB.datos_paciente(_Base(), "p1"), elegir=falso)
    assert [i["id"] for i in res["items"]] == ["laxvox_agua", "le_huche", "calentamiento"]
    assert "Lucía" not in json.dumps(vistos, ensure_ascii=False)
    le_huche = res["items"][1]
    assert "40%" not in le_huche["justificacion"]  # número que no está en el caso: se quita
    assert "6 horas" in le_huche["justificacion"]
    laxvox = res["items"][0]
    assert laxvox["fuente"] != EB.SIN_FUENTE  # tiene ficha clínica con fuente
    assert any(i["fuente"] == EB.SIN_FUENTE for i in res["items"])  # el resto lo dice
    texto = res["texto"]
    assert texto.startswith("Ejercicios sugeridos para LB")
    assert "para que evalúes vos" in texto and "Lucía" not in texto
    assert "https://vocalis-lab.vercel.app/?paciente=p1" in texto
    assert "Faltan datos" in texto and len(texto) <= EB.LIMITE_TELEGRAM


def test_sin_claude_arma_por_reglas_sin_otro_proveedor():
    res = EB.sugerir(EB.datos_caso_libre("Edema de Reinke, fumadora, locutora"))
    assert not res["con_modelo"] and len(res["items"]) == EB.MIN_SUGERENCIAS + 1
    assert all("protocolo «Edema de Reinke" in i["justificacion"] for i in res["items"])
    assert "sin la justificación por caso" in res["texto"]


def test_si_el_modelo_falla_tambien_usa_reglas():
    def roto(caso, lista):
        raise RuntimeError("caído")
    res = EB.sugerir(EB.datos_caso_libre("Presbifonía"), elegir=roto)
    assert not res["con_modelo"] and res["items"]


# ─── En el bot ─────────────────────────────────────────────────────────

def test_comando_sin_texto_explica(monkeypatch):
    assert "/ejercicios Ana Gómez" in A.comando("/ejercicios")


def test_comando_con_paciente_cargado(monkeypatch):
    monkeypatch.setattr(A, "_sb", lambda: _Base())
    monkeypatch.setattr(A, "h_buscar_paciente", lambda texto: {"cantidad": 1, "pacientes": [
        {"paciente_id": "p1", "nombre": "Lucía Benítez", "centro": "Fonoar La Plata"}]})
    texto = A.comando("/ejercicios Lucía Benítez: ahora canta en un coro")
    assert texto.startswith("Ejercicios sugeridos para LB") and "Lucía" not in texto


def test_comando_caso_libre(monkeypatch):
    monkeypatch.setattr(A, "h_buscar_paciente", lambda texto: {"cantidad": 0, "pacientes": []})
    texto = A.comando("/ejercicios nódulos bilaterales, docente de 35 años")
    assert texto.startswith("Ejercicios sugeridos para el caso que describiste")


def test_comando_con_varios_pacientes_pregunta(monkeypatch):
    monkeypatch.setattr(A, "h_buscar_paciente", lambda texto: {"cantidad": 2, "pacientes": [
        {"paciente_id": "a", "nombre": "Ana Gómez", "centro": ""},
        {"paciente_id": "b", "nombre": "Ana Gómez Paz", "centro": "DUE Brandsen"}]})
    assert "varios pacientes" in A.comando("/ejercicios Ana Gómez")


def test_en_la_charla_se_manda_tal_cual(monkeypatch):
    monkeypatch.setitem(A.HERRAMIENTAS, "sugerir_ejercicios",
                        (lambda **k: {"mensaje_final": "TEXTO ARMADO"}, "x"))
    decisiones = iter([{"accion": "herramienta", "nombre": "sugerir_ejercicios", "args": {"caso": "nódulos"}},
                       {"accion": "responder", "texto": "reescrito por el modelo"}])
    assert A.pensar("¿qué ejercicios para nódulos?", llm=lambda m: next(decisiones)) == "TEXTO ARMADO"


def test_menu_de_comandos_se_vuelve_a_publicar():
    assert any(c["command"] == "ejercicios" for c in A.COMANDOS)
    assert A.COMANDOS_VERSION == 4
