"""Migraciones y datos de demostración. Se ejecuta con el rol propietario.

Uso: python -m crm.preparar [--semilla]
Se puede repetir: cada migración se aplica una vez y la semilla no duplica.
"""
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg
from werkzeug.security import generate_password_hash

MIGRACIONES = Path(__file__).resolve().parent.parent / "migraciones"
USUARIOS = [
    ("lucia@brokenpc.example", "Lucía Rey", "responsable"),
    ("marcos@brokenpc.example", "Marcos Vidal", "tecnico"),
    ("sara@brokenpc.example", "Sara Campos", "tecnico"),
    ("noa@brokenpc.example", "Noa Prieto", "recepcion"),
]
CLIENTES = [
    ("Panadería La Espiga", "pedidos@laespiga.example", "600000101", "activo", "marcos",
     "Un servidor con la web de pedidos.", "hosteleria", "2023-03-01"),
    ("Taller Motor Sur", "taller@motorsur.example", "600000102", "activo", "marcos", "Portátil e impresora en taller.",
     "taller", "2021-10-15"),
    ("Clínica Mar", "admin@clinicamar.example", "600000103", "activo", "sara", "Mantenimiento mensual.",
     "salud", "2019-05-20"),
    ("Librería Norte", "hola@librerianorte.example", "600000104", "potencial", "sara", "Pide presupuesto de copias.",
     "comercio", "2026-11-02"),
    ("Gestoría Alameda", "info@alameda.example", "600000105", "inactivo", "noa", "Contrato terminado.",
     "servicios", "2020-01-10"),
]
AGENTES = [
    ("voz", "Atiende llamadas y propone citas", ["consultar_disponibilidad", "crear_cita", "crear_incidencia"]),
    ("chatbot", "Responde dudas con la documentación y recoge pedidos",
     ["crear_lead", "registrar_consumo", "consultar_articulos", "encargar_articulo"]),
    ("n8n", "Convierte formularios en solicitudes de alta", ["crear_lead", "dejar_en_revision"]),
    ("ventas", "Ordena clientes potenciales y propone mensajes",
     ["consultar_potenciales", "proponer_mensaje", "registrar_consumo"]),
    ("ensayador", "Ensaya reparaciones en un clon", 
     ["consultar_incidencia", "proponer_reparacion", "registrar_consumo"]),
    ("compras", "Compara precios y propone pedidos", ["buscar_productos", "proponer_pedido", "registrar_consumo"]),
    ("mi-crm", "Busca clientes desde Claude Code", ["buscar_cliente"]),
    ("logs", "Resume registros de los servicios", ["crear_incidencia", "registrar_consumo"]),
    ("moria", "Trae el informe del vigilante del servidor", ["anotar_vigilancia"]),
]


def migrar(con):
    con.execute("CREATE TABLE IF NOT EXISTS migraciones (nombre text PRIMARY KEY, aplicada timestamptz DEFAULT now())")
    con.execute("LOCK TABLE migraciones")
    hechas = {f[0] for f in con.execute("SELECT nombre FROM migraciones")}
    nuevas = [m for m in sorted(MIGRACIONES.glob("*.sql")) if m.name not in hechas]
    for m in nuevas:
        con.execute(m.read_text(encoding="utf-8"))
        con.execute("INSERT INTO migraciones (nombre) VALUES (%s)", (m.name,))
    return [m.name for m in nuevas]


def sembrar(con, clave):
    if con.execute("SELECT count(*) FROM usuarios").fetchone()[0]:
        return False
    ids = {}
    for correo, nombre, rol in USUARIOS:
        ids[correo.split("@")[0]] = con.execute(
            "INSERT INTO usuarios (correo, nombre, rol, clave_hash) VALUES (%s, %s, %s, %s) RETURNING id",
            (correo, nombre, rol, generate_password_hash(clave))).fetchone()[0]
    sembrar_clientes(con, ids)
    for nombre, descripcion, permisos in AGENTES:
        con.execute("INSERT INTO agentes (nombre, descripcion, permisos, responsable_id) VALUES (%s, %s, %s, %s)",
                    (nombre, descripcion, permisos, ids["lucia"]))
    return True


def sembrar_clientes(con, ids):
    """Clientes, incidencias y la próxima cita. `ids` lleva el id de cada empleado por su nombre de correo."""
    for nombre, correo, telefono, estado, propietario, nota, sector, desde in CLIENTES:
        cliente = con.execute(
            "INSERT INTO clientes (nombre, correo, telefono, estado, propietario_id, sector, cliente_desde) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (nombre, correo, telefono, estado, ids[propietario], sector, desde)).fetchone()[0]
        con.execute("INSERT INTO notas (cliente_id, autor_id, texto) VALUES (%s, %s, %s)",
                    (cliente, ids[propietario], nota))
    espiga, taller, clinica = (con.execute("SELECT id FROM clientes WHERE nombre = %s", (c[0],)).fetchone()[0]
                               for c in CLIENTES[:3])
    for cliente, titulo, texto, prioridad in (
            (espiga, "La web de pedidos no carga", "Error 502 desde primera hora.", "alta"),
            (taller, "La impresora no aparece en la red", "Después de cambiar el router.", "media")):
        con.execute("INSERT INTO incidencias (cliente_id, titulo, descripcion, prioridad) VALUES (%s, %s, %s, %s)",
                    (cliente, titulo, texto, prioridad))
    dia = datetime.now(ZoneInfo("Europe/Madrid")).replace(hour=10, minute=0, second=0, microsecond=0)
    dia += timedelta(days=1)
    while dia.weekday() > 4:
        dia += timedelta(days=1)
    con.execute("INSERT INTO citas (cliente_id, inicio, fin, motivo) VALUES (%s, %s, %s, 'Revisión mensual')",
                (clinica, dia, dia + timedelta(minutes=30)))


def main():
    with psycopg.connect(os.environ["BD_DUENO"], connect_timeout=10) as con:
        print("Migraciones aplicadas:", ", ".join(migrar(con)) or "ninguna, ya estaban")
        if "--semilla" in sys.argv:
            print("Semilla:", "datos ficticios creados" if sembrar(con, os.environ["CLAVE_DEMO"])
                  else "sin cambios, ya había datos")
        cuentas = [f"{t}={con.execute(f'SELECT count(*) FROM {t}').fetchone()[0]}"
                   for t in ("usuarios", "clientes", "notas", "incidencias", "citas", "agentes")]
        print("Filas:", " ".join(cuentas))


if __name__ == "__main__":
    main()
