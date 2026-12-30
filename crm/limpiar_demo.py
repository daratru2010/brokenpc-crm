"""Deja los datos de la demostración como recién creados. Se ejecuta con el rol propietario.

Uso: python -m crm.limpiar_demo --si
Borra clientes, citas, incidencias, solicitudes, pedidos, encargos y devoluciones, y vuelve a crear los de la semilla.
Conserva usuarios, doble factor, agentes con sus credenciales, consumo, informes de Moria y todo el registro.
Los números de cita y de solicitud siguen contando: así un apunte antiguo nunca señala un dato nuevo.
"""
import os
import sys

import psycopg

from .bd import anotar
from .preparar import USUARIOS, sembrar_clientes

SE_BORRA = ("clientes", "notas", "incidencias", "citas", "mensajes", "entradas", "solicitudes", "respuestas", "pedidos",
            "devoluciones", "encargos")


def limpiar(con):
    ids = {}
    for correo, nombre, _ in USUARIOS:
        f = con.execute("SELECT id FROM usuarios WHERE correo = %s", (correo,)).fetchone()
        if not f:
            raise ValueError(f"falta {nombre}: esta base no es la de la demostración")
        ids[correo.split("@")[0]] = f[0]
    antes = {t: con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in SE_BORRA}
    con.execute(f"TRUNCATE {', '.join(SE_BORRA)}")          # sin CASCADE: si algo más dependiera de esto, falla
    sembrar_clientes(con, ids)
    anotar(con, "consola", "limpiar demostración", "permitida", datos={"borradas": antes})
    return ", ".join(f"{t} {n}" for t, n in antes.items() if n) or "nada"


def main():
    if sys.argv[1:] != ["--si"]:
        raise SystemExit(__doc__)
    try:
        with psycopg.connect(os.environ["BD_DUENO"], connect_timeout=10) as con:
            print("Borrado:", limpiar(con))
    except ValueError as e:
        raise SystemExit(str(e)) from None
    print("La demostración vuelve a tener los datos de partida.")


if __name__ == "__main__":
    main()
