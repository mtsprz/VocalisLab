"""El asistente corrige turnos que vinieron mal de Fonoar y nunca pide un ID."""
import os
import sys
from datetime import datetime

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server_api"))

import asistente as A  # noqa: E402


class _Q:
    def __init__(self, base, tabla):
        self.b, self.t, self.f, self.cambio, self.n = base, tabla, [], None, None

    def select(self, *_):
        return self

    def order(self, *_a, **_k):
        return self

    def limit(self, n):
        self.n = n
        return self

    def eq(self, k, v):
        self.f.append(lambda x: x.get(k) == v)
        return self

    def gte(self, k, v):
        self.f.append(lambda x: datetime.fromisoformat(x[k]) >= datetime.fromisoformat(v))
        return self

    def lte(self, k, v):
        self.f.append(lambda x: datetime.fromisoformat(x[k]) <= datetime.fromisoformat(v))
        return self

    def update(self, d):
        self.cambio = d
        return self

    def execute(self):
        class R:
            pass
        r = R()
        if self.t in self.b.rotas:
            raise RuntimeError("base caída")
        filas = [x for x in self.b.tablas.get(self.t, []) if all(f(x) for f in self.f)]
        if self.cambio is not None:
            for x in filas:
                x.update(self.cambio)
        nombres = {p["id"]: p for p in self.b.tablas["pacientes"]}
        r.data = [dict(x, pacientes=nombres.get(x.get("paciente_id"))) if self.t == "turnos" else dict(x)
                  for x in filas][:self.n]
        return r


class _Base:
    def __init__(self):
        self.rotas = set()
        self.tablas = {
            "pacientes": [
                {"id": "falso", "nombre_completo": "Javier", "origen": "agenda_fonoar"},
                {"id": "real", "nombre_completo": "Ferreyra Javier", "origen": "agenda_fonoar"},
                {"id": "bloq", "nombre_completo": "Bloqueado", "origen": "agenda_fonoar"}],
            "turnos": [
                {"id": "t1", "paciente_id": "falso", "fecha_hora": "2026-12-23T13:30:00-03:00", "duracion_min": 30,
                 "estado": "programado", "notas": "Importado de la agenda de Fonoar"},
                {"id": "t2", "paciente_id": "real", "fecha_hora": "2026-12-23T14:30:00-03:00", "duracion_min": 30,
                 "estado": "programado"},
                {"id": "b1", "paciente_id": "bloq", "fecha_hora": "2026-12-23T09:00:00-03:00", "duracion_min": 30,
                 "estado": "programado"},
                {"id": "b2", "paciente_id": "bloq", "fecha_hora": "2026-12-30T09:00:00-03:00", "duracion_min": 30,
                 "estado": "programado"}]}

    def table(self, t):
        return _Q(self, t)

    def fila(self, tabla, i):
        return next(x for x in self.tablas[tabla] if x["id"] == i)


@pytest.fixture
def base(monkeypatch):
    b, config = _Base(), {}
    b.config = config
    monkeypatch.setattr(A, "_sb", lambda: b)
    monkeypatch.setattr(A, "config_leer", lambda k, d=None: config.get(k, d))
    monkeypatch.setattr(A, "config_guardar", lambda k, v: config.__setitem__(k, v) or True)
    monkeypatch.setattr(A, "_ahora", lambda: datetime(2026, 12, 23, 12, 0, tzinfo=A.ZONA))
    b.sync = []
    monkeypatch.setattr(A, "_actualizar_turno", lambda tid, **c: b.sync.append((tid, c)))
    return b


def test_corrige_el_paciente_del_turno(base):
    r = A.p_corregir_paciente("t1", "real")["resumen"]
    assert "«Javier»" in r and "pasa a ser de Ferreyra Javier" in r
    assert "otro turno ese día a las 14:30" in r and "Archivo la ficha provisoria" in r
    assert base.fila("turnos", "t1")["paciente_id"] == "falso"  # proponer no cambia nada
    A.e_corregir_paciente("t1", "real")
    assert base.fila("turnos", "t1")["paciente_id"] == "real"
    assert base.fila("pacientes", "falso")["activo"] is False and base.sync == []


