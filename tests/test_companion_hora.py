"""La hora de las grabaciones: Companion mandaba la hora del teléfono sin zona."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server_api"))

from companion import instante  # noqa: E402


def test_hora_sin_zona_es_hora_argentina():
    # Grabada a las 14:11 en Argentina = 17:11 UTC; antes quedaba 14:11 UTC (se veía 11:11).
    assert instante("2026-12-22T14:11:00.123456") == "2026-12-22T17:11:00.123456+00:00"
    assert instante("2026-12-22 14:11:00") == "2026-12-22T17:11:00+00:00"
    assert instante("2026-12-22T14:11") == "2026-12-22T17:11:00+00:00"


def test_hora_con_zona_no_se_toca():
    assert instante("2026-12-22T17:11:00.123456Z") == "2026-12-22T17:11:00.123456+00:00"
    assert instante("2026-12-22T14:11:00-03:00") == "2026-12-22T17:11:00+00:00"
    assert instante("2026-12-22T14:11:00-0300") == "2026-12-22T17:11:00+00:00"
    assert instante("2026-12-22T17:11:00.5+00:00") == "2026-12-22T17:11:00.500000+00:00"


def test_valores_invalidos():
    assert instante("") is None and instante(None) is None and instante("ayer") is None
