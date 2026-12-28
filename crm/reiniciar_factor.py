"""Quita el segundo factor a quien ha perdido el móvil y los códigos de recuperación.

Uso, con la conexión del rol dueño en BD_DUENO: python -m crm.reiniciar_factor correo
"""
import os
import sys

import psycopg

from .factor import reiniciar


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    try:
        with psycopg.connect(os.environ["BD_DUENO"], connect_timeout=10) as con:
            print(reiniciar(con, sys.argv[1].strip().lower()))
    except ValueError as e:
        raise SystemExit(str(e)) from None


if __name__ == "__main__":
    main()
