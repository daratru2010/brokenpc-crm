"""Cola de revisión de solicitudes y mensajes de ventas."""
import re

LEAD = {"nombre": "Bar Andaluz", "correo": "bar@andaluz.example", "telefono": "600000201",
        "mensaje": "Cuatro equipos. Mi correo es bar@andaluz.example"}
MENSAJE = {"cliente_id": 4, "tipo": "propuesta", "asunto": "Copias de seguridad para la librería",
           "cuerpo": "Hola:\n\nTe proponemos una revisión de tus copias.", "puntos": 55, "motivos": "pide presupuesto"}


def test_lo_dudoso_va_a_revision_y_no_crea_clientes(agente, dueno, entrar):
    r = agente("n8n")("dejar_en_revision", resultado="incompleta", motivo="falta el correo", texto="Llamadme.\nSoy Ana")
    assert (r.status_code, r.json["estado"]) == (200, "incompleta")
    assert dueno.execute("SELECT count(*) FROM clientes").fetchone()[0] == 5
    noa = entrar("noa")
    pagina = noa.get("/revision").text
    assert "Incompleta: falta el correo" in pagina and "Soy Ana" in pagina
    assert noa.enviar("/revision/1").status_code == 302
    assert dueno.execute("SELECT atendida_por FROM entradas").fetchone()[0] == 4
    assert noa.enviar("/revision/1").status_code == 404


def test_un_tecnico_no_ve_la_revision(agente, dueno, entrar):
    agente("n8n")("dejar_en_revision", resultado="rechazada", motivo="publicidad", texto="Compra ya")
    marcos = entrar("marcos")
    assert marcos.get("/revision").status_code == 403
    assert marcos.enviar("/revision/1").status_code == 404
    assert dueno.execute("SELECT atendida FROM entradas").fetchone()[0] is None


def test_el_texto_recibido_no_se_interpreta_como_html(agente, entrar):
    agente("n8n")("dejar_en_revision", resultado="rechazada", motivo="publicidad", texto="<script>x</script>")
    assert "<script>" not in entrar("lucia").get("/revision").text


def test_potenciales_sin_datos_de_contacto(agente, entrar):
    assert agente("n8n")("crear_lead", **LEAD).status_code == 202
    entrar("lucia").enviar("/autorizaciones/1", decision="aprobar")
    r = agente("ventas")("consultar_potenciales")
    nombres = [c["nombre"] for c in r.json["clientes"]]
    assert nombres == ["Librería Norte", "Bar Andaluz"]
    assert r.json["clientes"][1]["contactos"] == 2 and "Cuatro equipos" in r.json["clientes"][1]["notas"]
    assert not re.search(r"andaluz\.example|600000", r.text)


def test_ningun_mensaje_sin_aprobacion(agente, dueno, entrar):
    llamar, lucia = agente("ventas"), entrar("lucia")
    assert llamar("proponer_mensaje", **MENSAJE).status_code == 202
    assert dueno.execute("SELECT count(*) FROM mensajes").fetchone()[0] == 0
    lucia.enviar("/autorizaciones/1", decision="rechazar", motivo="tono")
    assert dueno.execute("SELECT count(*) FROM mensajes").fetchone()[0] == 0
    llamar("proponer_mensaje", **{**MENSAJE, "puntos": 56})
    lucia.enviar("/autorizaciones/2", decision="aprobar")
    assert dueno.execute("SELECT cliente_id, tipo FROM mensajes").fetchall() == [(4, "propuesta")]
    assert "Copias de seguridad para la librería" in lucia.get("/clientes/4").text
    c = llamar("consultar_potenciales").json["clientes"][0]
    assert (c["ultimo_mensaje"], c["dias_mensaje"]) == ("propuesta", 0)


def test_solo_se_escribe_a_clientes_potenciales(agente, dueno, entrar):
    agente("ventas")("proponer_mensaje", **{**MENSAJE, "cliente_id": 1})
    entrar("lucia").enviar("/autorizaciones/1", decision="aprobar")
    assert dueno.execute("SELECT count(*) FROM mensajes").fetchone()[0] == 0
    assert dueno.execute("SELECT estado FROM solicitudes").fetchone()[0] == "pendiente"


def test_un_tecnico_no_ve_mensajes_de_clientes_ajenos(agente, entrar):
    agente("ventas")("proponer_mensaje", **MENSAJE)
    entrar("lucia").enviar("/autorizaciones/1", decision="aprobar")
    assert "Mensajes aprobados" in entrar("sara").get("/clientes/4").text
    assert entrar("marcos").get("/clientes/4").status_code == 404
