"""Borrar lo cargado por error: solo si está vacío, y sin que Fonoar lo vuelva a crear."""
import copy
import os
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server_api"))

import agenda_fonoar as AF  # noqa: E402
import api_clinica  # noqa: E402
import asistente as A  # noqa: E402
import borrar_errores as B  # noqa: E402

IMPORTADO = "Importado de la agenda de Fonoar · Original: Reunion Equipo-TTO"


class _Q:
    def __init__(self, base, tabla):
        self.b, self.t, self.f, self.op, self.n = base, tabla, [], None, None

    def select(self, *_a, **_k):
        return self

    order = select

    def limit(self, n):
        self.n = n
        return self

    def eq(self, k, v):
        self.f.append((k, v))
        return self

    def __getattr__(self, op):
        if op not in ("insert", "update", "upsert", "delete"):
            raise AttributeError(op)

        def guardar(d=None, **_k):
            self.op = (op, d)
            return self
        return guardar

    def execute(self):
        if self.t in self.b.rotas:
            raise RuntimeError("sin conexión")
        if self.t in self.b.inexistentes:
            raise RuntimeError("PGRST205: Could not find the table")
        filas = self.b.tablas.setdefault(self.t, [])
        toca = [x for x in filas if all(x.get(k) == v for k, v in self.f)]
        op, d = self.op or (None, None)
        if op == "delete":
            self.b.tablas[self.t] = [x for x in filas if x not in toca]
        elif op == "update":
            [x.update(d) for x in toca]
        elif op in ("insert", "upsert"):
            if op == "upsert":
                self.b.tablas[self.t] = filas = [x for x in filas if x.get("clave") != d.get("clave")]
            toca = [dict({"id": f"n{len(filas)}"}, **d)]
            filas += toca
        if self.t == "turnos":
            pac = {p["id"]: p for p in self.b.tablas["pacientes"]}
            toca = [dict(x, pacientes=pac.get(x["paciente_id"])) for x in toca]
        return type("R", (), {"data": copy.deepcopy(toca)[:self.n]})()


class _Base:
    def __init__(self):
        self.rotas, self.inexistentes = set(), {"practicas"}
        self.tablas = {
            "pacientes": [{"id": "p1", "nombre_completo": "Reunion Equipo", "activo": True, "dni": "SD-1",
                           "notas_iniciales": "Alta automática desde la agenda de Fonoar (2026-12-20)."},
                          {"id": "p2", "nombre_completo": "Ana Prueba", "activo": True}],
            "turnos": [{"id": "t1", "paciente_id": "p1", "fecha_hora": "2026-12-20T10:00:00-03:00",
                        "estado": "programado", "notas": IMPORTADO},
                       {"id": "t2", "paciente_id": "p2", "fecha_hora": "2026-12-20T11:00:00-03:00",
                        "estado": "programado", "notas": IMPORTADO}],
        }

    def table(self, t):
        return _Q(self, t)


@pytest.fixture
def base(monkeypatch):
    b = _Base()
    monkeypatch.setattr(api_clinica, "supabase", b)
    monkeypatch.setattr(A, "_sb", lambda: b)
    monkeypatch.setattr(A, "_CACHE_CONFIG", {})
    return b


def ids(b, t):
    return [x["id"] for x in b.tablas[t]]


def test_borra_ficha_vacia_con_sus_turnos_y_nada_mas(base):
    r = B.revisar("p1")
    assert r["se_puede_borrar"] and r["turnos"] == 1 and r["datos"] == []
    B.borrar_paciente("p1")
    assert ids(base, "pacientes") == ["p2"] and ids(base, "turnos") == ["t2"]
    assert B.es_olvidado("equipo reunión") and not B.es_olvidado("Ana Prueba")


@pytest.mark.parametrize("tabla,columna", [(t, c) for t, (c, _n) in B.CONTENIDO.items() if t != "practicas"])
def test_con_contenido_no_se_borra(base, tabla, columna):
    base.tablas[tabla] = [{"id": "x", columna: "p1"}]
    with pytest.raises(ValueError, match="archivar"):
        B.borrar_paciente("p1")
    assert ids(base, "pacientes") == ["p1", "p2"] and ids(base, "turnos") == ["t1", "t2"]


