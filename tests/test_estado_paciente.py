"""Estados del paciente, datos que faltan, aviso de la web y notas por sesión."""
import os
import sys
from datetime import datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server_api"))

import asistente as A  # noqa: E402
import estado_paciente as E  # noqa: E402
import notas_sesion as N  # noqa: E402
import tratamiento as T  # noqa: E402
from fechas import ZONA  # noqa: E402

AHORA = datetime(2026, 12, 23, 10, 10, tzinfo=ZONA)


class _Q:
    def __init__(self, b, t):
        self.b, self.t, self.f, self.cambio, self.n, self.r = b, t, [], None, None, None

    def select(self, *_):
        return self

    order = lambda self, *_a, **_k: self  # noqa: E731

    def limit(self, n):
        self.n = n
        return self

    def range(self, a, b):
        self.r = (a, b + 1)
        return self

    def eq(self, k, v):
        self.f.append(lambda x: x.get(k) == v)
        return self

    def in_(self, k, vs):
        self.f.append(lambda x: x.get(k) in vs)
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
        filas = [x for x in self.b.tablas.get(self.t, []) if all(f(x) for f in self.f)]
        if self.cambio is not None:
            for x in filas:
                x.update(self.cambio)
        pac = {p["id"]: p for p in self.b.tablas["pacientes"]}
        filas = [dict(x, pacientes=pac.get(x["paciente_id"])) if self.t == "turnos" else dict(x) for x in filas]
        if self.r:
            filas = filas[self.r[0]:self.r[1]]
        return type("R", (), {"data": filas[:self.n]})()


class _Base:
    def __init__(self):
        self.tablas = {"pacientes": [
            {"id": "ana", "nombre_completo": "Ana Gómez", "dni": "SD-123", "activo": True, "obra_social": "IOMA",
             "created_at": "2026-11-20T12:00:00+00:00", "email": "ana@example.com"},
            {"id": "luz", "nombre_completo": "Luz Canto", "tipo_atencion": "canto", "activo": True}],
            "turnos": [], "companion_sessions": [], "session_transcripts": []}

    def table(self, t):
        return _Q(self, t)

    def turno(self, i, fecha, tipo="terapia", estado="completado", hora="10:00", **k):
        self.tablas["turnos"].append({"id": f"t{i}", "paciente_id": "ana", "tipo": tipo, "estado": estado,
                                      "fecha_hora": f"{fecha}T{hora}:00-03:00", "notas": "", **k})


@pytest.fixture
def base(monkeypatch):
    b, config = _Base(), {}
    b.config = config
    for m in (A, E, N, T):
        monkeypatch.setattr(m, "_sb", lambda: b)
    monkeypatch.setattr(A, "config_leer", lambda k, d=None: config.get(k, d))
    monkeypatch.setattr(A, "config_guardar", lambda k, v: config.__setitem__(k, v) or True)
    monkeypatch.setattr(A, "_ahora", lambda: AHORA)
    for m in (E, N, T):
        monkeypatch.setattr(m, "ahora_ar", lambda: AHORA)
    app = FastAPI()
    app.include_router(E.router)
    app.include_router(N.router)
    b.web = TestClient(app)
    return b


def _r(b):
    return b.web.get("/api/pacientes-estado").json()["pacientes"]["ana"]


def test_estado_automatico_fechas_y_sesiones(base):
    r = _r(base)
    assert r["estado"] == "evaluacion" and r["primera_visita"] is None and r["cargado"].startswith("2026-11-20")
    base.turno(1, "2026-12-02", "evaluacion")
    assert _r(base)["estado"] == "evaluacion"
    base.turno(2, "2026-12-09")
    base.turno(3, "2026-12-16", estado="no_asistio")
    base.turno(4, "2026-12-30", estado="programado")
    r = _r(base)
    assert r["estado"] == "tratamiento" and r["automatico"]
    assert r["evaluacion"].startswith("2026-12-02") and r["proxima"].startswith("2026-12-30")
    assert (r["sesiones"]["hechas"], r["sesiones"]["plan"], r["sesiones"]["faltas"]) == (1, 8, 1)
    assert "luz" not in base.web.get("/api/pacientes-estado").json()["pacientes"]


