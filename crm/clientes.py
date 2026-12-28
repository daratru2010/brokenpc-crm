"""Clientes, notas, incidencias y citas. Las políticas de la base de datos deciden qué ve cada usuario."""
import re
from datetime import date, datetime

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from . import riesgo
from .bd import anotar, transaccion
from .pasarela import MADRID, Rechazo, huecos, reservar
from .sesion import con_sesion

bp = Blueprint("clientes", __name__)
ESTADOS = ("potencial", "activo", "inactivo")
ESTADOS_INCIDENCIA = ("abierta", "en curso", "resuelta", "no resuelta")


def validar(f):
    datos = {k: f.get(k, "").strip() for k in ("nombre", "correo", "telefono", "estado")}
    errores = {}
    if not 2 <= len(datos["nombre"]) <= 120:
        errores["nombre"] = "Entre 2 y 120 caracteres."
    if datos["correo"] and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", datos["correo"]):
        errores["correo"] = "No parece un correo."
    if datos["telefono"] and not re.fullmatch(r"\+?[0-9 ]{9,16}", datos["telefono"]):
        errores["telefono"] = "Entre 9 y 16 cifras; puede empezar por +."
    if datos["estado"] not in ESTADOS:
        errores["estado"] = "Elige un estado de la lista."
    datos["sector"] = f.get("sector", "").strip()
    if datos["sector"] not in riesgo.SECTORES:
        errores["sector"] = "Elige un sector de la lista."
    try:
        datos["cliente_desde"] = date.fromisoformat(f.get("cliente_desde", "").strip() or date.today().isoformat())
        if not date(1990, 1, 1) <= datos["cliente_desde"] <= date.today():
            raise ValueError
    except ValueError:
        datos["cliente_desde"] = None
        errores["cliente_desde"] = "Una fecha entre 1990 y hoy."
    return datos, errores


def buscar(con, ident):
    c = con.execute("SELECT c.*, u.nombre AS propietario FROM clientes c JOIN usuarios u ON u.id = c.propietario_id "
                    "WHERE c.id = %s", (ident,)).fetchone()
    return c or abort(404)


def repetido(con, datos):
    """Primer cliente visible con el mismo teléfono o correo."""
    return con.execute(
        "SELECT id, nombre FROM clientes WHERE (%(t)s <> '' AND ultimas_cifras(telefono) = ultimas_cifras(%(t)s)) "
        "OR (%(c)s <> '' AND lower(correo) = lower(%(c)s)) ORDER BY id LIMIT 1",
        {"t": datos["telefono"], "c": datos["correo"]}).fetchone()


@bp.get("/clientes")
@con_sesion
def lista():
    q, estado = request.args.get("q", "").strip()[:80], request.args.get("estado", "")
    patron = "%" + re.sub(r"([\\%_])", r"\\\1", q) + "%"
    with transaccion(g.usuario["id"]) as con:
        filas = con.execute(
            "SELECT c.id, c.nombre, c.correo, c.telefono, c.estado, u.nombre AS propietario FROM clientes c "
            "JOIN usuarios u ON u.id = c.propietario_id "
            "WHERE (c.nombre ILIKE %(p)s OR c.correo ILIKE %(p)s OR c.telefono ILIKE %(p)s) "
            "AND (%(e)s = '' OR c.estado = %(e)s) ORDER BY c.nombre LIMIT 200", {"p": patron, "e": estado}).fetchall()
    return render_template("clientes.html", filas=filas, q=q, estado=estado, estados=ESTADOS)


@bp.route("/clientes/nuevo", methods=["GET", "POST"])
@con_sesion
def nuevo():
    datos, errores, otro = {"estado": "potencial"}, {}, None
    if request.method == "POST":
        datos, errores = validar(request.form)
        if not errores:
            with transaccion(g.usuario["id"]) as con:
                otro = None if request.form.get("repetido") else repetido(con, datos)
                if not otro:
                    ident = con.execute(
                        "INSERT INTO clientes (nombre, correo, telefono, estado, sector, cliente_desde, "
                        "propietario_id) VALUES (%(nombre)s, %(correo)s, %(telefono)s, %(estado)s, %(sector)s, "
                        "%(cliente_desde)s, "
                        "usuario_actual()) RETURNING id",
                        datos).fetchone()["id"]
                    anotar(con, f"usuario:{g.usuario['nombre']}", "alta de cliente", "permitida",
                           datos={"cliente": ident})
            if not otro:
                flash("Cliente creado.", "bien")
                return redirect(url_for("clientes.ficha", ident=ident))
    codigo = 422 if errores else 409 if otro else 200
    return render_template("cliente_form.html", c=datos, errores=errores, estados=ESTADOS, otro=otro,
                           sectores=riesgo.SECTORES), codigo


