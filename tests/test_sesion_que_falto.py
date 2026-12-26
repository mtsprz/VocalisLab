"""Una sesión que se hizo y no vino en la agenda, y pacientes que llegan ya evaluados por un colega."""
from datetime import timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from test_correcciones import HOY, base, dia, turno  # noqa: F401
import asistente as A
import estado_paciente as E
import notas_sesion as N
import tratamiento as T


@pytest.fixture
def derivada(base):  # noqa: F811
    """Un turno cancelado, una sesión hecha y una grabación de un día que no vino en la agenda."""
    base.tablas["turnos"] = [turno(-17, estado="cancelado"), turno(-10)]
    base.tablas["companion_sessions"] = [{"id": "g1", "patient_id": "p2", "recorded_at": f"{dia(-3)}T15:43:00+00:00",
                                          "audio_duration_sec": 900}]
    return base


def test_derivada_por_colega_y_sesion_que_falto(derivada):
    assert E.resumen_paciente("p2")["sesiones"]["conocido"] is False
    r = E.editar_seguimiento("p2", {"evaluada_por": "Laura Colega"})
    assert r["estado"] == "tratamiento" and r["automatico"] and r["evaluada_por"] == "Laura Colega"
    assert r["sesiones"]["hechas"] == 1 and r["sesiones"]["conocido"] and r["evaluacion"] is None
    antes = N.listar("p2")
    assert [g["id"] for g in antes["grabaciones_sin_turno"]] == ["g1"] and antes["hora_habitual"] == "10:00"
    d = N.agregar_sesion("p2", dia(-3), "12:30", nota="Trabajamos apoyo")
    s = d["sesiones"][0]
    assert (s["etiqueta"], s["condicion"]) == ("sesión 2 de 8", "asistió") and d["grabaciones_sin_turno"] == []
    assert [g["id"] for g in s["grabaciones"]] == ["g1"] and "Trabajamos apoyo" in s["notas"][-1]["texto"]
    assert T.tratamiento_paciente("p2")["actual"]["inicio_tratamiento_fecha"][:10] == dia(-10)
    assert T.tratamiento_paciente("p2")["actual"]["evaluada_por"] == "Laura Colega"
    assert E.editar_seguimiento("p2", {"evaluada_por": ""})["sesiones"]["conocido"] is False


def test_no_duplica_ni_acepta_cualquier_cosa(derivada):
    n = len(derivada.tablas["turnos"])
    for f, h, t in ((dia(-10), "15:00", "tratamiento"), (dia(2), "10:00", "tratamiento"), ("ayer", "10:00", "tratamiento"),
                    (dia(-3), "", "tratamiento"), ("2026-02-31", "10:00", "tratamiento"), (dia(-3), "10:00", "otra")):
        with pytest.raises(ValueError):
            N.agregar_sesion("p2", f, h, t)
    assert len(derivada.tablas["turnos"]) == n
    N.agregar_sesion("p2", dia(-17), "10:00")  # ese día figuraba cancelado: sí se puede


def test_ruta(derivada):
    app = FastAPI()
    app.include_router(N.router)
    c = TestClient(app)
    ok = {"fecha": dia(-3), "hora": "12:30", "tipo": "tratamiento", "nota": ""}
    assert c.post("/api/pacientes/p2/sesiones", json=ok).status_code == 200
    r = c.post("/api/pacientes/p2/sesiones", json=ok)
    assert r.status_code == 400 and "Ya tiene una sesión" in r.json()["detail"]


def test_bot(derivada):
    p, e, _ = A.ACCIONES["agregar_sesion"]
    f = (HOY - timedelta(days=3)).strftime("%d/%m")
    r = p("p2", fecha=f, nota="Bien")["resumen"]
    assert "Registrar una sesión que faltaba de Ana Prueba" in r and "último turno" in r
    assert len(derivada.tablas["turnos"]) == 2
    e("p2", fecha=f, nota="Bien")
    t = derivada.tablas["turnos"][-1]
    assert t["fecha_hora"] == f"{dia(-3)}T10:00:00-03:00" and "Telegram] Bien" in t["notas"]
    assert "error" in p("p2", fecha=f)
    p, _e, _ = A.ACCIONES["corregir_seguimiento"]
    assert "la hizo Laura Colega" in p("p2", evaluada_por="Laura Colega")["resumen"]
