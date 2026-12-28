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
RECUPERACION, MAX_FALLOS, MAX_DIARIO = 8, 5, 20


def codigo(secreto, paso):
    resumen = hmac.new(base64.b32decode(secreto), paso.to_bytes(8, "big"), hashlib.sha1).digest()
    i = resumen[-1] & 15
    return f"{(int.from_bytes(resumen[i:i + 4], 'big') & 0x7FFFFFFF) % 10**6:06d}"


def huella(texto):
    """Los códigos de recuperación llevan 64 bits al azar: no hace falta una función lenta."""
    return hashlib.sha256(texto.replace("-", "").encode()).hexdigest()


def secreto_de(semilla):
    """El secreto no está en la base de datos: con una copia de ella no se pueden generar códigos."""
    clave = current_app.config["SECRET_KEY"].encode()
    return base64.b32encode(hmac.new(clave, b"totp:" + semilla.encode(), hashlib.sha256).digest()[:20]).decode()


def contador(correo):
    """Los fallos que llegan de Internet cuentan aparte: nadie de fuera puede bloquear la entrada desde el taller."""
    return ("exterior:" if current_app.config["EXTERIOR"] else "") + correo


def bloqueado(con, correo):
    """Demasiados fallos recientes. El cerrojo pone en fila los intentos de una cuenta: a la vez no pasa ninguno."""
    con.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ("acceso:" + contador(correo),))
    return con.execute("SELECT fallos_recientes(%s) AS n", (contador(correo),)).fetchone()["n"] >= MAX_FALLOS


def comprobar(con, ident, escrito, alta=None):
    """Gasta un código de la aplicación o de recuperación. Cada uno sirve una vez, aunque lleguen dos a la vez.

    Con «alta» solo vale el código de la aplicación, y solo si el secreto es el que se enseñó en ese intento.
    """
    escrito = "".join(escrito.lower().split())[:40]
    f = con.execute("SELECT semilla, intento, activado FROM segundo_factor WHERE usuario_id = %s FOR UPDATE",
                    (ident,)).fetchone()
    if not f or bool(f["activado"]) == bool(alta) or (alta and f["intento"] != huella(alta)):
        return False
    ahora, secreto = int(time.time()) // PASO, secreto_de(f["semilla"])
    for paso in range(ahora - MARGEN, ahora + MARGEN + 1):
        if hmac.compare_digest(codigo(secreto, paso).encode(), escrito.encode()):
            return con.execute("UPDATE segundo_factor SET ultimo_paso = %s WHERE usuario_id = %s AND ultimo_paso < %s "
                               "RETURNING usuario_id", (paso, ident, paso)).fetchone() is not None
    return not alta and con.execute(
        "UPDATE codigos_recuperacion SET usado = now() WHERE usuario_id = %s AND huella = %s AND usado IS NULL "
        "RETURNING usuario_id", (ident, huella(escrito))).fetchone() is not None


def intentar(ident, escrito, accion, alta=None, al_acertar=None):
    """Código HTTP del intento. Los fallos cuentan con los de la contraseña y se anotan.

    «al_acertar» se ejecuta en la misma transacción: o vale todo, o no vale nada.
    """
    with transaccion(ident) as con:
        cuenta = con.execute("SELECT correo FROM usuarios WHERE id = %s AND activo", (ident,)).fetchone()
        if not cuenta:
            return 401
        correo = cuenta["correo"]
        if bloqueado(con, correo) or \
                con.execute("SELECT fallos_de_codigo(%s) AS n", (contador(correo),)).fetchone()["n"] >= MAX_DIARIO:
            return 429
        bien = comprobar(con, ident, escrito, alta)
        anotar(con, "acceso:" + contador(correo), accion, "permitida" if bien else "denegada")
        if bien and al_acertar:
            al_acertar(con)
    return 200 if bien else 401


def avisar(estado):
    flash("Demasiados intentos. Espera cinco minutos; si sigue igual, prueba mañana." if estado == 429
          else "El código no es correcto.", "error")


def activo(ident):
    with transaccion(ident) as con:
        return con.execute("SELECT 1 FROM segundo_factor WHERE usuario_id = %s AND activado IS NOT NULL",
                           (ident,)).fetchone() is not None


