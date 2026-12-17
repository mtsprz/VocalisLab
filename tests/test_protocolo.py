"""Protocolo por centro (server_api/protocolo.py) y sus avisos en el bot."""
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server_api"))

import asistente as A  # noqa: E402
import protocolo as P  # noqa: E402
import tratamiento  # noqa: E402
from fechas import ZONA  # noqa: E402

AHORA = datetime(2026, 12, 9, 12, 0, tzinfo=ZONA)


# ─── Reglas ─────────────────────────────────────────────────────────────

def test_centro_define_el_protocolo():
    assert P.protocolo_de_centro("fonoar_la_plata") == P.FONOAR
    for c in ("due_brandsen", "virtual", None, ""):
        assert P.protocolo_de_centro(c) == P.PROPIO


def test_fonoar_evaluacion_pide_indicaciones():
    est = P.evaluar(P.FONOAR, 0, {"anamnesis": False, "analisis": False})
    assert est["faltan"] == ["anamnesis", "indicaciones de la evaluación", "análisis acústico"]
    assert any("anotale en el papel turno por 8 sesiones" in a for a in est["avisos"])
    ls = P.lineas(est)
    # «indicaciones» ya va en el aviso: no se repite en la lista de lo que falta.
    assert ls[-1] == "• Protocolo Fonoar: falta anamnesis, análisis acústico"
    assert [b[0]["callback_data"] for b in P.botones(est, "p1")] == ["pr:i:p1", "pr:a:p1"]
    assert "cuadernillo de Fonoar" in est["marco"] and "semiocluido" in est["terapeutica"]


def test_fonoar_analisis_acustico_antes_del_alta():
    datos = {"anamnesis": True, "analisis": False}
    marcas = {"indicaciones": "2026-11-11"}
    medio = P.evaluar(P.FONOAR, 4, datos, marcas)
    assert medio["avisos"] == [] and P.lineas(medio) == ["• Protocolo Fonoar: falta análisis acústico"]
    s7 = P.evaluar(P.FONOAR, 7, datos, marcas)
    assert len(s7["avisos"]) == 1 and "antes del alta" in s7["avisos"][0]
    assert next(p for p in s7["pasos"] if p["id"] == "analisis")["urgente"]
    assert P.lineas(s7) == s7["avisos"]  # no repite «falta análisis»
    s8 = P.evaluar(P.FONOAR, 8, datos, marcas)
    assert "No des el alta sin él" in s8["avisos"][0]
    # Cargado en la app o marcado a mano: sin aviso.
    assert P.evaluar(P.FONOAR, 8, dict(datos, analisis=True), marcas)["avisos"] == []
    listo = P.evaluar(P.FONOAR, 8, datos, dict(marcas, analisis="2026-12-09"))
    assert listo["faltan"] == [] and P.lineas(listo) == [] and P.botones(listo, "p1") == []


def test_numero_desconocido_no_inventa_urgencias():
    est = P.evaluar(P.FONOAR, None, {"anamnesis": True})
    assert est["avisos"] == [] and "análisis acústico" in est["faltan"]


def test_practica_propia_no_lleva_cosas_de_fonoar():
    est = P.evaluar(P.PROPIO, 7, {"anamnesis": True, "orl": False})
    assert est["faltan"] == ["informe ORL"] and est["avisos"] == []
    assert "Fonoar" not in " ".join(P.lineas(est)) and "propia" in est["marco"]
    assert P.botones(est, "p2")[0][0]["callback_data"] == "pr:o:p2"


# ─── Datos (base falsa) ─────────────────────────────────────────────────

class _Q:
    def __init__(self, filas):
        self.filas = filas

    def select(self, *_):
        return self

    def eq(self, k, v):
        return _Q([f for f in self.filas if f.get(k) == v])

    def limit(self, _):
        return self

    def order(self, *_, **__):
        return self

    def execute(self):
        return type("R", (), {"data": self.filas})()


class _SB:
    def __init__(self, tablas):
        self.tablas = tablas

    def table(self, t):
        return _Q(self.tablas.get(t, []))


