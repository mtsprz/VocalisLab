"""Asistente personal por Telegram (server_api/asistente.py), fases 1 y 2.

Se simulan el modelo de lenguaje, la base y Telegram.
"""
import os
import sys
from datetime import datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server_api"))

import asistente as A  # noqa: E402


@pytest.fixture(autouse=True)
def entorno(monkeypatch):
    monkeypatch.setenv("SESSION_SECRET", "secreto-de-prueba")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.delenv("TELEGRAM_NOTIFY_CHAT_ID", raising=False)
    config = {}
    monkeypatch.setattr(A, "config_leer", lambda k, d=None: config.get(k, d))
    monkeypatch.setattr(A, "config_guardar", lambda k, v: config.__setitem__(k, v) or True)
    enviados = []
    monkeypatch.setattr(A, "enviar", lambda texto, chat_id="": enviados.append((chat_id or config.get("chat_id"), texto)) or {"ok": True})
    llamadas_tg = []
    monkeypatch.setattr(A, "_tg", lambda metodo, datos, timeout=20: llamadas_tg.append((metodo, datos)) or {"ok": True})
    monkeypatch.setattr(A, "LLAMADAS_TG", llamadas_tg, raising=False)
    A._HISTORIAL.clear()
    A._PENDIENTES.clear()
    A._ADJUNTOS.clear()
    A._UPDATES_VISTOS.clear()
    return config, enviados


def test_piensa_con_herramientas(monkeypatch):
    llamados = []
    monkeypatch.setitem(A.HERRAMIENTAS, "buscar_paciente",
                        (lambda texto: llamados.append(texto) or {"pacientes": [{"paciente_id": "p1", "nombre": "Alvarez Yesica"}]}, "x"))
    pasos = iter([
        {"accion": "herramienta", "nombre": "buscar_paciente", "args": {"texto": "Yesica"}},
        {"accion": "responder", "texto": "Encontré a Alvarez Yesica."},
    ])
    vistos = []

    def llm(mensajes):
        vistos.append(mensajes[-1]["content"])
        return next(pasos)
    assert A.pensar("¿Está Yesica?", llm=llm) == "Encontré a Alvarez Yesica."
    assert llamados == ["Yesica"]
    assert "Alvarez Yesica" in vistos[-1]  # el resultado vuelve al modelo


def test_herramienta_inexistente_no_rompe():
    pasos = iter([{"accion": "herramienta", "nombre": "borrar_todo", "args": {}},
                  {"accion": "responder", "texto": "No puedo hacer eso."}])
    assert A.pensar("borrá todo", llm=lambda m: next(pasos)) == "No puedo hacer eso."


@pytest.fixture
def cliente():
    app = FastAPI()
    app.include_router(A.router)
    return TestClient(app)


def _update(texto, chat=555, uid=1):
    return {"update_id": uid, "message": {"chat": {"id": chat}, "text": texto}}


def test_webhook_rechaza_sin_secreto(cliente):
    assert cliente.post("/api/asistente/telegram", json=_update("hola")).status_code == 403


def test_vinculacion_y_chat(cliente, entorno, monkeypatch):
    config, enviados = entorno
    h = {"X-Telegram-Bot-Api-Secret-Token": A.secreto_webhook()}
    config["codigo_vinculacion"] = {"codigo": "a1b2c3d4", "vence": 9999999999}
    assert cliente.post("/api/asistente/telegram", json=_update("/start a1b2c3d4"), headers=h).status_code == 200
    assert config["chat_id"] == "555" and "vinculado" in enviados[-1][1]
    # Otro chat: se ignora.
    n = len(enviados)
    cliente.post("/api/asistente/telegram", json=_update("hola", chat=999, uid=2), headers=h)
    assert len(enviados) == n
    # El chat vinculado conversa.
    monkeypatch.setattr(A, "pensar", lambda texto, hist=None, llm=None, **kw: f"respuesta a: {texto}")
    cliente.post("/api/asistente/telegram", json=_update("¿qué tengo mañana?", uid=3), headers=h)
    assert enviados[-1] == ("555", "respuesta a: ¿qué tengo mañana?")
    # Telegram reintenta el mismo update: no se responde dos veces.
    n = len(enviados)
    cliente.post("/api/asistente/telegram", json=_update("¿qué tengo mañana?", uid=3), headers=h)
    assert len(enviados) == n


def test_codigo_vencido(cliente, entorno):
    config, enviados = entorno
    config["codigo_vinculacion"] = {"codigo": "a1b2c3d4", "vence": 1}
    cliente.post("/api/asistente/telegram", json=_update("/start a1b2c3d4"),
                 headers={"X-Telegram-Bot-Api-Secret-Token": A.secreto_webhook()})
    assert "chat_id" not in config and "venció" in enviados[-1][1]


