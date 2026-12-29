"""La demo se puede dejar como al principio sin perder cuentas, credenciales ni registro."""
import pytest

from crm.limpiar_demo import limpiar


def foto(con):
    return {t: con.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
            for t in ("clientes", "notas", "incidencias", "citas", "solicitudes", "encargos", "agentes", "usuarios")}


def test_vuelve_a_los_datos_de_partida(agente, dueno, entrar):
    antes, chat, lucia = foto(dueno), agente("chatbot"), entrar("lucia")
    clave = dueno.execute("SELECT token_hash FROM agentes WHERE nombre = 'chatbot'").fetchone()[0]
    r = chat("encargar_articulo", nombre="Rosa Gil", correo="r@x.example", articulo="Disco SSD SATA de 1 TB",
             unidades=1)
    lucia.enviar(f"/autorizaciones/{r.json['solicitud']}", decision="aprobar")
    chat("crear_lead", nombre="Otra", correo="o@x.example", mensaje="Hola")
    apuntes = dueno.execute("SELECT count(*) FROM registro").fetchone()[0]
    with dueno.transaction():
        assert "encargos 1" in limpiar(dueno)
    assert foto(dueno) == antes
    assert dueno.execute("SELECT count(*) FROM registro").fetchone()[0] == apuntes + 1
    assert dueno.execute("SELECT token_hash FROM agentes WHERE nombre = 'chatbot'").fetchone()[0] == clave
    assert "Rosa Gil" not in lucia.get("/").text and lucia.get("/compras").status_code == 200
    r = chat("crear_lead", nombre="Nueva", correo="n@x.example", mensaje="Hola")
    assert r.json["solicitud"] > 2          # los números no se repiten


def test_no_toca_una_base_que_no_sea_la_de_la_demo(dueno):
    dueno.execute("UPDATE usuarios SET correo = 'real@empresa.example' WHERE nombre = 'Noa Prieto'")
    with pytest.raises(ValueError, match="no es la de la demostración"):
        limpiar(dueno)
