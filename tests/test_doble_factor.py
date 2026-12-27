"""Segundo factor: sin el código no se entra, y cada código sirve una vez."""
import re
import time
from types import SimpleNamespace

import pytest

from crm import crear_app, factor
from tests.conftest import CLAVE, ficha_csrf

CORREO = "lucia@brokenpc.example"


class Entrada:
    """Un navegador que se queda en la puerta."""

    def __init__(self, app):
        self.c = app.test_client()

    def enviar(self, ruta, desde="/entrar", **datos):
        return self.c.post(ruta, data={"csrf_token": ficha_csrf(self.c.get(desde).text), **datos})

    def clave(self):
        return self.enviar("/entrar", correo=CORREO, clave=CLAVE)

    def dentro(self):
        return self.c.get("/api/sesion").status_code == 200


def secreto(dueno):
    return dueno.execute("SELECT secreto FROM segundo_factor").fetchone()[0]


def codigo(dueno, pasos=0):
    return factor.codigo(secreto(dueno), int(factor.time.time()) // 30 + pasos)


@pytest.fixture(autouse=True)
def reloj(monkeypatch):
    """El reloj parado: si no, una prueba fallaría cuando el código cambia a mitad."""
    ahora = time.time()
    monkeypatch.setattr(factor, "time", SimpleNamespace(time=lambda: ahora))


@pytest.fixture
def activado(app, dueno):
    """Lucía con el segundo factor puesto. Devuelve sus códigos de recuperación."""
    n = Entrada(app)
    n.clave()
    n.c.get("/seguridad")
    r = n.enviar("/seguridad", "/seguridad", codigo=codigo(dueno, -1))
    assert r.status_code == 200 and n.dentro()
    return re.findall(r"<code>([0-9a-f]{4}(?:-[0-9a-f]{4}){3})</code>", r.text)


def test_los_codigos_son_los_del_estandar():
    # RFC 6238, apéndice B, con seis cifras
    clave = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    assert [factor.codigo(clave, t // 30) for t in (59, 1111111109, 2000000000)] == ["287082", "081804", "279037"]


def test_con_la_contrasena_sola_no_se_entra(app, dueno, activado):
    n = Entrada(app)
    r = n.clave()
    assert r.location.endswith("/entrar/codigo") and not n.dentro()
    assert n.c.get("/clientes").location.endswith("/entrar")
    assert n.enviar("/entrar/codigo", "/entrar/codigo", codigo="000000").status_code == 401 and not n.dentro()
    n.enviar("/entrar/codigo", "/entrar/codigo", codigo=codigo(dueno))
    assert n.dentro()


def test_un_codigo_no_sirve_dos_veces(app, dueno, activado):
    valido = codigo(dueno)
    for veces in (True, False):
        n = Entrada(app)
        n.clave()
        n.enviar("/entrar/codigo", "/entrar/codigo", codigo=valido)
        assert n.dentro() is veces


def test_un_codigo_de_recuperacion_sirve_una_vez(app, activado):
    assert len(set(activado)) == 8
    for veces in (True, False):
        n = Entrada(app)
        n.clave()
        n.enviar("/entrar/codigo", "/entrar/codigo", codigo=activado[0].upper())
        assert n.dentro() is veces


def test_los_fallos_bloquean_tambien_el_codigo_bueno(app, dueno, activado):
    n = Entrada(app)
    n.clave()
    for _ in range(5):
        n.enviar("/entrar/codigo", "/entrar/codigo", codigo="000000")
    assert n.enviar("/entrar/codigo", "/entrar/codigo", codigo=codigo(dueno)).status_code == 429 and not n.dentro()


def test_el_paso_intermedio_caduca(app, activado, monkeypatch):
    n = Entrada(app)
    n.clave()
    ahora = factor.time.time()
    monkeypatch.setattr(factor, "time", SimpleNamespace(time=lambda: ahora + 301))
    assert n.c.get("/entrar/codigo").location.endswith("/entrar")


def test_cuando_es_obligatorio_hay_que_activarlo_para_entrar(dueno):
    app = crear_app(SECRET_KEY="x" * 40, TESTING=True, DOBLE_FACTOR=True)
    n = Entrada(app)
    assert n.clave().location.endswith("/seguridad") and not n.dentro()
    assert n.c.get("/").location.endswith("/entrar")
    assert "<svg" in n.c.get("/seguridad").text
    assert n.enviar("/seguridad", "/seguridad", codigo=codigo(dueno)).status_code == 200 and n.dentro()
    assert n.enviar("/seguridad/quitar", "/seguridad", codigo=codigo(dueno, 1)).status_code == 403


def test_una_vez_activado_no_se_ensena_ni_se_cambia_el_secreto(app, dueno, activado):
    antes = secreto(dueno)
    n = Entrada(app)
    n.clave()
    assert n.c.get("/seguridad").location.endswith("/entrar/codigo")       # sin el código no se puede reiniciar
    n.enviar("/entrar/codigo", "/entrar/codigo", codigo=codigo(dueno))
    pagina = n.c.get("/seguridad").text
    assert antes not in pagina and "<svg" not in pagina and secreto(dueno) == antes


def test_quitarlo_pide_un_codigo(app, dueno, activado):
    n = Entrada(app)
    n.clave()
    n.enviar("/entrar/codigo", "/entrar/codigo", codigo=codigo(dueno))
    n.enviar("/seguridad/quitar", "/seguridad", codigo="000000")
    assert dueno.execute("SELECT count(*) FROM segundo_factor").fetchone()[0] == 1
    n.enviar("/seguridad/quitar", "/seguridad", codigo=codigo(dueno, 1))
    assert dueno.execute("SELECT count(*) FROM segundo_factor").fetchone()[0] == 0


def test_nadie_ve_el_secreto_de_otro(dueno, activado):
    from crm.bd import transaccion
    marcos = dueno.execute("SELECT id FROM usuarios WHERE correo LIKE 'marcos%'").fetchone()[0]
    with transaccion(marcos) as con:
        assert con.execute("SELECT count(*) AS n FROM segundo_factor").fetchone()["n"] == 0
        assert con.execute("SELECT count(*) AS n FROM codigos_recuperacion").fetchone()["n"] == 0
