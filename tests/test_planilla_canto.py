"""Planilla de alumnos de canto (server_api/planilla_canto.py)."""
import os
import sys
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server_api"))

from planilla_canto import NOTA_PLANILLA, clases_proximas, importar_planilla, parsear_planilla  # noqa: E402

FILAS = [
    ["DÍA", "HORA", "ALUMNOS", "EDAD", "DNI", "CELULAR", "EMAIL", "NOVIEMBRE", "DICIEMBRE"],
    ["MIÉRCOLES", "15 HS", "Elena Figueroa", "18", "40111222", "2215550101", "",
     "$20.000 por TRF el 4/11 / 60.000 por TRF el 11/11", ""],
    ["18/11 a las 6 hs y 25/11 a las 10 am", "16 HS", "Juan Ignacio Bertotti", "14", "50333444",
     "1155550102", "mama@ejemplo.com", ".80.000 por TRF el 10/11", "Tiene 1 clase a favor"],
    ["MIÉRCOLES", "17 HS", "", "", "", "", "", "", ""],
    [],
    ["Liquidacion Matias Perez- NOVIEMBRE", "", "", ""],
    ["ACTIVIDAD", "ALUMNOS", "PAGO", "DOCENTE 60%"],
    ["Canto individual", "Elena Figueroa", "$80,000", "$48,000"],
    ["", "", "$160,000", "$96,000"],
]
HOY = date(2026, 11, 18)


def test_horarios_reemplazos_y_pagos():
    d = parsear_planilla(FILAS, hoy=HOY)
    elena, juan = d["alumnos"]
    assert (elena["dia_semana"], elena["hora"]) == (2, (15, 0))
    assert juan["hora"] == (16, 0)
    assert juan["pagos"] == {"Noviembre": ".80.000 por TRF el 10/11", "Diciembre": "Tiene 1 clase a favor"}
    clases = [(f.isoformat(), h) for f, h in clases_proximas(juan, HOY)]
    assert clases[:3] == [("2026-11-18", (18, 0)), ("2026-11-25", (10, 0)), ("2026-12-02", (16, 0))]
    assert len(d["alumnos"]) == 2  # el horario libre de las 17 h no es un alumno
    assert d["liquidacion"]["mes"] == "Noviembre" and d["liquidacion"]["items"][-1]["docente"] == "$96,000"


class _Q:
    def __init__(self, base, tabla):
        self.base, self.tabla, self.f, self.rangos, self.op, self.d = base, tabla, {}, [], "select", None

    def select(self, *_):
        return self

    def limit(self, *_):
        return self

    def eq(self, k, v):
        self.f[k] = v
        return self

    def gte(self, k, v):
        self.rangos.append((k, ">=", v))
        return self

    def lte(self, k, v):
        self.rangos.append((k, "<=", v))
        return self

    def insert(self, d):
        self.op, self.d = "insert", d
        return self

    def update(self, d):
        self.op, self.d = "update", d
        return self

    def execute(self):
        class R:
            pass
        r, filas = R(), self.base.t.setdefault(self.tabla, [])
        sel = [x for x in filas if all(x.get(k) == v for k, v in self.f.items())
               and all((str(x.get(k)) >= v) if op == ">=" else (str(x.get(k)) <= v) for k, op, v in self.rangos)]
        if self.op == "insert":
            fila = dict(self.d, id=f"{self.tabla}-{len(filas) + 1}")
            filas.append(fila)
            r.data = [fila]
        elif self.op == "update":
            for x in sel:
                x.update(self.d)
            r.data = sel
        else:
            r.data = sel
        return r


class _Base:
    def __init__(self, pacientes=None, turnos=None):
        self.t = {"pacientes": list(pacientes or []), "turnos": list(turnos or [])}

    def table(self, t):
        return _Q(self, t)


def test_importa_sin_duplicar_y_respeta_la_agenda_de_fonoar():
    # Juan ya existe (vino por la agenda de Fonoar) con un turno el 18/11 a las 10.
    base = _Base(pacientes=[{"id": "p-juan", "nombre_completo": "Juan Bertotti", "dni": None,
                             "telefono": "", "centro": "fonoar_la_plata"}],
                 turnos=[{"id": "t1", "paciente_id": "p-juan", "fecha_hora": "2026-11-18T10:00:00-03:00"}])
    r = importar_planilla(parsear_planilla(FILAS, hoy=HOY), sb=base, hoy=HOY)
    assert (r["alumnos_nuevos"], r["alumnos_actualizados"]) == (1, 1)
    juan = base.t["pacientes"][0]
    assert juan["tipo_atencion"] == "canto" and juan["telefono"] == "1155550102" and juan["dni"] == "50333444"
    assert juan["datos_canto"]["pagos"]["Diciembre"] == "Tiene 1 clase a favor"
    fechas_juan = sorted(t["fecha_hora"] for t in base.t["turnos"] if t["paciente_id"] == "p-juan")
    assert fechas_juan[0] == "2026-11-18T10:00:00-03:00"  # no se agrega otra clase el 18/11
    assert "2026-11-25T10:00:00-03:00" in fechas_juan and "2026-12-02T16:00:00-03:00" in fechas_juan
    elena = next(p for p in base.t["pacientes"] if p["nombre_completo"] == "Elena Figueroa")
    assert elena["centro"] == "fonoar_la_plata" and elena["tipo_atencion"] == "canto"
    # Correr de nuevo (el script corre cada día): nada nuevo.
    r2 = importar_planilla(parsear_planilla(FILAS, hoy=HOY), sb=base, hoy=HOY)
    assert (r2["alumnos_nuevos"], r2["clases_nuevas"]) == (0, 0)


