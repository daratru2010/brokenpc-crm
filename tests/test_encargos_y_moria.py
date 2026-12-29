"""Pedidos de clientes desde la web, informe del vigilante y registro sin datos personales."""
import json

import pytest

ENCARGO = {"nombre": "Rosa Gil", "correo": "rosa@x.example", "articulo": "Disco SSD SATA de 1 TB", "unidades": 2}
VUELTA = {"momento": "2026-12-29T10:07:00+01:00", "gravedad": "baja", "lineas": 812, "resumen": "Intentos de acceso.",
          "horas": 37.5, "disco": 41, "memoria": 63, "servicios": ["pi5-web-puerta-1: Up 2 days"]}


def cuantos(dueno, tabla):
    return dueno.execute(f"SELECT count(*) FROM {tabla}").fetchone()[0]


def test_los_articulos_salen_sin_precio_ni_proveedor(agente):
    r = agente("chatbot")("consultar_articulos").json
    assert ENCARGO["articulo"] in r["articulos"] and all(isinstance(a, str) for a in r["articulos"])
    assert "Gibralfaro" not in json.dumps(r) and len(set(r["articulos"])) == len(r["articulos"])


def test_el_pedido_de_la_web_espera_a_la_responsable(agente, dueno, entrar):
    lucia = entrar("lucia")
    r = agente("chatbot")("encargar_articulo", **ENCARGO)
    assert r.status_code == 202 and cuantos(dueno, "encargos") == 0
    inicio = lucia.get("/").text
    assert "Rosa Gil: 2 x Disco SSD SATA de 1 TB" in inicio and "rosa@x.example" not in inicio
    lucia.enviar(f"/autorizaciones/{r.json['solicitud']}", decision="aprobar")
    pagina = lucia.get("/compras").text
    assert cuantos(dueno, "encargos") == 1 and "Rosa Gil" in pagina and "por servir" in pagina
    lucia.enviar("/encargos/1", estado="servido")
    assert dueno.execute("SELECT estado FROM encargos").fetchone()[0] == "servido"
    assert lucia.enviar("/encargos/1", estado="anulado").status_code == 404
    assert lucia.enviar("/encargos/1", estado="otro").status_code == 400


@pytest.mark.parametrize("cambio, codigo", [({"articulo": "Coche"}, 404), ({"unidades": 21}, 422),
                                            ({"unidades": 0}, 422), ({"correo": "nada"}, 422)])
def test_pedidos_que_no_valen(agente, dueno, cambio, codigo):
    assert agente("chatbot")("encargar_articulo", **ENCARGO | cambio).status_code == codigo
    assert cuantos(dueno, "solicitudes") == 0


def test_otros_agentes_no_pueden_encargar_ni_anotar(agente):
    assert agente("voz")("encargar_articulo", **ENCARGO).status_code == 403
    assert agente("chatbot")("anotar_vigilancia", **VUELTA).status_code == 403


def test_el_informe_de_moria_se_ve_y_no_se_duplica(agente, dueno, entrar):
    lucia, moria = entrar("lucia"), agente("moria")
    assert "Todavía no ha llegado" in lucia.get("/moria").text
    assert moria("anotar_vigilancia", **VUELTA).status_code == 200
    assert moria("anotar_vigilancia", **VUELTA | {"disco": 42}).status_code == 200
    pagina = lucia.get("/moria").text
    assert cuantos(dueno, "vigilancia") == 1
    assert "42 %" in pagina and "37,5" in pagina and "Intentos de acceso." in pagina and "pi5-web-puerta-1" in pagina
    assert moria("anotar_vigilancia", **VUELTA | {"disco": 101}).status_code == 422


@pytest.mark.parametrize("quien", ["marcos", "sara", "noa"])
def test_solo_la_responsable(entrar, quien):
    otro = entrar(quien)
    assert otro.get("/moria").status_code == 403 and otro.enviar("/encargos/1", estado="servido").status_code == 403


def test_el_registro_no_guarda_lo_que_decia_la_peticion(agente, dueno):
    chat, voz = agente("chatbot"), agente("voz")
    chat("crear_lead", nombre="Rosa Gil", correo="rosa@x.example", mensaje="Mi clave es Perro1234")
    chat("encargar_articulo", **ENCARGO)
    voz("crear_cita", telefono="600000101", inicio="ayer", motivo="Motivo secreto", confirmada=True)
    chat("crear_lead", **{"Rosa Gil como campo": "x"})
    datos = dueno.execute("SELECT motivo, datos::text AS d FROM registro WHERE actor LIKE 'agente:%'").fetchall()
    todo = " ".join(f"{m} {d}" for m, d in datos)
    for palabra in ("Rosa", "rosa@", "Perro1234", "600000101", "secreto"):
        assert palabra not in todo, palabra
    assert '"nombre": 8' in todo and '"campos_desconocidos": 1' in todo


def test_un_inicio_numerico_no_rompe_el_resumen(agente, entrar):
    agente("voz")("crear_cita", telefono="600000101", inicio=1893495600, motivo="Fecha en número", confirmada=True)
    assert entrar("lucia").get("/").status_code == 200
