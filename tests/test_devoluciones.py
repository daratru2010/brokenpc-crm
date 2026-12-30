"""Devoluciones al proveedor: solo la responsable, las reglas se cumplen en el servidor y cada paso queda anotado."""
import os
import threading
from datetime import timedelta

import psycopg
import pytest

MOTIVO = "Disco defectuoso al llegar"
PRODUCTO = "Disco SSD SATA de 1 TB"


def pedido(dueno, unidades=4, total=262.00, estado="simulado", hace=timedelta(hours=1)):
    """Pedido de prueba insertado directamente, con la antigüedad indicada."""
    return dueno.execute(
        "INSERT INTO pedidos (referencia, unidades, total, motivo, estado, creado) "
        "VALUES ('GIB-SSD1T', %s, %s, 'Reponer discos del taller', %s, now() - %s) RETURNING id",
        (unidades, total, estado, hace)).fetchone()[0]


def devolucion(dueno, pedido_id, unidades=1, estado="pedida"):
    """Devolución de prueba insertada directamente, en el estado indicado."""
    return dueno.execute(
        "INSERT INTO devoluciones (pedido_id, unidades, motivo, estado, resuelta) "
        "VALUES (%s, %s, %s, %s, CASE WHEN %s::text = 'pedida' THEN NULL ELSE now() END) RETURNING id",
        (pedido_id, unidades, MOTIVO, estado, estado)).fetchone()[0]


def situacion(dueno, devolucion_id):
    return dueno.execute("SELECT estado, resuelta IS NOT NULL FROM devoluciones WHERE id = %s",
                         (devolucion_id,)).fetchone()


def filas(dueno):
    return dueno.execute("SELECT pedido_id, unidades, estado FROM devoluciones ORDER BY id").fetchall()


def apuntes(dueno, accion):
    return dueno.execute("SELECT decision, datos FROM registro WHERE accion = %s ORDER BY id", (accion,)).fetchall()


def apunta_al_pedido(datos, pedido_id):
    return str(pedido_id) in [str(valor) for valor in datos.values()]


def avisos(navegador):
    with navegador.c.session_transaction() as sesion:
        return [categoria for categoria, _ in sesion.get("_flashes", [])]


def crear(navegador, pedido_id, unidades=1, motivo=MOTIVO):
    return navegador.enviar("/devoluciones", pedido=pedido_id, unidades=unidades, motivo=motivo)


def rechazo(navegador, dueno, pedido_id, **cambios):
    """Petición que incumple las reglas: no se guarda nada, hay aviso de error y vuelta a la lista."""
    antes, antes_apuntes = len(filas(dueno)), len(apuntes(dueno, "pedir devolución"))
    r = crear(navegador, pedido_id, **cambios)
    assert r.status_code == 302 and r.headers["Location"].endswith("/devoluciones"), r.status_code
    assert "error" in avisos(navegador)
    assert len(filas(dueno)) == antes
    assert len(apuntes(dueno, "pedir devolución")) == antes_apuntes


# Regla 1: solo pedidos en estado simulado y de hace 14 días o menos

def test_no_se_devuelve_un_pedido_anulado(dueno, entrar):
    rechazo(entrar("lucia"), dueno, pedido(dueno, estado="anulado"))


def test_se_puede_devolver_un_pedido_de_hace_13_dias_y_23_horas(dueno, entrar):
    id_pedido = pedido(dueno, hace=timedelta(days=13, hours=23))
    crear(entrar("lucia"), id_pedido)
    assert filas(dueno) == [(id_pedido, 1, "pedida")]


def test_no_se_devuelve_un_pedido_de_mas_de_14_dias(dueno, entrar):
    rechazo(entrar("lucia"), dueno, pedido(dueno, hace=timedelta(days=14, hours=1)))


# Regla 2: las unidades devueltas, sin contar las rechazadas, no superan las pedidas

def test_no_se_devuelven_mas_unidades_que_las_pedidas(dueno, entrar):
    lucia, id_pedido = entrar("lucia"), pedido(dueno, unidades=4)
    crear(lucia, id_pedido, unidades=3)
    rechazo(lucia, dueno, id_pedido, unidades=2)
    crear(lucia, id_pedido, unidades=1)
    assert [unidades for _, unidades, _ in filas(dueno)] == [3, 1]


