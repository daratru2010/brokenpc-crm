"""Alta de agentes y emisión de credenciales. Se ejecuta con el rol propietario.

Uso: python -m crm.agentes <nombre> <acción,acción> [descripción]
Crea el agente o actualiza sus permisos, y emite un token nuevo que invalida el anterior.
El token solo se muestra aquí: la base de datos guarda su huella.
"""
import os
import re
import secrets
import sys

import psycopg

from .pasarela import ACCIONES, huella_token


def emitir(con, nombre, permisos, descripcion=""):
    if not re.fullmatch(r"[a-z0-9-]{2,30}", nombre):
        raise ValueError("el nombre solo admite minúsculas, números y guiones")
    if desconocidas := set(permisos) - set(ACCIONES):
        raise ValueError(f"acciones que no existen: {', '.join(sorted(desconocidas))}")
    token = "pi5_" + secrets.token_urlsafe(32)
    con.execute(
        "INSERT INTO agentes (nombre, descripcion, permisos, responsable_id, token_hash) "
        "VALUES (%s, %s, %s, (SELECT min(id) FROM usuarios WHERE rol = 'responsable'), %s) "
        "ON CONFLICT (nombre) DO UPDATE SET permisos = excluded.permisos, token_hash = excluded.token_hash, "
        "descripcion = coalesce(nullif(excluded.descripcion, ''), agentes.descripcion)",
        (nombre, descripcion, permisos, huella_token(token)))
    return token


def main():
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    try:
        with psycopg.connect(os.environ["BD_DUENO"], connect_timeout=10) as con:
            print(emitir(con, sys.argv[1], sys.argv[2].split(","), " ".join(sys.argv[3:])))
    except ValueError as e:
        raise SystemExit(str(e)) from None


if __name__ == "__main__":
    main()