def despues_de_la_clave(ident):
    """La contraseña es correcta: se pide el código, se obliga a activarlo o se entra."""
    from .sesion import abrir
    with transaccion(ident) as con:     # en una sola consulta: si se activa mientras tanto, esta versión ya no vale
        cuenta = con.execute("SELECT sesion, EXISTS (SELECT 1 FROM segundo_factor WHERE usuario_id = u.id "
                             "AND activado IS NOT NULL) AS factor FROM usuarios u WHERE id = %s", (ident,)).fetchone()
    if not cuenta:
        return redirect(url_for("sesion.entrar"))
    con_factor = cuenta["factor"]
    if not con_factor and current_app.config["EXTERIOR"]:
        # Si se pudiera activar desde fuera, con una contraseña robada bastaría para quedarse la cuenta
        flash("Activa primero el segundo factor desde el taller.", "error")
        return redirect(url_for("sesion.entrar"))
    if not con_factor and not current_app.config["DOBLE_FACTOR"]:
        abrir(ident, cuenta["sesion"])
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


def secreto_del_alta(ident, crear):
    """El de este mismo intento o uno nuevo. Si alguien empezó antes con la contraseña, el suyo deja de valer.

    Al enviar el código no se crea otro: cambiaría el dibujo que la persona acaba de escanear.

    No va en la cookie, que está firmada pero se puede leer.
    """
    alta = session.setdefault("alta", secrets.token_urlsafe(24))
    with transaccion(ident) as con:
        cuenta = con.execute("SELECT correo FROM usuarios WHERE id = %s AND activo", (ident,)).fetchone()
        if not cuenta:
            return None
        if crear:
            con.execute("INSERT INTO segundo_factor AS s (usuario_id, semilla, intento) VALUES (%s, %s, %s) "
                        "ON CONFLICT (usuario_id) DO UPDATE SET semilla = excluded.semilla, "
                        "intento = excluded.intento, ultimo_paso = 0 "
                        "WHERE s.activado IS NULL AND s.intento <> excluded.intento",
                        (ident, secrets.token_hex(20), huella(alta)))
        f = con.execute("SELECT semilla FROM segundo_factor WHERE usuario_id = %s AND activado IS NULL "
                        "AND intento = %s", (ident, huella(alta))).fetchone()
    return f and {"correo": cuenta["correo"], "secreto": secreto_de(f["semilla"])}


def cambiar_codigos(con, ident):
    """Ocho códigos de recuperación nuevos. Los anteriores dejan de valer."""
    nuevos = ["-".join(secrets.token_hex(2) for _ in range(4)) for _ in range(RECUPERACION)]
    con.execute("DELETE FROM codigos_recuperacion WHERE usuario_id = %s", (ident,))
    con.cursor().executemany("INSERT INTO codigos_recuperacion (usuario_id, huella) VALUES (%s, %s)",
                             [(ident, huella(c)) for c in nuevos])
    return nuevos


@bp.route("/seguridad", methods=["GET", "POST"])
def seguridad():
    """Activar el segundo factor. Llega quien ya está dentro o quien está obligado a ponerlo para entrar."""
    from .sesion import abrir
    puerta, estado, nuevos = en_la_puerta(), 200, []
    ident = g.usuario["id"] if g.usuario else puerta
    if not ident:
        return redirect(url_for("sesion.entrar"))
    if current_app.config["EXTERIOR"]:
        abort(404)
    if activo(ident):
        return render_template("seguridad.html", activo=True) if g.usuario else redirect(url_for("factor.pedir"))
    if puerta != ident:                 # una sesión abierta no basta: puede ser un equipo desatendido
        return render_template("seguridad.html", pedir_clave=True)
    s = secreto_del_alta(ident, crear=request.method == "GET")
    if not s and request.method == "POST":
        flash("Se ha empezado otra activación de esta cuenta. Escanea el dibujo nuevo; si no has sido tú, avisa.",
              "error")
        return redirect(url_for("factor.seguridad"))
    if not s:
        session.clear()
        return redirect(url_for("sesion.entrar"))
    if request.method == "POST":
        def activar(con):
            con.execute("UPDATE segundo_factor SET activado = now() WHERE usuario_id = %s", (ident,))
            nuevos.extend(cambiar_codigos(con, ident))
            con.execute("SELECT cerrar_sesiones()")         # las abiertas antes, sin código, dejan de valer

        estado = intentar(ident, request.form.get("codigo", ""), "activar segundo factor", session["alta"], activar)
        if estado == 200:
            abrir(ident)
            return render_template("seguridad.html", codigos=nuevos)
        avisar(estado)
    enlace = f"otpauth://totp/BrokenPC:{s['correo']}?secret={s['secreto']}&issuer=BrokenPC"
    dibujo = Markup(segno.make(enlace, error="m").svg_inline(scale=5, border=3, dark="#000", light="#fff"))
    clave = " ".join(s["secreto"][i:i + 4] for i in range(0, len(s["secreto"]), 4))
    return render_template("seguridad.html", dibujo=dibujo, clave=clave), estado


