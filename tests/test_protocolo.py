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
    est = P.evaluar(P.FONOAR, 0, {"anamnesis": False, "analisis_inicial": False, "analisis": False})
    assert est["faltan"] == ["anamnesis", "indicaciones de la evaluación", "análisis acústico inicial"]
    assert P.AVISO_EVALUACION in est["avisos"]
    assert "Solicitar: 8 sesiones de fonoaudiología" in P.AVISO_EVALUACION
    ls = P.lineas(est)
    # «indicaciones» ya va en el aviso: no se repite en la lista de lo que falta.
    assert ls[-1] == "• Protocolo Fonoar: falta anamnesis, análisis acústico inicial"
    # El análisis final todavía no corresponde: ni en la lista ni en los botones.
    assert [b[0]["callback_data"] for b in P.botones(est, "p1")] == ["pr:i:p1", "pr:p:p1", "pr:b:p1"]
    assert "cuadernillo de Fonoar" in est["marco"] and "semiocluido" in est["terapeutica"]


HOY = AHORA.date()
DATOS = {"anamnesis": True, "analisis_inicial": True, "analisis": False}
MARCAS = {"indicaciones": "2026-11-11"}


def test_fonoar_analisis_final_antes_del_alta():
    medio = P.evaluar(P.FONOAR, 4, DATOS, MARCAS, hoy=HOY)
    assert medio["avisos"] == [] and P.lineas(medio) == []
    s6 = P.evaluar(P.FONOAR, 6, DATOS, MARCAS, hoy=HOY)
    assert s6["avisos"] == [] and P.lineas(s6) == ["• Protocolo Fonoar: falta análisis acústico final"]
    s7 = P.evaluar(P.FONOAR, 7, DATOS, MARCAS, hoy=HOY)
    assert len(s7["avisos"]) == 1 and "antes del alta" in s7["avisos"][0]
    assert next(p for p in s7["pasos"] if p["id"] == "analisis")["urgente"]
    assert P.lineas(s7) == s7["avisos"]  # no repite «falta análisis»
    s8 = P.evaluar(P.FONOAR, 8, DATOS, MARCAS, hoy=HOY)
    assert "No des el alta sin él" in s8["avisos"][0]
    # Cargado en la app o marcado a mano: sin aviso.
    assert P.evaluar(P.FONOAR, 8, dict(DATOS, analisis=True), MARCAS, hoy=HOY)["avisos"] == []
    listo = P.evaluar(P.FONOAR, 8, DATOS, dict(MARCAS, analisis="2026-12-09"), hoy=HOY)
    assert listo["faltan"] == [] and P.lineas(listo) == [] and P.botones(listo, "p1") == []


def test_fonoar_analisis_inicial():
    sin = dict(DATOS, analisis_inicial=False)
    assert P.evaluar(P.FONOAR, 1, sin, MARCAS, hoy=HOY)["avisos"] == []
    s2 = P.evaluar(P.FONOAR, 2, sin, MARCAS, hoy=HOY)
    assert s2["avisos"] == ["🎙️ Falta el análisis acústico inicial: pedíselo pronto para poder compararlo "
                            "con el final."]
    # Pedido hace poco: queda en la lista como esperando, sin aviso.
    pedido = dict(MARCAS, analisis_inicial_pedido="2026-12-01")
    s3 = P.evaluar(P.FONOAR, 3, sin, pedido, hoy=HOY)
    assert s3["avisos"] == []
    assert P.lineas(s3) == ["• Protocolo Fonoar: falta análisis acústico inicial (pedido, esperando)"]
    paso = next(p for p in s3["pasos"] if p["id"] == "analisis_inicial")
    assert paso["como"] == "pedido el 01/12, esperando resultado" and not paso["pedible"]
    # Ya pedido: solo queda el botón «ya lo tengo».
    assert [b[0]["callback_data"] for b in P.botones(s3, "p1")] == ["pr:b:p1"]
    # Pedido hace más de 3 semanas y sin resultado: aviso.
    viejo = dict(MARCAS, analisis_inicial_pedido="2026-11-12")
    assert "⏳ El análisis acústico inicial se pidió el 12/11" in P.evaluar(P.FONOAR, 4, sin, viejo, hoy=HOY)["avisos"][0]
    # Pasada la sesión 6 ya no se pide el inicial.
    assert "análisis acústico inicial" not in " ".join(P.evaluar(P.FONOAR, 7, sin, MARCAS, hoy=HOY)["faltan"])


