"""Entrada, salida y permisos de los usuarios."""
from functools import wraps

from flask import Blueprint, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from . import factor
from .bd import anotar, transaccion

bp = Blueprint("sesion", __name__)
SENUELO = generate_password_hash("sin-cuenta")     # iguala el tiempo si el correo no existe
MAX_FALLOS = 5


@bp.before_app_request
def cargar_usuario():
    g.usuario = None
    ident = session.get("usuario")
    if ident:
        with transaccion(ident) as con:
            g.usuario = con.execute("SELECT id, nombre, rol FROM usuarios WHERE id = %s AND activo AND sesion = %s",
                                    (ident, session.get("version"))).fetchone()


def abrir(ident):
    """Sesión completa: ya se ha comprobado todo lo que hacía falta."""
    session.clear()
    with transaccion(ident) as con:
        version = con.execute("SELECT sesion FROM usuarios WHERE id = %s", (ident,)).fetchone()["sesion"]
    session.update(usuario=ident, version=version)
    session.permanent = True


def con_sesion(vista):
    @wraps(vista)
    def envoltura(*args, **kw):
        if not g.usuario:
            return redirect(url_for("sesion.entrar"))
        return vista(*args, **kw)
    return envoltura


def solo_responsable(vista):
    @wraps(vista)
    @con_sesion
    def envoltura(*args, **kw):
        if g.usuario["rol"] != "responsable":
            abort(403)
        return vista(*args, **kw)
    return envoltura


@bp.route("/entrar", methods=["GET", "POST"])
def entrar():
    if request.method == "POST":
        correo = request.form.get("correo", "").strip().lower()[:120]
        with transaccion() as con:
            fallos = con.execute("SELECT fallos_recientes(%s) AS n", (correo,)).fetchone()["n"]
            if fallos >= MAX_FALLOS:
                flash("Demasiados intentos. Espera cinco minutos.", "error")
                return render_template("entrar.html"), 429
            cuenta = con.execute("SELECT * FROM buscar_acceso(%s)", (correo,)).fetchone()
            valida = check_password_hash(cuenta["clave_hash"] if cuenta else SENUELO, request.form.get("clave", ""))
            anotar(con, f"acceso:{correo}", "entrar", "permitida" if cuenta and valida else "denegada")
        if cuenta and valida:
            return factor.despues_de_la_clave(cuenta["id"])
        flash("Correo o contraseña incorrectos.", "error")
        return render_template("entrar.html"), 401
    return redirect(url_for("panel.resumen")) if g.usuario else render_template("entrar.html")


@bp.post("/salir")
def salir():
    """La cookie la guarda el navegador: subir la versión deja sin valor cualquier copia."""
    if g.usuario:
        with transaccion(g.usuario["id"]) as con:
            con.execute("SELECT cerrar_sesiones()")
    session.clear()
    return redirect(url_for("sesion.entrar"))


@bp.get("/api/sesion")
def quien():
    """Otros servicios del equipo, como el chatbot, preguntan aquí quién ha entrado y con qué rol."""
    if not g.usuario:
        return {"error": "sin sesión"}, 401
    return {"nombre": g.usuario["nombre"], "rol": g.usuario["rol"]}
