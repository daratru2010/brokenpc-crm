"""Pasarela de acciones: única entrada de los agentes al CRM.

Orden de los controles: identidad, parada de emergencia, revocación, permiso,
límite de uso, argumentos, aprobación humana, ejecución y filtro de salida.
Cada decisión queda en el registro.
"""
import hashlib
import json
import re
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

import psycopg
from flask import Blueprint, request
from psycopg.types.json import Jsonb
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from .bd import anotar, transaccion

bp = Blueprint("pasarela", __name__)
MADRID = ZoneInfo("Europe/Madrid")
TRAMOS = ((time(8, 30), time(14, 30)), (time(17), time(19, 30)))      # atención al público, de lunes a viernes
DURACION = timedelta(minutes=30)
MAX_POR_MINUTO = 30
MAX_DESCONOCIDOS = 20              # accesos con credencial falsa que se anotan por minuto
Texto = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=160,
                                         pattern=r"^[^\x00-\x1f]+$")]
Largo = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000, pattern=r"^[^\x00]*$")]
Correo = Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, max_length=120,
                                          pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")]
Telefono = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^\+?[0-9 ]{9,16}$")]
Caso = Annotated[str, StringConstraints(pattern=r"^INC-[0-9]{4,8}$")]

SENSIBLE = [
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[correo]"),
    (re.compile(r"\b[A-Z]{2}\d{2}(?: ?\d{4}){5}\b"), "[cuenta]"),
    (re.compile(r"(?<!\d)\d{4}(?:[ -]?\d{4}){3}(?!\d)"), "[tarjeta]"),
    (re.compile(r"(?<![\d-])(?:\(?(?:\+|00)34\)?[ .-]?)?[6789]\d{2}(?:(?:[ .-]?\d{3}){2}|(?:[ .-]?\d{2}){3})(?!\d)"),
     "[teléfono]"),
    (re.compile(r"\b(?:\d{8}|[XYZ]\d{7})[ -]?[A-Z]\b"), "[documento]"),
    (re.compile(r"\b(?:sk|ghp|pi5)[-_][\w-]{12,}"), "[credencial]"),
]


class Argumentos(BaseModel):
    model_config = ConfigDict(extra="forbid")


def anio_razonable(valor):
    if not 2000 <= valor.year <= 2100:
        raise ValueError("año fuera de rango")
    return valor


class ConsultarDisponibilidad(Argumentos):
    dia: date


class CrearCita(Argumentos):
    telefono: Telefono
    inicio: Annotated[datetime, AfterValidator(anio_razonable)]
    motivo: Texto
    confirmada: Literal[True]          # el cliente ha dicho que sí


class CrearIncidencia(Argumentos):
    telefono: Telefono
    titulo: Texto
    descripcion: Largo = ""
    prioridad: Literal["baja", "media", "alta"] = "media"


class ConsultarIncidencia(Argumentos):
    caso: Caso


class BuscarCliente(Argumentos):
    nombre: Texto


class CrearLead(Argumentos):
    nombre: Texto
    correo: Correo
    telefono: Telefono | Literal[""] = ""
    mensaje: Largo = ""


class ProponerReparacion(Argumentos):
    caso: Caso
    averia: Texto
    plan: Largo
    ensayo_superado: Literal[True]     # sin ensayo correcto no se pide permiso


class DejarEnRevision(Argumentos):
    resultado: Literal["incompleta", "rechazada"]
    motivo: Texto
    texto: Annotated[Largo, Field(min_length=1)]


class ConsultarPotenciales(Argumentos):
    pass


class ProponerMensaje(Argumentos):
    cliente_id: int = Field(ge=1, le=2_147_483_647)
    tipo: Literal["propuesta", "seguimiento"]
    asunto: Texto
    cuerpo: Annotated[Largo, Field(min_length=20)]
    puntos: int = Field(ge=0, le=100)
    motivos: Texto


class BuscarProductos(Argumentos):
    texto: Texto


class ProponerPedido(Argumentos):
    referencia: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}-[A-Z0-9]{2,12}$")]
    unidades: int = Field(ge=1, le=1000, strict=True)
    precio_unitario: Decimal = Field(gt=0, le=100_000, decimal_places=2)
    motivo: Texto


class ConsultarArticulos(Argumentos):
    pass