def test_fonoar_analisis_final_pedido():
    pedido = dict(MARCAS, analisis_pedido="2026-12-07")
    s7 = P.evaluar(P.FONOAR, 7, DATOS, pedido, hoy=HOY)
    assert s7["avisos"] == ["⚠️ Falta el análisis acústico final de la voz y quedan pocas sesiones. "
                            "Se pidió el 07/12 y todavía no llegó."]
    s8 = P.evaluar(P.FONOAR, 8, DATOS, pedido, hoy=HOY)
    assert s8["avisos"][0] == ("⚠️ Última sesión: falta el análisis acústico final de la voz. Se pidió el 07/12 "
                               "y todavía no llegó. No des el alta sin él.")
    s6 = P.evaluar(P.FONOAR, 6, DATOS, dict(MARCAS, analisis_pedido="2026-11-10"), hoy=HOY)
    assert s6["avisos"][0].startswith("⏳ El análisis acústico final se pidió el 10/11")


def test_numero_desconocido_no_inventa_urgencias():
    est = P.evaluar(P.FONOAR, None, {"anamnesis": True})
    assert est["avisos"] == []
    assert "análisis acústico inicial" in est["faltan"] and "análisis acústico final" in est["faltan"]


def test_clasificar_analisis_inicial_y_final():
    ev = "2026-11-11T09:30:00-03:00"
    f = [{"fecha": "2026-06-01"}, {"fecha": "2026-10-20"}, {"fecha": "2026-11-18"},
         {"fecha": "2026-12-16"}, {"fecha": "2027-01-10"}, {"fecha": None}]
    ini, fin = P.clasificar_analisis(f, ev, "2026-12-16T10:00:00-03:00")
    # El de junio es de otro tratamiento; el de octubre (antes de evaluar) cuenta como inicial.
    assert [x["fecha"] for x in ini] == ["2026-10-20", "2026-11-18"]
    assert [x["fecha"] for x in fin] == ["2026-12-16", "2027-01-10"]
    # Sin fecha de la sesión 5: el corte es la evaluación + 5 semanas (16/12).
    ini, fin = P.clasificar_analisis(f, ev)
    assert [x["fecha"] for x in fin] == ["2026-12-16", "2027-01-10"]
    # Sin evaluación: el primero es inicial y el último final, nunca el mismo para los dos.
    ini, fin = P.clasificar_analisis(f[:1], None)
    assert ini == f[:1] and fin == []
    ini, fin = P.clasificar_analisis(f[:3], None)
    assert ini == f[:1] and fin == [f[2]]


