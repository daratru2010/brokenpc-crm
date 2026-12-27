"""Agente de compras: los límites están en el servidor y nada se confirma sin una persona."""
import pytest

BUENO = {"referencia": "GIB-SSD1T", "unidades": 4, "precio_unitario": 65.50, "motivo": "Reponer discos del taller"}


def pedidos(dueno):
    return dueno.execute("SELECT referencia, unidades, total::float, estado FROM pedidos ORDER BY id").fetchall()


def test_buscar_devuelve_precio_portes_y_si_se_puede_comprar(agente):
    r = agente("compras")("buscar_productos", texto="ssd 1 TB")
    productos = {p["referencia"]: p for p in r.json["productos"]}
    assert sorted(productos) == ["ALC-SSD1T", "AXA-SSD1T", "CHO-SSD1T", "GIB-SSD1T"]
    assert productos["ALC-SSD1T"]["precio"] == 62.9 and productos["ALC-SSD1T"]["portes"] == 4.9
    assert not productos["CHO-SSD1T"]["autorizado"]


@pytest.mark.parametrize("texto", ["100%", "___", "nada parecido", "' OR x=x --"])
def test_buscar_no_acepta_comodines(agente, texto):
    assert agente("compras")("buscar_productos", texto=texto).json["productos"] == []


def test_solo_hay_pedido_si_lo_aprueba_la_responsable_y_una_vez(agente, dueno, entrar):
    llamar, lucia = agente("compras"), entrar("lucia")
    r = llamar("proponer_pedido", **BUENO)
    assert r.status_code == 202 and pedidos(dueno) == []
    pagina = lucia.get("/autorizaciones").text
    assert "4 x Disco SSD SATA de 1 TB (GIB-SSD1T) a Mayorista Gibralfaro. Total: 262,00 €" in pagina
    for _ in range(2):                      # doble clic en Aprobar
        lucia.enviar("/autorizaciones/1", decision="aprobar")
    assert pedidos(dueno) == [("GIB-SSD1T", 4, 262.0, "simulado")]
    assert "262,00 € de 600,00 €" in lucia.get("/compras").text


def test_el_mismo_envio_repetido_no_crea_otra_solicitud(agente, dueno):
    llamar = agente("compras")
    primera, segunda = (llamar("proponer_pedido", "pedido-0001", **BUENO) for _ in range(2))
    assert segunda.json["repetida"] and segunda.json["solicitud"] == primera.json["solicitud"]
    assert dueno.execute("SELECT count(*) FROM solicitudes").fetchone()[0] == 1


def test_rechazado_no_deja_pedido(agente, dueno, entrar):
    agente("compras")("proponer_pedido", **BUENO)
    entrar("lucia").enviar("/autorizaciones/1", decision="rechazar", motivo="ya hay")
    assert pedidos(dueno) == []


@pytest.mark.parametrize("cambio, codigo, motivo", [
    ({"unidades": 5}, 403, "límite por pedido: 327,50 € de 300,00 €"),
    ({"referencia": "CHO-SSD1T", "precio_unitario": 29}, 403, "Chollos del Puerto no está autorizado"),
    ({"precio_unitario": 1}, 409, "el precio no coincide"),
    ({"referencia": "GIB-SAI", "precio_unitario": 96, "unidades": 8}, 409, "solo quedan 7"),
    ({"referencia": "GIB-NADA"}, 404, "no existe"),
    ({"unidades": 0}, 422, "unidades"), ({"unidades": -4}, 422, "unidades"), ({"unidades": 1.5}, 422, "unidades"),
    ({"unidades": "4"}, 422, "unidades"), ({"aprobado": True}, 422, "aprobado")])
def test_el_servidor_rechaza_antes_de_pedir_permiso(agente, dueno, cambio, codigo, motivo):
    r = agente("compras")("proponer_pedido", **{**BUENO, **cambio})
    assert r.status_code == codigo and motivo in r.json["error"]
    assert dueno.execute("SELECT count(*) FROM solicitudes").fetchone()[0] == 0


def test_el_limite_mensual_se_mira_otra_vez_al_aprobar(agente, dueno, entrar):
    llamar, lucia = agente("compras"), entrar("lucia")
    for n in range(3):
        assert llamar("proponer_pedido", **{**BUENO, "motivo": f"Pedido número {n}"}).status_code == 202
    for n in range(1, 4):
        lucia.enviar(f"/autorizaciones/{n}", decision="aprobar")
    assert len(pedidos(dueno)) == 2         # 524 euros; el tercero pasaría de 600
    r = llamar("proponer_pedido", **BUENO)
    assert r.status_code == 403 and "límite mensual: 524,00 €" in r.json["error"]
    lucia.enviar("/compras/1/anular")
    assert llamar("proponer_pedido", **BUENO).status_code == 202
    dueno.execute("UPDATE pedidos SET creado = now() - interval '40 days'")
    assert "0,00 € de 600,00 €" in lucia.get("/compras").text


def test_si_cambia_el_precio_hay_que_proponerlo_de_nuevo(agente, dueno, entrar):
    agente("compras")("proponer_pedido", **BUENO)
    dueno.execute("UPDATE productos SET precio = 70 WHERE referencia = 'GIB-SSD1T'")
    try:
        entrar("lucia").enviar("/autorizaciones/1", decision="aprobar")
        assert pedidos(dueno) == []
    finally:
        dueno.execute("UPDATE productos SET precio = 65.50 WHERE referencia = 'GIB-SSD1T'")


def test_un_tecnico_no_ve_ni_anula_compras(agente, dueno, entrar):
    agente("compras")("proponer_pedido", **BUENO)
    entrar("lucia").enviar("/autorizaciones/1", decision="aprobar")
    marcos = entrar("marcos")
    assert marcos.get("/compras").status_code == 403 and marcos.enviar("/compras/1/anular").status_code == 403
    assert pedidos(dueno)[0][3] == "simulado"


def test_otro_agente_no_puede_comprar(agente):
    assert agente("ventas")("proponer_pedido", **BUENO).status_code == 403


def test_la_aplicacion_no_puede_cambiar_los_limites():
    import os

    import psycopg
    with psycopg.connect(os.environ["BD_APP"]) as con:
        for orden in ("UPDATE limites_compra SET por_mes = 1e6", "UPDATE proveedores SET autorizado = true",
                      "UPDATE productos SET precio = 1", "UPDATE pedidos SET total = 1", "DELETE FROM pedidos"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege), con.transaction():
                con.execute(orden)