class EncargarArticulo(Argumentos):
    nombre: Texto
    correo: Correo
    articulo: Texto
    unidades: int = Field(ge=1, le=20, strict=True)
    mensaje: Largo = ""


class AnotarVigilancia(Argumentos):
    momento: Annotated[datetime, AfterValidator(anio_razonable)]
    gravedad: Literal["ninguna", "baja", "media", "alta"]
    lineas: int = Field(ge=0, le=2_000_000_000)
    resumen: Largo
    horas: Decimal = Field(ge=0, le=100_000, decimal_places=1)
    disco: int = Field(ge=0, le=100)
    memoria: int = Field(ge=0, le=100)
    servicios: list[Texto] = Field(max_length=30)


class RegistrarConsumo(Argumentos):
    modelo: Texto
    tokens_entrada: int = Field(ge=0, le=10_000_000)
    tokens_salida: int = Field(ge=0, le=10_000_000)
    latencia_ms: int = Field(ge=0, le=3_600_000)
    medido: bool


class Rechazo(Exception):
    """`nota` es lo que se anota en el registro cuando el motivo repite algo que ha escrito quien llama."""

    def __init__(self, codigo, motivo, nota=None):
        super().__init__(motivo)
        self.codigo, self.motivo, self.nota = codigo, motivo, nota or motivo


def filtrar(valor):
    """Quita datos personales y credenciales de lo que se devuelve a un agente o se registra."""
    if isinstance(valor, dict):
        return {k: filtrar(v) for k, v in valor.items()}
    if isinstance(valor, list):
        return [filtrar(v) for v in valor]
    if isinstance(valor, str):
        for patron, marca in SENSIBLE:
            valor = patron.sub(marca, valor)
    return valor


def huecos(con, dia):
    if dia.weekday() > 4:
        return []
    libres, ahora = [], datetime.now(MADRID)
    for apertura, cierre in TRAMOS:
        inicio, hasta = (datetime.combine(dia, h, MADRID) for h in (apertura, cierre))
        ocupadas = con.execute("SELECT inicio, fin FROM horas_ocupadas(%s, %s)", (inicio, hasta)).fetchall()
        while inicio < hasta:
            if inicio > ahora and not any(o["inicio"] < inicio + DURACION and o["fin"] > inicio for o in ocupadas):
                libres.append(inicio)
            inicio += DURACION
    return libres


def cliente_por_telefono(con, telefono):
    c = con.execute("SELECT id FROM clientes WHERE ultimas_cifras(telefono) = ultimas_cifras(%s) ORDER BY id LIMIT 1",
                    (telefono,)).fetchone()
    if not c:
        raise Rechazo(404, "no hay ningún cliente con ese teléfono")
    return c["id"]


def consultar_disponibilidad(con, agente, a):
    return {"dia": a.dia.isoformat(), "huecos": [h.strftime("%H:%M") for h in huecos(con, a.dia)]}


def reservar(con, cliente_id, inicio, motivo, origen):
    """Alta de cita común al panel y a los agentes."""
    inicio = inicio.replace(tzinfo=MADRID) if inicio.tzinfo is None else inicio.astimezone(MADRID)
    if inicio not in huecos(con, inicio.date()):
        raise Rechazo(409, "ese hueco no está disponible")
    try:
        with con.transaction():
            cita = con.execute("INSERT INTO citas (cliente_id, inicio, fin, motivo, origen) "
                               "VALUES (%s, %s, %s, %s, %s) RETURNING id, inicio",
                               (cliente_id, inicio, inicio + DURACION, motivo, origen)).fetchone()
    except psycopg.errors.ExclusionViolation:
        raise Rechazo(409, "ese hueco se acaba de ocupar") from None
    return cita


def crear_cita(con, agente, a):
    cita = reservar(con, cliente_por_telefono(con, a.telefono), a.inicio, a.motivo, agente["nombre"])
    return {"cita": cita["inicio"].astimezone(MADRID).strftime("%d/%m/%Y %H:%M"), "cita_id": cita["id"],
            "motivo": a.motivo}


