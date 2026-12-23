"""Un solo inicio de sesión: el dispositivo vinculado abre la web en la app."""
import os
import sys

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server_api"))

import companion_google as cg  # noqa: E402
from sesion_web import verificar_token  # noqa: E402

EMAIL = "profesional@ejemplo.com"


class _Consulta:
    def __init__(self, filas):
        self.filas = filas

    def select(self, columnas="*"):
        # Como Supabase: pedir una columna que no existe hace fallar la consulta.
        if columnas != "*":
            for c in columnas.split(","):
                if any(c.strip() not in f for f in self.filas):
                    raise RuntimeError("42703 column does not exist")
        return self

    def eq(self, campo, valor):
        self.filas = [f for f in self.filas if f.get(campo) == valor]
        return self

    def execute(self):
        self.data = self.filas
        return self


class _Base:
    def __init__(self, filas):
        self.filas = filas

    def table(self, _nombre):
        return _Consulta(list(self.filas))


@pytest.fixture
def cliente(monkeypatch):
    monkeypatch.setenv("SESSION_SECRET", "secreto-de-prueba")
    monkeypatch.setenv("EMAILS_PERMITIDOS", EMAIL)
    monkeypatch.delenv("PROFESIONAL_GOOGLE_ID", raising=False)
    monkeypatch.setattr(cg, "_dev_autorizado", lambda _r: {"id": "d1", "profesional_google_id": "g1"})
    monkeypatch.setattr(cg, "_sb", lambda: _Base([{"google_id": "g1", "email": EMAIL, "name": "Prueba"}]))
    app = FastAPI()
    app.include_router(cg.router)
    return TestClient(app)


def test_entrega_una_sesion_valida(cliente):
    r = cliente.post("/api/companion/sesion-web")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    u = r.json()["user"]
    assert u["id"] == "g1" and u["email"] == EMAIL
    assert verificar_token(u["session_token"])["sub"] == "g1"


def test_base_sin_columna_de_foto_igual_entra(cliente):
    # La fila de prueba no tiene «picture», como una base con esquema anterior.
    r = cliente.post("/api/companion/sesion-web")
    assert r.status_code == 200 and r.json()["user"]["picture"] == ""


def test_corte_momentaneo_de_la_base_se_reintenta(cliente, monkeypatch):
    buena = _Base([{"google_id": "g1", "email": EMAIL}])
    intentos = []

    def _sb():
        intentos.append(1)
        if len(intentos) == 1:
            raise ConnectionError("cortada")
        return buena
    monkeypatch.setattr(cg, "_sb", _sb)
    assert cliente.post("/api/companion/sesion-web").status_code == 200


def test_sin_fila_entra_con_el_email_que_confirmo_google(cliente, monkeypatch):
    monkeypatch.setattr(cg, "_sb", lambda: _Base([]))
    monkeypatch.setattr(cg, "_EMAIL_CONFIRMADO", {"g1": EMAIL})
    r = cliente.post("/api/companion/sesion-web")
    assert r.status_code == 200
    assert verificar_token(r.json()["user"]["session_token"])["email"] == EMAIL


def test_email_confirmado_fuera_de_la_lista_no_entra(cliente, monkeypatch):
    monkeypatch.setattr(cg, "_sb", lambda: _Base([]))
    monkeypatch.setattr(cg, "_EMAIL_CONFIRMADO", {"g1": "otra@ejemplo.com", "g2": EMAIL})
    assert cliente.post("/api/companion/sesion-web").status_code == 403


def test_registra_la_cuenta_aunque_falte_la_columna_nombre():
    guardadas = []

    class _Tabla(_Consulta):
        def insert(self, fila):
            if "name" in fila:
                raise RuntimeError("PGRST204 no existe la columna name")
            guardadas.append(fila)
            return self

    class _Vieja:
        def table(self, _n):
            return _Tabla([])
    cg._registrar_cuenta(_Vieja(), "g1", EMAIL, "Prueba")
    assert guardadas == [{"google_id": "g1", "email": EMAIL}]


def test_cuenta_fuera_de_la_lista_no_entra(cliente, monkeypatch):
    monkeypatch.setenv("EMAILS_PERMITIDOS", "otra@ejemplo.com")
    assert cliente.post("/api/companion/sesion-web").status_code == 403


def test_cuenta_desconocida_no_entra(cliente, monkeypatch):
    monkeypatch.setattr(cg, "_sb", lambda: _Base([]))
    assert cliente.post("/api/companion/sesion-web").status_code == 403


def test_dispositivo_no_vinculado_no_entra(cliente, monkeypatch):
    def _no(_r):
        raise HTTPException(status_code=401, detail="Dispositivo no vinculado")
    monkeypatch.setattr(cg, "_dev_autorizado", _no)
    assert cliente.post("/api/companion/sesion-web").status_code == 401
