"""Lo que Matías corrige a mano manda sobre la agenda; lo demás sigue automático. Y «APTO» en el mail."""
from datetime import timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from test_borrar_errores import _Base, _Q  # noqa: F401
import agenda_fonoar as AF
import api_clinica
import asistente as A
import estado_paciente as E
import tratamiento as T
from fechas import ahora_ar

HOY = ahora_ar()


def dia(n):
    return (HOY + timedelta(days=n)).date().isoformat()


def turno(n, tipo="terapia", **k):
    return {"id": f"t{n}", "paciente_id": "p2", "fecha_hora": f"{dia(n)}T10:00:00-03:00", "tipo": tipo,
            "estado": "completado" if n < 0 else "programado", "motivo": "", "notas": "", **k}


_Q.in_ = lambda self, k, vs: self
_Q.range = lambda self, a, b: self


@pytest.fixture
def base(monkeypatch):
    b = _Base()
    b.tablas["pacientes"] = [b.tablas["pacientes"][1]]
    b.tablas["turnos"] = [turno(-40, "evaluacion"), turno(-33), turno(-26), turno(-19), turno(7)]
    monkeypatch.setattr(api_clinica, "supabase", b)
    monkeypatch.setattr(A, "_sb", lambda: b)
    monkeypatch.setattr(A, "_CACHE_CONFIG", {})
    return b


def test_sin_corregir_todo_es_automatico(base):
    r = E.resumen_paciente("p2")
    assert (r["estado"], r["sesiones"]["hechas"], r["corregido"]) == ("tratamiento", 3, [])
    assert r["ultima_evaluacion"][:10] == dia(-40) and r["inicio_tratamiento"][:10] == dia(-33)


def test_corregir_sesiones_sigue_sumando_y_vuelve_a_automatico(base):
    assert E.editar_seguimiento("p2", {"hechas": 5, "plan": 10})["sesiones"]["hechas"] == 5
    tr = T.tratamiento_paciente("p2")
    assert T.etiqueta(tr["sesiones"][-1], tr["actual"]["plan"]) == "sesión 6 de 10"
    despues = T.numerar(base.tablas["turnos"], plan=10, ahora=HOY + timedelta(days=8), conf=T.datos_paciente("p2"))
    assert despues["actual"]["ultima_numero"] == 6
    assert E.editar_seguimiento("p2", {"hechas": ""})["sesiones"]["hechas"] == 3
    r = E.editar_seguimiento("p2", {"hechas": 0})
    assert r["sesiones"]["hechas"] == 0 and r["estado"] == "evaluacion"


@pytest.mark.parametrize("n", [-45, -33, -30])
def test_corregir_evaluacion_no_abre_otro_tratamiento(base, n):
    r = E.editar_seguimiento("p2", {"fecha_evaluacion": dia(n)})
    assert r["ultima_evaluacion"][:10] == r["evaluacion"][:10] == dia(n)
    assert r["estado"] == "tratamiento"
    if n == -33:  # ese turno es la evaluación: las sesiones son las que siguen
        assert r["sesiones"]["hechas"] == 2 and r["inicio_tratamiento"][:10] == dia(-26)
    assert E.editar_seguimiento("p2", {"fecha_evaluacion": ""})["ultima_evaluacion"][:10] == dia(-40)


def test_inicio_y_validaciones_no_guardan_nada_a_medias(base):
    assert E.editar_seguimiento("p2", {"fecha_inicio": dia(-26)})["inicio_tratamiento"][:10] == dia(-26)
    antes = T.datos_paciente("p2")
    for malo in ({"fecha_inicio": dia(-50)}, {"fecha_evaluacion": dia(3)}, {"fecha_evaluacion": "ayer"},
                 {"plan": 0}, {"plan": 9, "hechas": "x"}, {"estado": "otro"}, {}):
        with pytest.raises(ValueError):
            E.editar_seguimiento("p2", malo)
    assert T.datos_paciente("p2") == antes


def test_reevaluacion_con_su_fecha(base):
    r = E.editar_seguimiento("p2", {"estado": "reevaluacion", "desde": dia(-26), "motivo": "Cirugía"})
    assert r["desde"] == dia(-26) and r["sesiones"]["hechas"] == 1 and r["ultima_evaluacion"][:10] == dia(-26)
    r = E.editar_seguimiento("p2", {"estado": "reevaluacion", "desde": dia(-19)})
    assert T.datos_paciente("p2")["reinicios"] == [dia(-19)] and r["sesiones"]["hechas"] == 0