def _clases(base, pid):
    return sorted((t["fecha_hora"], t.get("estado")) for t in base.t["turnos"] if t["paciente_id"] == pid)


def test_la_planilla_manda_mueve_cancela_y_no_toca_el_pasado():
    base = _Base(pacientes=[{"id": "p-elena", "nombre_completo": "Elena Figueroa", "dni": "40111222"}])
    importar_planilla(parsear_planilla(FILAS, hoy=HOY), sb=base, hoy=HOY)
    assert ("2026-11-25T15:00:00-03:00", "programado") in _clases(base, "p-elena")

    # Le cambian la hora a Elena (15 → 18 h) desde el 20/11: se mueven sus clases futuras.
    filas = [list(f) for f in FILAS]
    filas[1][1] = "18 HS"
    from datetime import datetime
    from fechas import ZONA
    ahora = datetime(2026, 11, 20, 10, 0, tzinfo=ZONA)
    r = importar_planilla(parsear_planilla(filas, hoy=ahora.date()), sb=base, hoy=ahora.date(), ahora=ahora)
    clases = _clases(base, "p-elena")
    assert ("2026-11-18T15:00:00-03:00", "programado") in clases  # la clase pasada queda igual
    assert ("2026-11-25T18:00:00-03:00", "programado") in clases
    assert not any(f.startswith("2026-11-25T15") for f, _ in clases)
    assert (r["clases_movidas"], r["clases_nuevas"]) == (4, 0)
    assert any("pasa de 15:00 a 18:00" in c for c in r["cambios"])

    # Elena sale de la planilla: se cancelan sus clases futuras (no se borran).
    sin_lara = [f for f in filas if "Elena" not in "".join(f) or f[0] == "Canto individual"]
    r = importar_planilla(parsear_planilla(sin_lara, hoy=ahora.date()), sb=base, hoy=ahora.date(), ahora=ahora)
    futuras = [e for f, e in _clases(base, "p-elena") if f >= "2026-11-21"]
    assert futuras and set(futuras) == {"cancelado"} and r["clases_canceladas"] == len(futuras)

    # Vuelve a la planilla: se crean de nuevo (las canceladas no cuentan como "ya tiene clase").
    r = importar_planilla(parsear_planilla(filas, hoy=ahora.date()), sb=base, hoy=ahora.date(), ahora=ahora)
    assert r["clases_nuevas"] == len(futuras)


def test_no_toca_clases_que_no_vienen_de_la_planilla():
    base = _Base(pacientes=[{"id": "p-juan", "nombre_completo": "Juan Bertotti", "dni": None}],
                 turnos=[{"id": "t1", "paciente_id": "p-juan", "fecha_hora": "2026-11-25T11:00:00-03:00",
                          "estado": "programado", "notas": "Importado de la agenda de Fonoar"}])
    r = importar_planilla(parsear_planilla(FILAS, hoy=HOY), sb=base, hoy=HOY)
    assert base.t["turnos"][0]["fecha_hora"] == "2026-11-25T11:00:00-03:00"
    assert base.t["turnos"][0]["estado"] == "programado" and r["clases_canceladas"] == 0


def test_nombre_completado_en_la_planilla_es_el_mismo_alumno_y_no_pisa_su_repertorio():
    # «Rosa» (miércoles 17 h) pasa a figurar como «Rosa Quiroga»: no se duplica.
    base = _Base(pacientes=[{"id": "p-rosa", "nombre_completo": "Rosa", "tipo_atencion": "canto",
                             "origen": "planilla_canto",
                             "datos_canto": {"horario": "Miercoles 17:00",
                                             "repertorio": [{"id": "r1", "titulo": "Zamba para olvidar"}]}}])
    filas = FILAS[:3] + [["MIÉRCOLES", "17 HS", "Rosa Quiroga", "60", "", "", "", "", ""]] + FILAS[4:]
    r = importar_planilla(parsear_planilla(filas, hoy=HOY), sb=base, hoy=HOY)
    rosas = [p for p in base.t["pacientes"] if "Rosa" in p["nombre_completo"]]
    assert len(rosas) == 1 and rosas[0]["nombre_completo"] == "Rosa Quiroga"
    assert rosas[0]["datos_canto"]["repertorio"][0]["titulo"] == "Zamba para olvidar"
    assert rosas[0]["datos_canto"]["edad"] == "60"
    assert any("ahora figura como Rosa Quiroga" in c for c in r["cambios"])


