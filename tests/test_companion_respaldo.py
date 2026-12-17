"""Copia en la nube mientras se graba: firma por bloque, aislamiento por
dispositivo/profesional, listado de grabaciones sin audio completo, unión
para descargar y borrado automático cuando llega el audio completo.
Todos los datos son inventados."""
import os
import shutil
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server_api"))

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import companion as C
import companion_respaldo as R
import test_companion as T


class _StorageCarpetas(T._Storage):
    """Como Supabase: list() devuelve solo los hijos directos de la carpeta."""

    def list(self, prefix="", options=None):
        pre = prefix.rstrip("/") + "/"
        hijos = []
        for p in self.files:
            if p.startswith(pre):
                h = p[len(pre):].split("/", 1)[0]
                if h not in hijos:
                    hijos.append(h)
        return [{"name": h} for h in hijos]


class _SB(T._FakeSB):
    @property
    def storage(self):
        return _StorageCarpetas(self.files)


@pytest.fixture()
def sb(monkeypatch):
    fake = _SB()
    monkeypatch.setattr(C, "supabase", fake)
    return fake


@pytest.fixture()
def client(sb):
    app = FastAPI()
    app.include_router(C.router)
    app.include_router(R.router)
    return TestClient(app)


def _firmar(client, tok, **kw):
    body = {"device_session_id": "ses-1", "pieza": 0, "mime": "audio/mp4", "size_bytes": 1000}
    body.update(kw)
    return client.post("/api/companion/respaldo/firmar", json=body, headers=T._hdr(tok))


def test_firma_bloque_y_meta_en_carpeta_del_dispositivo(client, sb):
    tok = T._dev(sb, name="a")
    r = _firmar(client, tok, pieza=3)
    assert r.status_code == 200
    assert r.json()["path"] == "vault/respaldo/dev-a/ses-1/b0003.m4a"
    m = _firmar(client, tok, pieza="meta", mime="application/json", size_bytes=200)
    assert m.status_code == 200 and m.json()["path"].endswith("/ses-1/meta.json")


def test_firma_valida_lo_que_recibe(client, sb):
    tok = T._dev(sb)
    assert _firmar(client, tok, device_session_id="../otro").status_code == 400
    assert _firmar(client, tok, pieza=-1).status_code == 400
    assert _firmar(client, tok, pieza="x").status_code == 400
    assert _firmar(client, tok, mime="audio/wav").status_code == 400
    assert _firmar(client, tok, size_bytes=R.RESPALDO_MAX_BYTES + 1).status_code == 413
    assert _firmar(client, tok, pieza="meta", mime="audio/mp4").status_code == 400
    r = client.post("/api/companion/respaldo/firmar", json={"device_session_id": "ses-1"})
    assert r.status_code == 401


def test_no_firma_si_la_sesion_ya_tiene_audio_o_es_de_otro(client, sb):
    tok = T._dev(sb, prof="prof-1")
    sb.db["companion_sessions"] = [
        {"id": "s1", "device_session_id": "ses-1", "status": "processed",
         "profesional_google_id": "prof-1"},
        {"id": "s2", "device_session_id": "ses-2", "status": "pending",
         "profesional_google_id": "prof-2"}]
    assert _firmar(client, tok).status_code == 409
    assert _firmar(client, tok, device_session_id="ses-2").status_code == 403


def _cargar_respaldo(sb, dev="dev-a", dsid="ses-1", n=3, meta=True):
    for i in range(n):
        sb.files[f"vault/respaldo/{dev}/{dsid}/b{i:04d}.m4a"] = b"aac" + bytes([i])
    if meta:
        sb.files[f"vault/respaldo/{dev}/{dsid}/meta.json"] = (
            b'{"patient_id": "pac-inventado", "recorded_at": "2026-12-17T10:00:00"}')


def test_lista_solo_las_grabaciones_sin_audio_completo(client, sb):
    tok = T._dev(sb, name="a", prof="prof-1")
    T._dev(sb, name="b", prof="prof-2")
    _cargar_respaldo(sb, dsid="ses-1", n=3)
    _cargar_respaldo(sb, dsid="ses-2", n=2)            # ya llegó completo
    _cargar_respaldo(sb, dev="dev-b", dsid="ses-9")    # de otro profesional
    sb.db["companion_sessions"] = [{"id": "s2", "device_session_id": "ses-2",
                                    "status": "uploaded", "profesional_google_id": "prof-1"}]
    r = client.get("/api/companion/respaldos", headers=T._hdr(tok))
    assert r.status_code == 200
    lista = r.json()["respaldos"]
    assert [x["device_session_id"] for x in lista] == ["ses-1"]
    assert lista[0]["bloques"] == 3 and lista[0]["minutos_aprox"] == 1.5
    assert lista[0]["patient_id"] == "pac-inventado"
    # El de la sesión ya completa se limpió de paso.
    assert not any("/ses-2/" in p for p in sb.files)
    assert any("/ses-9/" in p for p in sb.files)


def test_al_confirmar_el_audio_completo_se_borra_el_respaldo(client, sb):
    sb.db["pacientes"] = [{"id": "pac-1"}]
    tok = T._dev(sb, name="a")
    ses = dict(T.BASE_SES, device_session_id="ses-1")
    assert client.post("/api/companion/sessions", json=ses, headers=T._hdr(tok)).status_code == 200
    _cargar_respaldo(sb, dsid="ses-1", n=4)
    up = client.post("/api/companion/uploads", headers=T._hdr(tok), json={
        "device_session_id": "ses-1", "kind": "session_audio", "mime": "audio/mp4",
        "size_bytes": 5000})
    assert up.status_code == 200
    sb.files[up.json()["path"]] = b"audio completo"
    r = client.post("/api/companion/uploads/confirm", headers=T._hdr(tok),
                    json={"device_session_id": "ses-1", "kind": "session_audio"})
    assert r.status_code == 200
    assert not any(p.startswith("vault/respaldo/dev-a/ses-1/") for p in sb.files)
    assert up.json()["path"] in sb.files


def test_otro_profesional_no_puede_bajar_el_respaldo(client, sb):
    T._dev(sb, name="a", prof="prof-1")
    tok2 = T._dev(sb, name="b", prof="prof-2")
    _cargar_respaldo(sb, dsid="ses-1")
    r = client.post("/api/companion/respaldos/ses-1/audio", headers=T._hdr(tok2))
    assert r.status_code == 404


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="sin ffmpeg")
def test_une_los_bloques_y_da_link(client, sb, tmp_path):
    import subprocess
    tok = T._dev(sb, name="a")
    for i in range(3):
        out = tmp_path / f"b{i}.m4a"
        subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"sine=frequency={220 + i * 50}:duration=2",
                        "-ac", "1", "-c:a", "aac", "-b:a", "32k", str(out)],
                       check=True, capture_output=True)
        sb.files[f"vault/respaldo/dev-a/ses-1/b{i:04d}.m4a"] = out.read_bytes()
    r = client.post("/api/companion/respaldos/ses-1/audio", headers=T._hdr(tok))
    assert r.status_code == 200, r.text
    assert r.json()["bloques"] == 3
    unido = sb.files["vault/respaldo/dev-a/ses-1/unido.m4a"]
    f = tmp_path / "unido.m4a"
    f.write_bytes(unido)
    dur = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", str(f)], capture_output=True, text=True).stdout
    assert 5.5 < float(dur) < 6.5
