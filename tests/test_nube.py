"""La copia pública: roles de Supabase sin acceso y todas las tablas con RLS."""
import os

import psycopg
import pytest

from crm import nube


@pytest.fixture
def supabase(dueno):
    """Imita lo que Supabase da por defecto: roles de su API con permiso sobre todo «public». Se deshace al acabar."""
    with psycopg.connect(os.environ["BD_DUENO"]) as con:
        for rol in nube.DE_LA_API:
            con.execute(f"CREATE ROLE {rol}")
            con.execute(f"GRANT ALL ON ALL TABLES IN SCHEMA public TO {rol}")
            con.execute(f"GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO {rol}")
        yield con
        con.rollback()


def test_todas_las_tablas_tienen_rls(dueno):
    assert nube.comprobar(dueno, []) == []


def test_se_cierra_la_api_de_supabase(supabase):
    api = nube.roles(supabase, os.environ["BD_APP"].split(":")[2].split("@")[0])
    assert api == list(nube.DE_LA_API)
    assert len(nube.comprobar(supabase, api)) == 3
    nube.cerrar_api(supabase, api)
    assert nube.comprobar(supabase, api) == []


def test_una_tabla_nueva_sin_rls_no_pasa(supabase):
    supabase.execute("CREATE TABLE olvidada (id int)")
    assert nube.comprobar(supabase, []) == ["tablas sin RLS: olvidada"]