def test_comparacion_inicial_final():
    praat_i = {"fecha": "2026-11-12T10:00:00-03:00", "f0_mean": 180.0, "jitter_local_pct": 1.2, "hnr_db": 14.0}
    praat_f = {"fecha": "2026-12-20T10:00:00-03:00", "f0_mean": 195.0, "jitter_local_pct": 0.6, "hnr_db": None}
    c = P.comparar(praat_i, praat_f)
    assert c["inicial_fecha"] == "2026-11-12" and c["final_fecha"] == "2026-12-20"
    assert [(x["nombre"], x["inicial"], x["final"]) for x in c["filas"]] == [("F0 media", 180.0, 195.0),
                                                                             ("Jitter local", 1.2, 0.6)]
    ana = lambda f0, jit: {"fecha": "2026-12-20", "f0_mean": f0, "cross_check": {  # noqa: E731
        "origen_externo": "ANAGRAF", "anagraf": {"f0": {"valor": f0, "referencia": "100/150 (masc) 200/250 (fem)"},
                                                 "jitter": {"valor": jit, "referencia": "<1"},
                                                 "b3": {"estado": "dudoso"}}}}
    c = P.comparar(ana(152.0, 1.31), ana(150.0, 0.8))
    assert c["programa"] == "ANAGRAF"
    assert [(x["nombre"], x["unidad"], x["inicial"], x["final"]) for x in c["filas"]] == [
        ("F0", "Hz", 152.0, 150.0), ("Jitter", "cc", 1.31, 0.8)]
    # Programas distintos: el jitter de ANAGRAF (cc) no se compara con el de Praat (%).
    c = P.comparar(ana(152.0, 1.31), dict(praat_f, jitter_local_pct=0.6))
    assert [x["nombre"] for x in c["filas"]] == ["F0 media"] and "programas distintos" in c["nota"]
    assert P.comparar(praat_i, None) is None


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
    assert est["sesion"] == 7 and est["faltan"] == ["indicaciones de la evaluación", "análisis acústico final"]
    assert "antes del alta" in est["avisos"][0] and est["comparacion"] is None
    # El análisis inicial cargado en la app (evaluación 11/11) cuenta como inicial, no como final.
    tablas["analisis_acusticos"].append({"paciente_id": "p1", "id": "i", "fecha": "2026-11-13T10:00:00-03:00",
                                         "f0_mean": 180.0})
    assert "antes del alta" in P.estado_paciente("p1", turno_id="t7")["avisos"][0]
    # El análisis final traído impreso y guardado como estudio en la ficha sí cuenta.
    tablas["archivos_paciente"] = [{"paciente_id": "p1", "tipo": "estudio", "titulo": "Análisis acústico",
                                    "notas": "", "fecha": "2026-12-17"}]
    assert P.estado_paciente("p1", turno_id="t7")["avisos"] == []
    # Con el final cargado en la app, se comparan los dos.
    tablas["analisis_acusticos"].append({"paciente_id": "p1", "id": "f", "fecha": "2026-12-18T10:00:00-03:00",
                                         "f0_mean": 196.0})
    comp = P.estado_paciente("p1", turno_id="t7")["comparacion"]
    assert comp["filas"] == [{"clave": "f0_mean", "nombre": "F0 media", "unidad": "Hz", "inicial": 180.0,
                              "final": 196.0, "referencia": ""}]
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
EST7 = dict(P.evaluar(P.FONOAR, 7, {"anamnesis": True, "analisis_inicial": True}, {"indicaciones": "2026-11-11"},
                      hoy=AHORA.date()), paciente_id="p1")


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
    assert d["reply_markup"]["inline_keyboard"] == [
        [{"text": "📨 Ya pedí el análisis final", "callback_data": "pr:q:p1"}],
        [{"text": "🎙️ Ya tengo el análisis final", "callback_data": "pr:a:p1"}]]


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
    assert enviados[-1] == "✅ Anotado para Marta Gómez: análisis acústico final de la voz recibido (antes del alta)."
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


def test_boton_pedido_marca_esperando(monkeypatch):
    monkeypatch.setattr(A, "_nombre_paciente", lambda pid: "Marta Gómez")
    marcados = []
    monkeypatch.setattr(P, "marcar", lambda pid, paso, hecho=True, sb=None: marcados.append((pid, paso)))
    assert A.registrar_protocolo("p1", "p") == ("✅ Anotado para Marta Gómez: análisis acústico inicial pedido, "
                                                "esperando resultado.")
    assert A.registrar_protocolo("p1", "q").endswith("análisis acústico final pedido, esperando resultado.")
    assert marcados == [("p1", "analisis_inicial_pedido"), ("p1", "analisis_pedido")]


def test_marcar_pedido_es_valido(monkeypatch):
    config = _entorno(monkeypatch, {"pacientes": [PAC_FONOAR]}, [1, 2, 3])
    P.marcar("p1", "analisis_inicial_pedido")
    est = P.estado_paciente("p1")
    assert "análisis acústico inicial (pedido, esperando)" in est["faltan"]
    assert "analisis_inicial_pedido" in config["protocolos"]["p1"]["t0"]


# ─── Evaluación: aviso antes del turno y tipo sin código ────────────────

import agenda_fonoar as AF  # noqa: E402


def test_codigo_de_la_agenda_dice_si_es_evaluacion():
    ev = AF.interpretar_paciente("PEREZ ANA EVAL")
    assert (ev["tipo"], ev["tipo_claro"]) == ("evaluacion", True)
    tto = AF.interpretar_paciente("PEREZ ANA TTO")
    assert (tto["tipo"], tto["tipo_claro"]) == ("terapia", True)
    nada = AF.interpretar_paciente("PEREZ ANA")
    assert (nada["tipo"], nada["tipo_claro"]) == ("control", False)
    assert AF.interpretar_paciente("CLASE DE CANTO PEREZ ANA")["tipo_claro"] is True


def test_tipo_sin_codigo_en_las_notas():
    assert AF.tipo_sin_codigo("Importado de la agenda de Fonoar · Sin código EVAL/TTO · Original: PEREZ ANA")
    # Turnos importados antes de la marca: se mira el campo original.
    assert AF.tipo_sin_codigo("Importado de la agenda de Fonoar · O. social: IOMA · Original: PEREZ ANA")
    assert not AF.tipo_sin_codigo("Importado de la agenda de Fonoar · Original: PEREZ ANA EVAL")
    assert not AF.tipo_sin_codigo("Importado de la agenda de Fonoar · Original: PEREZ ANA TTO\n\n[10/12 · Evolución] x")
    assert not AF.tipo_sin_codigo("Turno cargado a mano")
    assert not AF.tipo_sin_codigo("")


