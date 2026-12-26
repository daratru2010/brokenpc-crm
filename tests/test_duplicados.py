"""Función hecha por TDD: avisar antes de dar de alta a un cliente que ya existe."""
import pytest


@pytest.mark.parametrize("campo, valor", [("telefono", "+34 600 000 101"), ("correo", "PEDIDOS@laespiga.example")])
def test_avisa_de_un_cliente_repetido(entrar, dueno, campo, valor):
    datos = {"nombre": "Panaderia Espiga", "correo": "", "telefono": "", "estado": "activo", campo: valor}
    n = entrar("marcos")
    r = n.enviar("/clientes/nuevo", **datos)
    assert r.status_code == 409 and "Panadería La Espiga" in r.text
    assert dueno.execute("SELECT count(*) FROM clientes").fetchone()[0] == 5
    assert n.enviar("/clientes/nuevo", **datos, repetido="1").status_code == 302


def test_no_revela_clientes_de_otra_persona(entrar):
    datos = {"nombre": "Bar Central", "correo": "", "telefono": "600000101", "estado": "activo"}
    assert entrar("sara").enviar("/clientes/nuevo", **datos).status_code == 302


def test_sin_telefono_ni_correo_no_hay_repetidos(entrar):
    n = entrar("marcos")
    for nombre in ("Bar Uno", "Bar Dos"):
        assert n.enviar("/clientes/nuevo", nombre=nombre, correo="", telefono="", estado="activo").status_code == 302
