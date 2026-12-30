"""Panel de control: resumen, agentes, autorizaciones, consumo, servicios y registro."""
import csv
import io
import time

from flask import Blueprint, Response, abort, flash, g, redirect, render_template, request, url_for

from .bd import anotar, transaccion
from .pasarela import ACCIONES, decidir, filtrar, gastado_este_mes
from .sesion import con_sesion, solo_responsable

bp = Blueprint("panel", __name__)
ATIENDEN = ("recepcion", "responsable")
LLEGA = {"crear_cita": "Cita", "crear_lead": "Solicitud", "crear_incidencia": "Incidencia", "proponer_pedido": "Compra",
         "encargar_articulo": "Pedido"}


@bp.app_context_processor
def comunes():
    """Avisos que se ven en todas las páginas."""
    if not g.get("usuario"):
        return {"parada": False, "pendientes": 0, "por_revisar": 0}
    with transaccion(g.usuario["id"]) as con:
        return con.execute("SELECT (SELECT parada_emergencia FROM ajustes) AS parada, "
                           "(SELECT count(*) FROM solicitudes WHERE estado = 'pendiente') AS pendientes, "
                           "(SELECT count(*) FROM entradas WHERE atendida IS NULL) AS por_revisar").fetchone()


@bp.get("/")
@con_sesion
def resumen():
    with transaccion(g.usuario["id"]) as con:
        n = con.execute(
            "SELECT (SELECT count(*) FROM clientes) AS clientes, "
            "(SELECT count(*) FROM incidencias WHERE estado IN ('abierta', 'en curso')) AS abiertas, "
            "(SELECT count(*) FROM citas WHERE estado = 'confirmada' AND inicio::date = current_date) AS citas_hoy, "
            "(SELECT count(*) FROM agentes WHERE activo) AS agentes").fetchone()
        casos = con.execute("SELECT i.caso, i.titulo, i.prioridad, i.estado, c.nombre AS cliente FROM incidencias i "
                            "JOIN clientes c ON c.id = i.cliente_id WHERE i.estado IN ('abierta', 'en curso') "
                            "ORDER BY array_position(ARRAY['alta', 'media', 'baja'], i.prioridad), i.id LIMIT 8"
                            ).fetchall()
        citas = con.execute("SELECT t.inicio, t.motivo, c.nombre AS cliente FROM citas t JOIN clientes c "
                            "ON c.id = t.cliente_id WHERE t.estado = 'confirmada' AND t.fin > now() "
                            "ORDER BY t.inicio LIMIT 5").fetchall()
        # El registro solo lo ve la responsable: para los demás esta lista sale vacía. El registro no guarda lo que
        # decía cada petición: se busca en la cita, la solicitud o la incidencia. Si se han borrado, no sale
        nuevo = con.execute("SELECT r.id, r.momento, r.actor, r.accion, i.caso, s.estado, t.inicio AS cuando, "
                            "coalesce(t.motivo, i.titulo) AS texto, s.argumentos AS datos FROM registro r "
                            "LEFT JOIN citas t ON r.accion = 'crear_cita' AND t.id = (r.datos->>'cita_id')::int "
                            "LEFT JOIN solicitudes s ON s.id = (r.datos->>'solicitud')::int "
                            "LEFT JOIN incidencias i ON r.accion = 'crear_incidencia' AND i.caso = r.caso "
                            "WHERE r.accion = ANY(%s) AND r.decision IN ('permitida', 'pendiente') "
                            "AND r.actor LIKE 'agente:%%' AND coalesce(t.id, s.id, i.id) IS NOT NULL "
                            "AND r.momento > now() - interval '1 day' ORDER BY r.id DESC LIMIT 6",
                            (list(LLEGA),)).fetchall()
    for f in nuevo:
        f["tipo"] = LLEGA[f["accion"]]
        f["agente"] = f["actor"].removeprefix("agente:")
        if (d := f["datos"]) is not None:
            partes = {"crear_lead": ("nombre", "mensaje"), "proponer_pedido": ("motivo",)}.get(f["accion"], ())
            f["texto"] = filtrar(". ".join(str(d[k]) for k in partes if d.get(k)))
            if f["accion"] == "encargar_articulo":
                f["texto"] = f"{filtrar(d['nombre'])}: {d['unidades']} x {d['articulo']}"
    return render_template("resumen.html", n=n, casos=casos, citas=citas, nuevo=nuevo)