def test_libre_escrito_en_la_planilla_no_es_un_alumno():
    for texto in ("Libreeeeee", "LIBRE", "libre x hoy", "Bloqueado", "---"):
        filas = [list(f) for f in FILAS]
        filas[3][2] = texto
        alumnos = parsear_planilla(filas, hoy=HOY)["alumnos"]
        assert len(alumnos) == 2 and texto.lower() not in [a["nombre"].lower() for a in alumnos]


def test_un_libre_ya_cargado_deja_de_tener_clases():
    """El «Libreeeeee» que entró como alumno: sus clases futuras se cancelan y no se crean más."""
    base = _Base(pacientes=[{"id": "p-libre", "nombre_completo": "Libreeeeee", "tipo_atencion": "canto"}],
                 turnos=[{"id": "t1", "paciente_id": "p-libre", "fecha_hora": "2026-11-25T17:00:00-03:00",
                          "estado": "programado", "notas": NOTA_PLANILLA}])
    filas = [list(f) for f in FILAS]
    filas[3][2] = "Libreeeeee"
    importar_planilla(parsear_planilla(filas, hoy=HOY), sb=base, hoy=HOY)
    assert _clases(base, "p-libre") == [("2026-11-25T17:00:00-03:00", "cancelado")]


def test_de_vacaciones_no_tiene_clases_aunque_siga_en_la_planilla():
    base = _Base(pacientes=[{"id": "p-juan", "nombre_completo": "Juan Bertotti", "tipo_atencion": "canto",
                             "datos_canto": {"pausa_hasta": "2026-12-10"}}],
                 turnos=[{"id": "t1", "paciente_id": "p-juan", "fecha_hora": "2026-12-02T16:00:00-03:00",
                          "estado": "programado", "notas": NOTA_PLANILLA}])
    filas = [list(f) for f in FILAS]
    filas[2][0] = "MIÉRCOLES"  # sin fechas puntuales
    for _ in range(2):  # el script corre cada hora: no se vuelven a crear
        importar_planilla(parsear_planilla(filas, hoy=HOY), sb=base, hoy=HOY)
    assert _clases(base, "p-juan") == [("2026-12-02T16:00:00-03:00", "cancelado"),
                                       ("2026-12-16T16:00:00-03:00", "programado")]
    t1 = next(t for t in base.t["turnos"] if t["id"] == "t1")
    assert "de vacaciones hasta el 10/12/2026" in t1["notas"]
    assert base.t["pacientes"][0]["datos_canto"]["pausa_hasta"] == "2026-12-10"


def _de_vacaciones():
    return _Base(pacientes=[{"id": "p-juan", "nombre_completo": "Juan Bertotti", "tipo_atencion": "canto",
                             "datos_canto": {"pausa_hasta": "2027-03-01", "horario": "Miercoles 16:00", "notas": "x"}}])


def test_la_pausa_se_levanta_si_le_cambian_el_horario_en_la_planilla():
    base = _de_vacaciones()
    importar_planilla(parsear_planilla(FILAS, hoy=date(2026, 12, 1)), sb=base, hoy=date(2026, 12, 1))
    assert _clases(base, "p-juan") == []  # misma fila de siempre: la pausa sigue
    filas = [list(f) for f in FILAS]
    filas[2][1] = "11 HS"
    r = importar_planilla(parsear_planilla(filas, hoy=date(2026, 12, 1)), sb=base, hoy=date(2026, 12, 1))
    assert ("2026-12-02T11:00:00-03:00", "programado") in _clases(base, "p-juan")
    dc = base.t["pacientes"][0]["datos_canto"]
    assert dc["pausa_hasta"] == "" and dc["notas"] == "x"
    assert any("levanté la pausa" in c and "16:00 → Miercoles 11:00" in c for c in r["cambios"])


def test_la_pausa_se_levanta_si_sale_de_la_planilla():
    base = _de_vacaciones()
    sin_juan = FILAS[:2] + FILAS[3:]
    r = importar_planilla(parsear_planilla(sin_juan, hoy=HOY), sb=base, hoy=HOY)
    assert base.t["pacientes"][0]["datos_canto"]["pausa_hasta"] == ""
    assert any("quedó libre" in c for c in r["cambios"])
    # Una lectura vacía de la planilla no levanta nada.
    base = _de_vacaciones()
    importar_planilla({"alumnos": []}, sb=base, hoy=HOY)
    assert base.t["pacientes"][0]["datos_canto"]["pausa_hasta"] == "2027-03-01"
