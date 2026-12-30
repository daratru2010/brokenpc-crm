"""Las pruebas usan una base de datos desechable y el mismo rol limitado que la aplicación."""
import os
import re
import secrets

import psycopg
import pytest

os.environ.setdefault("CLAVE_DEMO", "clave-de-prueba")

CLAVE = os.environ["CLAVE_DEMO"]
TABLAS = ("usuarios, clientes, notas, incidencias, citas, agentes, solicitudes, respuestas, registro, consumo, "
          "pedidos, encargos, vigilancia")


@pytest.fixture(scope="session")
def esquema():
    from crm import preparar
    with psycopg.connect(os.environ["BD_DUENO"]) as con:
        preparar.migrar(con)


@pytest.fixture
def dueno(esquema):
    """Conexión de propietario, para preparar y comprobar. La aplicación nunca la usa."""
    from crm import preparar
    with psycopg.connect(os.environ["BD_DUENO"], autocommit=True) as con:
        con.execute(f"TRUNCATE {TABLAS} RESTART IDENTITY CASCADE")
        con.execute("UPDATE ajustes SET parada_emergencia = false")
        preparar.sembrar(con, CLAVE)
        yield con


@pytest.fixture
def app(dueno):
    from crm import crear_app
    return crear_app(SECRET_KEY=secrets.token_hex(32), TESTING=True)


def ficha_csrf(html):
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


class Navegador:
    """Cliente que envía el token CSRF como lo haría el formulario."""

    def __init__(self, app, quien):
        self.c = app.test_client()
        self.token = ficha_csrf(self.c.get("/entrar").text)
        r = self.enviar("/entrar", correo=f"{quien}@brokenpc.example", clave=CLAVE)
        assert r.status_code == 302, r.text
        self.token = ficha_csrf(self.c.get("/").text)

    def get(self, ruta):
        return self.c.get(ruta)

    def enviar(self, ruta, **datos):
        return self.c.post(ruta, data={"csrf_token": self.token, **datos})


@pytest.fixture
def entrar(app):
    return lambda quien: Navegador(app, quien)


@pytest.fixture
def agente(app, dueno):
    """Da un token a un agente de la semilla y devuelve una función para llamar a la pasarela."""
    from crm.pasarela import huella_token

    def crear(nombre):
        token = "pi5_" + secrets.token_urlsafe(32)
        dueno.execute("UPDATE agentes SET token_hash = %s WHERE nombre = %s", (huella_token(token), nombre))

        def llamar(accion, clave=None, **argumentos):
            return app.test_client().post("/api/acciones", headers={"Authorization": f"Bearer {token}"}, json={
                "accion": accion, "argumentos": argumentos, "clave": clave or secrets.token_hex(8)})
        llamar.token = token
        return llamar
    return crear
