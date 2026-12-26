import pytest


def test_sin_sesion_no_se_ve_nada(app):
    for ruta in ("/", "/clientes", "/clientes/1", "/incidencias", "/citas", "/agentes", "/registro"):
        r = app.test_client().get(ruta)
        assert r.status_code == 302 and r.location.endswith("/entrar"), ruta


def test_clave_incorrecta_y_bloqueo(app):
    from tests.conftest import ficha_csrf
    c = app.test_client()
    token = ficha_csrf(c.get("/entrar").text)
    datos = {"csrf_token": token, "correo": "lucia@brokenpc.example", "clave": "mala"}
    codigos = [c.post("/entrar", data=datos).status_code for _ in range(6)]
    assert codigos == [401] * 5 + [429]


def test_alta_edicion_busqueda_y_baja(entrar):
    n = entrar("marcos")
    r = n.enviar("/clientes/nuevo", nombre="Bar Central", correo="bar@central.example", telefono="600000200",
                 estado="potencial")
    ficha = r.location
    assert r.status_code == 302 and "Bar Central" in n.get(ficha).text
    n.enviar(f"{ficha}/editar", nombre="Bar Central", correo="", telefono="600000200", estado="activo")
    assert "Bar Central" in n.get("/clientes?q=central&estado=activo").text
    assert "Bar Central" not in n.get("/clientes?q=central&estado=potencial").text
    n.enviar(f"{ficha}/notas", texto="Llamar el lunes")
    assert "Llamar el lunes" in n.get(ficha).text
    n.enviar(f"{ficha}/borrar")
    assert n.get(ficha).status_code == 404


@pytest.mark.parametrize("campo, valor", [("nombre", "A"), ("correo", "sin-arroba"), ("telefono", "abc"),
                                          ("estado", "inventado")])
def test_validacion(entrar, dueno, campo, valor):
    datos = {"nombre": "Bar Central", "correo": "", "telefono": "", "estado": "activo", campo: valor}
    assert entrar("marcos").enviar("/clientes/nuevo", **datos).status_code == 422
    assert dueno.execute("SELECT count(*) FROM clientes WHERE nombre IN ('Bar Central', 'A')").fetchone()[0] == 0


def test_sin_token_csrf_devuelve_400(entrar, dueno):
    n = entrar("marcos")
    for ruta in ("/clientes/nuevo", "/clientes/1/editar", "/clientes/1/borrar", "/clientes/1/notas", "/citas",
                 "/salir"):
        assert n.c.post(ruta, data={"nombre": "Intruso"}).status_code == 400, ruta
    assert dueno.execute("SELECT count(*) FROM clientes").fetchone()[0] == 5


def test_el_texto_se_escapa(entrar):
    n = entrar("marcos")
    n.enviar("/clientes/1/notas", texto="<script>alert(1)</script>")
    html = n.get("/clientes/1").text
    assert "<script>" not in html and "&lt;script&gt;" in html


def test_la_busqueda_no_interpreta_comodines_ni_sql(entrar):
    n = entrar("lucia")
    for q in ("%25", "_", "' OR 1=1 --"):
        assert "Ningún cliente coincide" in n.get(f"/clientes?q={q}").text


def test_reserva_y_hueco_ocupado(entrar, dueno):
    n = entrar("lucia")
    dia = dueno.execute("SELECT (inicio AT TIME ZONE 'Europe/Madrid')::date FROM citas").fetchone()[0]
    assert 'value="10:00"' not in n.get(f"/citas?dia={dia}").text
    for _ in range(2):
        n.enviar("/citas", dia=dia, hora="11:00", cliente="1", motivo="Cambio de disco")
    assert dueno.execute("SELECT count(*) FROM citas").fetchone()[0] == 2


def test_cabeceras_y_salud(app):
    c = app.test_client()
    assert c.get("/salud").json == {"estado": "correcto"}
    r = c.get("/entrar")
    assert "default-src 'none'" in r.headers["Content-Security-Policy"]
    assert "HttpOnly" in r.headers["Set-Cookie"] and "SameSite=Lax" in r.headers["Set-Cookie"]