def _tr(numeros, eval_id="t0", eval_fecha="2026-11-11T09:30:00-03:00"):
    ses = [{"turno_id": "t0", "numero": 0, "es_evaluacion": True, "conocido": True, "fecha_hora": eval_fecha}]
    ses += [{"turno_id": f"t{n}", "numero": n, "es_evaluacion": False, "conocido": True} for n in numeros]
    return {"sesiones": ses, "previas": None,
            "actual": {"plan": 8, "conocido": True, "ultima_numero": numeros[-1] if numeros else 0,
                       "empezo_con_evaluacion": True, "evaluacion_turno_id": eval_id,
                       "evaluacion_fecha": eval_fecha}}


def _entorno(monkeypatch, tablas, numeros, config=None):
    config = {} if config is None else config
    monkeypatch.setattr(A, "config_leer", lambda k, d=None: config.get(k, d))
    monkeypatch.setattr(A, "config_guardar", lambda k, v: config.__setitem__(k, v) or True)
    monkeypatch.setattr(tratamiento, "tratamiento_paciente", lambda pid, sb=None, ahora=None: _tr(numeros))
    sb = _SB(tablas)
    monkeypatch.setattr(P, "_sb", lambda: sb)
    return config


PAC_FONOAR = {"id": "p1", "centro": "fonoar_la_plata", "tipo_atencion": "voz"}


def test_estado_paciente_lee_la_app_y_mira_la_sesion_del_turno(monkeypatch):
    tablas = {"pacientes": [PAC_FONOAR],
              "anamnesis": [{"paciente_id": "p1", "id": "a1"}],
              # Un análisis de un tratamiento anterior no cuenta para este.
              "analisis_acusticos": [{"paciente_id": "p1", "id": "x", "fecha": "2026-06-01T10:00:00-03:00"}]}
    _entorno(monkeypatch, tablas, [1, 2, 3, 4, 5, 6, 7])
    est = P.estado_paciente("p1", turno_id="t7")
    assert est["sesion"] == 7 and est["faltan"] == ["indicaciones de la evaluación", "análisis acústico"]
    assert "antes del alta" in est["avisos"][0]
    # El análisis traído impreso y guardado como estudio en la ficha sí cuenta.
    tablas["archivos_paciente"] = [{"paciente_id": "p1", "tipo": "estudio", "titulo": "Análisis acústico",
                                    "notas": "", "fecha": "2026-12-02"}]
    assert P.estado_paciente("p1", turno_id="t7")["avisos"] == []
    assert P.estado_paciente("p1", turno_id="t0")["sesion"] == 0


def test_marcar_queda_en_el_tratamiento_en_curso(monkeypatch):
    config = _entorno(monkeypatch, {"pacientes": [PAC_FONOAR]}, [1, 2])
    P.marcar("p1", "indicaciones")
    assert list(config["protocolos"]["p1"]["t0"]) == ["indicaciones"]
    assert "indicaciones de la evaluación" not in P.estado_paciente("p1")["faltan"]
    # Un tratamiento nuevo (otra evaluación) arranca sin marcas.
    monkeypatch.setattr(tratamiento, "tratamiento_paciente",
                        lambda pid, sb=None, ahora=None: _tr([1], eval_id="t9"))
    assert "indicaciones de la evaluación" in P.estado_paciente("p1")["faltan"]
    try:
        P.marcar("p1", "cualquiera")
        assert False
    except ValueError:
        pass


def test_alumno_de_canto_no_tiene_protocolo(monkeypatch):
    _entorno(monkeypatch, {"pacientes": [{"id": "p3", "tipo_atencion": "canto"}]}, [])
    assert P.estado_paciente("p3") is None


# ─── Bot ────────────────────────────────────────────────────────────────

TURNO = {"turno_id": "t7", "paciente_id": "p1", "paciente": "Marta Gómez", "cuando": "mié 09/12 10:00",
         "tipo": "tratamiento", "sesion": "sesión 7 de 8", "centro": "Fonoar La Plata",
         "atencion": "paciente clínico (voz)", "estado": "programado"}
EST7 = dict(P.evaluar(P.FONOAR, 7, {"anamnesis": True}, {"indicaciones": "2026-11-11"}), paciente_id="p1")


def test_aviso_previo_trae_el_marco_y_lo_que_falta(monkeypatch):
    monkeypatch.setattr(A, "h_resumen_paciente", lambda pid: {"anamnesis": {"motivo": "disfonía"}})
    monkeypatch.setattr(A, "_ultima_evolucion", lambda pid, antes: "")
    monkeypatch.setattr(A, "h_practica_paciente", lambda pid: {})
    monkeypatch.setattr(A, "_protocolo_turno", lambda t: EST7)
    txt = A.texto_previa(TURNO, 30)
    assert "• Marco: Fonoar: cuadernillo de Fonoar + tracto vocal semiocluido" in txt
    assert "⚠️ Falta el análisis acústico" in txt


