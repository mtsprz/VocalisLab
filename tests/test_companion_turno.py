"""Companion propone el paciente del turno de ahora (datos inventados)."""
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server_api"))

from companion_google import turno_para_proponer  # noqa: E402
from fechas import ZONA  # noqa: E402


def _t(hora, **kw):
    base = {"turno_id": f"t-{hora}", "paciente_id": f"p-{hora}", "paciente": "Ana Inventada",
            "fecha_hora_iso": f"2026-12-23T{hora}:00-03:00", "estado": "pendiente",
            "atencion": "paciente clínico (voz)", "motivo": "", "notas": "", "tipo": "Terapia"}
    return dict(base, **kw)


def test_propone_el_turno_de_ahora():
    turnos = [_t("10:00"), _t("10:30"), _t("11:00")]
    assert turno_para_proponer(turnos, datetime(2026, 12, 23, 10, 32, tzinfo=ZONA))["turno_id"] == "t-10:30"
    assert turno_para_proponer(turnos, datetime(2026, 12, 23, 10, 20, tzinfo=ZONA))["turno_id"] == "t-10:30"
    assert turno_para_proponer(turnos, datetime(2026, 12, 23, 13, 0, tzinfo=ZONA)) is None


def test_saltea_bloqueados_canto_y_cancelados():
    ahora = datetime(2026, 12, 23, 11, 5, tzinfo=ZONA)
    turnos = [_t("11:00", paciente="BLOQUEADO"), _t("11:30", motivo="Horario bloqueado"),
              _t("11:15", atencion="clase de canto (alumno, no es paciente)"),
              _t("11:10", estado="cancelado"), _t("11:20", paciente_id=None)]
    assert turno_para_proponer(turnos, ahora) is None
