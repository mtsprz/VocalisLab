"""Datos para cargar, carga dictada con confirmación y recordatorios (asistente).

Todo con datos inventados; base, Telegram y modelo simulados.
"""
import os
import sys
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server_api"))

import asistente as A  # noqa: E402
from fechas import ZONA  # noqa: E402

AHORA = datetime(2026, 12, 22, 10, 0, tzinfo=ZONA)


class _Q:
    def __init__(self, db, tabla):
        self.db, self.tabla, self.filtros, self.neg, self.op, self.datos = db, tabla, [], [], "select", None

    def select(self, *a, **k): return self
    def order(self, *a, **k): return self
    def limit(self, *a, **k): return self

    def eq(self, c, v):
        self.filtros.append((c, v))
        return self

    @property
    def not_(self):
        q = self

        class _N:
            def is_(self, c, v):
                q.neg.append(c)
                return q
        return _N()

    def insert(self, d):
        self.op, self.datos = "insert", d
        return self

    def update(self, d):
        self.op, self.datos = "update", d
        return self

    def execute(self):
        filas = self.db.setdefault(self.tabla, [])
        if self.op == "insert":
            filas.append(dict(self.datos, id=f"n{len(filas)}"))
            return type("R", (), {"data": [self.datos]})()
        sel = [f for f in filas if all(f.get(c) == v for c, v in self.filtros)
               and all(f.get(c) is not None for c in self.neg)]
        if self.op == "update":
            for f in sel:
                f.update(self.datos)
        return type("R", (), {"data": sel})()


@pytest.fixture
def base(monkeypatch):
    db = {"pacientes": [{"id": "p1", "activo": True}, {"id": "p2", "activo": True}, {"id": "p3", "activo": False}],
          "anamnesis": [{"id": "a2", "paciente_id": "p2", "motivo_consulta": "Disfonía", "fecha": "2026-12-01"}],
          "evaluaciones_clinicas": [{"id": "e2", "paciente_id": "p2", "fecha": "2026-12-01",
                                     "grbas": {"G": 1, "R": 1, "B": 0, "A": 0, "S": 0}, "rasati": {}, "vhi10_score": None}],
          "autoevaluaciones": [{"id": "x", "paciente_id": "p2", "vhi10_score": 14}]}
    config = {"chat_id": "555"}
    enviados = []
    monkeypatch.setattr(A, "_sb", lambda: type("S", (), {"table": lambda self, t: _Q(db, t)})())
    monkeypatch.setattr(A, "config_leer", lambda k, d=None: config.get(k, d))
    monkeypatch.setattr(A, "config_guardar", lambda k, v: config.__setitem__(k, v) or True)
    monkeypatch.setattr(A, "enviar", lambda texto, chat_id="": enviados.append(texto) or {"ok": True})
    monkeypatch.setattr(A, "_responder", lambda chat_id, r: enviados.append(r))
    monkeypatch.setattr(A, "_tg", lambda *a, **k: {"ok": True})
    monkeypatch.setattr(A, "_ahora", lambda: AHORA)
    monkeypatch.setattr(A, "h_agenda", lambda d, h: {"turnos": [
        {"paciente_id": "p1", "paciente": "Ana Inventada", "estado": "completado", "atencion": "paciente"},
        {"paciente_id": "p2", "paciente": "Beto Inventado", "estado": "pendiente", "atencion": "paciente"},
        {"paciente_id": "p3", "paciente": "Caro Inactiva", "estado": "pendiente", "atencion": "paciente"},
        {"paciente_id": "p4", "paciente": "Clase Inventada", "estado": "pendiente", "atencion": "canto"},
        {"paciente_id": "p5", "paciente": "Cancelado Inventado", "estado": "cancelado", "atencion": "paciente"}]})
    nombres = {"p1": "Ana Inventada", "p2": "Beto Inventado"}
    monkeypatch.setattr(A, "_nombre_paciente", lambda pid: nombres.get(pid, ""))

    def uno(tabla, pid, orden, campos="*"):
        filas = [f for f in db.get(tabla, []) if f.get("paciente_id") == pid]
        return sorted(filas, key=lambda f: str(f.get(orden) or ""))[-1] if filas else None
    monkeypatch.setattr(A, "_uno", uno)
    A._CACHE_CONFIG.clear()
    return db, config, enviados


def test_datos_pendientes_de_todos_los_pacientes_en_tratamiento(base):
    db = base[0]
    lista = {x["paciente"]: x["falta"] for x in A.datos_pendientes()}
    assert lista == {"Ana Inventada": ["anamnesis", "GRBAS", "RASATI", "VHI-10", "ficha de riesgo vocal"],
                     "Beto Inventado": ["RASATI", "ficha de riesgo vocal"]}  # VHI-10 lo respondió por autoevaluación
    texto = A.texto_datos_pendientes(A.datos_pendientes())
    assert texto.startswith("📝 Datos para cargar") and "Beto Inventado: RASATI, ficha de riesgo vocal" in texto
    db["autoevaluaciones"].append({"id": "y", "paciente_id": "p2", "riesgo_vocal_score": 60})
    assert {x["paciente"]: x["falta"] for x in A.datos_pendientes()}["Beto Inventado"] == ["RASATI"]


def test_aviso_diario_una_vez_con_botones_y_posponer(base):
    db, config, enviados = base
    assert A.aviso_diario_pendientes() is True
    msg = enviados[-1]
    assert {b["callback_data"] for fila in msg["botones"] for b in fila} >= {"dp:c:p1", "dp:p:p1", "dp:p:p2"}
    assert A.aviso_diario_pendientes() is False  # una vez por día
    assert "28 de diciembre" in A.posponer_pendiente("p1") or "25" in A.posponer_pendiente("p1")
    assert [x["paciente_id"] for x in A.datos_pendientes()] == ["p2"]