def test_se_puede_devolver_todo_el_pedido(dueno, entrar):
    id_pedido = pedido(dueno, unidades=4)
    crear(entrar("lucia"), id_pedido, unidades=4)
    assert filas(dueno) == [(id_pedido, 4, "pedida")]


def test_las_aceptadas_tambien_cuentan(dueno, entrar):
    id_pedido = pedido(dueno, unidades=4)
    devolucion(dueno, id_pedido, unidades=3, estado="aceptada")
    rechazo(entrar("lucia"), dueno, id_pedido, unidades=2)


def test_las_rechazadas_no_cuentan(dueno, entrar):
    id_pedido = pedido(dueno, unidades=4)
    devolucion(dueno, id_pedido, unidades=3, estado="rechazada")
    crear(entrar("lucia"), id_pedido, unidades=4)
    assert [unidades for _, unidades, _ in filas(dueno)] == [3, 4]


def test_dos_peticiones_a_la_vez_no_superan_las_unidades(dueno, entrar):
    id_pedido = pedido(dueno, unidades=4)
    navegadores = [entrar("lucia"), entrar("lucia")]
    barrera = threading.Barrier(2, timeout=10)
    respuestas = []

    def pedir(navegador):
        barrera.wait()
        respuestas.append(crear(navegador, id_pedido, unidades=3).status_code)

    hilos = [threading.Thread(target=pedir, args=(n,)) for n in navegadores]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join(timeout=30)
    assert len(respuestas) == 2
    assert [unidades for _, unidades, _ in filas(dueno)] == [3]


# Regla 3: unidades entero mayor que 0; motivo de 5 a 300 caracteres, sin espacios a los lados

@pytest.mark.parametrize("unidades", [0, -1, "1,5", "1.5", "abc", ""])
def test_unidades_tiene_que_ser_un_entero_mayor_que_cero(dueno, entrar, unidades):
    rechazo(entrar("lucia"), dueno, pedido(dueno), unidades=unidades)


@pytest.mark.parametrize("motivo", ["abcd", "   abcd   ", "     ", "a" * 301])
def test_motivo_fuera_de_limites_no_se_guarda(dueno, entrar, motivo):
    rechazo(entrar("lucia"), dueno, pedido(dueno), motivo=motivo)


@pytest.mark.parametrize("motivo", ["abcde", "a" * 300])
def test_motivo_en_el_limite_se_acepta(dueno, entrar, motivo):
    crear(entrar("lucia"), pedido(dueno), motivo=motivo)
    assert len(filas(dueno)) == 1


# Regla 4: solo se resuelve una devolución en estado pedida; si no lo está, 404

@pytest.mark.parametrize("estado", ["aceptada", "rechazada"])
def test_una_devolucion_ya_resuelta_da_404_y_no_cambia(dueno, entrar, estado):
    id_dev = devolucion(dueno, pedido(dueno), estado=estado)
    r = entrar("lucia").enviar(f"/devoluciones/{id_dev}", decision="aceptar")
    assert r.status_code == 404
    assert situacion(dueno, id_dev) == (estado, True)


def test_resolver_una_devolucion_que_no_existe_da_404(dueno, entrar):
    assert entrar("lucia").enviar("/devoluciones/999999", decision="aceptar").status_code == 404


# Regla 5: pedido inexistente, 404

def test_pedido_inexistente_da_404(dueno, entrar):
    assert crear(entrar("lucia"), 999999).status_code == 404
    assert filas(dueno) == []


# Regla 7: decision distinta de aceptar o rechazar, 400 sin cambios

@pytest.mark.parametrize("decision", ["talvez", "", "ACEPTAR", "pedida"])
def test_decision_desconocida_responde_400_y_no_cambia_nada(dueno, entrar, decision):
    id_dev = devolucion(dueno, pedido(dueno))
    r = entrar("lucia").enviar(f"/devoluciones/{id_dev}", decision=decision)
    assert r.status_code == 400
    assert situacion(dueno, id_dev) == ("pedida", False)
    assert apuntes(dueno, "resolver devolución") == []


