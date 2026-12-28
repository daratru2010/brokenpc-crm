"""Prepara la base de datos de la copia pública, en Supabase. Se puede repetir.

Uso: BD_NUBE=... CLAVE_BD_APP=... CLAVE_DEMO=... python -m crm.nube

Supabase no deja crear superusuarios y publica el esquema «public» en una API propia. Por eso, además de las
migraciones de siempre, aquí se crean los dos roles y se cierra esa API: el CRM solo se usa a través de Flask.
"""
import os
import sys

import psycopg
from psycopg import sql

from .preparar import migrar, sembrar

DE_LA_API = ("anon", "authenticated", "service_role")


def roles(con, clave):
    existentes = {f[0] for f in con.execute("SELECT rolname FROM pg_roles")}
    if "crm_dueno" not in existentes:
        con.execute("CREATE ROLE crm_dueno NOLOGIN")      # solo lo nombran las políticas; el dueño real es «postgres»
    if "crm_app" not in existentes:
        con.execute("CREATE ROLE crm_app LOGIN NOCREATEDB NOCREATEROLE")
    con.execute(sql.SQL("ALTER ROLE crm_app PASSWORD {}").format(sql.Literal(clave)))
    con.execute("GRANT USAGE ON SCHEMA public TO crm_app")
    return [r for r in DE_LA_API if r in existentes]


def cerrar_api(con, api):
    """Quita a los roles de la API de Supabase lo que tengan sobre las tablas y funciones del CRM."""
    for rol in map(sql.Identifier, api):
        for cosas in ("TABLES", "SEQUENCES", "FUNCTIONS"):
            con.execute(sql.SQL("REVOKE ALL ON ALL {} IN SCHEMA public FROM {}").format(sql.SQL(cosas), rol))
            con.execute(sql.SQL("ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON {} FROM {}")
                        .format(sql.SQL(cosas), rol))


def comprobar(con, api):
    """Lo que tiene que cumplirse antes de publicar. Devuelve los fallos."""
    fallos = []
    sin_rls = [f[0] for f in con.execute(
        "SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace AND relkind = 'r' "
        "AND NOT relrowsecurity ORDER BY 1")]
    if sin_rls:
        fallos.append(f"tablas sin RLS: {', '.join(sin_rls)}")
    for rol in api:
        tablas = con.execute(
            "SELECT count(*) FROM pg_class WHERE relnamespace = 'public'::regnamespace AND relkind IN ('r', 'v') "
            "AND has_table_privilege(%s, oid, 'SELECT, INSERT, UPDATE, DELETE')", (rol,)).fetchone()[0]
        funciones = con.execute(
            "SELECT count(*) FROM pg_proc WHERE pronamespace = 'public'::regnamespace "
            "AND has_function_privilege(%s, oid, 'EXECUTE')", (rol,)).fetchone()[0]
        if tablas or funciones:
            fallos.append(f"{rol} llega a {tablas} tablas y {funciones} funciones")
    r = con.execute("SELECT rolsuper OR rolbypassrls OR rolcreaterole FROM pg_roles WHERE rolname = 'crm_app'")
    if r.fetchone()[0]:
        fallos.append("crm_app tiene privilegios de más")
    return fallos


def main():
    # Sin sentencias preparadas: así vale también para el puerto de transacciones de Supabase
    with psycopg.connect(os.environ["BD_NUBE"], connect_timeout=15, prepare_threshold=None) as con:
        api = roles(con, os.environ["CLAVE_BD_APP"])
        print("Migraciones aplicadas:", ", ".join(migrar(con)) or "ninguna, ya estaban")
        print("Semilla:", "datos ficticios creados" if sembrar(con, os.environ["CLAVE_DEMO"]) else "sin cambios")
        cerrar_api(con, api)
        fallos = comprobar(con, api)
        if fallos:
            con.rollback()
            print("No se ha cambiado nada:", "; ".join(fallos))
            return 1
        n = con.execute("SELECT count(*) FROM pg_class WHERE relnamespace = 'public'::regnamespace "
                        "AND relkind = 'r'").fetchone()[0]
        print(f"RLS activado en las {n} tablas; la API de Supabase no llega a ninguna "
              f"({', '.join(api) or 'sin roles'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
