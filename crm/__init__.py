"""CRM de BrokenPC Solutions, empresa ficticia."""
import os
from datetime import timedelta
from zoneinfo import ZoneInfo

from flask import Flask, abort, flash, redirect, render_template, request, url_for
from flask_wtf.csrf import CSRFError, CSRFProtect

from . import clientes, devoluciones, factor, panel, pasarela, sesion
from .bd import transaccion

csrf = CSRFProtect()


def crear_app(**ajustes):
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.environ.get("FLASK_SECRET_KEY"),
        MAX_CONTENT_LENGTH=64 * 1024,
        SESSION_COOKIE_NAME="crm_sesion",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("CRM_HTTPS") == "1",
        DOBLE_FACTOR=os.environ.get("CRM_DOBLE_FACTOR") == "1",     # obligatorio para entrar
        EXTERIOR=os.environ.get("CRM_EXTERIOR") == "1",             # la puerta que se ve desde Internet
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
    )
    app.config.update(ajustes)
    if app.config["EXTERIOR"]:
        app.config.update(DOBLE_FACTOR=True, SESSION_COOKIE_SECURE=True, SESSION_COOKIE_SAMESITE="Strict")
    if len(app.config["SECRET_KEY"] or "") < 32:
        raise RuntimeError("FLASK_SECRET_KEY falta o tiene menos de 32 caracteres")
    csrf.init_app(app)
    csrf.exempt(pasarela.bp)           # los agentes usan token en la cabecera, no cookies
    for modulo in (sesion, factor, clientes, panel, devoluciones, pasarela):
        app.register_blueprint(modulo.bp)

    @app.template_filter("fecha")
    def fecha(valor, formato="%d/%m/%Y %H:%M"):
        return valor.astimezone(ZoneInfo("Europe/Madrid")).strftime(formato) if valor else ""

    @app.before_request
    def texto_guardable():
        """PostgreSQL no admite el carácter nulo. Se rechaza aquí para no repetir la comprobación en cada campo."""
        if any("\x00" in v for _, v in request.values.items(multi=True)):
            abort(400)

    @app.before_request
    def solo_personas():
        """Desde Internet solo entran personas: los agentes y los servicios del equipo usan la puerta interior."""
        if app.config["EXTERIOR"] and request.path.startswith("/api/"):
            abort(404)

    @app.get("/salud")
    def salud():
        try:
            with transaccion() as con:
                con.execute("SELECT 1")
        except Exception:
            app.logger.exception("base de datos no disponible")
            return {"estado": "sin base de datos"}, 503
        return {"estado": "correcto", "version": os.environ.get("VERSION_CRM", "local")}

    @app.after_request
    def cabeceras(r):
        r.headers["Content-Security-Policy"] = ("default-src 'none'; style-src 'self'; img-src 'self'; "
                                                "script-src 'self'; connect-src 'self'; "
                                                "form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "same-origin"
        if app.config["EXTERIOR"]:
            r.headers["X-Robots-Tag"] = "noindex, nofollow"
            r.headers["Strict-Transport-Security"] = "max-age=86400"
        if request.endpoint != "static":
            r.headers["Cache-Control"] = "no-store"
        return r

    @app.errorhandler(CSRFError)
    def sin_csrf(e):
        return render_template("error.html", titulo="Petición no válida",
                               texto="El formulario ha caducado o no viene de esta aplicación."), 400

    @app.errorhandler(400)
    def no_valida(e):
        return render_template("error.html", titulo="Petición no válida",
                               texto="Los datos contienen caracteres que no se admiten."), 400

    @app.errorhandler(403)
    def prohibido(e):
        return render_template("error.html", titulo="Sin permiso", texto="Tu usuario no puede hacer esto."), 403

    @app.errorhandler(404)
    def no_existe(e):
        return render_template("error.html", titulo="No encontrado", texto="No existe o no lo puedes ver."), 404

    @app.errorhandler(pasarela.Rechazo)
    def rechazo(e):
        flash(e.motivo[:1].upper() + e.motivo[1:], "error")
        return redirect(request.referrer or url_for("panel.resumen"))

    return app
