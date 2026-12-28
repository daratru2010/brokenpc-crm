"""Segundo factor: sin el código no se entra, y cada código sirve una vez."""
import re
import time
from concurrent.futures import ThreadPoolExecutor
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


    def codigo(self, valor):
        return self.enviar("/entrar/codigo", "/entrar/codigo", codigo=valor)


def secreto(app, dueno):
    with app.app_context():
        return factor.secreto_de(dueno.execute("SELECT semilla FROM segundo_factor").fetchone()[0])


@pytest.fixture
def codigo(app, dueno):
    def dar(pasos=0, clave=None):
        return factor.codigo(clave or secreto(app, dueno), int(factor.time.time()) // 30 + pasos)
    return dar


@pytest.fixture
def obligatorio(app):
    app.config["DOBLE_FACTOR"] = True
    return app


@pytest.fixture(autouse=True)
def reloj(monkeypatch):
    """El reloj parado: si no, una prueba fallaría cuando el código cambia a mitad."""
    ahora = time.time()
    monkeypatch.setattr(factor, "time", SimpleNamespace(time=lambda: ahora))


@pytest.fixture
def activado(app, dueno, codigo):
    """Lucía con el segundo factor puesto. Devuelve sus códigos de recuperación."""
    n = Entrada(app)
    n.clave()
    n.enviar("/seguridad/clave", "/seguridad", clave=CLAVE)
    n.c.get("/seguridad")
    r = n.enviar("/seguridad", "/seguridad", codigo=codigo(-1))
    assert r.status_code == 200 and n.dentro()
    return re.findall(r"<code>([0-9a-f]{4}(?:-[0-9a-f]{4}){3})</code>", r.text)


def test_los_codigos_son_los_del_estandar():
    # RFC 6238, apéndice B, con seis cifras
    clave = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    assert [factor.codigo(clave, t // 30) for t in (59, 1111111109, 2000000000)] == ["287082", "081804", "279037"]


def test_con_la_contrasena_sola_no_se_entra(app, dueno, activado, codigo):
    n = Entrada(app)
    r = n.clave()
    assert r.location.endswith("/entrar/codigo") and not n.dentro()
    assert n.c.get("/clientes").location.endswith("/entrar")
    assert n.codigo("000000").status_code == 401 and not n.dentro()
    n.codigo(codigo())
    assert n.dentro()


def test_un_codigo_no_sirve_dos_veces(app, dueno, activado, codigo):
    valido = codigo()
    for veces in (True, False):
        n = Entrada(app)
        n.clave()
        n.codigo(valido)
        assert n.dentro() is veces


def test_un_codigo_de_recuperacion_sirve_una_vez(app, activado):
    assert len(set(activado)) == 8
    for veces in (True, False):
        n = Entrada(app)
        n.clave()
        n.codigo(activado[0].upper())
        assert n.dentro() is veces


def test_los_fallos_bloquean_tambien_el_codigo_bueno(app, dueno, activado, codigo):
    n = Entrada(app)
    n.clave()
    for _ in range(5):
        n.codigo("000000")
    assert n.codigo(codigo()).status_code == 429 and not n.dentro()


def test_el_paso_intermedio_caduca(app, activado, monkeypatch):
    n = Entrada(app)
    n.clave()
    ahora = factor.time.time()
    monkeypatch.setattr(factor, "time", SimpleNamespace(time=lambda: ahora + 301))
    assert n.c.get("/entrar/codigo").location.endswith("/entrar")


def test_cuando_es_obligatorio_hay_que_activarlo_para_entrar(obligatorio, codigo):
    n = Entrada(obligatorio)
    assert n.clave().location.endswith("/seguridad") and not n.dentro()
    assert n.c.get("/").location.endswith("/entrar")
    assert "<svg" in n.c.get("/seguridad").text
    assert n.enviar("/seguridad", "/seguridad", codigo=codigo()).status_code == 200 and n.dentro()
    assert n.enviar("/seguridad/quitar", "/seguridad", codigo=codigo(1)).status_code == 403


def test_una_vez_activado_no_se_ensena_ni_se_cambia_el_secreto(app, dueno, activado, codigo):
    antes = secreto(app, dueno)
    n = Entrada(app)
    n.clave()
    assert n.c.get("/seguridad").location.endswith("/entrar/codigo")       # sin el código no se puede reiniciar
    n.codigo(codigo())
    pagina = n.c.get("/seguridad").text
    assert antes not in pagina and "<svg" not in pagina and secreto(app, dueno) == antes


def test_quitarlo_pide_un_codigo(app, dueno, activado, codigo):
    n = Entrada(app)
    n.clave()
    n.codigo(codigo())
    n.enviar("/seguridad/quitar", "/seguridad", codigo="000000")
    assert dueno.execute("SELECT count(*) FROM segundo_factor").fetchone()[0] == 1
    n.enviar("/seguridad/quitar", "/seguridad", codigo=codigo(1))
    assert dueno.execute("SELECT count(*) FROM segundo_factor").fetchone()[0] == 0


def test_nadie_ve_el_secreto_de_otro(dueno, activado):
    from crm.bd import transaccion
    marcos = dueno.execute("SELECT id FROM usuarios WHERE correo LIKE 'marcos%'").fetchone()[0]
    with transaccion(marcos) as con:
        assert con.execute("SELECT count(*) AS n FROM segundo_factor").fetchone()["n"] == 0
        assert con.execute("SELECT count(*) AS n FROM codigos_recuperacion").fetchone()["n"] == 0


# --- Lo que encontró la revisión de Claude en la PR ---


def clave_en_pantalla(n):
    return re.search(r"esta clave: <code>([A-Z2-7 ]+)</code>", n.c.get("/seguridad").text).group(1).replace(" ", "")


def test_un_secreto_visto_en_un_alta_abandonada_no_sirve(obligatorio, codigo):
    intruso, lucia = Entrada(obligatorio), Entrada(obligatorio)
    intruso.clave()
    visto = clave_en_pantalla(intruso)
    lucia.clave()
    suyo = clave_en_pantalla(lucia)
    assert suyo != visto and clave_en_pantalla(lucia) == suyo            # recargar no lo cambia
    assert lucia.enviar("/seguridad", "/seguridad", codigo=codigo(0, suyo)).status_code == 200 and lucia.dentro()
    otra = Entrada(obligatorio)
    otra.clave()
    assert otra.codigo(codigo(1, visto)).status_code == 401 and not otra.dentro()


def test_si_otro_empieza_despues_no_se_activa_su_secreto(obligatorio, dueno, codigo):
    lucia, intruso = Entrada(obligatorio), Entrada(obligatorio)
    lucia.clave()
    clave_en_pantalla(lucia)
    pagina = ficha_csrf(lucia.c.get("/seguridad").text)
    intruso.clave()
    visto = clave_en_pantalla(intruso)
    r = lucia.c.post("/seguridad", data={"csrf_token": pagina, "codigo": codigo(0, visto)})
    assert r.location.endswith("/seguridad") and not lucia.dentro()
    assert dueno.execute("SELECT count(*) FROM registro WHERE accion = 'activar segundo factor'").fetchone()[0] == 0
    assert dueno.execute("SELECT activado FROM segundo_factor").fetchone()[0] is None


def a_la_vez(app, dueno, cuantos, ruta, **datos):
    """La misma petición desde muchos navegadores a la vez. Devuelve sus códigos HTTP."""
    listos = []
    for _ in range(cuantos):
        n = Entrada(app)
        if ruta != "/entrar":
            n.clave()
        listos.append((n, ficha_csrf(n.c.get(ruta).text)))
    with ThreadPoolExecutor(cuantos) as grupo:
        return list(grupo.map(lambda x: x[0].c.post(ruta, data={"csrf_token": x[1], **datos}).status_code, listos))


def test_a_la_vez_tampoco_se_prueban_mas_de_cinco_codigos(app, dueno, activado):
    assert sorted(a_la_vez(app, dueno, 15, "/entrar/codigo", codigo="000000")) == [401] * 5 + [429] * 10


def test_a_la_vez_tampoco_se_prueban_mas_de_cinco_contrasenas(app, dueno):
    assert sorted(a_la_vez(app, dueno, 12, "/entrar", correo=CORREO, clave="mala")) == [401] * 5 + [429] * 7


@pytest.mark.parametrize("de_recuperacion", [False, True])
def test_el_mismo_codigo_a_la_vez_entra_una_vez(app, dueno, activado, codigo, de_recuperacion):
    estados = a_la_vez(app, dueno, 4, "/entrar/codigo", codigo=activado[0] if de_recuperacion else codigo())
    assert sorted(estados) == [302, 401, 401, 401]


def test_el_limite_diario_no_se_quita_esperando_cinco_minutos(app, dueno, activado, codigo):
    dueno.execute("INSERT INTO registro (actor, accion, decision, momento) SELECT %s, 'segundo factor', 'denegada', "
                  "now() - interval '1 hour' FROM generate_series(1, 20)", (f"acceso:{CORREO}",))
    n = Entrada(app)
    n.clave()
    assert n.codigo(codigo()).status_code == 429 and not n.dentro()


def test_al_hacerlo_obligatorio_las_sesiones_sin_factor_dejan_de_valer(app, dueno):
    n = Entrada(app)
    n.clave()
    assert n.dentro()
    app.config["DOBLE_FACTOR"] = True
    assert not n.dentro() and n.c.get("/clientes").location.endswith("/entrar")


def test_la_variable_de_entorno_lo_hace_obligatorio(monkeypatch):
    for valor, esperado in (("1", True), ("", False)):
        monkeypatch.setenv("CRM_DOBLE_FACTOR", valor)
        assert crear_app(SECRET_KEY="x" * 40).config["DOBLE_FACTOR"] is esperado


def test_con_la_sesion_abierta_hay_que_repetir_la_contrasena(app, dueno):
    n = Entrada(app)
    n.clave()
    assert "<svg" not in n.c.get("/seguridad").text
    n.enviar("/seguridad", "/seguridad", codigo="000000")
    n.enviar("/seguridad/clave", "/seguridad", clave="mala")
    assert "<svg" not in n.c.get("/seguridad").text
    assert dueno.execute("SELECT count(*) FROM segundo_factor").fetchone()[0] == 0
    n.enviar("/seguridad/clave", "/seguridad", clave=CLAVE)
    assert "<svg" in n.c.get("/seguridad").text


@pytest.mark.parametrize("pasos,entra", [(-2, False), (-1, False), (0, True), (1, True), (2, False)])
def test_margen_del_reloj(app, dueno, activado, codigo, pasos, entra):
    """El de -1 está dentro del margen, pero ya se gastó al activarlo."""
    n = Entrada(app)
    n.clave()
    n.codigo(codigo(pasos))
    assert n.dentro() is entra


def test_quitarlo_borra_los_codigos_y_vuelve_a_bastar_la_contrasena(app, dueno, activado):
    n = Entrada(app)
    n.clave()
    n.codigo(activado[0])
    n.enviar("/seguridad/quitar", "/seguridad", codigo=activado[1])
    assert dueno.execute("SELECT count(*) FROM codigos_recuperacion").fetchone()[0] == 0
    otra = Entrada(app)
    otra.clave()
    assert otra.dentro()


def test_cambiar_los_codigos_de_recuperacion(app, activado, codigo):
    n = Entrada(app)
    n.clave()
    n.codigo(codigo())
    assert n.enviar("/seguridad/codigos", "/seguridad", codigo="000000").status_code == 302
    nuevos = re.findall(r"<li><code>([0-9a-f-]{19})</code>",
                        n.enviar("/seguridad/codigos", "/seguridad", codigo=codigo(1)).text)
    assert len(nuevos) == 8 and not set(nuevos) & set(activado)
    for valor, entra in ((activado[0], False), (nuevos[0], True)):
        otra = Entrada(app)
        otra.clave()
        otra.codigo(valor)
        assert otra.dentro() is entra


def test_un_codigo_de_recuperacion_no_sirve_para_otra_persona(app, dueno, activado):
    marcos = dueno.execute("SELECT id FROM usuarios WHERE correo LIKE 'marcos%'").fetchone()[0]
    dueno.execute("INSERT INTO segundo_factor (usuario_id, semilla, intento, activado) VALUES (%s, 'x', 'x', now())",
                  (marcos,))
    n = Entrada(app)
    n.enviar("/entrar", correo="marcos@brokenpc.example", clave=CLAVE)
    assert n.codigo(activado[0]).status_code == 401 and not n.dentro()


def test_con_una_copia_de_la_base_de_datos_no_se_generan_codigos(app, dueno, activado):
    guardado = dueno.execute("SELECT semilla FROM segundo_factor").fetchone()[0]
    ajena = crear_app(SECRET_KEY="y" * 40, TESTING=True)
    with ajena.app_context():
        assert factor.secreto_de(guardado) != secreto(app, dueno)


def test_reiniciar_desde_la_consola(app, dueno, activado):
    abierta = Entrada(app)
    abierta.clave()
    abierta.codigo(activado[0])
    assert abierta.dentro()
    with pytest.raises(ValueError):
        factor.reiniciar(dueno, "nadie@brokenpc.example")
    factor.reiniciar(dueno, CORREO)
    assert not abierta.dentro()
    n = Entrada(app)
    n.clave()
    assert n.dentro()
    assert dueno.execute("SELECT count(*) FROM registro WHERE accion = 'reiniciar segundo factor'").fetchone()[0] == 1


def test_un_usuario_desactivado_a_medias_vuelve_a_la_entrada(obligatorio, dueno):
    n = Entrada(obligatorio)
    n.clave()
    ficha = ficha_csrf(n.c.get("/seguridad").text)
    dueno.execute("UPDATE usuarios SET activo = false WHERE correo = %s", (CORREO,))
    r = n.c.post("/seguridad", data={"csrf_token": ficha, "codigo": "1"})
    assert r.status_code == 302 and not n.dentro()
    assert n.c.get("/seguridad").location.endswith("/entrar")


# --- Segunda revisión ---


def test_reiniciar_quita_el_bloqueo_diario(obligatorio, dueno, codigo):
    dueno.execute("INSERT INTO registro (actor, accion, decision, momento) SELECT %s, 'segundo factor', 'denegada', "
                  "now() - interval '1 hour' FROM generate_series(1, 20)", (f"acceso:{CORREO}",))
    n = Entrada(obligatorio)
    n.clave()
    assert n.enviar("/seguridad", "/seguridad", codigo=codigo_de(n)).status_code == 429
    factor.reiniciar(dueno, CORREO)
    n = Entrada(obligatorio)
    n.clave()
    assert n.enviar("/seguridad", "/seguridad", codigo=codigo_de(n)).status_code == 200 and n.dentro()


def codigo_de(n):
    return factor.codigo(clave_en_pantalla(n), int(factor.time.time()) // 30)


def test_cambiar_de_movil_con_un_codigo_de_recuperacion(obligatorio, dueno, activado, codigo):
    perdido, n = secreto(obligatorio, dueno), Entrada(obligatorio)
    n.clave()
    n.codigo(activado[0])
    for clave, valor in (("mala", activado[1]), (CLAVE, "000000")):
        n.enviar("/seguridad/movil", "/seguridad", clave=clave, codigo=valor)
        assert n.dentro() and secreto(obligatorio, dueno) == perdido
    n.enviar("/seguridad/movil", "/seguridad", clave=CLAVE, codigo=activado[1])
    assert not n.dentro() and clave_en_pantalla(n) != perdido
    assert n.enviar("/seguridad", "/seguridad", codigo=codigo_de(n)).status_code == 200 and n.dentro()
    for valor in (factor.codigo(perdido, int(factor.time.time()) // 30 + 1), activado[2]):
        otra = Entrada(obligatorio)
        otra.clave()
        assert otra.codigo(valor).status_code == 401 and not otra.dentro()


def test_si_se_activa_a_mitad_de_una_entrada_esa_sesion_no_vale(app, dueno, monkeypatch):
    from crm import sesion
    abrir = sesion.abrir

    def con_activacion(ident, version=None):
        dueno.execute("INSERT INTO segundo_factor (usuario_id, semilla, intento, activado) "
                      "VALUES (%s, 'x', 'x', now())", (ident,))
        dueno.execute("UPDATE usuarios SET sesion = sesion + 1 WHERE id = %s", (ident,))
        abrir(ident, version)
    monkeypatch.setattr(sesion, "abrir", con_activacion)
    n = Entrada(app)
    n.clave()
    assert not n.dentro()


def test_un_alta_solo_vale_con_su_intento(app, dueno, codigo):
    n = Entrada(app)
    n.clave()
    n.enviar("/seguridad/clave", "/seguridad", clave=CLAVE)
    n.c.get("/seguridad")
    ident = dueno.execute("SELECT usuario_id FROM segundo_factor").fetchone()[0]
    with app.app_context():
        assert factor.intentar(ident, codigo(), "activar segundo factor", "de otro") == 401


@pytest.mark.parametrize("accion", ["activar segundo factor", "quitar segundo factor", "segundo factor",
                                    "códigos nuevos del segundo factor", "cambiar el móvil del segundo factor"])
def test_todos_los_fallos_de_codigo_cuentan_para_el_limite_diario(dueno, accion):
    dueno.execute("INSERT INTO registro (actor, accion, decision) VALUES (%s, %s, 'denegada')",
                  (f"acceso:{CORREO}", accion))
    assert dueno.execute("SELECT fallos_de_codigo(%s)", (CORREO,)).fetchone()[0] == 1


def test_los_fallos_de_contrasena_y_de_codigo_suman(app, dueno, activado, codigo):
    n, otro = Entrada(app), Entrada(app)
    n.clave()
    for _ in range(3):
        n.codigo("000000")
    for _ in range(2):
        otro.enviar("/entrar", correo=CORREO, clave="mala")
    assert n.codigo(codigo()).status_code == 429


@pytest.fixture
def fuera():
    """La puerta que se ve desde Internet, con la misma base de datos y la misma clave."""
    return crear_app(SECRET_KEY="x" * 40, EXTERIOR=True, TESTING=True)


class Lejos(Entrada):
    """Entra con HTTPS, como quien llega por el dominio."""

    def __init__(self, app):
        super().__init__(app)
        abrir = self.c.open
        self.c.open = lambda *a, **k: abrir(*a, **{"base_url": "https://panel.example", "headers": {
            "Referer": "https://panel.example/"}, **k})

    def dentro(self):
        return self.c.get("/clientes").status_code == 200


def test_desde_fuera_sin_factor_no_se_entra_ni_se_activa(fuera, dueno):
    n = Lejos(fuera)
    assert n.clave().location.endswith("/entrar") and not n.dentro()
    assert n.c.get("/seguridad").status_code in (302, 404)
    assert dueno.execute("SELECT count(*) FROM segundo_factor").fetchone()[0] == 0


def test_desde_fuera_se_entra_con_contrasena_y_codigo(app, fuera, dueno, activado):
    fuera.config["SECRET_KEY"] = app.config["SECRET_KEY"]
    n = Lejos(fuera)
    n.clave()
    assert not n.dentro()
    r = n.codigo(activado[0])
    assert "Secure" in r.headers["Set-Cookie"] and "SameSite=Strict" in r.headers["Set-Cookie"] and n.dentro()
    assert n.c.get("/seguridad").status_code == 404
    for ruta in ("/seguridad/movil", "/seguridad/clave"):
        assert n.enviar(ruta, "/clientes/nuevo", clave=CLAVE, codigo=activado[1]).status_code == 404


def test_desde_fuera_no_hay_api(fuera):
    n = Lejos(fuera)
    assert n.c.get("/api/sesion").status_code == 404 and n.c.post("/api/acciones", json={}).status_code == 404


def test_los_fallos_de_fuera_no_bloquean_la_entrada_del_taller(app, fuera, activado, codigo):
    lejos = Lejos(fuera)
    for _ in range(6):
        r = lejos.enviar("/entrar", correo=CORREO, clave="mala")
    assert r.status_code == 429
    n = Entrada(app)
    n.clave()
    n.codigo(codigo())
    assert n.dentro()


@pytest.mark.parametrize("ruta", ["/entrar/codigo", "/seguridad"])
def test_enviar_el_codigo_tarde_no_sirve(app, request, monkeypatch, codigo, ruta):
    if ruta == "/seguridad":
        app.config["DOBLE_FACTOR"] = True
    else:
        request.getfixturevalue("activado")
    n = Entrada(app)
    n.clave()
    ficha, valor = ficha_csrf(n.c.get(ruta).text), codigo()
    ahora = factor.time.time()
    monkeypatch.setattr(factor, "time", SimpleNamespace(time=lambda: ahora + 301))
    assert n.c.post(ruta, data={"csrf_token": ficha, "codigo": valor}).location.endswith("/entrar") and not n.dentro()