TURNO_EVAL = {"turno_id": "t0", "paciente_id": "p1", "paciente": "Paciente Inventado", "cuando": "mié 09/12 10:00",
              "tipo": "evaluación", "sesion": "evaluación", "centro": "Fonoar La Plata",
              "atencion": "paciente clínico (voz)", "notas": "Importado de la agenda de Fonoar · Original: X EVAL"}
EST0 = dict(P.evaluar(P.FONOAR, 0, {"anamnesis": False, "analisis_inicial": False}, {}, hoy=AHORA.date()),
            paciente_id="p1")


def test_evaluacion_va_primero_con_lo_que_se_pide():
    ls, bot = P.lineas_evaluacion(TURNO_EVAL, EST0)
    assert ls == ["📋 Mati, el que sigue es evaluación.",
                  "• Solicitar: 8 sesiones de fonoaudiología",
                  "• Solicitar: cuadernillo terapéutico vocal Fonoar",
                  "• Solicitar: análisis acústico de la voz / laboratorio de la voz"]
    assert bot == []
    # Sin el estado del protocolo (si falló la lectura) igual avisa por la etiqueta del turno.
    assert P.lineas_evaluacion(TURNO_EVAL, None)[0][0] == "📋 Mati, el que sigue es evaluación."


def test_fuera_de_fonoar_no_hay_papelito_de_fonoar():
    t = dict(TURNO_EVAL, centro="DUE Brandsen")
    assert P.lineas_evaluacion(t, None) == ([], [])
    assert P.lineas_evaluacion(dict(t, sesion="1ª registrada", tipo="control"), None, True) == ([], [])


def test_tratamiento_con_codigo_no_pregunta_nada():
    t = dict(TURNO_EVAL, sesion="sesión 3 de 8", tipo="terapia")
    assert P.lineas_evaluacion(t, EST7) == ([], [])


def test_primer_turno_sin_codigo_avisa_igual_y_pide_confirmar():
    t = dict(TURNO_EVAL, turno_id="abcdef12", sesion="1ª registrada", tipo="control")
    ls, bot = P.lineas_evaluacion(t, None, sin_codigo=True)
    assert ls[0].startswith("❓ Mati, el que sigue es su primer turno y la agenda de Fonoar no dice")
    assert "• Solicitar: cuadernillo terapéutico vocal Fonoar" in ls
    assert bot == [[{"text": "📋 Es evaluación", "callback_data": "tt:e:abcdef12"},
                    {"text": "Es tratamiento", "callback_data": "tt:t:abcdef12"}]]


def test_turno_sin_codigo_de_paciente_en_curso_pregunta_igual():
    t = dict(TURNO_EVAL, turno_id="abcdef12", sesion="4ª registrada", tipo="control")
    ls, bot = P.lineas_evaluacion(t, None, sin_codigo=True)
    assert ls == ["❓ Mati, la agenda de Fonoar no dice si el que sigue es evaluación o tratamiento: por ahora "
                  "lo cuento como tratamiento. Confirmame cuál es."]
    assert len(bot[0]) == 2
    # Ya confirmado (tipo cambiado), no vuelve a preguntar.
    assert P.lineas_evaluacion(dict(t, tipo="terapia"), None, sin_codigo=True) == ([], [])


def test_aviso_previo_de_evaluacion_arranca_con_mati(monkeypatch):
    monkeypatch.setattr(A, "h_resumen_paciente", lambda pid: {})
    monkeypatch.setattr(A, "_ultima_evolucion", lambda pid, antes: "")
    monkeypatch.setattr(A, "h_practica_paciente", lambda pid: {})
    monkeypatch.setattr(A, "_protocolo_turno", lambda t: EST0)
    txt = A.texto_previa(TURNO_EVAL, 30)
    lineas = txt.split("\n")
    assert lineas[0] == "📋 Mati, el que sigue es evaluación."
    assert lineas[3] == "• Solicitar: análisis acústico de la voz / laboratorio de la voz"
    assert lineas[4].startswith("⏰ En 30 min:")
    assert txt.count("Solicitar: 8 sesiones") == 1  # no se repite abajo


