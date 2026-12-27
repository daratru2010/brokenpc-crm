"""Hallazgos de la auditoría de seguridad. Cada prueba falla con el código anterior y pasa con la corrección."""
import pytest

from tests.conftest import ficha_csrf


@pytest.mark.parametrize("dato", ["612 34 56 78", "612.345.678", "0034 612 345 678", "(+34) 612-34-56-78",
                                  "12345678Z", "X1234567L", "4111 1111 1111 1111"])
def test_a1_datos_personales_en_la_respuesta_a_un_agente(agente, dueno, dato):
    """El filtro de salida solo reconocía algunos formatos de teléfono, y ningún DNI ni tarjeta."""
    dueno.execute("UPDATE incidencias SET descripcion = %s WHERE id = 1", (f"Avisar a {dato} mañana",))
    r = agente("ensayador")("consultar_incidencia", caso="INC-0001")
    assert dato not in r.json["descripcion"]
    assert r.json["descripcion"].startswith("Avisar a ") and r.json["descripcion"].endswith(" mañana")


def test_a1_no_oculta_lo_que_no_es_personal(agente, dueno):
    texto = "INC-0001: error 502 en 192.168.1.10, 20/12/2026 10:30, 1250,50 euros, serie SN-00012345"
    dueno.execute("UPDATE incidencias SET descripcion = %s WHERE id = 1", (texto,))
    assert agente("ensayador")("consultar_incidencia", caso="INC-0001").json["descripcion"] == texto


def test_a2_credenciales_falsas_sin_llenar_el_registro(app, agente, dueno):
    """Sin credencial se podía escribir en el registro sin límite."""
    codigos = [app.test_client().post("/api/acciones", headers={"Authorization": f"Bearer falsa{n}"},
                                      json={}).status_code for n in range(40)]
    assert codigos[0] == 401 and codigos[-1] == 429
    assert dueno.execute("SELECT count(*) FROM registro WHERE actor = 'desconocido'").fetchone()[0] <= 20
    # Un agente legítimo sigue funcionando
    assert agente("ensayador")("consultar_incidencia", caso="INC-0001").status_code == 200


def test_a3_cookie_copiada_no_sirve_despues_de_salir(app, entrar):
    """Salir borraba la cookie del navegador, pero una copia seguía valiendo ocho horas."""
    n = entrar("lucia")
    copia = n.c.get_cookie("crm_sesion").value
    assert n.enviar("/salir").status_code == 302
    ladron = app.test_client()
    ladron.set_cookie("crm_sesion", copia)
    assert ladron.get("/").status_code == 302
    # Y se puede volver a entrar
    assert ficha_csrf(entrar("lucia").get("/clientes/nuevo").text)
