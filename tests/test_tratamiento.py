"""Tratamiento clínico: número de sesión y asistencia (server_api/tratamiento.py)
y su uso en el asistente (agenda separada de las clases de canto, «¿vino?»)."""
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server_api"))

import asistente as A  # noqa: E402
from fechas import ZONA  # noqa: E402
from tratamiento import es_canto, etiqueta, numerar  # noqa: E402

AHORA = datetime(2026, 12, 9, 12, 0, tzinfo=ZONA)


def _t(i, fecha, tipo="terapia", estado="completado"):
    return {"id": f"t{i}", "fecha_hora": f"{fecha}T09:30:00-03:00", "tipo": tipo, "estado": estado}


def test_evaluacion_va_aparte_y_faltas_no_consumen_numero():
    """Fonoar: evaluación + 8 sesiones de tratamiento (9 encuentros)."""
    tr = numerar([
        _t(1, "2026-11-11", "evaluacion"), _t(2, "2026-11-18"), _t(3, "2026-11-25", estado="no_asistio"),
        _t(4, "2026-12-02"), _t(5, "2026-12-09", estado="programado"),  # hoy 9:30, ya pasó
        _t(6, "2026-12-16", estado="programado"), _t(7, "2026-12-23", estado="cancelado"),
    ], ahora=AHORA)
    num = {s["turno_id"]: (s["numero"], s["condicion"]) for s in tr["sesiones"]}
    assert num == {"t1": (0, "asistió"), "t2": (1, "asistió"), "t3": (None, "faltó"), "t4": (2, "asistió"),
                   "t5": (3, "sin confirmar"), "t6": (4, "próxima"), "t7": (None, "canceló")}
    a = tr["actual"]
    assert (a["asistidas"], a["faltas"], a["canceladas"], a["sin_confirmar"], a["proximas"]) == (3, 1, 1, 1, 1)
    assert (a["ultima_numero"], a["restantes"], a["conocido"]) == (3, 4, True)
    assert a["empezo_con_evaluacion"] and a["evaluacion_turno_id"] == "t1"
    assert etiqueta(tr["sesiones"][0]) == "evaluación"
    assert etiqueta(tr["sesiones"][4]) == "sesión 3 de 8"


def test_paciente_que_venia_de_antes_numera_relativo_hasta_saber_previas():
    turnos = [_t(1, "2026-11-11"), _t(2, "2026-11-18"), _t(3, "2026-12-02")]
    rel = numerar(turnos, previas=None, ahora=AHORA)
    assert [etiqueta(s) for s in rel["sesiones"]] == ["1ª registrada", "2ª registrada", "3ª registrada"]
    assert rel["actual"]["restantes"] is None
    real = numerar(turnos, previas=3, ahora=AHORA)  # «el 2/12 hizo la 6ª»
    assert [s["numero"] for s in real["sesiones"]] == [4, 5, 6]
    assert real["actual"]["restantes"] == 2


def test_nueva_evaluacion_abre_otro_tratamiento():
    tr = numerar([_t(1, "2026-10-01", "evaluacion")] + [_t(i, f"2026-10-{i + 1:02d}") for i in range(2, 9)]
                 + [_t(20, "2026-12-02", "evaluacion"), _t(21, "2026-12-09", estado="programado")], ahora=AHORA)
    assert tr["sesiones"][7]["numero"] == 7 and tr["sesiones"][8]["numero"] == 0
    assert tr["sesiones"][8]["es_evaluacion"] and tr["sesiones"][9]["numero"] == 1
    assert tr["actual"]["asistidas"] == 1 and tr["actual"]["ultima_numero"] == 1
    assert tr["actual"]["evaluacion_turno_id"] == "t20"


def test_clases_de_canto_no_son_sesiones():
    assert es_canto({"motivo": "Clase de canto"})
    assert es_canto({"notas": "Importado de la planilla de alumnos de canto (Fonoar)"})
    assert es_canto({"pacientes": {"tipo_atencion": "canto"}})
    assert not es_canto({"motivo": "Tratamiento", "pacientes": {"tipo_atencion": "voz"}})


def _agenda(turnos, aviso=""):
    out = {"turnos": turnos}
    if aviso:
        out["aviso"] = aviso
    return out


PAC = {"turno_id": "11111111-aaaa", "cuando": "mié 09/12 09:30", "fecha_hora_iso": "2026-12-09T12:30:00+00:00",
       "duracion_min": 30, "paciente": "Yesica Alvarez", "paciente_id": "p1", "tipo": "tratamiento",
       "sesion": "sesión 4 de 8", "centro": "Fonoar La Plata", "estado": "programado",
       "atencion": "paciente clínico (voz)"}
ALU = {"turno_id": "22222222-bbbb", "cuando": "mié 09/12 15:00", "fecha_hora_iso": "2026-12-09T18:00:00+00:00",
       "duracion_min": 60, "paciente": "Lara Rozenfeld", "paciente_id": "p2", "tipo": "control", "sesion": "",
       "centro": "Fonoar La Plata", "estado": "programado", "atencion": "clase de canto (alumno, no es paciente)"}