# Regla 8: apuntes en el registro con anotar

def test_crear_deja_un_apunte_con_el_numero_de_pedido(dueno, entrar):
    id_pedido = pedido(dueno)
    crear(entrar("lucia"), id_pedido)
    apunte = apuntes(dueno, "pedir devolución")
    assert [decision for decision, _ in apunte] == ["permitida"]
    assert apunta_al_pedido(apunte[0][1], id_pedido)


@pytest.mark.parametrize("decision, estado", [("aceptar", "aceptada"), ("rechazar", "rechazada")])
def test_resolver_cambia_el_estado_y_deja_un_apunte(dueno, entrar, decision, estado):
    id_pedido = pedido(dueno)
    id_dev = devolucion(dueno, id_pedido)
    entrar("lucia").enviar(f"/devoluciones/{id_dev}", decision=decision)
    assert situacion(dueno, id_dev) == (estado, True)
    apunte = apuntes(dueno, "resolver devolución")
    assert [valor for valor, _ in apunte] == ["permitida"]
    assert apunta_al_pedido(apunte[0][1], id_pedido)


# Lista e importe: total * unidades / unidades del pedido, redondeado a dos decimales

def test_la_lista_muestra_producto_unidades_motivo_y_el_importe(dueno, entrar):
    id_pedido = pedido(dueno, unidades=4, total=262.00)
    devolucion(dueno, id_pedido, unidades=2)
    pagina = entrar("lucia").get("/devoluciones").text
    assert PRODUCTO in pagina and MOTIVO in pagina and "131,00 €" in pagina


def test_el_importe_es_proporcional_a_las_unidades(dueno, entrar):
    id_pedido = pedido(dueno, unidades=4, total=262.00)
    devolucion(dueno, id_pedido, unidades=1)
    devolucion(dueno, id_pedido, unidades=3)
    pagina = entrar("lucia").get("/devoluciones").text
    assert "65,50 €" in pagina and "196,50 €" in pagina


def test_el_importe_se_redondea_a_dos_decimales(dueno, entrar):
    id_pedido = pedido(dueno, unidades=3, total=10.00)
    devolucion(dueno, id_pedido, unidades=1)
    assert "3,33 €" in entrar("lucia").get("/devoluciones").text


# Permisos: solo la responsable

@pytest.mark.parametrize("quien", ["marcos", "sara", "noa"])
def test_solo_la_responsable_ve_y_toca_las_devoluciones(dueno, entrar, quien):
    id_dev = devolucion(dueno, pedido(dueno))
    otro = entrar(quien)
    assert otro.get("/devoluciones").status_code == 403
    assert crear(otro, pedido(dueno)).status_code == 403
    assert otro.enviar(f"/devoluciones/{id_dev}", decision="aceptar").status_code == 403
    assert situacion(dueno, id_dev) == ("pedida", False)
    assert len(filas(dueno)) == 1


def test_la_aplicacion_no_puede_cambiar_unidades_motivo_ni_borrar(dueno):
    devolucion(dueno, pedido(dueno))
    with psycopg.connect(os.environ["BD_APP"]) as con:
        for orden in ("UPDATE devoluciones SET unidades = 4", "UPDATE devoluciones SET motivo = 'otro'",
                      "DELETE FROM devoluciones"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege), con.transaction():
                con.execute(orden)


def test_sin_usuario_la_base_no_muestra_ninguna_devolucion(dueno):
    devolucion(dueno, pedido(dueno))
    with psycopg.connect(os.environ["BD_APP"]) as con:
        assert con.execute("SELECT count(*) FROM devoluciones").fetchone()[0] == 0


# Cambios pedidos en la revisión humana

def test_sin_sesion_se_va_a_entrar_como_en_el_resto_del_crm(app):
    r = app.test_client().get("/devoluciones")
    assert r.status_code == 302 and r.location.startswith("/entrar")


