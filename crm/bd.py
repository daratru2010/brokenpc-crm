"""Acceso a PostgreSQL. Cada petición es una transacción a nombre de un usuario."""
import os
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


@contextmanager
def transaccion(usuario_id=None):
    """Conexión con el rol limitado. Sin usuario, las políticas no dejan ver ninguna fila."""
    with psycopg.connect(os.environ["BD_APP"], row_factory=dict_row, connect_timeout=5,
                         prepare_threshold=None) as con:
        con.execute("SELECT set_config('app.usuario', %s, true), set_config('timezone', 'Europe/Madrid', true)",
                    (str(usuario_id or ""),))
        yield con


def anotar(con, actor, accion, decision, motivo="", caso=None, datos=None):
    con.execute("INSERT INTO registro (actor, accion, decision, motivo, caso, datos) VALUES (%s, %s, %s, %s, %s, %s)",
                (actor, accion, decision, motivo, caso, Jsonb(datos or {})))