@bp.get("/agentes")
@solo_responsable
def agentes():
    with transaccion(g.usuario["id"]) as con:
        filas = con.execute("SELECT a.id, a.nombre, a.descripcion, a.permisos, a.activo, a.ultima_actividad, "
                            "u.nombre AS responsable FROM agentes a JOIN usuarios u ON u.id = a.responsable_id "
                            "ORDER BY a.nombre").fetchall()
    return render_template("agentes.html", filas=filas, con_aprobacion={k for k, v in ACCIONES.items() if v[2]})


@bp.post("/agentes/<int:ident>/activo")
@solo_responsable
def cambiar_agente(ident):
    activo = request.form.get("activo") == "1"
    with transaccion(g.usuario["id"]) as con:
        a = con.execute("UPDATE agentes SET activo = %s WHERE id = %s RETURNING nombre", (activo, ident)).fetchone()
        if a:
            anotar(con, f"usuario:{g.usuario['nombre']}", "reactivar agente" if activo else "revocar agente",
                   "permitida", a["nombre"])
    return redirect(url_for("panel.agentes"))


@bp.post("/parada")
@solo_responsable
def parada():
    activar = request.form.get("activar") == "1"
    with transaccion(g.usuario["id"]) as con:
        con.execute("UPDATE ajustes SET parada_emergencia = %s", (activar,))
        anotar(con, f"usuario:{g.usuario['nombre']}", "parada de emergencia", "activada" if activar else "desactivada")
    flash("Todos los agentes están parados." if activar else "Los agentes vuelven a funcionar.",
          "error" if activar else "bien")
    return redirect(url_for("panel.agentes"))


@bp.get("/autorizaciones")
@solo_responsable
def autorizaciones():
    with transaccion(g.usuario["id"]) as con:
        filas = con.execute("SELECT s.*, a.nombre AS agente, u.nombre AS decisor FROM solicitudes s "
                            "JOIN agentes a ON a.id = s.agente_id LEFT JOIN usuarios u ON u.id = s.decidida_por "
                            "ORDER BY s.estado <> 'pendiente', s.id DESC LIMIT 100").fetchall()
    return render_template("autorizaciones.html", filas=filas)


@bp.post("/autorizaciones/<int:ident>")
@solo_responsable
def resolver(ident):
    aprobar = request.form.get("decision") == "aprobar"
    with transaccion(g.usuario["id"]) as con:
        decidir(con, g.usuario, ident, aprobar, request.form.get("motivo", "").strip()[:300])
    flash("Solicitud aprobada y ejecutada." if aprobar else "Solicitud rechazada.", "bien")
    return redirect(url_for("panel.autorizaciones"))


@bp.get("/revision")
@con_sesion
def revision():
    if g.usuario["rol"] not in ATIENDEN:
        abort(403)
    with transaccion(g.usuario["id"]) as con:
        filas = con.execute("SELECT e.*, a.nombre AS agente, u.nombre AS quien FROM entradas e "
                            "JOIN agentes a ON a.id = e.agente_id LEFT JOIN usuarios u ON u.id = e.atendida_por "
                            "ORDER BY e.atendida IS NOT NULL, e.id DESC LIMIT 100").fetchall()
    return render_template("revision.html", filas=filas)


@bp.get("/compras")
@solo_responsable
def compras():
    with transaccion(g.usuario["id"]) as con:
        pedidos = con.execute("SELECT d.*, p.nombre, v.nombre AS proveedor FROM pedidos d "
                              "JOIN productos p USING (referencia) JOIN proveedores v ON v.id = p.proveedor_id "
                              "ORDER BY d.id DESC LIMIT 100").fetchall()
        catalogo = con.execute("SELECT p.*, v.nombre AS proveedor, v.autorizado, v.portes FROM productos p "
                               "JOIN proveedores v ON v.id = p.proveedor_id ORDER BY p.nombre, p.precio").fetchall()
        limites = con.execute("SELECT por_pedido, por_mes FROM limites_compra").fetchone()
        gastado = gastado_este_mes(con)
        encargos = con.execute("SELECT * FROM encargos ORDER BY estado <> 'por servir', id DESC LIMIT 100").fetchall()
    return render_template("compras.html", pedidos=pedidos, catalogo=catalogo, limites=limites, gastado=gastado,
                           encargos=encargos)