@bp.route("/clientes/<int:ident>/editar", methods=["GET", "POST"])
@con_sesion
def editar(ident):
    errores = {}
    with transaccion(g.usuario["id"]) as con:
        c = buscar(con, ident)
        if request.method == "POST":
            datos, errores = validar(request.form)
            if not errores:
                con.execute("UPDATE clientes SET nombre = %(nombre)s, correo = %(correo)s, telefono = %(telefono)s, "
                            "estado = %(estado)s, sector = %(sector)s, cliente_desde = %(cliente_desde)s, "
                            "modificado = now() WHERE id = %(id)s", {**datos, "id": ident})
                anotar(con, f"usuario:{g.usuario['nombre']}", "edición de cliente", "permitida",
                       datos={"cliente": ident})
                flash("Cambios guardados.", "bien")
                return redirect(url_for("clientes.ficha", ident=ident))
            c = {**c, **datos}
    html = render_template("cliente_form.html", c=c, errores=errores, estados=ESTADOS, sectores=riesgo.SECTORES)
    return html, 422 if errores else 200


@bp.post("/clientes/<int:ident>/borrar")
@con_sesion
def borrar(ident):
    with transaccion(g.usuario["id"]) as con:
        buscar(con, ident)
        con.execute("DELETE FROM clientes WHERE id = %s", (ident,))
        anotar(con, f"usuario:{g.usuario['nombre']}", "baja de cliente", "permitida", datos={"cliente": ident})
    flash("Cliente borrado.", "bien")
    return redirect(url_for("clientes.lista"))


@bp.get("/clientes/<int:ident>")
@con_sesion
def ficha(ident):
    with transaccion(g.usuario["id"]) as con:
        c = buscar(con, ident)
        notas = con.execute("SELECT n.texto, n.creada, u.nombre AS autor FROM notas n "
                            "JOIN usuarios u ON u.id = n.autor_id WHERE cliente_id = %s ORDER BY n.id DESC",
                            (ident,)).fetchall()
        casos = con.execute("SELECT caso, titulo, prioridad, estado FROM incidencias WHERE cliente_id = %s "
                            "ORDER BY id DESC", (ident,)).fetchall()
        citas = con.execute("SELECT inicio, motivo, estado FROM citas WHERE cliente_id = %s ORDER BY inicio DESC",
                            (ident,)).fetchall()
        mensajes = con.execute("SELECT tipo, asunto, cuerpo, aprobado FROM mensajes WHERE cliente_id = %s "
                               "ORDER BY id DESC", (ident,)).fetchall()
        entrada = riesgo.datos(con, c)
    # Fuera de la transacción: si el servicio tarda, no retiene la conexión con la base de datos
    return render_template("cliente.html", c=c, notas=notas, casos=casos, citas=citas, mensajes=mensajes,
                           sector=riesgo.SECTORES[c["sector"]], riesgo=riesgo.consultar(entrada))


@bp.post("/clientes/<int:ident>/notas")
@con_sesion
def anadir_nota(ident):
    texto = request.form.get("texto", "").strip()
    with transaccion(g.usuario["id"]) as con:
        buscar(con, ident)
        if not 1 <= len(texto) <= 2000:
            raise Rechazo(422, "la nota debe tener entre 1 y 2000 caracteres")
        con.execute("INSERT INTO notas (cliente_id, autor_id, texto) VALUES (%s, usuario_actual(), %s)", (ident, texto))
    return redirect(url_for("clientes.ficha", ident=ident))