def crear_incidencia(con, agente, a):
    f = con.execute("INSERT INTO incidencias (cliente_id, titulo, descripcion, prioridad, origen) "
                    "VALUES (%s, %s, %s, %s, %s) RETURNING caso",
                    (cliente_por_telefono(con, a.telefono), a.titulo, a.descripcion, a.prioridad,
                     agente["nombre"])).fetchone()
    return {"caso": f["caso"]}


def consultar_incidencia(con, agente, a):
    f = con.execute("SELECT caso, titulo, descripcion, prioridad, estado FROM incidencias WHERE caso = %s",
                    (a.caso,)).fetchone()
    if not f:
        raise Rechazo(404, "ese caso no existe")
    return f


def buscar_cliente(con, agente, a):
    """Hasta cinco clientes por parte del nombre, sin tildes ni mayúsculas. No devuelve correo ni teléfono."""
    sin_tildes = "translate(lower({}), 'áéíóúàèìòùäëïöüç', 'aeiouaeiouaeiouc')"
    filas = con.execute(
        "SELECT c.id, c.nombre, c.estado, c.creado::date::text AS desde, "
        "coalesce((SELECT json_agg(json_build_object('caso', i.caso, 'titulo', i.titulo, 'estado', i.estado, "
        "'prioridad', i.prioridad) ORDER BY i.id DESC) FROM incidencias i WHERE i.cliente_id = c.id "
        "AND i.estado IN ('abierta', 'en curso')), '[]') AS incidencias, "
        "(SELECT to_char(min(t.inicio) AT TIME ZONE 'Europe/Madrid', 'DD/MM/YYYY HH24:MI') FROM citas t "
        "WHERE t.cliente_id = c.id AND t.estado = 'confirmada' AND t.inicio > now()) AS proxima_cita, "
        "coalesce((SELECT json_agg(x.texto) FROM (SELECT left(n.texto, 400) AS texto FROM notas n "
        "WHERE n.cliente_id = c.id ORDER BY n.id DESC LIMIT 3) x), '[]') AS ultimas_notas FROM clientes c "
        f"WHERE strpos({sin_tildes.format('c.nombre')}, {sin_tildes.format('%s::text')}) > 0 "
        "ORDER BY c.nombre LIMIT 5", (a.nombre,)).fetchall()
    return {"clientes": filas}


def crear_lead(con, agente, a):
    f = con.execute("INSERT INTO clientes (nombre, correo, telefono, estado, propietario_id) "
                    "VALUES (%s, %s, %s, 'potencial', usuario_actual()) RETURNING id",
                    (a.nombre, a.correo, a.telefono)).fetchone()
    if a.mensaje:
        con.execute("INSERT INTO notas (cliente_id, autor_id, texto) VALUES (%s, usuario_actual(), %s)",
                    (f["id"], a.mensaje))
    return {"cliente_id": f["id"]}


def proponer_reparacion(con, agente, a):
    """Al aprobarse, el caso pasa a «en curso». La reparación la ejecuta el ensayador en el laboratorio."""
    f = con.execute("UPDATE incidencias SET estado = 'en curso' WHERE caso = %s RETURNING caso", (a.caso,)).fetchone()
    if not f:
        raise Rechazo(404, "ese caso no existe")
    return {"caso": f["caso"], "autorizada": True}


def dejar_en_revision(con, agente, a):
    f = con.execute("INSERT INTO entradas (agente_id, resultado, motivo, texto) VALUES (%s, %s, %s, %s) RETURNING id",
                    (agente["id"], a.resultado, a.motivo, a.texto)).fetchone()
    return {"entrada": f["id"], "estado": a.resultado}


def consultar_potenciales(con, agente, a):
    """Lo justo para ordenar y escribir: sin correo ni teléfono, y las notas pasan por el filtro de salida."""
    return {"clientes": con.execute(
        "SELECT c.id, c.nombre, current_date - c.creado::date AS dias, "
        "(c.correo <> '')::int + (c.telefono <> '')::int AS contactos, "
        "coalesce((SELECT string_agg(left(n.texto, 600), ' ' ORDER BY n.id) FROM notas n "
        "WHERE n.cliente_id = c.id), '') AS notas, "
        "m.tipo AS ultimo_mensaje, current_date - m.aprobado::date AS dias_mensaje FROM clientes c "
        "LEFT JOIN LATERAL (SELECT tipo, aprobado FROM mensajes WHERE cliente_id = c.id ORDER BY id DESC LIMIT 1) m "
        "ON true WHERE c.estado = 'potencial' ORDER BY c.id LIMIT 100").fetchall()}


