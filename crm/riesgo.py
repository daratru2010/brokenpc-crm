"""Riesgo de abandono de un cliente, calculado por un servicio aparte.

Solo salen del CRM cinco datos sin nombre ni contacto. Es orientativo: ninguna acción depende de él.
"""
import json
import os
import urllib.request

SECTORES = {"": "Sin indicar", "comercio": "Comercio", "hosteleria": "Hostelería", "salud": "Salud",
            "servicios": "Servicios", "taller": "Taller"}


def datos(con, cliente):
    """Variables del modelo, contadas con las filas que puede ver quien consulta."""
    f = con.execute(
        "SELECT (extract(year FROM edad) * 12 + extract(month FROM edad))::int AS antiguedad_meses, "
        "(SELECT count(*) FROM notas WHERE cliente_id = c.id)::int AS notas, "
        "greatest(0, current_date - greatest(c.cliente_desde, "
        "(SELECT max(creada)::date FROM notas WHERE cliente_id = c.id), "
        "(SELECT max(creada)::date FROM incidencias WHERE cliente_id = c.id), "
        "(SELECT max(inicio)::date FROM citas WHERE cliente_id = c.id AND inicio <= now() AND estado = 'confirmada')"
        "))::int AS dias_sin_contacto "
        "FROM clientes c, LATERAL age(greatest(current_date, c.cliente_desde), c.cliente_desde) AS edad "
        "WHERE c.id = %s",
        (cliente["id"],)).fetchone()
    return {**f, "sector": cliente["sector"], "estado": cliente["estado"]}


def nivel(probabilidad):
    return "alto" if probabilidad >= 0.5 else "medio" if probabilidad >= 0.25 else "bajo"


def consultar(entrada):
    """Respuesta del servicio, o None si no está. La ficha tiene que abrirse igual."""
    url = os.environ.get("RIESGO_URL")
    if not url or entrada["estado"] == "inactivo":
        return None
    peticion = urllib.request.Request(f"{url}/predecir", json.dumps(entrada).encode(),
                                      {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(peticion, timeout=1.5) as r:
            d = json.load(r)
        p = float(d["probabilidad"])
        if not 0 <= p <= 1:
            return None
        return {"nivel": nivel(p), "porcentaje": round(100 * p), "version": int(d["version"]), **entrada}
    except (OSError, ValueError, KeyError, TypeError):
        return None
