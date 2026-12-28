"""Panel que se actualiza solo: lo que llega de la web o del teléfono se ve en el resumen."""
from datetime import date, timedelta

ESPIGA = "600000101"


def lunes():
    d = date.today() + timedelta(14)
    return d + timedelta((7 - d.weekday()) % 7)


def test_lo_que_llega_se_ve_en_el_resumen(entrar, agente):
    panel, voz, chat = entrar("lucia"), agente("voz"), agente("chatbot")
    assert "Nada en las últimas 24 horas" in panel.get("/").text
    r = voz("crear_cita", telefono=ESPIGA, inicio=f"{lunes()}T11:00:00", motivo="El TPV no arranca", confirmada=True)
    assert r.status_code == 200, r.text
    r = chat("crear_lead", nombre="Rosa <b>Gil</b>", correo="rosa@x.example", mensaje="Quiero 3 PC")
    assert r.status_code == 202, r.text
    html = panel.get("/").text
    assert "El TPV no arranca" in html and f"{lunes():%d/%m} a las 11:00" in html
    assert "Rosa &lt;b&gt;Gil" in html and "Por autorizar</a>" in html and "rosa@x.example" not in html
    panel.enviar("/autorizaciones/1", decision="rechazar")
    html = panel.get("/").text
    assert "Rechazada" in html and "Por autorizar</a>" not in html


def test_lo_denegado_no_sale_como_llegada(entrar, agente):
    agente("voz")("crear_cita", telefono="699999999", inicio=f"{lunes()}T11:00:00", motivo="Cliente que no existe",
                  confirmada=True)
    assert "Cliente que no existe" not in entrar("lucia").get("/").text


def test_solo_la_responsable_ve_las_llegadas(entrar, agente):
    agente("voz")("crear_cita", telefono=ESPIGA, inicio=f"{lunes()}T11:00:00", motivo="El TPV no arranca",
                  confirmada=True)
    assert "Acaba de llegar" not in entrar("marcos").get("/").text


def test_solo_se_admiten_scripts_propios(app):
    csp = app.test_client().get("/entrar").headers["Content-Security-Policy"]
    assert "script-src 'self'" in csp and "unsafe" not in csp