def test_aviso_previo_sin_codigo_manda_botones(monkeypatch):
    config = {"chat_id": "555"}
    monkeypatch.setattr(A, "config_leer", lambda k, d=None: config.get(k, d))
    monkeypatch.setattr(A, "config_guardar", lambda k, v: config.__setitem__(k, v) or True)
    monkeypatch.setattr(A, "_ahora", lambda: datetime(2026, 12, 9, 9, 30, tzinfo=ZONA))
    t = dict(TURNO_EVAL, turno_id="abcdef12", sesion="1ª registrada", tipo="control",
             notas="Importado de la agenda de Fonoar · Sin código EVAL/TTO · Original: X")
    monkeypatch.setattr(A, "h_agenda", lambda d="", h="": {"turnos": [t]})
    monkeypatch.setattr(A, "texto_previa", lambda t, m: "⏰ resumen")
    monkeypatch.setattr(A, "_protocolo_turno", lambda t: None)
    monkeypatch.setattr(A, "preguntar_asistencia", lambda *a, **k: 0)
    tg = []
    monkeypatch.setattr(A, "_tg", lambda m, d, timeout=20: tg.append((m, d)) or {"ok": True})
    from fastapi.testclient import TestClient
    from fastapi import FastAPI
    app = FastAPI()
    app.include_router(A.router)
    assert TestClient(app).post("/api/asistente/previa").json()["avisos"] == 1
    m, d = tg[-1]
    assert d["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == "tt:e:abcdef12"


def test_boton_es_evaluacion_cambia_el_turno(monkeypatch):
    monkeypatch.setattr(A, "chat_vinculado", lambda: "555")
    tg, enviados, cambios = [], [], []
    monkeypatch.setattr(A, "_tg", lambda m, d, timeout=20: tg.append((m, d)) or {"ok": True})
    monkeypatch.setattr(A, "enviar", lambda texto, chat_id="": enviados.append(texto) or {"ok": True})
    monkeypatch.setattr(A, "_actualizar_turno", lambda tid, **c: cambios.append((tid, c)))
    tid = "11111111-2222-3333-4444-555555555555"
    A._procesar_callback({"id": "cb", "data": f"tt:e:{tid}", "message": {
        "chat": {"id": 555}, "message_id": 9,
        "reply_markup": {"inline_keyboard": [[{"text": "a", "callback_data": f"tt:e:{tid}"},
                                              {"text": "b", "callback_data": f"tt:t:{tid}"}],
                                             [{"text": "x", "callback_data": "pr:a:p1"}]]}}})
    assert cambios == [(tid, {"tipo": "evaluacion", "motivo": "Evaluación"})]
    assert enviados[-1].startswith("✅ Anotado: es evaluación.")
    assert "• Solicitar: 8 sesiones de fonoaudiología" in enviados[-1]
    editado = next(d for m, d in tg if m == "editMessageReplyMarkup")
    assert editado["reply_markup"]["inline_keyboard"] == [[{"text": "x", "callback_data": "pr:a:p1"}]]
    A._procesar_callback({"id": "cb", "data": f"tt:t:{tid}", "message": {"chat": {"id": 555}}})
    assert cambios[-1] == (tid, {"tipo": "terapia", "motivo": "Tratamiento"})
    assert enviados[-1] == "✅ Anotado: es tratamiento."


def test_registra_fecha_de_evaluacion_e_inicio_del_tratamiento():
    ahora = datetime(2026, 12, 20, 12, 0, tzinfo=ZONA)
    turnos = [
        {"id": "a", "fecha_hora": "2026-11-04T10:00:00-03:00", "tipo": "evaluacion", "estado": "completado"},
        {"id": "b", "fecha_hora": "2026-11-11T10:00:00-03:00", "tipo": "terapia", "estado": "no_asistio"},
        {"id": "c", "fecha_hora": "2026-11-18T10:00:00-03:00", "tipo": "terapia", "estado": "completado"},
        {"id": "d", "fecha_hora": "2026-11-25T10:00:00-03:00", "tipo": "terapia", "estado": "completado"},
    ]
    a = tratamiento.numerar(turnos, ahora=ahora)["actual"]
    assert a["evaluacion_fecha"] == "2026-11-04T10:00:00-03:00"
    # La falta del 11/11 no cuenta: el tratamiento empieza el 18/11 (sesión 1).
    assert a["inicio_tratamiento_fecha"] == "2026-11-18T10:00:00-03:00"
    solo_eval = tratamiento.numerar(turnos[:1], ahora=ahora)["actual"]
    assert solo_eval["inicio_tratamiento_fecha"] is None