def test_aviso_agenda_importada(entorno):
    config, enviados = entorno
    config["chat_id"] = "555"
    A.aviso_agenda_importada({"fecha": "2026-11-18", "turnos_nuevos": 2, "pacientes_nuevos": 1,
                              "detalle": [{"hora": "09:30", "paciente": "Alvarez Yesica", "tipo": "terapia",
                                           "obra_social": "IOMA", "accion_paciente": "existente"},
                                          {"hora": "14:30", "paciente": "Pineyro Javier", "tipo": "evaluacion",
                                           "obra_social": "", "accion_paciente": "nuevo"}]})
    texto = enviados[-1][1]
    assert "18/11" in texto and "09:30 Alvarez Yesica (tratamiento, IOMA)" in texto
    assert "Pineyro Javier (evaluación) · NUEVO" in texto


def test_repaso_una_vez_por_dia_y_en_horario(cliente, entorno, monkeypatch):
    config, enviados = entorno
    config["chat_id"] = "555"
    monkeypatch.setattr(A, "repaso_del_dia", lambda llm=None, fecha="": "Repaso de hoy: 2 turnos")
    monkeypatch.setattr(A, "_ahora", lambda: datetime(2026, 11, 18, 7, 30, tzinfo=A.ZONA))
    assert cliente.post("/api/asistente/repaso-dia").json()["motivo"] == "enviando"
    assert enviados[-1][1] == "Repaso de hoy: 2 turnos"
    assert cliente.post("/api/asistente/repaso-dia").json()["motivo"] == "ya enviado hoy"
    monkeypatch.setattr(A, "_ahora", lambda: datetime(2026, 11, 19, 22, 0, tzinfo=A.ZONA))
    assert cliente.post("/api/asistente/repaso-dia").json()["motivo"] == "fuera de horario"


# ─── Fase 2: notas de voz, acciones con confirmación y comandos ─────────

def _h():
    return {"X-Telegram-Bot-Api-Secret-Token": A.secreto_webhook()}


def test_nota_de_voz_se_transcribe_y_responde(cliente, entorno, monkeypatch):
    config, enviados = entorno
    config["chat_id"] = "555"
    pedidos = []
    monkeypatch.setattr(A, "transcribir", lambda fid, mime="audio/ogg": pedidos.append(fid) or "qué tengo mañana")
    monkeypatch.setattr(A, "pensar", lambda texto, hist=None, llm=None, **kw: f"respuesta a: {texto}")
    upd = {"update_id": 10, "message": {"chat": {"id": 555}, "voice": {"file_id": "F1", "mime_type": "audio/ogg"}}}
    cliente.post("/api/asistente/telegram", json=upd, headers=_h())
    assert pedidos == ["F1"]
    assert enviados[-2][1] == "🎙️ «qué tengo mañana»"
    assert enviados[-1][1] == "respuesta a: (nota de voz) qué tengo mañana"


def test_nota_de_voz_fallida_avisa(cliente, entorno, monkeypatch):
    config, enviados = entorno
    config["chat_id"] = "555"

    def falla(fid, mime="audio/ogg"):
        raise RuntimeError("sin clave")
    monkeypatch.setattr(A, "transcribir", falla)
    upd = {"update_id": 11, "message": {"chat": {"id": 555}, "voice": {"file_id": "F1"}}}
    cliente.post("/api/asistente/telegram", json=upd, headers=_h())
    assert "No pude entender el audio" in enviados[-1][1]


def test_whisper_groq_renombra_oga(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "k")
    vistos = {}

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"text": " hola "}

    def post(url, headers=None, data=None, files=None, timeout=None):
        vistos.update(url=url, nombre=files["file"][0], modelo=data["model"])
        return Resp()
    monkeypatch.setattr(A.httpx, "post", post)
    assert A._whisper_groq(b"x", "file_7.oga") == "hola"
    assert vistos["nombre"] == "file_7.ogg" and vistos["modelo"] == "whisper-large-v3-turbo"
    assert vistos["url"].endswith("/audio/transcriptions")


def _accion_falsa(monkeypatch, ejecutados):
    monkeypatch.setitem(A.ACCIONES, "agendar_turno", (
        lambda paciente_id, fecha, hora, **kw: {"resumen": f"Agendar a Yesica el {fecha} {hora}"},
        lambda paciente_id, fecha, hora, **kw: ejecutados.append((paciente_id, fecha, hora)) or {"texto": "✅ Agendado"},
        "x"))


