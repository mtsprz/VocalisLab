"""Importación de la agenda de Fonoar (server_api/agenda_fonoar.py).

Formato real del mail: asunto "Fonoar: Turnos del 18/11/2026 Mat: 7276",
tabla Hora | Paciente | O.Social | Telefono, filas de sección ("Estudios") y
códigos en el campo Paciente (TTO, EVAL, prefijo CLASE DE CANTO).
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server_api"))

from agenda_fonoar import importar_agenda, interpretar_paciente, parsear_agenda  # noqa: E402

HTML = """<p>Turnos del 18/11/2026 Mat: 7276</p><table>
<tr><th>Hora</th><th>Paciente</th><th>O.Social</th><th>Telefono</th></tr>
<tr><td>Estudios</td></tr>
<tr><td>09:30</td><td>ALVAREZ YESICA TTO</td><td>IOMA</td><td></td><td></td></tr>
<tr><td>10:00</td><td>CLASE DE CANTO JUAN SORACCO</td><td></td><td></td></tr>
<tr><td>14:30</td><td>PINEYRO JAVIER EVAL</td><td>PARTICU</td><td>221 555-1234</td></tr>
</table>"""
TEXTO_PEGADO = ("Turnos del 18/11/2026 Mat: 7276\nHora\tPaciente\tO.Social\tTelefono\n"
                "Estudios\n09:30\tALVAREZ YESICA TTO\tIOMA\t\n"
                "10:00\tCLASE DE CANTO JUAN SORACCO\t\t\n14:30\tPINEYRO JAVIER EVAL\tPARTICU\t")


def test_codigos_del_campo_paciente():
    assert interpretar_paciente("ALVAREZ YESICA TTO")[ "tipo"] == "terapia"
    assert interpretar_paciente("PINEYRO JAVIER EVAL")["tipo"] == "evaluacion"
    c = interpretar_paciente("CLASE DE CANTO JUAN SORACCO")
    assert c["nombre"] == "Juan Soracco" and c["motivo"] == "Clase de canto"


def test_html_y_texto_pegado_dan_lo_mismo():
    a, b = parsear_agenda(HTML), parsear_agenda(TEXTO_PEGADO)
    assert a["fecha"] == b["fecha"] == "2026-11-18"
    clave = lambda r: [(t["hora"], t["nombre"], t["tipo"], t["obra_social"]) for t in r["turnos"]]
    assert clave(a) == clave(b) == [
        ("09:30", "Alvarez Yesica", "terapia", "IOMA"),
        ("10:00", "Juan Soracco", "control", ""),
        ("14:30", "Pineyro Javier", "evaluacion", "Particular"),
    ]
    assert a["turnos"][0]["seccion"] == "Estudios"


class _Q:
    def __init__(self, base, tabla):
        self.base, self.tabla, self.filtros, self.op, self.datos = base, tabla, {}, "select", None

    def select(self, *_):
        return self

    def limit(self, *_):
        return self

    def eq(self, k, v):
        self.filtros[k] = v
        return self

    def insert(self, d):
        self.op, self.datos = "insert", d
        return self

    def update(self, d):
        self.op, self.datos = "update", d
        return self

    def execute(self):
        class R:
            pass
        r, filas = R(), self.base.tablas.setdefault(self.tabla, [])
        if self.op == "insert":
            fila = dict(self.datos, id=f"{self.tabla}-{len(filas) + 1}")
            filas.append(fila)
            r.data = [fila]
        elif self.op == "update":
            for f in filas:
                if all(f.get(k) == v for k, v in self.filtros.items()):
                    f.update(self.datos)
            r.data = []
        else:
            r.data = [f for f in filas if all(f.get(k) == v for k, v in self.filtros.items())]
        return r


class _Base:
    def __init__(self, pacientes=None):
        self.tablas = {"pacientes": list(pacientes or []), "turnos": []}

    def table(self, t):
        return _Q(self, t)


def test_importa_sin_duplicar_y_reconoce_existentes():
    base = _Base([{"id": "p-viejo", "nombre_completo": "Yesica Alvarez", "telefono": ""}])
    agenda = parsear_agenda(HTML)
    r = importar_agenda(agenda, sb=base)
    assert (r["pacientes_nuevos"], r["turnos_nuevos"]) == (2, 3)
    yesica = base.tablas["pacientes"][0]
    assert yesica["centro"] == "fonoar_la_plata" and yesica["obra_social"] == "IOMA"
    nuevos = [p for p in base.tablas["pacientes"] if p["id"] != "p-viejo"]
    assert {p["nombre_completo"] for p in nuevos} == {"Juan Soracco", "Pineyro Javier"}
    assert all(p["centro"] == "fonoar_la_plata" and p["dni"] is None for p in nuevos)
    t = base.tablas["turnos"][0]
    assert t["fecha_hora"] == "2026-11-18T09:30:00-03:00" and t["tipo"] == "terapia"
    # Segunda importación del mismo mail: nada nuevo.
    r2 = importar_agenda(parsear_agenda(HTML), sb=base)
    assert (r2["pacientes_nuevos"], r2["turnos_nuevos"], r2["turnos_existentes"]) == (0, 0, 3)


def test_simulacion_no_escribe():
    base = _Base()
    r = importar_agenda(parsear_agenda(HTML), simular=True, sb=base)
    assert r["turnos_nuevos"] == 3 and base.tablas["turnos"] == [] and base.tablas["pacientes"] == []


def test_horario_libre_no_es_paciente():
    from agenda_fonoar import parsear_agenda
    html = ("<table><tr><td>Hora</td><td>Paciente</td><td>O.Social</td><td>Telefono</td></tr>"
            "<tr><td>09:00</td><td>LIBREEE</td><td>UOM</td><td></td></tr>"
            "<tr><td>09:30</td><td>ALVAREZ YESICA TTO</td><td>IOMA</td><td></td></tr></table>")
    a = parsear_agenda(html, "Fonoar: Turnos del 28/10/2026 Mat: 7276")
    assert [t["nombre"] for t in a["turnos"]] == ["Alvarez Yesica"]


BLOQUEADOS = ("<table><tr><td>09:00</td><td>--&gt; BLOQUEADO</td><td></td><td></td></tr>"
              "<tr><td>09:30</td><td>→ Bloqueada</td><td></td><td></td></tr>"
              "<tr><td>10:00</td><td></td><td>BLOQUEADO</td><td></td></tr>"
              "<tr><td>13:30</td><td>JAVIER</td><td></td><td></td></tr>"
              "<tr><td>14:00</td><td>-&gt; ALVAREZ YESICA TTO</td><td>IOMA</td><td></td></tr></table>")


def _config(monkeypatch):
    import asistente
    config, avisos = {}, []
    monkeypatch.setattr(asistente, "config_leer", lambda k, d=None: config.get(k, d))
    monkeypatch.setattr(asistente, "config_guardar", lambda k, v: config.__setitem__(k, v) or True)
    monkeypatch.setattr(asistente, "avisar", avisos.append)
    return config, avisos


def test_bloqueados_y_nombres_incompletos_no_son_pacientes(monkeypatch):
    config, avisos = _config(monkeypatch)
    config["bloqueos"] = [{"id": "propio", "inicio": "2027-01-04T00:00:00-03:00", "fin": "2027-01-05T00:00:00-03:00"}]
    base = _Base([{"id": "p1", "nombre_completo": "Pineyro Javier"}, {"id": "p2", "nombre_completo": "Yesica Alvarez"}])
    agenda = lambda: parsear_agenda(BLOQUEADOS, "Fonoar: Turnos del 23/12/2026 Mat: 7276")
    assert agenda()["bloqueados"] == ["09:00", "09:30", "10:00"]
    r = importar_agenda(agenda(), sb=base)
    assert r["pacientes_nuevos"] == 0 and len(base.tablas["pacientes"]) == 2
    assert [t["paciente_id"] for t in base.tablas["turnos"]] == ["p2"]
    assert r["sin_identificar"][0]["posibles"] == ["Pineyro Javier"]
    assert "¿Es Pineyro Javier?" in avisos[0] and "NO lo agendé" in avisos[0] and "09:00, 09:30, 10:00" in avisos[0]
    assert config["fonoar_sin_identificar"][0]["hora"] == "13:30"
    # Si vuelve a llegar, no se duplican los bloqueos y se conserva el propio.
    importar_agenda(agenda(), sb=base)
    assert [b["id"] for b in config["bloqueos"]] == [
        "propio", "fonoar-2026-12-23-0900", "fonoar-2026-12-23-0930", "fonoar-2026-12-23-1000"]
    # Ya aclarado (turno de Javier a esa hora): no se vuelve a preguntar.
    base.tablas["turnos"].append({"id": "t9", "paciente_id": "p1", "fecha_hora": "2026-12-23T13:30:00-03:00"})
    assert importar_agenda(agenda(), sb=base)["sin_identificar"] == []


def test_solo_bloqueados_y_simulacion(monkeypatch):
    config, _ = _config(monkeypatch)
    agenda = parsear_agenda("Turnos del 23/12/2026\n09:00\t→ BLOQUEADO\t\t")
    assert agenda["bloqueados"] == ["09:00"] and not any("No se encontraron" in a for a in agenda["avisos"])
    importar_agenda(agenda, simular=True, sb=_Base())
    assert config == {}


def test_alumno_de_canto_con_un_solo_nombre_ya_cargado(monkeypatch):
    _config(monkeypatch)
    base = _Base([{"id": "c1", "nombre_completo": "Juan", "tipo_atencion": "canto"}])
    r = importar_agenda(parsear_agenda("Turnos del 23/12/2026\n09:00\tCLASE DE CANTO JUAN\t\t"), sb=base)
    assert r["turnos_nuevos"] == 1 and base.tablas["turnos"][0]["paciente_id"] == "c1"


def test_canto_en_cualquier_lugar_es_alumno(monkeypatch):
    for campo in ("CANTO JUAN SORACCO", "JUAN SORACCO CANTO", "JUAN SORACCO (CANTO)", "CLASE CANTO JUAN SORACCO",
                  "JUAN SORACCO - CLASE DE CANTO", "ALUMNO DE CANTO: JUAN SORACCO", "-> Canto Juan Soracco"):
        c = interpretar_paciente(campo)
        assert (c["nombre"], c["motivo"], c["tipo_claro"]) == ("Juan Soracco", "Clase de canto", True), campo
    d = interpretar_paciente("DEL CANTO MARIA TTO")
    assert (d["nombre"], d["motivo"]) == ("Del Canto Maria", "Tratamiento")
    config, avisos = _config(monkeypatch)
    base = _Base()
    r = importar_agenda(parsear_agenda("Turnos del 23/12/2026\n09:00\tSORACCO JUAN CANTO\t\t\n10:00\tCANTO\t\t"), sb=base)
    assert [p["tipo_atencion"] for p in base.tablas["pacientes"]] == ["canto"]
    assert r["sin_identificar"][0]["paciente"] == "Canto" and "(clase de canto)" in avisos[0]
