"""Turnos tentativos (falta confirmar con el paciente) y reprogramar sin perder faltas ni cancelaciones."""
import asyncio

import pytest
from fastapi import HTTPException

from test_agenda_fonoar import HTML
from test_correcciones import base, dia, turno  # noqa: F401
import agenda_fonoar as AF
import api_clinica
import asistente as A
import estado_paciente as E
import notas_sesion as N
import tratamiento as T


@pytest.fixture(autouse=True)
def sin_google(monkeypatch):
    monkeypatch.setattr(A, "_google_id", lambda: "")
    monkeypatch.setattr(A, "_superpuestos", lambda *a, **k: [])


def test_tentativo_no_cuenta_hasta_confirmar(base):  # noqa: F811
    t = base.tablas["turnos"][-1]
    t["estado"] = "tentativo"
    tr = T.tratamiento_paciente("p2")
    assert T.etiqueta(tr["sesiones"][-1]) == "tentativo" and tr["actual"]["proximas"] == 0
    assert E.resumen_paciente("p2")["sesiones"]["hechas"] == 3
    A.e_estado_turno(t["id"], "programado")
    assert T.etiqueta(T.tratamiento_paciente("p2")["sesiones"][-1]) == "sesión 4 de 8"


def test_tentativo_que_ya_paso_no_suma_ni_se_duplica(base):  # noqa: F811
    base.tablas["turnos"].append(turno(-3, estado="tentativo"))
    assert E.resumen_paciente("p2")["sesiones"]["hechas"] == 3
    with pytest.raises(ValueError, match="tentativo"):
        N.agregar_sesion("p2", dia(-3), "12:00")


def test_bot_agenda_y_mueve_tentativo(base):  # noqa: F811
    p, e, _ = A.ACCIONES["agendar_turno"]
    assert "TENTATIVO" in p("p2", dia(14), "11:00", tentativo=True)["resumen"]
    e("p2", dia(14), "11:00", tentativo=True)
    assert base.tablas["turnos"][-1]["estado"] == "tentativo"
    p, e, _ = A.ACCIONES["reprogramar_turno"]
    assert "Pasar el turno" in p("t7", dia(8), "11:00", tentativo=True)["resumen"]
    n = len(base.tablas["turnos"])
    e("t7", dia(8), "11:00", tentativo=True)
    t = next(x for x in base.tablas["turnos"] if x["id"] == "t7")
    assert t["estado"] == "tentativo" and t["fecha_hora"][:10] == dia(8) and len(base.tablas["turnos"]) == n


@pytest.mark.parametrize("estado", ["no_asistio", "cancelado"])
def test_reprogramar_una_falta_la_conserva(base, estado):  # noqa: F811
    viejo = turno(-5, estado=estado)
    base.tablas["turnos"].append(viejo)
    p, e, _ = A.ACCIONES["reprogramar_turno"]
    assert "queda como está" in p("t-5", dia(9), "10:00")["resumen"]
    e("t-5", dia(9), "10:00")
    nuevo = base.tablas["turnos"][-1]
    assert nuevo["id"] != "t-5" and nuevo["estado"] == "programado" and nuevo["tipo"] == "terapia"
    assert viejo["estado"] == estado and viejo["fecha_hora"][:10] == dia(-5)


def test_fonoar_confirma_el_tentativo(base):  # noqa: F811
    base.tablas["pacientes"][0]["nombre_completo"] = "Medina Carla"
    for hora in ("09:30", "11:00"):  # a la misma hora, o movido
        base.tablas["turnos"] = [turno(1, fecha_hora=f"2026-11-18T{hora}:00-03:00", estado="tentativo")]
        ag = AF.parsear_agenda(HTML)
        ag["turnos"] = ag["turnos"][:1]
        AF.importar_agenda(ag, sb=base)
        t = base.tablas["turnos"]
        assert len(t) == 1 and t[0]["estado"] == "programado" and "T09:30" in t[0]["fecha_hora"]


def test_sin_la_migracion_se_explica(base, monkeypatch):  # noqa: F811
    def falla(*_a):
        raise HTTPException(500, 'violates check constraint "turnos_estado_check"')
    monkeypatch.setattr(api_clinica, "_db_insert", falla)
    monkeypatch.setattr(api_clinica, "_db_update", falla)
    with pytest.raises(Exception, match="Falta activar"):
        A.e_agendar("p2", dia(14), "11:00", tentativo=True)
    with pytest.raises(Exception, match="Falta activar"):
        A.e_estado_turno("t7", "tentativo")
