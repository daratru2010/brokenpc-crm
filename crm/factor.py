"""Segundo factor: códigos TOTP (RFC 6238) y códigos de recuperación de un solo uso."""
import base64
import hashlib
import hmac
import secrets
import time

import segno
from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, session, url_for
from markupsafe import Markup

from .bd import anotar, transaccion

bp = Blueprint("factor", __name__)
PASO, MARGEN, ESPERA = 30, 1, 300       # segundos por código, códigos de margen y tiempo para escribirlo
RECUPERACION, MAX_FALLOS = 8, 5


def codigo(secreto, paso):
    resumen = hmac.new(base64.b32decode(secreto), paso.to_bytes(8, "big"), hashlib.sha1).digest()
    i = resumen[-1] & 15
    return f"{(int.from_bytes(resumen[i:i + 4], 'big') & 0x7FFFFFFF) % 10**6:06d}"


def huella(texto):
    """Los códigos de recuperación llevan 64 bits al azar: no hace falta una función lenta."""
    return hashlib.sha256(texto.replace("-", "").encode()).hexdigest()


def comprobar(con, ident, escrito):
    """Gasta un código de la aplicación o de recuperación. Cada uno sirve una vez, aunque lleguen dos a la vez."""
    escrito = "".join(escrito.lower().split())[:40]
    f = con.execute("SELECT secreto, activado FROM segundo_factor WHERE usuario_id = %s", (ident,)).fetchone()
    if not f:
        return False
    ahora = int(time.time()) // PASO
    for paso in range(ahora - MARGEN, ahora + MARGEN + 1):
        if hmac.compare_digest(codigo(f["secreto"], paso).encode(), escrito.encode()):
            return con.execute("UPDATE segundo_factor SET ultimo_paso = %s WHERE usuario_id = %s AND ultimo_paso < %s "
                               "RETURNING usuario_id", (paso, ident, paso)).fetchone() is not None
    return bool(f["activado"]) and con.execute(
        "UPDATE codigos_recuperacion SET usado = now() WHERE usuario_id = %s AND huella = %s AND usado IS NULL "
        "RETURNING usuario_id", (ident, huella(escrito))).fetchone() is not None


def intentar(ident, escrito, accion):
    """Código HTTP del intento. Los fallos cuentan con los de la contraseña y se anotan."""
    with transaccion(ident) as con:
        correo = con.execute("SELECT correo FROM usuarios WHERE id = %s", (ident,)).fetchone()["correo"]
        actor = "acceso:" + correo
        if con.execute("SELECT fallos_recientes(%s) AS n", (correo,)).fetchone()["n"] >= MAX_FALLOS:
            return 429
        bien = comprobar(con, ident, escrito)
        anotar(con, actor, accion, "permitida" if bien else "denegada")
    return 200 if bien else 401


def avisar(estado):
    flash("Demasiados intentos. Espera cinco minutos." if estado == 429 else "El código no es correcto.", "error")


def activo(ident):
    with transaccion(ident) as con:
        return con.execute("SELECT 1 FROM segundo_factor WHERE usuario_id = %s AND activado IS NOT NULL",
                           (ident,)).fetchone() is not None


def despues_de_la_clave(ident):
    """La contraseña es correcta: se pide el código, se obliga a activarlo o se entra."""
    from .sesion import abrir
    con_factor = activo(ident)
    if not con_factor and not current_app.config["DOBLE_FACTOR"]:
        abrir(ident)
        return redirect(url_for("panel.resumen"))
    session.clear()
    session.update(pendiente=ident, hasta=int(time.time()) + ESPERA)
    return redirect(url_for("factor.pedir" if con_factor else "factor.seguridad"))


def en_la_puerta():
    """Quien ya dio la contraseña hace menos de cinco minutos."""
    return session.get("pendiente") if session.get("hasta", 0) >= time.time() else None


@bp.route("/entrar/codigo", methods=["GET", "POST"])
def pedir():
    from .sesion import abrir
    ident, estado = en_la_puerta(), 200
    if not ident or not activo(ident):
        return redirect(url_for("sesion.entrar"))
    if request.method == "POST":
        estado = intentar(ident, request.form.get("codigo", ""), "segundo factor")
        if estado == 200:
            abrir(ident)
            return redirect(url_for("panel.resumen"))
        avisar(estado)
    return render_template("codigo.html"), estado


def nuevo_secreto(ident):
    """El que ya se empezó a configurar, o uno nuevo. No va en la cookie, que está firmada pero se puede leer."""
    with transaccion(ident) as con:
        con.execute("INSERT INTO segundo_factor (usuario_id, secreto) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                    (ident, base64.b32encode(secrets.token_bytes(20)).decode()))
        return con.execute("SELECT s.secreto, u.correo FROM segundo_factor s JOIN usuarios u ON u.id = s.usuario_id "
                           "WHERE s.usuario_id = %s AND s.activado IS NULL", (ident,)).fetchone()


@bp.route("/seguridad", methods=["GET", "POST"])
def seguridad():
    """Activar el segundo factor. Llega quien ya está dentro o quien está obligado a ponerlo para entrar."""
    from .sesion import abrir
    ident, estado = (g.usuario["id"] if g.usuario else en_la_puerta()), 200
    if not ident:
        return redirect(url_for("sesion.entrar"))
    if activo(ident):
        return render_template("seguridad.html", activo=True) if g.usuario else redirect(url_for("factor.pedir"))
    s = nuevo_secreto(ident)
    if request.method == "POST":
        estado = intentar(ident, request.form.get("codigo", ""), "activar segundo factor")
        if estado == 200:
            nuevos = ["-".join(secrets.token_hex(2) for _ in range(4)) for _ in range(RECUPERACION)]
            with transaccion(ident) as con:
                con.execute("UPDATE segundo_factor SET activado = now() WHERE usuario_id = %s", (ident,))
                con.execute("DELETE FROM codigos_recuperacion WHERE usuario_id = %s", (ident,))
                con.cursor().executemany("INSERT INTO codigos_recuperacion (usuario_id, huella) VALUES (%s, %s)",
                                         [(ident, huella(c)) for c in nuevos])
                con.execute("SELECT cerrar_sesiones()")         # las abiertas antes, sin código, dejan de valer
            abrir(ident)
            return render_template("seguridad.html", codigos=nuevos)
        avisar(estado)
    enlace = f"otpauth://totp/BrokenPC:{s['correo']}?secret={s['secreto']}&issuer=BrokenPC"
    dibujo = Markup(segno.make(enlace, error="m").svg_inline(scale=5, border=3, dark="#000", light="#fff"))
    clave = " ".join(s["secreto"][i:i + 4] for i in range(0, len(s["secreto"]), 4))
    return render_template("seguridad.html", dibujo=dibujo, clave=clave), estado


@bp.post("/seguridad/quitar")
def quitar():
    if not g.usuario:
        return redirect(url_for("sesion.entrar"))
    if current_app.config["DOBLE_FACTOR"]:
        abort(403)
    estado = intentar(g.usuario["id"], request.form.get("codigo", ""), "quitar segundo factor")
    if estado == 200:
        with transaccion(g.usuario["id"]) as con:
            con.execute("DELETE FROM segundo_factor WHERE usuario_id = %s", (g.usuario["id"],))
            con.execute("DELETE FROM codigos_recuperacion WHERE usuario_id = %s", (g.usuario["id"],))
        flash("Segundo factor quitado.", "bien")
    else:
        avisar(estado)
    return redirect(url_for("factor.seguridad"))
