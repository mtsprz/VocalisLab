"""Cambios de horario en la agenda de Fonoar: cada secretaria los escribe distinto."""
import os
import sys
from datetime import datetime

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server_api"))
sys.path.insert(0, os.path.dirname(__file__))

import asistente as A  # noqa: E402
from agenda_fonoar import es_bloqueado, es_libre, importar_agenda, interpretar_paciente, parsear_agenda  # noqa: E402
from planilla_canto import NOTA_PLANILLA  # noqa: E402
from test_agenda_fonoar import _Base  # noqa: E402

DIA = "2026-12-23"


def _mail(*filas):
    return parsear_agenda("Turnos del 23/12/2026\n" + "\n".join(f"{h}\t{p}\t{o}\t" for h, p, o in filas))


def _turno(i, pid, hora, **k):
    return {"id": i, "paciente_id": pid, "fecha_hora": f"{DIA}T{hora}:00-03:00", "estado": "programado", **k}


@pytest.fixture
def bot(monkeypatch):
    config, avisos, propuestas = {"chat_id": "5"}, [], []
    monkeypatch.setattr(A, "config_leer", lambda k, d=None: config.get(k, d))
    monkeypatch.setattr(A, "config_guardar", lambda k, v: config.__setitem__(k, v) or True)
    monkeypatch.setattr(A, "avisar", avisos.append)
    monkeypatch.setattr(A, "proponer", lambda chat, p, texto="", minutos=30: propuestas.append((p, minutos)))
    monkeypatch.setattr(A, "p_reprogramar", None)
    monkeypatch.setitem(A.ACCIONES, "reprogramar_turno", (lambda **a: {"resumen": f"mover {a}"}, None, ""))
    monkeypatch.setitem(A.ACCIONES, "agendar_turno", (lambda **a: {"resumen": f"agendar {a}"}, None, ""))
    return config, avisos, propuestas


@pytest.mark.parametrize("texto", ["-> BLOQUEADO", "Bloq.", "BLOQUEAR", "NO DAR TURNO", "no agendar", "OCUPADO",
                                   "ALMUERZO", "Feriado", "REUNION", "RESERVADO"])
def test_horarios_que_no_se_toman(texto):
    a = _mail(("09:00", texto, ""))
    assert a["turnos"] == [] and a["bloqueados"] == ["09:00"]


@pytest.mark.parametrize("texto,nombre", [
    ("HOY JAVIER", "Javier"), ("viene Javier 11 hs", "Javier"), ("JAVIER (reprogramado)", "Javier"),
    ("RESERVADO JAVIER", "Javier")])
def test_nombres_con_aclaraciones(texto, nombre):
    d = interpretar_paciente(texto)
    assert d["nombre"] == nombre and d["dudoso"] and not es_bloqueado(texto)


def test_aclaraciones_no_ensucian_un_nombre_completo():
    d = interpretar_paciente("HOY FERREYRA JAVIER 11:00 hs TTO")
    assert (d["nombre"], d["tipo"], d["dudoso"]) == ("Ferreyra Javier", "terapia", False)


def test_hoy_javier_es_el_paciente_que_cambio_de_horario(bot):
    config, avisos, propuestas = bot
    base = _Base([{"id": "p1", "nombre_completo": "Ferreyra Javier"}, {"id": "p2", "nombre_completo": "Lopez Javier"},
                  {"id": "f", "nombre_completo": "Hoy Javier"}])
    base.tablas["turnos"] = [_turno("t1", "p1", "14:30")]
    r = importar_agenda(_mail(("11:00", "HOY JAVIER", "")), sb=base)
    assert r["pacientes_nuevos"] == r["turnos_nuevos"] == 0 and len(base.tablas["pacientes"]) == 3
    assert "Creo que es Ferreyra Javier" in avisos[0]
    p, minutos = propuestas[0]
    assert p["nombre"] == "reprogramar_turno" and minutos > 600
    assert p["args"] == {"turno_id": "t1", "fecha": DIA, "hora": "11:00"}
    assert base.tablas["turnos"][0]["fecha_hora"].endswith("14:30:00-03:00")  # sin confirmar no se mueve


def test_si_hay_varios_javier_pregunta(bot):
    _, avisos, propuestas = bot
    base = _Base([{"id": "p1", "nombre_completo": "Ferreyra Javier"}, {"id": "p2", "nombre_completo": "Lopez Javier"}])
    importar_agenda(_mail(("11:00", "JAVIER", "")), sb=base)
    assert not propuestas and "¿Es Ferreyra Javier o Lopez Javier?" in avisos[0]


def test_no_propone_a_quien_ya_figura_en_el_mail(bot):
    base = _Base([{"id": "p1", "nombre_completo": "Ferreyra Javier"}])
    r = importar_agenda(_mail(("11:00", "JAVIER", ""), ("14:30", "FERREYRA JAVIER TTO", "IOMA")), sb=base)
    assert r["sin_identificar"][0]["posibles"] == [] and r["turnos_nuevos"] == 1


def test_nombre_completo_a_otra_hora_se_mueve(bot):
    _, avisos, _p = bot
    base = _Base([{"id": "p1", "nombre_completo": "Ferreyra Javier"}])
    base.tablas["turnos"] = [_turno("t1", "p1", "14:30", notas="x")]
    mail = _mail(("11:00", "FERREYRA JAVIER TTO", "IOMA"))
    r = importar_agenda(mail, sb=base)
    assert r["turnos_movidos"] == 1 and len(base.tablas["turnos"]) == 1
    assert base.tablas["turnos"][0]["fecha_hora"] == f"{DIA}T11:00:00-03:00" and "de las 14:30" in avisos[0]
    assert importar_agenda(mail, sb=base)["turnos_existentes"] == 1