def test_los_espacios_de_los_lados_se_quitan_y_no_cuentan(dueno, entrar):
    lucia, id_pedido = entrar("lucia"), pedido(dueno)
    crear(lucia, id_pedido, motivo="   abc   ")
    assert filas(dueno) == []
    crear(lucia, id_pedido, motivo="   Llegó roto   ")
    assert dueno.execute("SELECT motivo FROM devoluciones").fetchone()[0] == "Llegó roto"


def test_si_otra_devolucion_se_cuela_en_medio_no_se_pasa_de_unidades(dueno, entrar):
    """Cruce forzado: otra conexión tiene el pedido bloqueado y ya ha metido 3 de 4 unidades sin confirmar."""
    id_pedido, lucia = pedido(dueno, unidades=4), entrar("lucia")
    respuestas = []
    hilo = threading.Thread(target=lambda: respuestas.append(crear(lucia, id_pedido, unidades=3)))
    with psycopg.connect(os.environ["BD_DUENO"]) as otra:
        otra.execute("SELECT id FROM pedidos WHERE id = %s FOR UPDATE", (id_pedido,))
        otra.execute("INSERT INTO devoluciones (pedido_id, unidades, motivo) VALUES (%s, 3, 'Se coló antes')",
                     (id_pedido,))
        hilo.start()
        hilo.join(timeout=1.5)
        assert hilo.is_alive(), "la petición tenía que esperar al bloqueo del pedido"
    hilo.join(timeout=15)
    assert len(respuestas) == 1 and [u for _, u, _ in filas(dueno)] == [3]


def test_el_redondeo_sube_cuando_toca(dueno, entrar):
    devolucion(dueno, pedido(dueno, unidades=3, total=20.00), unidades=1)
    assert "6,67 €" in entrar("lucia").get("/devoluciones").text


def test_la_base_no_las_ensena_a_quien_no_es_responsable(dueno):
    devolucion(dueno, pedido(dueno))
    ver = {}
    for rol in ("responsable", "tecnico"):
        quien = dueno.execute("SELECT id FROM usuarios WHERE rol = %s ORDER BY id LIMIT 1", (rol,)).fetchone()[0]
        with psycopg.connect(os.environ["BD_APP"]) as con:
            con.execute("SELECT set_config('app.usuario', %s, true)", (str(quien),))
            ver[rol] = con.execute("SELECT count(*) FROM devoluciones").fetchone()[0]
    assert ver == {"responsable": 1, "tecnico": 0}


def test_el_apunte_lleva_el_pedido_y_no_la_devolucion(dueno, entrar):
    pedido(dueno), pedido(dueno)
    id_pedido = pedido(dueno)
    id_dev = devolucion(dueno, id_pedido)
    assert id_dev != id_pedido
    entrar("lucia").enviar(f"/devoluciones/{id_dev}", decision="rechazar")
    motivo, datos = dueno.execute("SELECT motivo, datos FROM registro WHERE accion = 'resolver devolución'").fetchone()
    assert motivo == "rechazada"
    assert datos == {"pedido": id_pedido, "devolucion": id_dev, "resultado": "rechazada"}


def test_paginas_de_25_con_las_pendientes_primero(dueno, entrar):
    id_pedido = pedido(dueno, unidades=50)
    dueno.execute("INSERT INTO devoluciones (pedido_id, unidades, motivo) VALUES (%s, 1, 'La pendiente antigua')",
                  (id_pedido,))
    dueno.execute("INSERT INTO devoluciones (pedido_id, unidades, motivo, estado, resuelta) "
                  "SELECT %s, 1, 'Cerrada número ' || n, 'aceptada', now() FROM generate_series(1, 29) n", (id_pedido,))
    lucia = entrar("lucia")
    primera, segunda = lucia.get("/devoluciones").text, lucia.get("/devoluciones?pagina=2").text
    assert "La pendiente antigua" in primera and primera.count("Cerrada número") == 24
    assert "Siguientes" in primera and "Anteriores" not in primera
    assert segunda.count("Cerrada número") == 5 and "Siguientes" not in segunda
    for rara in ("0", "-3", "x", "99999999999999999999"):
        assert lucia.get(f"/devoluciones?pagina={rara}").status_code == 200