@bp.post("/clientes/<int:ident>/incidencias")
@con_sesion
def abrir_incidencia(ident):
    titulo, prioridad = request.form.get("titulo", "").strip(), request.form.get("prioridad")
    with transaccion(g.usuario["id"]) as con:
        buscar(con, ident)
        if not 3 <= len(titulo) <= 160 or prioridad not in ("baja", "media", "alta"):
            raise Rechazo(422, "revisa el título y la prioridad de la incidencia")
        detalles = request.form.get("descripcion", "").strip()[:2000]
        caso = con.execute("INSERT INTO incidencias (cliente_id, titulo, descripcion, prioridad) "
                           "VALUES (%s, %s, %s, %s) RETURNING caso",
                           (ident, titulo, detalles, prioridad)).fetchone()["caso"]
        anotar(con, f"usuario:{g.usuario['nombre']}", "abrir incidencia", "permitida", caso=caso)
    return redirect(url_for("clientes.incidencia", caso=caso))


@bp.get("/incidencias")
@con_sesion
def incidencias():
    with transaccion(g.usuario["id"]) as con:
        filas = con.execute("SELECT i.caso, i.titulo, i.prioridad, i.estado, i.origen, i.creada, c.nombre AS cliente "
                            "FROM incidencias i JOIN clientes c ON c.id = i.cliente_id "
                            "ORDER BY i.estado IN ('resuelta', 'no resuelta'), i.id DESC LIMIT 200").fetchall()
    return render_template("incidencias.html", filas=filas)


@bp.route("/incidencias/<caso>", methods=["GET", "POST"])
@con_sesion
def incidencia(caso):
    with transaccion(g.usuario["id"]) as con:
        i = con.execute("SELECT i.*, c.nombre AS cliente FROM incidencias i JOIN clientes c ON c.id = i.cliente_id "
                        "WHERE i.caso = %s", (caso,)).fetchone() or abort(404)
        if request.method == "POST":
            estado = request.form.get("estado")
            if estado not in ESTADOS_INCIDENCIA:
                raise Rechazo(422, "estado no válido")
            con.execute("UPDATE incidencias SET estado = %s WHERE id = %s", (estado, i["id"]))
            anotar(con, f"usuario:{g.usuario['nombre']}", "cambio de estado", "permitida", estado, caso)
            return redirect(url_for("clientes.incidencia", caso=caso))
        linea = con.execute("SELECT momento, actor, accion, decision, motivo FROM registro WHERE caso = %s ORDER BY id",
                            (caso,)).fetchall()
    return render_template("incidencia.html", i=i, linea=linea, estados=ESTADOS_INCIDENCIA)


@bp.route("/citas", methods=["GET", "POST"])
@con_sesion
def citas():
    try:
        dia = date.fromisoformat(request.values.get("dia", ""))
    except ValueError:
        dia = datetime.now(MADRID).date()
    with transaccion(g.usuario["id"]) as con:
        if request.method == "POST":
            cliente = buscar(con, request.form.get("cliente", type=int) or 0)
            motivo = request.form.get("motivo", "").strip()
            if not 3 <= len(motivo) <= 200:
                raise Rechazo(422, "el motivo debe tener entre 3 y 200 caracteres")
            try:
                inicio = datetime.fromisoformat(f"{dia}T{request.form.get('hora', '')}")
            except ValueError:
                raise Rechazo(422, "elige una hora libre") from None
            reservar(con, cliente["id"], inicio, motivo, "crm")
            flash("Cita creada.", "bien")
            return redirect(url_for("clientes.citas", dia=dia))
        filas = con.execute("SELECT t.id, t.inicio, t.motivo, t.estado, t.origen, c.nombre AS cliente FROM citas t "
                            "JOIN clientes c ON c.id = t.cliente_id WHERE t.fin > now() - interval '1 day' "
                            "ORDER BY t.inicio LIMIT 200").fetchall()
        libres = huecos(con, dia)
        lista_clientes = con.execute("SELECT id, nombre FROM clientes ORDER BY nombre").fetchall()
    return render_template("citas.html", filas=filas, dia=dia, libres=libres, clientes=lista_clientes)


@bp.post("/citas/<int:ident>/anular")
@con_sesion
def anular(ident):
    with transaccion(g.usuario["id"]) as con:
        if not con.execute("UPDATE citas SET estado = 'anulada' WHERE id = %s RETURNING id", (ident,)).fetchone():
            abort(404)
        anotar(con, f"usuario:{g.usuario['nombre']}", "anular cita", "permitida", datos={"cita": ident})
    flash("Cita anulada. El hueco queda libre.", "bien")
    return redirect(url_for("clientes.citas"))