@pytest.mark.parametrize("cambio", [
    {"turno": {"estado": "completado"}},
    {"turno": {"notas": IMPORTADO + "\n[20/12 10:40 · A mano] Vino con disfonía"}},
    {"paciente": {"notas_iniciales": "Derivada por el otorrino"}},
    {"paciente": {"datos_canto": {"repertorio": [{"tema": "x"}]}}},
    {"config": {"clave": "informes_redactados:p1", "valor": [{"id": "i"}]}},
    {"config": {"clave": "protocolos", "valor": {"p1": {"1": {}}}}},
])
def test_notas_informes_y_sesiones_no_se_borran(base, cambio):
    base.tablas["turnos"][0].update(cambio.get("turno", {}))
    base.tablas["pacientes"][0].update(cambio.get("paciente", {}))
    if "config" in cambio:
        base.tablas["asistente_config"] = [cambio["config"]]
    with pytest.raises(ValueError):
        B.borrar_paciente("p1")
    assert "p1" in ids(base, "pacientes") and "t1" in ids(base, "turnos")


@pytest.mark.parametrize("tabla", ["companion_sessions", "asistente_config"])
def test_si_no_se_pudo_revisar_no_borra(base, tabla):
    base.rotas = {tabla}
    with pytest.raises(ValueError, match="no pude revisar"):
        B.borrar_paciente("p1")
    assert "p1" in ids(base, "pacientes")


def test_turnos(base):
    base.tablas["turnos"][1]["notas"] = IMPORTADO + "\n[20/12 11:40 · Telegram] Bien"
    with pytest.raises(ValueError, match="notas"):
        B.borrar_turno("t2")
    B.borrar_turno("t1")
    assert ids(base, "turnos") == ["t2"] and ids(base, "pacientes") == ["p1", "p2"]


def test_rutas(base):
    app = FastAPI()
    app.include_router(B.router)
    app.include_router(api_clinica.router)
    c = TestClient(app)
    base.tablas["anamnesis"] = [{"id": "a", "paciente_id": "p2"}]
    assert c.get("/api/pacientes/p2/revision-borrado").json()["tiene"] == ["anamnesis"]
    assert c.delete("/api/pacientes/p2/definitivo").status_code == 409
    assert c.delete("/api/pacientes/nada/definitivo").status_code == 404
    base.tablas["turnos"][1]["estado"] = "completado"
    assert c.delete("/api/turnos/t2").status_code == 409
    assert c.delete("/api/pacientes/p1/definitivo").json() == {"ok": True, "nombre": "Reunion Equipo"}
    assert c.delete("/api/pacientes/p2").status_code == 200  # archivar sigue conservando la ficha
    assert base.tablas["pacientes"][0]["activo"] is False


def test_bot_propone_y_recien_borra_al_confirmar(base):
    p, e, _ = A.ACCIONES["borrar_mal_cargado"]
    assert "No se puede deshacer" in p("p1")["resumen"] and "p1" in ids(base, "pacientes")
    e("p1")
    assert "p1" not in ids(base, "pacientes")
    base.tablas["anamnesis"] = [{"id": "a", "paciente_id": "p2"}]
    assert "archivar" in p("p2")["error"] and "error" in p("nada")
    p, e, _ = A.ACCIONES["borrar_turno"]
    assert "BORRAR el turno" in p("t2")["resumen"] and ids(base, "turnos") == ["t2"]
    e("t2")
    assert ids(base, "turnos") == [] and ids(base, "pacientes") == ["p2"]


def test_fonoar_no_lo_vuelve_a_crear_hasta_que_se_cargue_a_mano(base, monkeypatch):
    monkeypatch.setattr(A, "aviso_agenda_importada", lambda r: None)
    B.borrar_paciente("p1")
    agenda = {"fecha": "2026-12-27", "turnos": [{"hora": "10:00", "nombre": "Reunion Equipo", "tipo": "terapia",
                                                 "motivo": "TTO", "telefono": "221 555 0000"}]}
    r = AF.importar_agenda(agenda, sb=base)
    assert r["pacientes_nuevos"] == 0 and r["turnos_nuevos"] == 0 and "no es un paciente" in " ".join(r["avisos"])
    B.volver_a_aceptar("Reunion Equipo")
    assert AF.importar_agenda(agenda, sb=base)["pacientes_nuevos"] == 1