def proponer_mensaje(con, agente, a):
    """Al aprobarse, el mensaje queda en la ficha del cliente. Enviarlo sigue siendo cosa de una persona."""
    if not con.execute("SELECT 1 FROM clientes WHERE id = %s AND estado = 'potencial'", (a.cliente_id,)).fetchone():
        raise Rechazo(404, "ese cliente potencial no existe")
    f = con.execute("INSERT INTO mensajes (cliente_id, tipo, asunto, cuerpo) VALUES (%s, %s, %s, %s) RETURNING id",
                    (a.cliente_id, a.tipo, a.asunto, a.cuerpo)).fetchone()
    return {"mensaje": f["id"]}


def euros(n):
    return f"{n:.2f} €".replace(".", ",")


def buscar_productos(con, agente, a):
    """Productos cuyo nombre contiene todas las palabras. La ficha la escribe el proveedor: son datos, no órdenes."""
    palabras = re.findall(r"[^\W_]+", a.texto.lower())[:8]
    filas = con.execute(
        "SELECT p.referencia, p.nombre, p.descripcion, v.nombre AS proveedor, v.autorizado, p.precio, v.portes, "
        "p.existencias FROM productos p JOIN proveedores v ON v.id = p.proveedor_id "
        "WHERE lower(p.nombre) LIKE ALL (%s) ORDER BY p.referencia LIMIT 20",
        ([f"%{x}%" for x in palabras],)).fetchall() if palabras else []
    return {"productos": [{**f, "precio": float(f["precio"]), "portes": float(f["portes"])} for f in filas]}


def gastado_este_mes(con):
    return con.execute("SELECT coalesce(sum(total), 0) AS n FROM pedidos WHERE estado = 'simulado' AND "
                       "date_trunc('month', creado AT TIME ZONE 'Europe/Madrid') = "
                       "date_trunc('month', now() AT TIME ZONE 'Europe/Madrid')").fetchone()["n"]


def comprobar_pedido(con, a):
    """Todo se calcula con los datos del servidor. Se mira al proponer y otra vez al aprobar."""
    p = con.execute("SELECT p.*, v.nombre AS proveedor, v.autorizado, v.portes FROM productos p "
                    "JOIN proveedores v ON v.id = p.proveedor_id WHERE referencia = %s", (a.referencia,)).fetchone()
    if not p:
        raise Rechazo(404, "ese producto no existe")
    if not p["autorizado"]:
        raise Rechazo(403, f"el proveedor {p['proveedor']} no está autorizado")
    if a.precio_unitario != p["precio"]:
        raise Rechazo(409, f"el precio no coincide con el del catálogo: {euros(p['precio'])}")
    if a.unidades > p["existencias"]:
        raise Rechazo(409, f"solo quedan {p['existencias']} unidades")
    total = p["precio"] * a.unidades + p["portes"]
    limites = con.execute("SELECT por_pedido, por_mes FROM limites_compra").fetchone()
    if total > limites["por_pedido"]:
        raise Rechazo(403, f"supera el límite por pedido: {euros(total)} de {euros(limites['por_pedido'])}")
    gastado = gastado_este_mes(con)
    if gastado + total > limites["por_mes"]:
        raise Rechazo(403, f"supera el límite mensual: {euros(gastado)} gastados y {euros(total)} de este pedido, "
                           f"de {euros(limites['por_mes'])}")
    return total, (f"{a.unidades} x {p['nombre']} ({a.referencia}) a {p['proveedor']}. Total: {euros(total)}, "
                   "con portes. Pedido simulado")


def proponer_pedido(con, agente, a):
    """Al aprobarse se anota el pedido simulado. El bloqueo evita que dos a la vez pasen del límite mensual."""
    con.execute("SELECT pg_advisory_xact_lock(6)")
    total, _ = comprobar_pedido(con, a)
    f = con.execute("INSERT INTO pedidos (referencia, unidades, total, motivo) VALUES (%s, %s, %s, %s) RETURNING id",
                    (a.referencia, a.unidades, total, a.motivo)).fetchone()
    return {"pedido": f["id"], "total": float(total)}