def test_agenda_separa_pacientes_de_alumnos_y_avisa_si_no_llego_fonoar(monkeypatch):
    monkeypatch.setattr(A, "h_agenda", lambda d="", h="": _agenda([ALU], A.fonoar_sin_cargar(d, h, [ALU])))
    monkeypatch.setattr(A, "_ahora", lambda: datetime(2026, 12, 8, 15, 0, tzinfo=ZONA))
    d = datetime(2026, 12, 9).date()
    txt = A._texto_agenda(d, d, "Mañana")
    assert "🩺 Pacientes: ninguno cargado." in txt
    assert "todavía no llegó" in txt and "no digas" not in txt
    assert txt.endswith("🎤 Clases de canto (1):\n• 15:00 Lara Rozenfeld")
    # Con la agenda de Fonoar cargada no hay aviso, y el paciente lleva su número de sesión.
    pac = dict(PAC, notas="Importado de la agenda de Fonoar")
    assert A.fonoar_sin_cargar("2026-12-09", "2026-12-09", [pac, ALU]) == ""
    monkeypatch.setattr(A, "h_agenda", lambda d="", h="": _agenda([pac, ALU]))
    txt = A._texto_agenda(d, d, "Mañana")
    assert "• 09:30 Yesica Alvarez — tratamiento, sesión 4 de 8 (Fonoar La Plata)" in txt


def test_aviso_fonoar_solo_miercoles_futuros(monkeypatch):
    monkeypatch.setattr(A, "_ahora", lambda: datetime(2026, 12, 8, 15, 0, tzinfo=ZONA))
    assert A.fonoar_sin_cargar("2026-12-10", "2026-12-11", []) == ""   # jueves y viernes
    assert A.fonoar_sin_cargar("2026-12-02", "2026-12-02", []) == ""   # miércoles pasado
    assert "9 de diciembre" in A.fonoar_sin_cargar("2026-12-07", "2026-12-13", [])


def test_pregunta_asistencia_una_vez_y_registra_con_boton(monkeypatch):
    config = {"chat_id": "555"}
    monkeypatch.setattr(A, "config_leer", lambda k, d=None: config.get(k, d))
    monkeypatch.setattr(A, "config_guardar", lambda k, v: config.__setitem__(k, v) or True)
    tg, enviados, cambios = [], [], []
    monkeypatch.setattr(A, "_tg", lambda m, d, timeout=20: tg.append((m, d)) or {"ok": True})
    monkeypatch.setattr(A, "enviar", lambda texto, chat_id="": enviados.append(texto) or {"ok": True})
    monkeypatch.setattr(A, "h_agenda", lambda d="", h="": _agenda([PAC, ALU]))
    # 10:20: el turno de las 9:30 (30 min) ya terminó; la clase de las 15 no.
    ahora = datetime(2026, 12, 9, 10, 20, tzinfo=ZONA)
    assert A.preguntar_asistencia(ahora) == 1
    msg = tg[-1][1]
    assert "Yesica Alvarez — sesión 4 de 8" in msg["text"]
    fila = msg["reply_markup"]["inline_keyboard"][0]
    assert [b["callback_data"] for b in fila] == ["as:v:11111111-aaaa", "as:f:11111111-aaaa", "as:c:11111111-aaaa"]
    assert A.preguntar_asistencia(ahora) == 0  # no repite
    # Toca «Faltó»: se marca no_asistio y se saca su fila.
    monkeypatch.setattr(A, "_turno", lambda tid: {"id": tid, "fecha_hora": "2026-12-09T12:30:00+00:00",
                                                  "paciente_id": "p1", "motivo": "Tratamiento",
                                                  "pacientes": {"nombre_completo": "Yesica Alvarez"}})
    monkeypatch.setattr(A, "_actualizar_turno", lambda tid, **c: cambios.append((tid, c)))
    import tratamiento
    monkeypatch.setattr(tratamiento, "tratamiento_paciente", lambda pid, sb=None, ahora=None: {
        "sesiones": [], "actual": {"plan": 8, "asistidas": 3, "faltas": 1, "restantes": 4}})
    A._procesar_callback({"id": "q", "data": "as:f:11111111-aaaa",
                          "message": {"chat": {"id": 555}, "message_id": 9, "reply_markup": msg["reply_markup"]}})
    assert cambios == [("11111111-aaaa", {"estado": "no_asistio"})]
    assert tg[-1][0] == "editMessageReplyMarkup" and tg[-1][1]["reply_markup"]["inline_keyboard"] == []
    assert enviados[-1].startswith("❌ Yesica Alvarez") and "faltó" in enviados[-1] and "1 faltas" in enviados[-1]


def test_previa_de_alumno_sin_datos_clinicos(monkeypatch):
    monkeypatch.setattr(A, "h_resumen_paciente", lambda pid: (_ for _ in ()).throw(AssertionError("clínico")))
    import canto
    monkeypatch.setattr(canto, "resumen_alumno", lambda pid: ["• Repertorio: Alfonsina y el mar"])
    txt = A.texto_previa(ALU, 20)
    assert txt == "🎤 En 20 min: clase de canto con Lara Rozenfeld — 15:00\n• Repertorio: Alfonsina y el mar"