@bp.post("/encargos/<int:ident>")
@solo_responsable
def cerrar_encargo(ident):
    estado = request.form.get("estado")
    if estado not in ("servido", "anulado"):
        abort(400)
    with transaccion(g.usuario["id"]) as con:
        if not con.execute("UPDATE encargos SET estado = %s WHERE id = %s AND estado = 'por servir' RETURNING id",
                           (estado, ident)).fetchone():
            abort(404)
        anotar(con, f"usuario:{g.usuario['nombre']}", "cerrar encargo", "permitida", estado, datos={"encargo": ident})
    return redirect(url_for("panel.compras"))


@bp.get("/moria")
@solo_responsable
def moria():
    """Lo último que contó el vigilante del servidor. Llega con la demo encendida; aquí no se conecta a nada."""
    with transaccion(g.usuario["id"]) as con:
        vueltas = con.execute("SELECT *, now() - momento > interval '2 hours' AS atrasada FROM vigilancia "
                              "ORDER BY momento DESC LIMIT 24").fetchall()
    return render_template("moria.html", vueltas=vueltas)


@bp.post("/compras/<int:ident>/anular")
@solo_responsable
def anular_pedido(ident):
    with transaccion(g.usuario["id"]) as con:
        if not con.execute("UPDATE pedidos SET estado = 'anulado' WHERE id = %s AND estado = 'simulado' RETURNING id",
                           (ident,)).fetchone():
            abort(404)
        anotar(con, f"usuario:{g.usuario['nombre']}", "anular pedido", "permitida", datos={"pedido": ident})
    return redirect(url_for("panel.compras"))


@bp.post("/revision/<int:ident>")
@con_sesion
def atender(ident):
    with transaccion(g.usuario["id"]) as con:
        if not con.execute("UPDATE entradas SET atendida_por = %s, atendida = now() WHERE id = %s "
                           "AND atendida IS NULL RETURNING id", (g.usuario["id"], ident)).fetchone():
            abort(404)
        anotar(con, f"usuario:{g.usuario['nombre']}", "atender solicitud", "permitida", datos={"entrada": ident})
    return redirect(url_for("panel.revision"))


def en_csv(nombre, filas):
    """Las hojas de cálculo ejecutan lo que empieza por = + - @: se neutraliza."""
    def celda(v):
        v = "" if v is None else str(v)
        return "'" + v if v[:1] in "=+-@\t\r" and v else v
    salida = io.StringIO()
    w = csv.writer(salida, delimiter=";")
    if filas:
        w.writerow(filas[0])
        w.writerows([celda(v) for v in f.values()] for f in filas)
    return Response("\ufeff" + salida.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={nombre}.csv"})


@bp.get("/consumo")
@solo_responsable
def consumo():
    with transaccion(g.usuario["id"]) as con:
        if request.args.get("csv"):
            return en_csv("consumo", con.execute(
                "SELECT c.momento, a.nombre AS agente, c.modelo, c.tokens_entrada, c.tokens_salida, c.latencia_ms, "
                "c.medido FROM consumo c JOIN agentes a ON a.id = c.agente_id ORDER BY c.id").fetchall())
        filas = con.execute(
            "SELECT a.nombre AS agente, c.modelo, c.medido, count(*) AS llamadas, sum(c.tokens_entrada) AS entrada, "
            "sum(c.tokens_salida) AS salida, round(avg(c.latencia_ms)) AS latencia FROM consumo c "
            "JOIN agentes a ON a.id = c.agente_id GROUP BY 1, 2, 3 ORDER BY 1, 2, 3").fetchall()
    return render_template("consumo.html", filas=filas)


@bp.get("/servicios")
@solo_responsable
def servicios():
    t = time.perf_counter()
    with transaccion(g.usuario["id"]) as con:
        version = con.execute("SELECT split_part(version(), ' ', 2) AS v").fetchone()["v"]
    ms = (time.perf_counter() - t) * 1000
    filas = [("CRM", "En marcha", "Esta aplicación"), ("PostgreSQL", "En marcha", f"Versión {version}, {ms:.0f} ms")]
    return render_template("servicios.html", filas=filas)


@bp.get("/registro")
@solo_responsable
def registro():
    q = request.args.get("q", "").strip()[:80]
    with transaccion(g.usuario["id"]) as con:
        filas = con.execute(
            "SELECT momento, actor, accion, decision, motivo, caso FROM registro "
            "WHERE strpos(lower(concat_ws(' ', actor, accion, decision, motivo, caso)), lower(%(q)s)) > 0 "
            "ORDER BY id DESC LIMIT %(n)s", {"q": q, "n": 10000 if request.args.get("csv") else 200}).fetchall()
    return en_csv("registro", filas) if request.args.get("csv") else render_template("registro.html", filas=filas, q=q)
