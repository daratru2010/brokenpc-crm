"""Regresión: un carácter nulo o una fecha imposible provocaban un error 500."""
import pytest


def test_caracter_nulo_en_la_web(entrar):
    n = entrar("marcos")
    assert n.get("/clientes?q=a%00b").status_code == 400
    assert n.enviar("/clientes/nuevo", nombre="Bar\x00", estado="activo").status_code == 400
    assert n.enviar("/clientes/1/notas", texto="hola\x00").status_code == 400


@pytest.mark.parametrize("accion, argumentos", [
    ("crear\x00cita", {}),
    ("crear_incidencia", {"telefono": "600000101", "titulo": "Sin\x00red"}),
    ("crear_incidencia", {"telefono": "600000101", "titulo": "Sin red\ud800"}),
])
def test_caracter_no_valido_en_la_pasarela(agente, accion, argumentos):
    assert agente("voz")(accion, **argumentos).status_code == 400


def test_fecha_fuera_de_rango(agente):
    r = agente("voz")("crear_cita", telefono="600000101", inicio="0001-01-01T00:00+05:00", motivo="Revisión",
                      confirmada=True)
    assert r.status_code == 422