def test_accion_se_propone_y_se_confirma_con_boton(cliente, entorno, monkeypatch):
    config, enviados = entorno
    config["chat_id"] = "555"
    ejecutados = []
    _accion_falsa(monkeypatch, ejecutados)
    pasos = iter([{"accion": "herramienta", "nombre": "agendar_turno",
                   "args": {"paciente_id": "p1", "fecha": "2026-11-26", "hora": "10:00"}},
                  {"accion": "responder", "texto": "Te lo dejo listo."}])
    monkeypatch.setattr(A, "_llm_json", lambda m: next(pasos))
    cliente.post("/api/asistente/telegram", json=_update("agendá a Yesica el jueves a las 10", uid=20), headers=_h())
    assert ejecutados == []  # nada se hace sin confirmar
    metodo, datos = A.LLAMADAS_TG[-1]
    assert metodo == "sendMessage" and "Agendar a Yesica el 2026-11-26 10:00" in datos["text"]
    boton_ok = datos["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
    assert boton_ok.startswith("ok:")
    cb = {"update_id": 21, "callback_query": {"id": "c1", "data": boton_ok,
                                              "message": {"message_id": 9, "chat": {"id": 555}}}}
    cliente.post("/api/asistente/telegram", json=cb, headers=_h())
    assert ejecutados == [("p1", "2026-11-26", "10:00")]
    assert enviados[-1][1] == "✅ Agendado"
    # El mismo botón otra vez no repite la acción.
    cliente.post("/api/asistente/telegram", json=dict(cb, update_id=22), headers=_h())
    assert len(ejecutados) == 1


def test_accion_se_confirma_o_cancela_por_texto(cliente, entorno, monkeypatch):
    config, enviados = entorno
    config["chat_id"] = "555"
    ejecutados = []
    _accion_falsa(monkeypatch, ejecutados)
    prop = {"nombre": "agendar_turno", "args": {"paciente_id": "p1", "fecha": "2026-11-26", "hora": "10:00"},
            "resumen": "Agendar"}
    A.proponer("555", prop)
    cliente.post("/api/asistente/telegram", json=_update("No", uid=30), headers=_h())
    assert ejecutados == [] and "no cambié nada" in enviados[-1][1]
    A.proponer("555", prop)
    monkeypatch.setattr(A, "pensar", lambda texto, hist=None, llm=None, **kw: "¿Confirmo o no?")
    cliente.post("/api/asistente/telegram", json=_update("Sí, pero a las 11", uid=31), headers=_h())
    assert ejecutados == []  # no es un «sí» suelto: lo interpreta el modelo
    cliente.post("/api/asistente/telegram", json=_update("dale", uid=32), headers=_h())
    assert len(ejecutados) == 1


def test_accion_con_error_vuelve_al_modelo(monkeypatch):
    monkeypatch.setitem(A.ACCIONES, "agendar_turno", (lambda **kw: {"error": "Paciente inexistente"}, None, "x"))
    vistos = []
    pasos = iter([{"accion": "herramienta", "nombre": "agendar_turno", "args": {}},
                  {"accion": "responder", "texto": "No encontré al paciente."}])

    def llm(m):
        vistos.append(m[-1]["content"])
        return next(pasos)
    props = []
    assert A.pensar("agendá a X", llm=llm, propuestas=props) == "No encontré al paciente."
    assert props == [] and "Paciente inexistente" in vistos[-1]


def test_sin_chat_las_acciones_no_se_proponen():
    pasos = iter([{"accion": "herramienta", "nombre": "estado_turno", "args": {"turno_id": "t", "estado": "cancelado"}},
                  {"accion": "responder", "texto": "ok"}])
    vistos = []

    def llm(m):
        vistos.append(m[-1]["content"])
        return next(pasos)
    A.pensar("cancelá", llm=llm)  # el repaso automático no puede cambiar datos
    assert "solo se pueden proponer" in vistos[-1]


def test_comandos_rapidos(cliente, entorno, monkeypatch):
    config, enviados = entorno
    config["chat_id"] = "555"
    monkeypatch.setattr(A, "h_agenda", lambda d="", h="": {"turnos": [
        {"cuando": "Thu 26/11 09:30", "paciente": "Alvarez Yesica", "tipo": "tratamiento",
         "centro": "Fonoar La Plata", "estado": "programado"},
        {"cuando": "Thu 26/11 11:00", "paciente": "Pineyro Javier", "tipo": "control",
         "centro": "", "estado": "cancelado"}]})
    monkeypatch.setattr(A, "pensar", lambda *a, **k: pytest.fail("los comandos no usan el modelo"))
    cliente.post("/api/asistente/telegram", json=_update("/hoy", uid=40), headers=_h())
    assert enviados[-1][1] == ("Hoy:\n\n🩺 Pacientes (1):\n"
                               "• 09:30 Alvarez Yesica — tratamiento (Fonoar La Plata)")
    cliente.post("/api/asistente/telegram", json=_update("/ayuda", uid=41), headers=_h())
    assert "/pendientes" in enviados[-1][1]


def test_fecha_hora_la_calcula_el_codigo(monkeypatch):
    monkeypatch.setattr(A, "_ahora", lambda: datetime(2026, 11, 20, 9, 0, tzinfo=A.ZONA))  # viernes
    assert A._fecha_hora("jueves", "10") == "2026-11-26T10:00:00-03:00"
    assert A._fecha_hora("26/11", "14:30") == "2026-11-26T14:30:00-03:00"
    assert A._fecha_hora("mañana", "5 de la tarde") == "2026-11-21T17:00:00-03:00"
    with pytest.raises(ValueError):
        A._fecha_hora("miércoles 26/11", "10")   # día y fecha no coinciden
    with pytest.raises(ValueError):
        A._fecha_hora("2026-11-26", "25:00")


def test_agendar_en_el_pasado_se_rechaza_y_domingo_avisa(monkeypatch):
    monkeypatch.setattr(A, "_ahora", lambda: datetime(2026, 11, 20, 9, 0, tzinfo=A.ZONA))
    monkeypatch.setattr(A, "_nombre_paciente", lambda pid: "Alvarez Yesica")
    monkeypatch.setattr(A, "_superpuestos", lambda *a, **k: [])
    with pytest.raises(ValueError):
        A.p_agendar("p1", "2026-11-19", "10")
    r = A.p_agendar("p1", "domingo", "10")
    assert "domingo 22 de noviembre de 2026 a las 10:00" in r["resumen"] and "es domingo" in r["resumen"]


def test_sistema_lista_acciones_y_calendario():
    s = A._sistema()
    assert "agendar_turno" in s and "Próximos días:" in s and "(nota de voz)" in s


# ─── Fase 3: adjuntos, análisis de voz y pacientes nuevos ───────────────

def test_adjunto_sin_texto_pregunta_y_queda_en_mano(cliente, entorno, monkeypatch):
    config, enviados = entorno
    config["chat_id"] = "555"
    monkeypatch.setattr(A, "transcribir", lambda *a, **k: pytest.fail("un audio reenviado no es una orden"))
    upd = {"update_id": 50, "message": {"chat": {"id": 555}, "forward_date": 1,
                                        "voice": {"file_id": "V9", "mime_type": "audio/ogg"}}}
    cliente.post("/api/asistente/telegram", json=upd, headers=_h())
    assert "¿De quién es?" in enviados[-1][1] and "seguimiento" in enviados[-1][1]
    assert A._ADJUNTOS["555"]["file_id"] == "V9" and A._ADJUNTOS["555"]["clase"] == "audio"
    # El mensaje siguiente lleva el contexto del adjunto al modelo.
    vistos = []
    monkeypatch.setattr(A, "pensar", lambda texto, hist=None, llm=None, **kw: vistos.append(texto) or "ok")
    cliente.post("/api/asistente/telegram", json=_update("es de Laura", uid=51), headers=_h())
    assert vistos[-1].startswith("(adjunto pendiente: audio")


def test_foto_con_leyenda_va_directo_al_modelo(cliente, entorno, monkeypatch):
    config, enviados = entorno
    config["chat_id"] = "555"
    vistos = []
    monkeypatch.setattr(A, "pensar", lambda texto, hist=None, llm=None, **kw: vistos.append(texto) or "ok")
    upd = {"update_id": 52, "message": {"chat": {"id": 555}, "caption": "informe ORL de Yesica",
                                        "photo": [{"file_id": "chica"}, {"file_id": "grande"}]}}
    cliente.post("/api/asistente/telegram", json=upd, headers=_h())
    assert A._ADJUNTOS["555"]["file_id"] == "grande"
    assert vistos[-1] == "(adjunto pendiente: foto «foto.jpg») informe ORL de Yesica"


def test_las_acciones_con_adjunto_reciben_el_chat_y_no_del_modelo(monkeypatch):
    recibidos = []
    monkeypatch.setitem(A.ACCIONES, "analizar_audio", (
        lambda paciente_id, chat_id="": recibidos.append(chat_id) or {"resumen": "Analizar"}, None, "x"))
    pasos = iter([{"accion": "herramienta", "nombre": "analizar_audio",
                   "args": {"paciente_id": "p1", "chat_id": "999"}},
                  {"accion": "responder", "texto": "Listo"}])
    props = []
    A.pensar("analizalo", llm=lambda m: next(pasos), propuestas=props, chat_id="555")
    assert recibidos == ["555"] and props[0]["args"]["chat_id"] == "555"


def test_analizar_audio_sin_adjunto_avisa():
    A._ADJUNTOS.clear()
    with pytest.raises(ValueError):
        A.p_analizar("p1", chat_id="555")


def test_crear_paciente_pide_nombre_y_apellido_y_avisa_parecidos(monkeypatch):
    assert "nombre y apellido" in A.p_crear_paciente("Ana")["error"]
    monkeypatch.setattr(A, "h_buscar_paciente", lambda t: {"pacientes": [{"nombre": "Gómez Ana"}]})
    r = A.p_crear_paciente("Ana Gómez", obra_social="IOMA", centro="fonoar_la_plata")
    assert "Ana Gómez" in r["resumen"] and "Fonoar La Plata" in r["resumen"] and "parecido" in r["resumen"]


def test_resumen_acustico_legible():
    t = A._resumen_acustico({"f0_mean": 201.44, "f0_min": 180, "f0_max": 220, "jitter_pct": 0.412,
                             "shimmer_pct": 3.1, "hnr_db": 21.3, "cpps_db": 12.04, "avqi_calculable": False})
    assert "F0 media: 201.4 Hz" in t and "Jitter: 0.41 %" in t and "AVQI: no calculable" in t


# ─── Fase 3: secretario confiable ─────────────────────────────────────

def _reinicio():
    """Simula que Render reinició el servidor: se pierde todo lo que estaba en memoria."""
    A._HISTORIAL.clear()
    A._PENDIENTES.clear()
    A._ADJUNTOS.clear()


def test_la_confirmacion_sobrevive_un_reinicio(cliente, entorno, monkeypatch):
    config, enviados = entorno
    config["chat_id"] = "555"
    ejecutados = []
    _accion_falsa(monkeypatch, ejecutados)
    A.proponer("555", {"nombre": "agendar_turno", "args": {"paciente_id": "p1", "fecha": "2026-12-10",
                                                          "hora": "10:00"}, "resumen": "Agendar"})
    _reinicio()
    cliente.post("/api/asistente/telegram", json=_update("sí", uid=60), headers=_h())
    assert ejecutados == [("p1", "2026-12-10", "10:00")]


def test_la_memoria_y_el_archivo_sobreviven_un_reinicio(cliente, entorno, monkeypatch):
    config, enviados = entorno
    config["chat_id"] = "555"
    historiales = []
    monkeypatch.setattr(A, "pensar", lambda texto, hist=None, llm=None, **kw: historiales.append(hist) or "ok")
    cliente.post("/api/asistente/telegram", json=_update("¿qué tengo el jueves?", uid=61), headers=_h())
    upd = {"update_id": 62, "message": {"chat": {"id": 555}, "document": {
        "file_id": "D1", "mime_type": "application/pdf", "file_name": "informe.pdf"}}}
    cliente.post("/api/asistente/telegram", json=upd, headers=_h())
    _reinicio()
    vistos = []
    monkeypatch.setattr(A, "pensar", lambda texto, hist=None, llm=None, **kw: vistos.append((texto, hist)) or "ok")
    cliente.post("/api/asistente/telegram", json=_update("es de Juan", uid=63), headers=_h())
    texto, hist = vistos[-1]
    assert texto.startswith("(adjunto pendiente: documento «informe.pdf»)")
    assert any("jueves" in m["content"] for m in hist)


def test_varias_acciones_se_confirman_juntas(cliente, entorno, monkeypatch):
    config, enviados = entorno
    config["chat_id"] = "555"
    ejecutados = []
    _accion_falsa(monkeypatch, ejecutados)
    anotados = []
    monkeypatch.setitem(A.ACCIONES, "anotar_turno", (
        lambda turno_id, texto: {"resumen": f"Anotar «{texto}»"},
        lambda turno_id, texto: anotados.append(texto) or {"texto": "📝 Anotado"}, "x"))
    pasos = iter([{"accion": "herramienta", "nombre": "agendar_turno",
                   "args": {"paciente_id": "p1", "fecha": "2026-12-10", "hora": "18:00"}},
                  {"accion": "herramienta", "nombre": "anotar_turno",
                   "args": {"turno_id": "t1", "texto": "trajo el informe"}},
                  {"accion": "responder", "texto": "Listo, te dejo las dos."}])
    monkeypatch.setattr(A, "_llm_json", lambda m: next(pasos))
    cliente.post("/api/asistente/telegram",
                 json=_update("pasala al jueves 18 y anotale que trajo el informe", uid=64), headers=_h())
    metodo, datos = A.LLAMADAS_TG[-1]
    assert "Son 2 cosas" in datos["text"] and "Anotar «trajo el informe»" in datos["text"]
    boton = datos["reply_markup"]["inline_keyboard"][0][0]
    assert boton["text"] == "✅ Confirmar las 2"
    assert ejecutados == [] and anotados == []
    _reinicio()
    cb = {"update_id": 65, "callback_query": {"id": "c", "data": boton["callback_data"],
                                              "message": {"message_id": 3, "chat": {"id": 555}}}}
    cliente.post("/api/asistente/telegram", json=cb, headers=_h())
    assert ejecutados == [("p1", "2026-12-10", "18:00")] and anotados == ["trajo el informe"]
    assert "✅ Agendado" in enviados[-1][1] and "📝 Anotado" in enviados[-1][1]


def test_si_una_accion_falla_frena_y_avisa_lo_que_no_hizo(entorno, monkeypatch):
    config, enviados = entorno
    hechos = []

    def falla(**kw):
        raise ValueError("ese horario está ocupado")
    monkeypatch.setitem(A.ACCIONES, "a1", (None, lambda: hechos.append(1) or {"texto": "uno"}, "x"))
    monkeypatch.setitem(A.ACCIONES, "a2", (None, falla, "x"))
    monkeypatch.setitem(A.ACCIONES, "a3", (None, lambda: hechos.append(3) or {"texto": "tres"}, "x"))
    A.proponer("555", A._agrupar([{"nombre": n, "args": {}, "resumen": r}
                                  for n, r in (("a1", "Primera"), ("a2", "Segunda"), ("a3", "Tercera"))]))
    res = A.resolver_pendiente("555", True)
    assert hechos == [1]
    assert "uno" in res["texto"] and "ocupado" in res["texto"] and "no hice Tercera" in res["texto"]


def test_tope_de_acciones_por_mensaje():
    monkeypatch_acc = {"resumen": "x"}
    A.ACCIONES["_prueba"] = (lambda: dict(monkeypatch_acc), None, "x")
    try:
        pasos = iter([{"accion": "herramienta", "nombre": "_prueba", "args": {}}] * (A.MAX_ACCIONES + 1)
                     + [{"accion": "responder", "texto": "ok"}])
        vistos, props = [], []

        def llm(m):
            vistos.append(m[-1]["content"])
            return next(pasos)
        A.pensar("hacé muchas cosas", llm=llm, propuestas=props, chat_id="555")
        assert len(props) == A.MAX_ACCIONES and "Ya hay" in vistos[-1]
    finally:
        A.ACCIONES.pop("_prueba", None)


def test_usa_claude_si_hay_clave_y_si_falla_sigue_con_groq(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "clave-de-prueba")
    monkeypatch.setattr(A, "_claude_json", lambda m: {"accion": "responder", "texto": "claude"})
    assert A._llm_json([{"role": "user", "content": "hola"}])["texto"] == "claude"

    def caido(m):
        raise RuntimeError("sin red")
    monkeypatch.setattr(A, "_claude_json", caido)
    import llm_client
    monkeypatch.setattr(llm_client, "groq_chat", lambda *a, **k: ('{"accion": "responder", "texto": "groq"}', "m"))
    assert A._llm_json([{"role": "user", "content": "hola"}])["texto"] == "groq"


# ─── Fase 4: agenda como secretario ───────────────────────────────────

class _Consulta:
    """Imitación mínima del cliente de Supabase para la tabla turnos."""
    def __init__(self, filas):
        self.filas = filas

    def table(self, _n):
        return self

    def select(self, *_a, **_k):
        return self

    def __getattr__(self, _n):  # gte, lte, lt, eq, order, limit, in_
        return lambda *a, **k: self

    def execute(self):
        class R:
            pass
        r = R()
        r.data = self.filas
        return r


def test_huecos_respetan_turnos_horario_y_bloqueos(entorno, monkeypatch):
    config, _ = entorno
    monkeypatch.setattr(A, "_ahora", lambda: datetime(2026, 12, 7, 8, 0, tzinfo=A.ZONA))  # lunes
    monkeypatch.setattr(A, "_sb", lambda: _Consulta([
        {"id": "t1", "fecha_hora": "2026-12-08T10:00:00-03:00", "duracion_min": 45, "estado": "programado",
         "pacientes": {"nombre_completo": "Juan"}},
        {"id": "t2", "fecha_hora": "2026-12-08T12:00:00-03:00", "duracion_min": 45, "estado": "cancelado",
         "pacientes": {"nombre_completo": "Ana"}}]))
    config["horario_atencion"] = {"1": ["09:00", "14:00"]}  # solo martes
    config["bloqueos"] = [{"id": "b1", "inicio": "2026-12-08T13:00:00-03:00", "fin": "2026-12-08T14:00:00-03:00",
                           "motivo": "trámite"}]
    hu = A.h_huecos("2026-12-07", "2026-12-08")
    lunes, martes = hu["dias"]
    assert lunes["huecos"] == [] and "no atendés" in lunes["nota"]
    assert martes["huecos"] == ["09:00–10:00", "10:45–13:00"]  # el cancelado no ocupa
    assert hu["bloqueos"][0]["bloqueo_id"] == "b1"


def test_bloqueo_y_horario_se_guardan(entorno, monkeypatch):
    config, _ = entorno
    monkeypatch.setattr(A, "_ahora", lambda: datetime(2026, 12, 7, 8, 0, tzinfo=A.ZONA))
    monkeypatch.setattr(A, "_sb", lambda: _Consulta([]))
    assert "vacaciones" in A.p_bloquear("2/1", motivo="vacaciones", fecha_hasta="9/1")["resumen"]
    A.e_bloquear("2/1", motivo="vacaciones", fecha_hasta="9/1")
    b = config["bloqueos"][0]
    assert b["inicio"].startswith("2027-01-02T00:00") and b["fin"].startswith("2027-01-09T23:59")
    assert "agenda bloqueada (vacaciones)" in A._superpuestos("2027-01-05T10:00:00-03:00", 45)
    A.e_horario(["sabado"])
    A.e_horario("lunes a viernes", "8", "13")
    h = config["horario_atencion"]
    assert h["5"] is None and h["0"] == ["08:00", "13:00"] and h["4"] == ["08:00", "13:00"]
    A.e_desbloquear(b["id"])
    assert config["bloqueos"] == []


def test_turno_fijo_agenda_cada_semana(entorno, monkeypatch):
    monkeypatch.setattr(A, "_ahora", lambda: datetime(2026, 12, 7, 8, 0, tzinfo=A.ZONA))
    monkeypatch.setattr(A, "_nombre_paciente", lambda pid: "Juan Pérez")
    monkeypatch.setattr(A, "_superpuestos", lambda fh, d, excluir="": ["17:30 Ana"] if fh.startswith("2026-12-15") else [])
    r = A.p_agendar_fijo("p1", "martes", "18", semanas=3)
    assert "martes a las 18:00, 3 semanas (08/12 al 22/12)" in r["resumen"] and "15/12: 17:30 Ana" in r["resumen"]
    creados = []
    import api_clinica
    monkeypatch.setattr(api_clinica, "crear_turno", lambda **kw: kw)
    monkeypatch.setattr(A, "_llamar", lambda kw: creados.append(kw["fecha_hora"]))
    A.e_agendar_fijo("p1", "martes", "18", semanas=3)
    assert creados == ["2026-12-08T18:00:00-03:00", "2026-12-15T18:00:00-03:00", "2026-12-22T18:00:00-03:00"]


def test_evolucion_va_al_turno_de_hoy_y_lo_marca_realizado(monkeypatch):
    monkeypatch.setattr(A, "_ahora", lambda: datetime(2026, 12, 7, 19, 0, tzinfo=A.ZONA))
    turno = {"id": "t9", "fecha_hora": "2026-12-07T18:00:00-03:00", "estado": "programado", "notas": "Trajo informe",
             "pacientes": {"nombre_completo": "Juan Pérez"}}
    monkeypatch.setattr(A, "_sb", lambda: _Consulta([turno]))
    r = A.p_evolucion("p1", "Trabajado: SOVTE.\nIndicaciones para casa: tubo en agua.")
    assert "Juan Pérez" in r["resumen"] and "marcarlo como realizado" in r["resumen"]
    cambios = {}
    monkeypatch.setattr(A, "_actualizar_turno", lambda tid, **kw: cambios.update(kw, id=tid))
    A.e_evolucion("p1", "Trabajado: SOVTE.")
    assert cambios["id"] == "t9" and cambios["estado"] == "completado"
    assert cambios["notas"].startswith("Trajo informe\n\n[07/12 19:00 · Evolución] Trabajado: SOVTE.")


def test_evolucion_sin_turno_reciente_pregunta(monkeypatch):
    monkeypatch.setattr(A, "_ahora", lambda: datetime(2026, 12, 7, 19, 0, tzinfo=A.ZONA))
    monkeypatch.setattr(A, "_sb", lambda: _Consulta([]))
    assert "últimos 3 días" in A.p_evolucion("p1", "algo")["error"]


def test_aviso_previo_una_vez_por_turno(cliente, entorno, monkeypatch):
    config, enviados = entorno
    config["chat_id"] = "555"
    monkeypatch.setattr(A, "_ahora", lambda: datetime(2026, 12, 7, 17, 30, tzinfo=A.ZONA))
    monkeypatch.setattr(A, "h_agenda", lambda d="", h="": {"turnos": [
        {"turno_id": "t1", "cuando": "lunes 7/12 18:00", "paciente": "Juan Pérez", "paciente_id": "p1",
         "tipo": "tratamiento", "centro": "Fonoar La Plata", "estado": "programado"},
        {"turno_id": "t2", "cuando": "lunes 7/12 19:30", "paciente": "Ana", "paciente_id": "p2",
         "tipo": "control", "centro": "", "estado": "programado"}]})
    monkeypatch.setattr(A, "texto_previa", lambda t, m: f"⏰ En {m} min: {t['paciente']}")
    r = cliente.post("/api/asistente/previa").json()
    assert r == {"ok": True, "avisos": 1} and enviados[-1][1] == "⏰ En 30 min: Juan Pérez"
    assert cliente.post("/api/asistente/previa").json()["avisos"] == 0  # no repite


def test_texto_previa_resume_al_paciente(monkeypatch):
    monkeypatch.setattr(A, "h_resumen_paciente", lambda pid: {
        "anamnesis": {"motivo": "disfonía", "diagnostico_orl": "nódulos"},
        "ultima_evaluacion": {"fecha": "2026-11-20", "vhi10_score": 18, "tme_o": 12, "indice_so": 1.1},
        "f0_conversacional": [{"mediana_hz": 210.0}, {"mediana_hz": 200.4}],
        "tratamiento": {"asistidas": 3, "faltas": 1, "canceladas": 0, "restantes": 4, "plan": 8}})
    monkeypatch.setattr(A, "_ultima_evolucion", lambda pid, antes: "30/11: Trabajado SOVTE")
    monkeypatch.setattr(A, "h_practica_paciente", lambda pid: {"tiene_rutina": True,
                                                               "adherencia_14_dias": {"dias_con_practica": 9}})
    txt = A.texto_previa({"paciente_id": "p1", "paciente": "Juan", "cuando": "lunes 18:00", "tipo": "tratamiento",
                          "centro": "Fonoar La Plata"}, 25)
    assert txt.startswith("⏰ En 25 min: Juan — 18:00, tratamiento (Fonoar La Plata)")
    for parte in ("nódulos", "VHI-10 18", "210 → 200 Hz", "3 asistidas, 1 faltas, 0 canceladas, quedan 4 de 8", "Trabajado SOVTE", "9 de 14 días"):
        assert parte in txt


def test_comando_huecos_y_herramientas_registradas(monkeypatch):
    monkeypatch.setattr(A, "h_huecos", lambda d, h: {"dias": [{"dia": "lunes 7", "huecos": ["09:00–10:00"]},
                                                              {"dia": "martes 8", "huecos": [], "nota": None}]})
    txt = A.comando("/huecos")
    assert "lunes 7: 09:00–10:00" in txt and "martes 8: completo" in txt
    for n in ("huecos_libres", "horario_atencion"):
        assert n in A.HERRAMIENTAS
    for n in ("bloquear_horario", "quitar_bloqueo", "fijar_horario", "agendar_fijo", "registrar_evolucion"):
        assert n in A.ACCIONES and n in A._sistema()


def test_alerta_si_el_script_de_google_no_corre(monkeypatch):
    from datetime import datetime
    from fechas import ZONA
    conf = {}
    monkeypatch.setattr(A, "config_leer", lambda k, d=None: conf.get(k, d))
    miercoles = datetime(2026, 12, 9, 7, 30, tzinfo=ZONA)
    texto = A.alerta_sincronizacion(miercoles)
    assert "planilla de canto todavía" in texto and "agenda de Fonoar de hoy" in texto
    conf.update(sync_canto="2026-12-09T07:00-03:00", ultima_agenda_fonoar="2026-12-09")
    assert A.alerta_sincronizacion(miercoles) == ""
    conf["sync_canto"] = "2026-12-08T07:00-03:00"
    assert "no leyó la planilla de canto desde" in A.alerta_sincronizacion(miercoles)


def test_aviso_de_cambios_en_canto(monkeypatch):
    enviados = []
    monkeypatch.setattr(A, "avisar", enviados.append)
    A.aviso_clases_canto({"simulacion": False, "cambios": []})
    assert enviados == []
    A.aviso_clases_canto({"simulacion": False, "cambios": ["Lara: nueva clase el 16/12 a las 18:00"]})
    assert "Lara: nueva clase" in enviados[0]