def test_primera_visita_sin_eval_es_evaluacion(base):
    base.turno(1, "2026-12-09")
    assert _r(base)["estado"] == "evaluacion"
    base.config["tratamientos"] = {"ana": {"previas": 3}}  # venía de antes de la app
    assert _r(base)["estado"] == "tratamiento"


def test_alta_y_reevaluacion_reinician_la_cuenta(base):
    base.turno(1, "2026-11-04", "evaluacion")
    base.turno(2, "2026-11-11")
    put = lambda **j: base.web.put("/api/pacientes/ana/estado", json=j)  # noqa: E731
    assert put(estado="alta").json()["estado"] == "alta"
    r = put(estado="reevaluacion", motivo="Lo mandó el otorrino").json()
    assert (r["estado"], r["motivo"], r["desde"]) == ("reevaluacion", "Lo mandó el otorrino", "2026-12-23")
    assert r["sesiones"]["hechas"] == 0  # cuenta nueva, aunque todavía no haya venido
    base.turno(3, "2026-12-23", hora="09:00")
    r = _r(base)
    assert r["sesiones"]["hechas"] == 0 and r["ultima_evaluacion"].startswith("2026-12-23")
    # marcado por error el mismo día: la cuenta vuelve a como estaba
    put(estado="tratamiento")
    assert base.config["tratamientos"]["ana"]["reinicios"] == [] and _r(base)["sesiones"]["hechas"] == 2
    assert len(base.config["tratamientos"]["ana"]["estado_historial"]) == 3
    assert put(estado="").json()["automatico"] is True
    assert put(estado="cualquiera").status_code == 400
    assert base.web.put("/api/pacientes/luz/estado", json={"estado": "alta"}).status_code == 400


def test_apto_es_una_sola_sesion(base):
    base.turno(1, "2026-12-09", "evaluacion")
    base.web.put("/api/pacientes/ana/estado", json={"estado": "apto"})
    s = _r(base)["sesiones"]
    assert (s["hechas"], s["plan"]) == (1, 1)


def test_datos_que_faltan_y_validacion(base):
    assert _r(base)["faltan"] == ["dni", "fecha_nacimiento", "telefono", "ocupacion"]
    put = lambda d, **k: base.web.put("/api/pacientes/ana/datos", json={"datos": d, **k})  # noqa: E731
    for malo in ({"dni": "123"}, {"fecha_nacimiento": "14/3/85"}, {"fecha_nacimiento": "2030-01-01"},
                 {"telefono": "1234"}, {"email": "ana arroba"}):
        assert put(malo).status_code == 400, malo
    r = put({"dni": "30.111.222", "fecha_nacimiento": "14/3/1985"}, omitir=["ocupacion"])
    assert r.json()["faltan"] == ["telefono"]
    p = base.tablas["pacientes"][0]
    assert (p["dni"], p["fecha_nacimiento"], p["email"]) == ("30111222", "1985-03-14", "ana@example.com")


def test_cartel_del_paciente_de_ahora(base):
    assert base.web.get("/api/paciente-ahora").json() == {"turno": None}
    base.turno(1, "2026-12-23", estado="programado")
    r = base.web.get("/api/paciente-ahora").json()
    assert r["paciente"] == {"id": "ana", "nombre": "Ana Gómez"} and r["turno"]["hora"] == "10:00"
    assert "DNI" in [x["nombre"] for x in r["faltan"]]
    base.tablas["turnos"][0]["estado"] = "cancelado"
    assert base.web.get("/api/paciente-ahora").json()["turno"] is None


def test_bot_cambia_estado_y_completa_datos(base):
    assert "de «Evaluación» a «Reevaluación» (la operaron)" in \
        A.p_estado_paciente("ana", "reevaluacion", "la operaron")["resumen"]
    assert "tratamientos" not in base.config  # proponer no guarda
    A.e_estado_paciente("ana", "reevaluacion", "la operaron")
    assert _r(base)["estado"] == "reevaluacion"
    r = A.p_completar_datos("ana", email="otra@example.com", fecha_nacimiento="14/3/1985")["resumen"]
    assert "14/03/1985" in r and "reemplaza «ana@example.com»" in r
    assert "error" in A.p_completar_datos("ana", dni="12") and "error" in A.p_estado_paciente("luz", "alta")
    assert "Todavía falta: DNI" in A.e_completar_datos("ana", telefono="221 555 1234")["texto"]
    assert {"estado_paciente", "completar_datos"} <= set(A.ACCIONES)