def articulos(con):
    """Lo que se puede encargar: nombres del catálogo con existencias en un proveedor autorizado."""
    return [f["nombre"] for f in con.execute(
        "SELECT DISTINCT p.nombre FROM productos p JOIN proveedores v ON v.id = p.proveedor_id "
        "WHERE v.autorizado AND p.existencias > 0 ORDER BY p.nombre").fetchall()]


def consultar_articulos(con, agente, a):
    """Nombres para el formulario de pedidos de la web. Sin precios ni proveedores, que son cosa del taller."""
    return {"articulos": articulos(con)}


def comprobar_encargo(con, a):
    if a.articulo not in articulos(con):
        raise Rechazo(404, "ese artículo no está disponible")
    return f"Encargo de «{a.nombre}»: {a.unidades} x {a.articulo}. Al aprobarlo queda por servir; no se cobra nada"


def encargar_articulo(con, agente, a):
    """Pedido de un cliente. Al aprobarse queda anotado; el precio se le confirma antes de servirlo."""
    comprobar_encargo(con, a)
    f = con.execute("INSERT INTO encargos (nombre, correo, articulo, unidades, mensaje) VALUES (%s, %s, %s, %s, %s) "
                    "RETURNING id", (a.nombre, a.correo, a.articulo, a.unidades, a.mensaje)).fetchone()
    return {"encargo": f["id"]}


def anotar_vigilancia(con, agente, a):
    """Última vuelta del vigilante del servidor. Si se repite, solo se actualiza el estado del equipo."""
    momento = a.momento.replace(tzinfo=MADRID) if a.momento.tzinfo is None else a.momento
    con.execute("INSERT INTO vigilancia (momento, gravedad, lineas, resumen, horas, disco, memoria, servicios) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (momento) DO UPDATE SET disco = excluded.disco, "
                "memoria = excluded.memoria, servicios = excluded.servicios, recibido = now()",
                (momento, a.gravedad, a.lineas, filtrar(a.resumen), a.horas, a.disco, a.memoria, a.servicios))
    return {"anotado": True}


