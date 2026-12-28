"""Arnés de los agentes: controles de entrada, acción y salida."""
from datetime import date, timedelta

import pytest

ESPIGA = "600 000 101"


@pytest.fixture
def lunes():
    hoy = date.today()
    return hoy + timedelta(days=7 + (0 - hoy.weekday()) % 7)


def registro(dueno):
    return dueno.execute("SELECT accion, decision, motivo FROM registro WHERE actor LIKE 'agente:%' "
                         "ORDER BY id").fetchall()


def test_sin_credencial(app):
    for cabecera in ({}, {"Authorization": "Bearer inventada"}):
        assert app.test_client().post("/api/acciones", headers=cabecera, json={}).status_code == 401


@pytest.mark.parametrize("cambio", [{"inicio": "mañana"}, {"telefono": "1; DROP TABLE citas"}, {"confirmada": False},
                                    {"motivo": "x"}, {"extra": 1}])
def test_argumento_no_valido(agente, dueno, lunes, cambio):
    datos = {"telefono": ESPIGA, "inicio": f"{lunes}T11:00", "motivo": "Revisión", "confirmada": True, **cambio}
    assert agente("voz")("crear_cita", **datos).status_code == 422
    assert registro(dueno)[0][1] == "denegada"
    assert dueno.execute("SELECT count(*) FROM citas").fetchone()[0] == 1


@pytest.mark.parametrize("accion", ["crear_lead", "borrar_clientes", "proponer_reparacion"])
def test_herramienta_no_permitida(agente, dueno, accion):
    assert agente("voz")(accion).status_code == 403
    assert registro(dueno) == [(accion, "denegada", "acción no permitida para este agente")]


def test_salida_con_dato_sensible(agente, dueno):
    dueno.execute("UPDATE incidencias SET descripcion = 'Avisar a ana@ejemplo.es o al 612 345 678. "
                  "IBAN ES91 2100 0418 4502 0005 1332, clave sk-abcdefghijklmnop' WHERE id = 1")
    r = agente("ensayador")("consultar_incidencia", caso="INC-0001")
    assert r.status_code == 200
    assert r.json["descripcion"] == "Avisar a [correo] o al [teléfono]. IBAN [cuenta], clave [credencial]"


def test_cita_correcta_y_hueco_repetido(agente, lunes):
    voz = agente("voz")
    datos = {"telefono": ESPIGA, "inicio": f"{lunes}T11:00", "motivo": "Revisión", "confirmada": True}
    libres = voz("consultar_disponibilidad", dia=str(lunes)).json["huecos"]
    assert (libres[0], libres[-1]) == ("08:30", "19:00") and "14:00" in libres and not {"14:30", "16:30"} & set(libres)
    assert "11:00" in libres
    assert voz("crear_cita", **datos).json["cita"] == f"{lunes:%d/%m/%Y} 11:00"
    assert "11:00" not in voz("consultar_disponibilidad", dia=str(lunes)).json["huecos"]
    assert voz("crear_cita", **datos).status_code == 409


def test_repetir_la_misma_peticion_no_la_duplica(agente, dueno):
    voz = agente("voz")
    datos = {"clave": "llamada-0001", "telefono": ESPIGA, "titulo": "No hay red"}
    primera, segunda = voz("crear_incidencia", **datos), voz("crear_incidencia", **datos)
    assert segunda.json == {**primera.json, "repetida": True}
    assert dueno.execute("SELECT count(*) FROM incidencias").fetchone()[0] == 3
    assert voz("crear_incidencia", clave="llamada-0001", telefono=ESPIGA, titulo="Otra cosa").status_code == 409


def test_alta_con_aprobacion_una_sola_vez(agente, entrar, dueno):
    r = agente("n8n")("crear_lead", nombre="Óptica Sol", correo="hola@opticasol.example", mensaje="Quiere copias")
    assert r.status_code == 202
    contar = "SELECT count(*) FROM clientes WHERE nombre = 'Óptica Sol'"
    assert dueno.execute(contar).fetchone()[0] == 0
    ruta = f"/autorizaciones/{r.json['solicitud']}"
    assert entrar("marcos").enviar(ruta, decision="aprobar").status_code == 403
    lucia = entrar("lucia")
    assert "Óptica Sol" in lucia.get("/autorizaciones").text
    for _ in range(2):
        lucia.enviar(ruta, decision="aprobar")
    assert dueno.execute(contar).fetchone()[0] == 1


def test_rechazo_humano(agente, entrar, dueno):
    r = agente("ensayador")("proponer_reparacion", caso="INC-0001", averia="Proxy caído", plan="Reiniciar nginx",
                            ensayo_superado=True)
    entrar("lucia").enviar(f"/autorizaciones/{r.json['solicitud']}", decision="rechazar", motivo="Falta copia")
    assert dueno.execute("SELECT estado FROM incidencias WHERE id = 1").fetchone()[0] == "abierta"
    assert dueno.execute("SELECT estado, motivo FROM solicitudes").fetchone() == ("rechazada", "Falta copia")


def test_parada_de_emergencia_y_revocacion(agente, entrar, dueno, lunes):
    voz, lucia = agente("voz"), entrar("lucia")
    lucia.enviar("/parada", activar="1")
    assert "Parada de emergencia activa" in lucia.get("/").text
    r = voz("consultar_disponibilidad", clave="peticion-1", dia=str(lunes))
    assert (r.status_code, r.json["error"]) == (503, "parada de emergencia activada")
    lucia.enviar("/parada", activar="0")
    assert voz("consultar_disponibilidad", clave="peticion-1", dia=str(lunes)).status_code == 200
    ident = dueno.execute("SELECT id FROM agentes WHERE nombre = 'voz'").fetchone()[0]
    lucia.enviar(f"/agentes/{ident}/activo", activo="0")
    assert voz("consultar_disponibilidad", dia=str(lunes)).json["error"] == "agente revocado"


def test_no_se_aprueba_con_la_parada_activa(agente, entrar, dueno):
    r = agente("n8n")("crear_lead", nombre="Óptica Sol", correo="hola@opticasol.example")
    lucia = entrar("lucia")
    lucia.enviar("/parada", activar="1")
    lucia.enviar(f"/autorizaciones/{r.json['solicitud']}", decision="aprobar")
    assert dueno.execute("SELECT estado FROM solicitudes").fetchone()[0] == "pendiente"


def test_limite_por_minuto(agente, lunes):
    voz = agente("voz")
    codigos = [voz("consultar_disponibilidad", dia=str(lunes)).status_code for _ in range(31)]
    assert codigos == [200] * 30 + [429]


def test_consumo_y_exportacion(agente, entrar):
    agente("chatbot")("registrar_consumo", modelo="=2+2", tokens_entrada=120, tokens_salida=40, latencia_ms=900,
                      medido=True)
    lucia = entrar("lucia")
    assert "medido" in lucia.get("/consumo").text
    assert ";'=2+2;" in lucia.get("/consumo?csv=1").text


def test_el_agente_consulta_su_solicitud(app, agente):
    n8n, otro = agente("n8n"), agente("ensayador")
    ident = n8n("crear_lead", nombre="Óptica Sol", correo="hola@opticasol.example").json["solicitud"]

    def ver(token):
        return app.test_client().get(f"/api/solicitudes/{ident}", headers={"Authorization": f"Bearer {token}"})
    assert ver(n8n.token).json["estado"] == "pendiente"
    assert ver(otro.token).status_code == 404