def test_aviso_de_telegram_pide_los_datos(base, monkeypatch):
    monkeypatch.setattr(A, "h_resumen_paciente", lambda _p: {"datos_que_faltan": ["DNI", "teléfono"]})
    monkeypatch.setattr(A, "_protocolo_turno", lambda _t: None)
    monkeypatch.setattr(A, "evaluacion_previa", lambda *_a: ([], []))
    t = {"paciente_id": "ana", "paciente": "Ana Gómez", "cuando": "miércoles 23/12 10:00", "fecha_hora": AHORA.isoformat()}
    assert "Pedile: DNI, teléfono" in A.texto_previa(t, 30)


NOTAS = ("Importado de la agenda de Fonoar\n[02/12 11:00 · Telegram] Trajo el informe\n\n"
         "[02/12 11:30 · Evolución] Trabajado: SOVTE\nPróxima sesión: tubo")


def test_separar_notas_no_pierde_nada():
    n = N.separar(NOTAS)
    assert [x["origen"] for x in n] == ["agenda", "bot", "bot"]
    assert n[2]["texto"] == "Trabajado: SOVTE\nPróxima sesión: tubo"
    assert "".join(x["crudo"] for x in n) == NOTAS and N.separar("") == []


def test_notas_agregar_y_corregir(base):
    base.turno(1, "2026-12-02", "evaluacion", notas=NOTAS)
    base.turno(2, "2026-12-09")
    url = "/api/pacientes/ana/notas-sesiones"
    r = base.web.post(url, json={"turno_id": "t1", "texto": "Derivar a ORL"}).json()
    assert [s["turno_id"] for s in r["sesiones"]] == ["t2", "t1"] and r["sesiones"][1]["etiqueta"] == "evaluación"
    assert r["sesiones"][1]["notas"][3] == {"indice": 3, "sello": "23/12 10:10", "rotulo": "A mano",
                                            "origen": "mano", "texto": "Derivar a ORL"}
    ok = {"turno_id": "t1", "indice": 1, "antes": "Trajo el informe", "texto": "Trajo el informe ORL"}
    assert base.web.put(url, json=ok).status_code == 200
    assert base.web.put(url, json=ok).status_code == 400  # cambió desde que se abrió: no pisa
    guardado = base.tablas["turnos"][0]["notas"]
    assert "Trajo el informe ORL" in guardado and "Trabajado: SOVTE\nPróxima sesión: tubo" in guardado
    n = N.separar(guardado)
    assert len(n) == 4 and n[1]["origen"] == "bot" and "corregida" in n[1]["rotulo"]
    assert base.web.put(url, json={"turno_id": "t1", "indice": 3, "antes": "Derivar a ORL", "texto": " "}).status_code == 400
    assert base.web.put(url, json={"turno_id": "t1", "indice": 0, "texto": "x",
                                   "antes": "Importado de la agenda de Fonoar"}).status_code == 400
    assert base.web.post("/api/pacientes/luz/notas-sesiones", json={"turno_id": "t1", "texto": "x"}).status_code == 404


def test_borrador_de_la_grabacion_no_guarda_nada(base):
    base.turno(1, "2026-12-23")
    base.tablas["companion_sessions"] = [{"id": "g1", "patient_id": "ana", "recorded_at": "2026-12-23T13:05:00+00:00"}]
    base.tablas["session_transcripts"] = [{"session_id": "g1", "speaker": "paciente", "start_sec": 1,
                                           "text": "mi teléfono es 221 555 1234"}]
    s = N.listar("ana")["sesiones"][0]
    assert s["grabaciones"][0]["transcripta"] and N.listar("ana")["grabaciones_sin_turno"] == []
    r = N.borrador("ana", "g1", llm=lambda p, max_tokens: {
        "nota": "Trabajado: respiración", "datos": {"telefono": "221 555 1234", "dni": "99", "email": "x@example.com"}})
    assert r["nota"] == "Trabajado: respiración"
    assert r["datos"] == {"telefono": "221 555 1234"}  # DNI incompleto y email ya cargado: afuera
    assert not base.tablas["pacientes"][0].get("telefono") and base.tablas["turnos"][0]["notas"] == ""
