import os

import psycopg

from crm import preparar


def test_repetir_no_duplica(dueno):
    contar = "SELECT (SELECT count(*) FROM clientes), (SELECT count(*) FROM usuarios), (SELECT count(*) FROM citas)"
    antes = dueno.execute(contar).fetchone()
    with psycopg.connect(os.environ["BD_DUENO"]) as con:
        assert preparar.migrar(con) == []
        assert preparar.sembrar(con, "otra") is False
    assert dueno.execute(contar).fetchone() == antes == (5, 4, 1)