def test_aviso_previo_manda_boton_para_marcar(monkeypatch):
    config = {"chat_id": "555"}
    monkeypatch.setattr(A, "config_leer", lambda k, d=None: config.get(k, d))
    monkeypatch.setattr(A, "config_guardar", lambda k, v: config.__setitem__(k, v) or True)
    monkeypatch.setattr(A, "_ahora", lambda: datetime(2026, 12, 9, 9, 30, tzinfo=ZONA))
    monkeypatch.setattr(A, "h_agenda", lambda d="", h="": {"turnos": [TURNO]})
    monkeypatch.setattr(A, "texto_previa", lambda t, m: "⏰ resumen")
    monkeypatch.setattr(A, "_protocolo_turno", lambda t: EST7)
    monkeypatch.setattr(A, "preguntar_asistencia", lambda *a, **k: 0)
    tg = []
    monkeypatch.setattr(A, "_tg", lambda m, d, timeout=20: tg.append((m, d)) or {"ok": True})
    from fastapi.testclient import TestClient
    from fastapi import FastAPI
    app = FastAPI()
    app.include_router(A.router)
    assert TestClient(app).post("/api/asistente/previa").json()["avisos"] == 1
    m, d = tg[-1]
    assert m == "sendMessage" and d["text"] == "⏰ resumen"
    assert d["reply_markup"]["inline_keyboard"] == [[{"text": "🎙️ Ya tengo el análisis",
                                                      "callback_data": "pr:a:p1"}]]


def test_boton_del_protocolo_marca_y_confirma(monkeypatch):
    monkeypatch.setattr(A, "chat_vinculado", lambda: "555")
    tg, enviados, marcados = [], [], []
    monkeypatch.setattr(A, "_tg", lambda m, d, timeout=20: tg.append((m, d)) or {"ok": True})
    monkeypatch.setattr(A, "enviar", lambda texto, chat_id="": enviados.append(texto) or {"ok": True})
    monkeypatch.setattr(A, "_nombre_paciente", lambda pid: "Marta Gómez")
    monkeypatch.setattr(P, "marcar", lambda pid, paso, hecho=True, sb=None: marcados.append((pid, paso)))
    pid = "11111111-2222-3333-4444-555555555555"
    A._procesar_callback({"id": "cb", "data": f"pr:a:{pid}", "message": {
        "chat": {"id": 555}, "message_id": 9,
        "reply_markup": {"inline_keyboard": [[{"text": "x", "callback_data": f"pr:i:{pid}"}],
                                             [{"text": "y", "callback_data": f"pr:a:{pid}"}]]}}})
    assert marcados == [(pid, "analisis")]
    assert enviados[-1] == "✅ Anotado para Marta Gómez: análisis acústico de la voz recibido (antes del alta)."
    editado = next(d for m, d in tg if m == "editMessageReplyMarkup")
    assert editado["reply_markup"]["inline_keyboard"] == [[{"text": "x", "callback_data": f"pr:i:{pid}"}]]


def test_comando_protocolo_y_repaso(monkeypatch):
    monkeypatch.setattr(A, "_ahora", lambda: AHORA)
    canto = dict(TURNO, turno_id="c1", paciente_id="p9", atencion="clase de canto (alumno, no es paciente)")
    monkeypatch.setattr(A, "h_agenda", lambda d="", h="": {"turnos": [TURNO, dict(TURNO, turno_id="t8"), canto]})
    monkeypatch.setattr(A, "_protocolo_turno", lambda t: EST7 if t["paciente_id"] == "p1" else None)
    txt = A.comando("/protocolo")
    assert txt.startswith("📋 Protocolo, próximos 7 días:\n10:00 Marta Gómez (sesión 7 de 8)\n• ⚠️ Falta")
    assert txt.count("Marta Gómez") == 1  # un bloque por paciente
    assert "protocolo" in [c["command"] for c in A.COMANDOS] and "/protocolo" in A.AYUDA
    monkeypatch.setattr(A, "_protocolo_turno", lambda t: None)
    assert "al día" in A.comando("/protocolo")
