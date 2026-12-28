"""Entrada, salida y permisos de los usuarios."""
from functools import wraps

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from . import factor
from .bd import anotar, transaccion

bp = Blueprint("sesion", __name__)
SENUELO = generate_password_hash("sin-cuenta")     # iguala el tiempo si el correo no existe


@bp.before_app_request
def cargar_usuario():
    g.usuario = None
    ident = session.get("usuario")
    if ident:
        with transaccion(ident) as con:
            g.usuario = con.execute("SELECT id, nombre, rol FROM usuarios WHERE id = %s AND activo AND sesion = %s",
                                    (ident, session.get("version"))).fetchone()
        # Si el segundo factor pasa a ser obligatorio, las sesiones abiertas sin él dejan de valer
        if g.usuario and current_app.config["DOBLE_FACTOR"] and not factor.activo(ident):
            g.usuario = None


def abrir(ident, version=None):
    """Sesión completa: ya se ha comprobado todo lo que hacía falta."""
    session.clear()
    if version is None:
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


def comprobar_clave(correo, clave, accion="entrar"):
    """Código HTTP del intento y la cuenta, si es correcto. Se anota siempre."""
    with transaccion() as con:
        if factor.bloqueado(con, correo):
            return 429, None
        cuenta = con.execute("SELECT * FROM buscar_acceso(%s)", (correo,)).fetchone()
        valida = check_password_hash(cuenta["clave_hash"] if cuenta else SENUELO, clave) and cuenta is not None
        anotar(con, "acceso:" + factor.contador(correo), accion, "permitida" if valida else "denegada")
    return (200, cuenta) if valida else (401, None)


@bp.route("/entrar", methods=["GET", "POST"])
def entrar():
    if request.method == "POST":
        correo = request.form.get("correo", "").strip().lower()[:120]
        estado, cuenta = comprobar_clave(correo, request.form.get("clave", ""))
        if cuenta:
            return factor.despues_de_la_clave(cuenta["id"])
        flash("Demasiados intentos. Espera cinco minutos." if estado == 429 else "Correo o contraseña incorrectos.",
              "error")
        return render_template("entrar.html"), estado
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