@pytest.mark.parametrize("extra", [{"estado": "completado"}, {"modalidad": "VIRTUAL"}, {"notas": "Evolución: ok"}])
def test_no_mueve_sesiones_hechas_ni_virtuales(bot, extra):
    base = _Base([{"id": "p1", "nombre_completo": "Ferreyra Javier"}])
    base.tablas["turnos"] = [_turno("t1", "p1", "14:30", **extra)]
    r = importar_agenda(_mail(("11:00", "FERREYRA JAVIER TTO", "IOMA")), sb=base)
    assert (r["turnos_movidos"], r["turnos_nuevos"]) == (0, 1)


@pytest.mark.parametrize("filas", [
    (("11:00", "-> BLOQUEADO", ""), ("11:30", "CLASE DE CANTO JUAN BERTOTTI", "")),
    (("11:00", "CANTO JUAN BERTOTTI", ""), ("11:30", "BLOQUEADO", "")),
    (("11:00", "BLOQUEADO CANTO", ""), ("11:30", "JUAN BERTOTTI CANTO", ""))])
def test_clase_de_canto_movida_ocupa_una_hora(bot, filas):
    config, _, _p = bot
    base = _Base([{"id": "c1", "nombre_completo": "Juan Bertotti", "tipo_atencion": "canto"}])
    base.tablas["turnos"] = [_turno("t1", "c1", "16:00", duracion_min=60, motivo="Clase de canto", notas=NOTA_PLANILLA)]
    r = importar_agenda(_mail(*filas), sb=base)
    t = base.tablas["turnos"][0]
    assert r["turnos_movidos"] == 1 and len(base.tablas["turnos"]) == 1 and r["bloqueados"] == []
    assert t["fecha_hora"] == f"{DIA}T11:00:00-03:00" and t["duracion_min"] == 60 and not config.get("bloqueos")
    assert "planilla de alumnos de canto" not in t["notas"]  # la lectura de cada hora no la devuelve a las 16


def test_clase_de_canto_sin_nombre_propone_al_alumno_de_ese_dia(bot):
    _, _a, propuestas = bot
    base = _Base([{"id": "c1", "nombre_completo": "Juan Bertotti", "tipo_atencion": "canto"},
                  {"id": "c2", "nombre_completo": "Ana Paz", "tipo_atencion": "canto"}])
    base.tablas["turnos"] = [_turno("t1", "c1", "16:00", motivo="Clase de canto")]
    importar_agenda(_mail(("11:00", "BLOQUEADO", ""), ("11:30", "clase de canto", "")), sb=base)
    assert propuestas[0][0]["args"] == {"turno_id": "t1", "fecha": DIA, "hora": "11:00"}


def test_canto_y_paciente_en_la_media_hora_siguiente():
    a = _mail(("10:00", "CANTO JUAN BERTOTTI", ""), ("10:30", "PEREZ ANA TTO", "IOMA"))
    assert [t["duracion_min"] for t in a["turnos"]] == [30, 30]


def test_comentarios_y_desconocidos_sin_datos_no_crean_pacientes(bot):
    base = _Base([{"id": "p1", "nombre_completo": "Perez Ana"}])
    r = importar_agenda(_mail(("09:00", "JAVIER EN LUGAR DE PEREZ ANA", ""), ("10:00", "LLAMAR A SECRETARIA", ""),
                              ("11:00", "GOMEZ LAURA", ""), ("12:00", "RUIZ PABLO", "OSDE")), sb=base)
    assert len(r["sin_identificar"]) == 3 and r["pacientes_nuevos"] == 1
    assert [t["fecha_hora"][11:16] for t in base.tablas["turnos"]] == ["12:00"]


def test_reprogramar_por_el_bot_suelta_la_clase_de_la_planilla(monkeypatch):
    cambios = {}
    monkeypatch.setattr(A, "_ahora", lambda: datetime(2026, 12, 22, 12, 0, tzinfo=A.ZONA))
    monkeypatch.setattr(A, "_turno", lambda i: {"id": i, "notas": NOTA_PLANILLA})
    monkeypatch.setattr(A, "_actualizar_turno", lambda i, **c: cambios.update(c))
    A.e_reprogramar("t1", DIA, "11:00")
    assert "planilla de alumnos de canto" not in cambios["notas"] and "T11:00" in cambios["fecha_hora"]


@pytest.mark.parametrize("texto", ["LIBRE", "LIBRE X HOY", "Libreeeeee", "---> LIBRE", "libre por hoy", "HORARIO LIBRE",
                                   "Turno disponible", "LIBRE 14:30 HS", "LIIBREE", "VACIO", "---"])
def test_horario_libre_no_crea_paciente_ni_turno(texto):
    base = _Base()
    importar_agenda(_mail(("14:30", texto, ""), ("15:00", "PEREZ ANA TTO", "IOMA")), sb=base)
    assert [p["nombre_completo"] for p in base.tablas["pacientes"]] == ["Perez Ana"]
    assert len(base.tablas["turnos"]) == 1


@pytest.mark.parametrize("texto", ["LIBRERO ANA", "LIBRE JUAN PEREZ", "PEREZ LIBERTAD", "HOY JAVIER", "CLASE DE CANTO", ""])
def test_un_nombre_no_es_un_horario_libre(texto):
    assert not es_libre(texto)
