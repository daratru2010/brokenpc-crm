"""Usuario A no ve ni cambia lo de B, tampoco con SQL directo y el rol de la aplicación."""
import os

import psycopg
import pytest

MARCOS, SARA = 2, 3             # técnicos; los clientes 1 y 2 son de Marcos y el 3 y 4 de Sara


@pytest.fixture
def sql(dueno):
    def ejecutar(usuario, orden, *valores):
        with psycopg.connect(os.environ["BD_APP"]) as con:
            con.execute("SELECT set_config('app.usuario', %s, true)", (str(usuario or ""),))
            c = con.execute(orden, valores)
            return c.fetchall() if c.description else c.rowcount
    return ejecutar


def test_el_rol_no_tiene_privilegios(sql):
    assert sql(None, "SELECT current_user::text, rolsuper, rolbypassrls, rolcreaterole FROM pg_roles "
                     "WHERE rolname = current_user") == [("crm_app", False, False, False)]
    assert sql(None, "SELECT count(*) FROM pg_tables WHERE tableowner = 'crm_app'") == [(0,)]


def test_lectura_cruzada(sql):
    assert sql(MARCOS, "SELECT id FROM clientes ORDER BY id") == [(1,), (2,)]
    assert sql(MARCOS, "SELECT * FROM clientes WHERE id = 3") == []
    for tabla in ("notas", "incidencias", "citas"):
        assert sql(MARCOS, f"SELECT * FROM {tabla} WHERE cliente_id IN (3, 4)") == [], tabla


def test_sin_usuario_no_hay_filas(sql):
    for tabla in ("clientes", "notas", "incidencias", "citas", "registro", "solicitudes"):
        assert sql(None, f"SELECT * FROM {tabla}") == [], tabla


def test_escritura_cruzada(sql, dueno):
    assert sql(MARCOS, "UPDATE clientes SET nombre = 'Robado' WHERE id = 3") == 0
    assert sql(MARCOS, "DELETE FROM clientes WHERE id = 3") == 0
    for orden in ("INSERT INTO clientes (nombre, propietario_id) VALUES ('Trampa', 3)",
                  "UPDATE clientes SET propietario_id = 3 WHERE id = 1",
                  "INSERT INTO notas (cliente_id, autor_id, texto) VALUES (3, 2, 'hola')",
                  "INSERT INTO citas (cliente_id, inicio, fin, motivo) VALUES (3, now(), now() + '1 h', 'nada')"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            sql(MARCOS, orden)
    assert dueno.execute("SELECT nombre, propietario_id FROM clientes WHERE id = 3").fetchone() == ("Clínica Mar", SARA)


@pytest.mark.parametrize("orden", [
    "UPDATE registro SET motivo = ''", "DELETE FROM registro", "TRUNCATE registro",
    "SELECT clave_hash FROM usuarios", "SELECT token_hash FROM agentes", "UPDATE usuarios SET rol = 'responsable'",
    "UPDATE agentes SET permisos = '{crear_lead}'", "ALTER TABLE clientes DISABLE ROW LEVEL SECURITY",
    "SET ROLE crm_dueno", "CREATE TABLE x (a int)",
])
def test_ordenes_prohibidas(sql, orden):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        sql(1, orden)


def test_solo_el_responsable_decide_en_la_base_de_datos(sql):
    assert sql(MARCOS, "UPDATE ajustes SET parada_emergencia = true") == 0
    assert sql(MARCOS, "UPDATE agentes SET activo = false") == 0
    assert sql(1, "UPDATE ajustes SET parada_emergencia = true") == 1


def test_lo_mismo_desde_la_web(entrar):
    n = entrar("marcos")
    assert "Clínica Mar" not in n.get("/clientes").text
    for ruta in ("/clientes/3", "/clientes/3/editar"):
        assert n.get(ruta).status_code == 404
    assert n.enviar("/clientes/3/borrar").status_code == 404
    for ruta in ("/agentes", "/autorizaciones", "/registro", "/consumo", "/servicios"):
        assert n.get(ruta).status_code == 403, ruta
    assert n.enviar("/parada", activar="1").status_code == 403


def test_usuario_desactivado_pierde_el_acceso(entrar, dueno, sql):
    n = entrar("marcos")
    dueno.execute("UPDATE usuarios SET activo = false WHERE id = 2")
    assert n.get("/clientes").status_code == 302
    assert sql(MARCOS, "SELECT * FROM clientes") == []
