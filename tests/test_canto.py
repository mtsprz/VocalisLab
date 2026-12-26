"""Sección Canto (server_api/canto.py): datos propios del alumno, sin datos clínicos."""
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server_api"))

from canto import limpiar_cambios, resumen_clases  # noqa: E402
from fechas import ZONA  # noqa: E402


def test_limpiar_cambios_solo_campos_conocidos():
    c = limpiar_cambios({"nivel": " intermedio ", "diagnostico": "no va", "repertorio": [
        {"titulo": "Alfonsina y el mar", "artista": "Mercedes Sosa", "estado": "raro"}, "basura"],
        "rutina": [{"nombre": "Escala de 5", "patron": "1-2-3-4-5-4-3-2-1", "desde": "C3", "hasta": "G3"}]})
    assert set(c) == {"nivel", "repertorio", "rutina"} and c["nivel"] == "intermedio"
    assert len(c["repertorio"]) == 1 and c["repertorio"][0]["estado"] == "nuevo" and c["repertorio"][0]["id"]
    assert c["rutina"][0]["patron"] == "1-2-3-4-5-4-3-2-1"


def test_resumen_de_clases():
    ahora = datetime(2026, 12, 9, 12, 0, tzinfo=ZONA)
    r = resumen_clases([
        {"fecha_hora": "2026-11-25T15:00:00-03:00", "estado": "completado"},
        {"fecha_hora": "2026-12-02T15:00:00-03:00", "estado": "no_asistio"},
        {"fecha_hora": "2026-12-09T10:00:00-03:00", "estado": "programado"},
        {"fecha_hora": "2026-12-16T15:00:00-03:00", "estado": "programado"},
        {"fecha_hora": "2026-12-23T15:00:00-03:00", "estado": "cancelado"}], ahora)
    assert (r["asistidas"], r["faltas"], r["sin_confirmar"], r["canceladas"]) == (1, 1, 1, 1)
    assert r["proxima"] == "2026-12-16T15:00:00-03:00"


def test_estadisticas_de_una_grabacion_cantada():
    from canto import estadisticas_canto, texto_canto
    # Do3 (60) un segundo afinado, Mi3 (64) un segundo 20 cents alto con vibrato de 5,5 Hz, silencio.
    import math
    paso = 0.02
    do = [60.0] * 50
    mi = [64.2 + 0.4 * math.sin(2 * math.pi * 5.5 * i * paso) for i in range(50)]
    est = estadisticas_canto(do + [None] * 10 + mi, paso)
    assert est["grave"] == "Do3" and est["agudo"] in ("Mi3", "Fa3") and est["notas_sostenidas"] >= 1
    assert est["vibrato"] and 4.5 <= est["vibrato"]["hz"] <= 6.5
    assert "extensión usada Do3" in texto_canto(dict(est, duracion_s=2))
    assert texto_canto({"con_voz_pct": 0}).endswith("casi no se detecta voz cantada.")


def test_fecha_de_regreso_de_vacaciones():
    import pytest
    from fastapi import HTTPException
    assert limpiar_cambios({"pausa_hasta": "2027-03-01"}) == {"pausa_hasta": "2027-03-01"}
    assert limpiar_cambios({"pausa_hasta": ""}) == {"pausa_hasta": ""}
    with pytest.raises(HTTPException):
        limpiar_cambios({"pausa_hasta": "marzo"})