@bp.post("/seguridad/clave")
def confirmar_clave():
    """Quien ya está dentro repite la contraseña antes de activar el segundo factor."""
    from .sesion import comprobar_clave
    if not g.usuario:
        return redirect(url_for("sesion.entrar"))
    if current_app.config["EXTERIOR"]:
        abort(404)
    with transaccion(g.usuario["id"]) as con:
        correo = con.execute("SELECT correo FROM usuarios WHERE id = %s", (g.usuario["id"],)).fetchone()["correo"]
    estado, _ = comprobar_clave(correo, request.form.get("clave", ""), "confirmar contraseña")
    if estado == 200:
        session.update(pendiente=g.usuario["id"], hasta=int(time.time()) + ESPERA)
    else:
        flash("Demasiados intentos. Espera cinco minutos." if estado == 429 else "La contraseña no es correcta.",
              "error")
    return redirect(url_for("factor.seguridad"))


@bp.post("/seguridad/codigos")
def otros_codigos():
    """Códigos de recuperación nuevos, a cambio de un código válido."""
    if not g.usuario:
        return redirect(url_for("sesion.entrar"))
    ident, nuevos = g.usuario["id"], []
    estado = intentar(ident, request.form.get("codigo", ""), "códigos nuevos del segundo factor",
                      al_acertar=lambda con: nuevos.extend(cambiar_codigos(con, ident)))
    if estado == 200:
        return render_template("seguridad.html", codigos=nuevos)
    avisar(estado)
    return redirect(url_for("factor.seguridad"))


@bp.post("/seguridad/movil")
def cambiar_movil():
    """Móvil nuevo, perdido o robado: con la contraseña y un código, también de recuperación, se empieza de cero."""
    from .sesion import comprobar_clave
    if not g.usuario:
        return redirect(url_for("sesion.entrar"))
    if current_app.config["EXTERIOR"]:
        abort(404)
    ident = g.usuario["id"]
    with transaccion(ident) as con:
        correo = con.execute("SELECT correo FROM usuarios WHERE id = %s", (ident,)).fetchone()["correo"]

    def soltar(con):
        borrar(con, ident)
        con.execute("SELECT cerrar_sesiones()")

    estado, _ = comprobar_clave(correo, request.form.get("clave", ""), "confirmar contraseña")
    if estado == 200:
        estado = intentar(ident, request.form.get("codigo", ""), "cambiar el móvil del segundo factor",
                          al_acertar=soltar)
    if estado == 200:
        session.clear()
        session.update(pendiente=ident, hasta=int(time.time()) + ESPERA)
    elif estado == 429:
        avisar(estado)
    else:
        flash("La contraseña o el código no son correctos.", "error")
    return redirect(url_for("factor.seguridad"))


def borrar(con, ident):
    con.execute("DELETE FROM segundo_factor WHERE usuario_id = %s", (ident,))
    con.execute("DELETE FROM codigos_recuperacion WHERE usuario_id = %s", (ident,))


@bp.post("/seguridad/quitar")
def quitar():
    if not g.usuario:
        return redirect(url_for("sesion.entrar"))
    if current_app.config["DOBLE_FACTOR"]:
        abort(403)
    ident = g.usuario["id"]
    estado = intentar(ident, request.form.get("codigo", ""), "quitar segundo factor",
                      al_acertar=lambda con: borrar(con, ident))
    if estado == 200:
        flash("Segundo factor quitado.", "bien")
    else:
        avisar(estado)
    return redirect(url_for("factor.seguridad"))


def reiniciar(con, correo):
    """Para quien ha perdido el móvil y los códigos. Se usa desde la consola, con el rol dueño."""
    cuenta = con.execute("SELECT id FROM usuarios WHERE correo = %s", (correo,)).fetchone()
    if not cuenta:
        raise ValueError("ese usuario no existe")
    borrar(con, cuenta[0])
    con.execute("UPDATE usuarios SET sesion = sesion + 1 WHERE id = %s", (cuenta[0],))
    anotar(con, "consola", "reiniciar segundo factor", "permitida", correo)
    return f"{correo}: tendrá que activar el segundo factor otra vez"
