"""Devoluciones simuladas de pedidos al proveedor. Solo para la responsable."""
import re

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .bd import anotar, transaccion
from .sesion import solo_responsable

bp = Blueprint("devoluciones", __name__)
DECISIONES = {"aceptar": "aceptada", "rechazar": "rechazada"}
PLAZO_DIAS = 14
POR_PAGINA = 25
NUMERO = r"[0-9]{1,9}"             # cabe en un integer de PostgreSQL


@bp.get("/devoluciones")
@solo_responsable
def lista():
    """Primero las pendientes. Se piden una fila más para saber si hay otra página."""
    pagina = min(max(request.args.get("pagina", 1, type=int), 1), 10_000)
    with transaccion(g.usuario["id"]) as con:
        filas = con.execute("SELECT d.*, p.nombre, round(o.total * d.unidades / o.unidades, 2) AS importe "
                            "FROM devoluciones d JOIN pedidos o ON o.id = d.pedido_id "
                            "JOIN productos p USING (referencia) "
                            "ORDER BY d.estado <> 'pedida', d.id DESC LIMIT %s OFFSET %s",
                            (POR_PAGINA + 1, (pagina - 1) * POR_PAGINA)).fetchall()
        pedidos = con.execute("SELECT o.id, o.unidades, p.nombre FROM pedidos o JOIN productos p USING (referencia) "
                              "WHERE o.estado = 'simulado' AND o.creado >= now() - make_interval(days => %s) "
                              "ORDER BY o.id DESC", (PLAZO_DIAS,)).fetchall()
    return render_template("devoluciones.html", filas=filas[:POR_PAGINA], pedidos=pedidos, pagina=pagina,
                           hay_mas=len(filas) > POR_PAGINA)


@bp.post("/devoluciones")
@solo_responsable
def crear():
    pedido = request.form.get("pedido", "")
    unidades = request.form.get("unidades", "")
    motivo = request.form.get("motivo", "").strip()
    if not re.fullmatch(NUMERO, pedido):
        abort(404)
    with transaccion(g.usuario["id"]) as con:
        # El bloqueo pone en cola las peticiones sobre el mismo pedido hasta que termina la transacción
        p = con.execute("SELECT id, unidades, estado, creado >= now() - make_interval(days => %s) AS en_plazo "
                        "FROM pedidos WHERE id = %s FOR UPDATE", (PLAZO_DIAS, int(pedido))).fetchone()
        if not p:
            abort(404)
        # Va en otra consulta, después del bloqueo, para ver lo que haya guardado la petición anterior
        devueltas = con.execute("SELECT coalesce(sum(unidades), 0) AS n FROM devoluciones "
                                "WHERE pedido_id = %s AND estado <> 'rechazada'", (p["id"],)).fetchone()["n"]
        error = None
        if p["estado"] != "simulado" or not p["en_plazo"]:
            error = f"Solo se devuelven pedidos simulados de hace {PLAZO_DIAS} días o menos."
        elif not re.fullmatch(NUMERO, unidades) or int(unidades) == 0:
            error = "Las unidades tienen que ser un número entero mayor que 0."
        elif devueltas + int(unidades) > p["unidades"]:
            error = f"De este pedido solo quedan {p['unidades'] - devueltas} unidades por devolver."
        elif not 5 <= len(motivo) <= 300:
            error = "El motivo tiene que tener entre 5 y 300 caracteres."
        if not error:
            con.execute("INSERT INTO devoluciones (pedido_id, unidades, motivo) VALUES (%s, %s, %s)",
                        (p["id"], int(unidades), motivo))
            anotar(con, f"usuario:{g.usuario['nombre']}", "pedir devolución", "permitida", datos={"pedido": p["id"]})
    flash(error or "Devolución pedida.", "error" if error else "bien")
    return redirect(url_for("devoluciones.lista"))


@bp.post("/devoluciones/<int:ident>")
@solo_responsable
def resolver(ident):
    estado = DECISIONES.get(request.form.get("decision"))
    if not estado:
        abort(400)
    with transaccion(g.usuario["id"]) as con:
        d = con.execute("UPDATE devoluciones SET estado = %s, resuelta = now() WHERE id = %s AND estado = 'pedida' "
                        "RETURNING pedido_id", (estado, ident)).fetchone()
        if not d:
            abort(404)
        anotar(con, f"usuario:{g.usuario['nombre']}", "resolver devolución", "permitida", estado,
               datos={"pedido": d["pedido_id"], "devolucion": ident, "resultado": estado})
    flash(f"Devolución {estado}.", "bien")
    return redirect(url_for("devoluciones.lista"))