def test_corrige_paciente_y_horario(base):
    r = A.p_corregir_paciente("t1", "real", hora="11:00")["resumen"]
    assert "11:00" in r
    A.e_corregir_paciente("t1", "real", hora="11:00")
    assert base.sync[0][0] == "t1" and "T11:00" in base.sync[0][1]["fecha_hora"]


def test_no_archiva_fichas_con_datos_ni_si_no_se_pudo_comprobar(base):
    base.tablas["anamnesis"] = [{"id": "a", "paciente_id": "falso"}]
    assert "Archivo" not in A.p_corregir_paciente("t1", "real")["resumen"]
    base.tablas["anamnesis"] = []
    base.rotas.add("practicas")
    A.e_corregir_paciente("t1", "real")
    assert base.fila("pacientes", "falso").get("activo") is None


def test_errores_claros(base):
    assert "error" in A.p_corregir_paciente("nada", "real")
    assert "error" in A.p_corregir_paciente("t1", "nadie")
    assert "error" in A.p_corregir_paciente("t2", "real")


def test_limpia_bloqueados(base):
    assert "2 turno(s)" in A.p_limpiar_bloqueados()["resumen"]
    A.e_limpiar_bloqueados()
    assert base.fila("turnos", "b1")["estado"] == base.fila("turnos", "b2")["estado"] == "cancelado"
    assert base.fila("pacientes", "bloq")["activo"] is False
    assert [b["inicio"][:16] for b in base.config["bloqueos"]] == ["2026-12-30T09:00"]
    assert base.fila("turnos", "t1")["estado"] == "programado"
    assert "error" in A.p_limpiar_bloqueados()


def test_busca_nombres_parecidos(base):
    r = A.h_buscar_paciente("Ferreira Javier")
    assert [p["paciente_id"] for p in r["pacientes"]] == ["real"] and "nota" in r
    assert "nota" not in A.h_buscar_paciente("javier")


def test_agenda_muestra_los_que_faltan_identificar(base):
    base.config["fonoar_sin_identificar"] = [
        {"fecha": "2026-12-23", "hora": "16:00", "paciente": "Laura", "posibles": ["Gomez Laura"]},
        {"fecha": "2026-12-23", "hora": "14:30", "paciente": "Javier"}]
    assert [x["dice"] for x in A.h_agenda("2026-12-23")["sin_identificar"]] == ["Laura"]


def test_no_le_pide_un_id_a_matias():
    vistos = []
    pasos = iter([{"accion": "responder", "texto": "Pasame el ID del paciente para reprogramar."},
                  {"accion": "responder", "texto": "¿Es Ferreyra Javier?"}])

    def llm(mensajes):
        vistos.append(mensajes[-1]["content"])
        return next(pasos)
    assert A.pensar("reprogramá a Javier", llm=llm) == "¿Es Ferreyra Javier?"
    assert "no ve los ID" in vistos[-1]
    assert not A._PIDE_ID.search("La idea es seguir; ¿a qué hora?")


def test_clase_de_canto_sin_nombre_se_aclara_con_el_turno(base):
    base.config["fonoar_sin_identificar"] = [
        {"fecha": "2026-12-23", "hora": "17:00", "paciente": "Canto", "motivo": "Clase de canto"}]
    assert "alumno" in A.h_agenda("2026-12-23")["sin_identificar"][0]["tipo"]
    base.tablas["pacientes"].append({"id": "c", "nombre_completo": "Ana Paz", "tipo_atencion": "canto"})
    base.tablas["turnos"].append({"id": "c1", "paciente_id": "c", "fecha_hora": "2026-12-23T17:00:00-03:00",
                                  "motivo": "Clase de canto", "estado": "programado", "duracion_min": 30})
    assert "sin_identificar" not in A.h_agenda("2026-12-23")