def test_ruta_y_falla_al_guardar(base, monkeypatch):
    app = FastAPI()
    app.include_router(E.router)
    c = TestClient(app)
    assert c.put("/api/pacientes/p2/seguimiento", json={"estado": "apto"}).json()["sesiones"]["plan"] == 1
    assert c.put("/api/pacientes/p2/seguimiento", json={"plan": "mil"}).status_code == 400
    assert c.get("/api/pacientes-estado").json()["pacientes"]["p2"]["estado"] == "apto"
    monkeypatch.setattr(A, "config_guardar", lambda *_: False)
    assert c.put("/api/pacientes/p2/seguimiento", json={"plan": 12}).status_code == 503


@pytest.mark.parametrize("campo", ["PEREZ ANA APTO", "APTO PEREZ ANA", "PEREZ ANA (APTO FONO)",
                                   "PEREZ ANA - APTO FONOAUDIOLÓGICO", "PEREZ ANA EVAL APTO"])
def test_apto_en_el_mail(campo):
    d = AF.interpretar_paciente(campo)
    assert (d["nombre"], d["tipo"], d["motivo"]) == ("Perez Ana", "evaluacion", T.MOTIVO_APTO)
    assert d["tipo_claro"] and not d["dudoso"]


def test_apto_en_otra_columna_y_apellidos_parecidos():
    a = AF.parsear_agenda("Turnos del 20/12/2026\n10:00\tPEREZ ANA\tIOMA APTO\t2215550000\n10:30\tAPTOWICZ JUAN TTO\tIOMA\t")
    assert a["turnos"][0]["motivo"] == T.MOTIVO_APTO and a["turnos"][0]["obra_social"] == "IOMA"
    assert a["turnos"][1]["nombre"] == "Aptowicz Juan" and a["turnos"][1]["tipo"] == "terapia"


def test_apto_automatico_hasta_que_empieza_tratamiento(base):
    base.tablas["turnos"] = [turno(-3, "evaluacion", motivo=T.MOTIVO_APTO)]
    assert E.resumen_paciente("p2")["estado"] == "apto"
    base.tablas["turnos"].append(turno(-1))
    assert E.resumen_paciente("p2")["estado"] == "tratamiento"


def test_bot_corrige_con_confirmacion(base):
    p, e, _ = A.ACCIONES["corregir_seguimiento"]
    assert "Sesiones: 5 de 8" in p("p2", hechas=5)["resumen"] and T.datos_paciente("p2") == {}
    e("p2", hechas=5, fecha_evaluacion=(HOY - timedelta(days=30)).strftime("%d/%m"))
    r = E.resumen_paciente("p2")
    assert r["sesiones"]["hechas"] == 5 and r["ultima_evaluacion"][:10] == dia(-30)
    e("p2", hechas="automatico")
    assert "cuenta" not in E.resumen_paciente("p2")["corregido"]
    p, e, _ = A.ACCIONES["corregir_ficha"]
    assert "Ana Prueba" in p("p2", nombre_completo="Ana Pruebas")["resumen"]
    e("p2", nombre_completo="Ana Pruebas")
    p, e, _ = A.ACCIONES["archivar_paciente"]
    e("p2")
    assert A.h_buscar_paciente("pruebas")["archivados"][0]["paciente_id"] == "p2"
    e("p2", reactivar=True)
    assert A.h_buscar_paciente("pruebas")["cantidad"] == 1


def test_bot_corrige_nota_sin_pisar(base):
    base.tablas["turnos"][1]["notas"] = "[01/12 10:40 · A mano] Vino con disfonia"
    n = next(s for s in A.h_notas_sesiones("p2")["sesiones"] if s["turno_id"] == "t-33")["notas"][0]
    p, e, _ = A.ACCIONES["corregir_nota"]
    args = ("p2", "t-33", n["indice"])
    assert "Queda: Vino con disfonía" in p(*args, "Vino con", "Vino con disfonía")["resumen"]
    with pytest.raises(ValueError):
        p(*args, "Otra cosa", "x")
    e(*args, "Vino con", "Vino con disfonía")
    assert "Vino con disfonía" in base.tablas["turnos"][1]["notas"]