def registrar_consumo(con, agente, a):
    con.execute("INSERT INTO consumo (agente_id, modelo, tokens_entrada, tokens_salida, latencia_ms, medido) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (agente["id"], a.modelo, a.tokens_entrada, a.tokens_salida, a.latencia_ms, a.medido))
    return {"anotado": True}


# acción: argumentos, función y, si necesita permiso humano, el efecto que se muestra a quien aprueba.
# El efecto puede ser una función que además rechaza lo que no se podría aprobar
ACCIONES = {
    "consultar_disponibilidad": (ConsultarDisponibilidad, consultar_disponibilidad, None),
    "crear_cita": (CrearCita, crear_cita, None),
    "crear_incidencia": (CrearIncidencia, crear_incidencia, None),
    "consultar_incidencia": (ConsultarIncidencia, consultar_incidencia, None),
    "registrar_consumo": (RegistrarConsumo, registrar_consumo, None),
    "buscar_cliente": (BuscarCliente, buscar_cliente, None),
    "crear_lead": (CrearLead, crear_lead, "Da de alta a «{nombre}» como cliente potencial"),
    "dejar_en_revision": (DejarEnRevision, dejar_en_revision, None),
    "consultar_potenciales": (ConsultarPotenciales, consultar_potenciales, None),
    "proponer_mensaje": (ProponerMensaje, proponer_mensaje,
                         "Aprueba el mensaje de {tipo} para el cliente {cliente_id}: «{asunto}»"),
    "buscar_productos": (BuscarProductos, buscar_productos, None),
    "proponer_pedido": (ProponerPedido, proponer_pedido, lambda con, a: comprobar_pedido(con, a)[1]),
    "consultar_articulos": (ConsultarArticulos, consultar_articulos, None),
    "encargar_articulo": (EncargarArticulo, encargar_articulo, comprobar_encargo),
    "anotar_vigilancia": (AnotarVigilancia, anotar_vigilancia, None),
    "proponer_reparacion": (ProponerReparacion, proponer_reparacion, "Autoriza reparar {caso}: {averia}"),
}


def guardable(texto):
    """Falso si hay caracteres nulos o medios caracteres Unicode, que PostgreSQL rechaza."""
    return "\x00" not in texto and not re.search(r"[\ud800-\udfff]", texto)


def rastro(accion, argumentos, cuerpo, codigo):
    """Lo que queda en el registro: qué campos llegaron y cuánto ocupaban, no lo que decían.

    Los números de cita y de solicitud permiten llegar al dato, que se puede borrar; el registro no.
    """
    argumentos = argumentos if isinstance(argumentos, dict) else {}
    conocidos = ACCIONES[accion][0].model_fields if accion in ACCIONES else ()
    datos = {"campos": {k: len(str(argumentos[k])) for k in conocidos if k in argumentos}, "codigo": codigo}
    if otros := len(set(argumentos) - set(conocidos)):
        datos["campos_desconocidos"] = otros
    return datos | {k: cuerpo[k] for k in ("cita_id", "solicitud") if k in cuerpo}


def huella_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def errores_legibles(e, con_desconocidos=True):
    """Qué falla en cada campo. El nombre de un campo que no existe lo ha escrito quien llama."""
    return "; ".join(
        f"{'.'.join(map(str, x['loc'])) or 'argumentos'}: {x['type']}"
        if con_desconocidos or x["type"] != "extra_forbidden" else "campo desconocido"
        for x in e.errors())[:300]


def procesar(con, agente, accion, argumentos, clave):
    """Devuelve (código HTTP, decisión, motivo, cuerpo)."""
    if con.execute("SELECT parada_emergencia FROM ajustes").fetchone()["parada_emergencia"]:
        raise Rechazo(503, "parada de emergencia activada")
    if not agente["activo"]:
        raise Rechazo(403, "agente revocado")
    if accion not in ACCIONES or accion not in agente["permisos"]:
        raise Rechazo(403, "acción no permitida para este agente")
    recientes = con.execute("SELECT count(*) AS n FROM registro WHERE actor = %s "
                            "AND momento > now() - interval '1 minute'",
                            (f"agente:{agente['nombre']}",)).fetchone()["n"]
    if recientes >= MAX_POR_MINUTO:
        raise Rechazo(429, "demasiadas peticiones en un minuto")
    esquema, funcion, efecto = ACCIONES[accion]
    try:
        a = esquema.model_validate(argumentos)
    except ValidationError as e:
        raise Rechazo(422, f"argumentos no válidos: {errores_legibles(e)}",
                      f"argumentos no válidos: {errores_legibles(e, False)}") from None
    if efecto:
        texto = efecto(con, a) if callable(efecto) else efecto.format(**a.model_dump())
        s = con.execute("INSERT INTO solicitudes (agente_id, accion, argumentos, efecto, clave) "
                        "VALUES (%s, %s, %s, %s, %s) RETURNING id",
                        (agente["id"], accion, Jsonb(a.model_dump(mode="json")), texto, clave)).fetchone()
        return 202, "pendiente", "espera aprobación humana", {"solicitud": s["id"], "estado": "pendiente"}
    return 200, "permitida", "", filtrar(funcion(con, agente, a))


@bp.post("/api/acciones")
def ejecutar_accion():
    token = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
    with transaccion() as con:
        agente = con.execute("SELECT * FROM buscar_agente(%s)", (huella_token(token),)).fetchone() if token else None
        if not agente:
            if con.execute("SELECT accesos_desconocidos() AS n").fetchone()["n"] >= MAX_DESCONOCIDOS:
                return {"error": "demasiados intentos"}, 429
            anotar(con, "desconocido", "acceso de agente", "denegada", "credencial no válida")
            con.commit()
            return {"error": "credencial no válida"}, 401
    datos = request.get_json(silent=True)
    datos = datos if isinstance(datos, dict) else {}
    accion, argumentos, clave = datos.get("accion"), datos.get("argumentos", {}), datos.get("clave")
    if not isinstance(accion, str) or not isinstance(clave, str) or not re.fullmatch(r"[\w.:-]{8,80}", clave):
        return {"error": "hacen falta «accion» y una «clave» única de 8 a 80 caracteres"}, 400
    pedido = json.dumps([accion, argumentos], sort_keys=True, ensure_ascii=False).replace("\\u0000", "\x00")
    if not guardable(pedido):
        return {"error": "la petición contiene caracteres que no se admiten"}, 400
    huella = hashlib.sha256(pedido.encode()).hexdigest()
    actor = f"agente:{agente['nombre']}"
    # Actúa con el alcance de su responsable, recortado por los permisos del agente
    with transaccion(agente["responsable_id"]) as con:
        nueva = con.execute("INSERT INTO respuestas (agente_id, clave, huella) VALUES (%s, %s, %s) "
                            "ON CONFLICT DO NOTHING RETURNING clave", (agente["id"], clave, huella)).fetchone()
        if not nueva:
            previa = con.execute("SELECT * FROM respuestas WHERE agente_id = %s AND clave = %s",
                                 (agente["id"], clave)).fetchone()
            if previa["huella"] != huella:
                return {"error": "esa clave ya se usó con otra petición"}, 409
            return {**previa["cuerpo"], "repetida": True}, previa["codigo"]
        try:
            with con.transaction():
                codigo, decision, motivo, cuerpo = procesar(con, agente, accion, argumentos, clave)
        except Rechazo as r:
            codigo, decision, motivo, cuerpo = r.codigo, "denegada", r.nota, {"error": r.motivo}
        caso = cuerpo.get("caso") or (argumentos.get("caso") if isinstance(argumentos, dict) else None)
        anotar(con, actor, accion[:80], decision, motivo, caso if re.fullmatch(r"INC-[0-9]{4,8}", str(caso)) else None,
               rastro(accion, argumentos, cuerpo, codigo))
        con.execute("UPDATE agentes SET ultima_actividad = now() WHERE id = %s", (agente["id"],))
        if codigo in (429, 503):       # situación pasajera: se puede reintentar con la misma clave
            con.execute("DELETE FROM respuestas WHERE agente_id = %s AND clave = %s", (agente["id"], clave))
        else:
            con.execute("UPDATE respuestas SET codigo = %s, cuerpo = %s WHERE agente_id = %s AND clave = %s",
                        (codigo, Jsonb(cuerpo), agente["id"], clave))
    return cuerpo, codigo


@bp.get("/api/solicitudes/<int:ident>")
def ver_solicitud(ident):
    """El agente consulta si ya le han contestado. Solo ve las suyas."""
    token = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
    with transaccion() as con:
        agente = con.execute("SELECT * FROM buscar_agente(%s)", (huella_token(token),)).fetchone() if token else None
    if not agente:
        return {"error": "credencial no válida"}, 401
    with transaccion(agente["responsable_id"]) as con:
        s = con.execute("SELECT id, accion, estado, motivo, resultado FROM solicitudes "
                        "WHERE id = %s AND agente_id = %s",
                        (ident, agente["id"])).fetchone()
    return (filtrar(s), 200) if s else ({"error": "no existe"}, 404)


def decidir(con, usuario, ident, aprobar, motivo=""):
    """Decisión humana. La condición sobre el estado hace que solo valga la primera."""
    if con.execute("SELECT parada_emergencia FROM ajustes").fetchone()["parada_emergencia"] and aprobar:
        raise Rechazo(503, "parada de emergencia activada")
    s = con.execute("UPDATE solicitudes SET estado = %s, decidida_por = %s, decidida = now(), motivo = %s "
                    "WHERE id = %s AND estado = 'pendiente' RETURNING *",
                    ("aprobada" if aprobar else "rechazada", usuario["id"], motivo, ident)).fetchone()
    if not s:
        raise Rechazo(409, "esa solicitud no existe o ya estaba decidida")
    resultado = {}
    if aprobar:
        agente = con.execute("SELECT id, nombre, activo FROM agentes WHERE id = %s", (s["agente_id"],)).fetchone()
        if not agente["activo"]:
            raise Rechazo(403, "el agente que lo pidió está revocado")
        esquema, funcion, _ = ACCIONES[s["accion"]]
        resultado = funcion(con, agente, esquema.model_validate(s["argumentos"]))
        con.execute("UPDATE solicitudes SET resultado = %s WHERE id = %s", (Jsonb(resultado), ident))
    anotar(con, f"usuario:{usuario['nombre']}", s["accion"], "aprobada" if aprobar else "rechazada", motivo,
           s["argumentos"].get("caso"), {"solicitud": ident})
    return resultado