def test_cargar_escalas_confirma_y_guarda_solo_lo_dictado(base):
    db, _, _ = base
    r = A.p_cargar_escalas("p1", grbas="G2 R1 B1 A0 S1", vhi10=18)
    assert "GRBAS G2 R1 B1 A0 S1" in r["resumen"] and "VHI-10 18" in r["resumen"]
    with pytest.raises(ValueError, match="faltan"):
        A.p_cargar_escalas("p1", grbas={"G": 2, "R": 1})  # no completa lo que no dijo
    with pytest.raises(ValueError, match="0 a 3"):
        A.p_cargar_escalas("p1", rasati={"R": 4, "A": 0, "S": 0, "A2": 0, "T": 0, "I": 0})
    with pytest.raises(ValueError, match="0 a 40"):
        A.p_cargar_escalas("p1", vhi10=55)
    out = A.e_cargar_escalas("p1", grbas="G2 R1 B1 A0 S1", vhi10=18)
    ev = [f for f in db["evaluaciones_clinicas"] if f["paciente_id"] == "p1"][-1]
    assert ev["grbas"] == {"G": 2, "R": 1, "B": 1, "A": 0, "S": 1} and ev["vhi10_score"] == 18
    assert "rasati" not in ev and "RASATI" in out["texto"]
    r = A.p_cargar_escalas("p1", riesgo_vocal=84)
    assert "total 84/207 (Grupo 2 (Riesgo Moderado))" in r["resumen"]
    with pytest.raises(ValueError, match="0 a 207"):
        A.p_cargar_escalas("p1", riesgo_vocal=300)
    A.e_cargar_escalas("p1", riesgo_vocal=84)
    assert [f for f in db["evaluaciones_clinicas"] if f["paciente_id"] == "p1"][-1]["riesgo_vocal_score"] == 84
    # Cargado en partes (dos evaluaciones): ya no figura nada de escalas para Ana.
    ana = {x["paciente"]: x["falta"] for x in A.datos_pendientes()}["Ana Inventada"]
    assert ana == ["anamnesis", "RASATI"]


def test_cargar_anamnesis_agrega_sin_pisar(base):
    db, _, _ = base
    r = A.p_cargar_anamnesis("p2", motivo_consulta="fatiga al final del día")
    assert "se agrega" in r["resumen"]
    A.e_cargar_anamnesis("p2", motivo_consulta="fatiga al final del día")
    assert db["anamnesis"][0]["motivo_consulta"] == "Disfonía · fatiga al final del día"
    with pytest.raises(ValueError, match="No tengo el campo"):
        A.p_cargar_anamnesis("p2", diagnostico_inventado="x")
    A.e_cargar_anamnesis("p1", campos={"motivo_consulta": "ronquera"})
    assert any(f["paciente_id"] == "p1" and f["motivo_consulta"] == "ronquera" for f in db["anamnesis"])


def test_recordatorio_sale_una_vez_cuando_llega_la_hora(base, monkeypatch):
    _, config, enviados = base
    assert "2 de enero" in A.p_recordatorio("2/1", "10", "hablar con Gaby del caso de prueba")["resumen"]
    A.e_recordatorio("2/1", "10", "hablar con Gaby del caso de prueba")
    assert A.enviar_recordatorios() == 0
    monkeypatch.setattr(A, "_ahora", lambda: datetime(2027, 1, 2, 10, 5, tzinfo=ZONA))
    assert A.enviar_recordatorios() == 1 and "hablar con Gaby" in enviados[-1]
    assert A.enviar_recordatorios() == 0
    with pytest.raises(ValueError, match="ya pasó"):
        A.p_recordatorio("1/1", "9", "algo")


def test_endpoints_mandan_avisos_aunque_sea_fuera_de_horario(base, monkeypatch):
    _, config, enviados = base
    monkeypatch.setattr(A, "_ahora", lambda: datetime(2026, 12, 22, 16, 52, tzinfo=ZONA))  # GitHub atrasado
    app = FastAPI()
    app.include_router(A.router)
    c = TestClient(app)
    r = c.post("/api/asistente/repaso-dia").json()
    assert r["motivo"] == "fuera de horario"
    assert any(isinstance(m, dict) and "Datos para cargar" in m["texto"] for m in enviados)


def test_boton_cargar_ahora_deja_al_paciente_en_contexto(base, monkeypatch):
    _, config, enviados = base
    pid = "0000aaaa-bbbb-cccc"
    monkeypatch.setattr(A, "datos_pendientes", lambda: [{"paciente_id": pid, "paciente": "Ana Inventada",
                                                         "falta": ["anamnesis", "GRBAS"]}])
    monkeypatch.setattr(A, "_nombre_paciente", lambda p: "Ana Inventada")
    A._procesar_callback({"id": "1", "data": f"dp:c:{pid}", "message": {"chat": {"id": 555}, "message_id": 9,
                                                                   "reply_markup": {"inline_keyboard": []}}})
    assert "Ana Inventada" in enviados[-1] and "anamnesis" in enviados[-1]
    assert A.carga_actual("555")["paciente_id"] == pid
    A._procesar_callback({"id": "2", "data": f"dp:p:{pid}", "message": {"chat": {"id": 555}, "message_id": 9}})
    assert "te lo vuelvo a mostrar" in enviados[-1]
