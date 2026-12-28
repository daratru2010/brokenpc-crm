"""Documenta la API a partir de los mismos esquemas que validan las peticiones.

Uso: python -m crm.documentar [carpeta]     escribe openapi.json y api.md en docs/
"""
import json
import sys
from pathlib import Path

from .pasarela import ACCIONES

TIPOS = {"string": "texto", "integer": "entero", "number": "número", "boolean": "sí o no"}
ERRORES = {
    "400": "Falta la acción o la clave, o hay caracteres no admitidos",
    "401": "Credencial no válida",
    "403": "El agente está revocado, no tiene ese permiso o la operación no se admite",
    "404": "El dato pedido no existe",
    "409": "Conflicto: clave repetida con otra petición, hueco ocupado o precio distinto",
    "422": "Argumentos no válidos",
    "429": "Más de 30 peticiones en un minuto",
    "503": "Parada de emergencia activada",
}


def variantes():
    """Una petición por acción. Pydantic pone los tipos compartidos en $defs; aquí se incluyen en su sitio."""
    for nombre, (esquema, funcion, efecto) in ACCIONES.items():
        s = esquema.model_json_schema()
        s.pop("title", None)
        s.pop("$defs", None)
        yield nombre, s, (funcion.__doc__ or "").strip().splitlines(), bool(efecto)


def openapi():
    return {
        "openapi": "3.1.0",
        "info": {"title": "Pasarela del CRM de BrokenPC Solutions", "version": "1.0.0",
                 "description": "Única entrada de los agentes. Empresa y datos ficticios."},
        "servers": [{"url": "http://127.0.0.1:8090"}],
        "components": {"securitySchemes": {"agente": {"type": "http", "scheme": "bearer"}}},
        "security": [{"agente": []}],
        "paths": {
            "/api/acciones": {"post": {
                "summary": "Ejecuta una acción o la deja pendiente de aprobación",
                "requestBody": {"required": True, "content": {"application/json": {"schema": {"oneOf": [
                    {"type": "object", "title": nombre, "required": ["accion", "argumentos", "clave"], "properties": {
                        "accion": {"const": nombre}, "argumentos": s,
                        "clave": {"type": "string", "pattern": r"^[\w.:-]{8,80}$",
                                  "description": "Única por petición: repetirla no repite la operación"}}}
                    for nombre, s, _, _ in variantes()]}}}},
                "responses": {"200": {"description": "Hecho"}, "202": {"description": "Espera aprobación humana"},
                              **{k: {"description": v} for k, v in ERRORES.items()}}}},
            "/api/solicitudes/{id}": {"get": {
                "summary": "Estado de una solicitud propia",
                "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "responses": {"200": {"description": "Estado, motivo y resultado"},
                              "401": {"description": ERRORES["401"]},
                              "404": {"description": "No existe o es de otro agente"}}}},
        },
    }


def tipo(p):
    if "const" in p:
        return f"siempre `{json.dumps(p['const'])}`"
    if "enum" in p:
        return " o ".join(f"`{x}`" for x in p["enum"])
    if "anyOf" in p:
        return "texto o vacío" if {x.get("type") for x in p["anyOf"]} == {"string"} else "número"
    return TIPOS.get(p.get("type"), "texto")


def markdown():
    lineas = [
        "# API de la pasarela", "",
        "Generado por `python -m crm.documentar` con los esquemas que validan cada petición. La versión para máquinas es `openapi.json`.", "", "## Llamada", "", "```bash",  # noqa: E501
        "curl -X POST http://127.0.0.1:8090/api/acciones \\", "  -H \"Authorization: Bearer $CRM_TOKEN\" "
        "-H 'Content-Type: application/json' \\",
        "  -d '" + json.dumps({"accion": "buscar_cliente", "argumentos": {"nombre": "espiga"}, "clave": "ejemplo-0001"})
        + "'", "```", "",
        "Cada agente tiene su credencial y su lista de acciones. `clave` identifica la petición: si se repite, se devuelve la primera respuesta y no se hace dos veces. Los correos, teléfonos, cuentas y credenciales "  # noqa: E501
        "salen tapados.", "", "## Acciones", ""]
    for nombre, s, doc, permiso in variantes():
        lineas += [f"### `{nombre}`", "", *([" ".join(x.strip() for x in doc), ""] if doc else [])]
        if permiso:
            lineas += ["Necesita aprobación humana: responde 202 y el número de solicitud.", ""]
        obligatorios = s.get("required", [])
        if s.get("properties"):
            lineas += ["| Argumento | Tipo | Obligatorio |", "|---|---|---|",
                       *(f"| `{k}` | {tipo(p)} | {'Sí' if k in obligatorios else 'No'} |"
                         for k, p in s["properties"].items()), ""]
        else:
            lineas += ["Sin argumentos.", ""]
    lineas += ["## Consultar una solicitud", "", "`GET /api/solicitudes/{id}` con la misma credencial. Cada agente ve "
               "solo las suyas.", "", "## Respuestas", "", "| Código | Significado |", "|---|---|", "| 200 | Hecho |",
               "| 202 | Espera aprobación humana |", *(f"| {k} | {v} |" for k, v in ERRORES.items())]
    return "\n".join(lineas) + "\n"


def archivos():
    return {"openapi.json": json.dumps(openapi(), ensure_ascii=False, indent=2) + "\n", "api.md": markdown()}


def main():
    carpeta = Path(sys.argv[1] if len(sys.argv) > 1 else "docs")
    carpeta.mkdir(exist_ok=True)
    for nombre, texto in archivos().items():
        (carpeta / nombre).write_text(texto, encoding="utf-8", newline="\n")
        print(carpeta / nombre)


if __name__ == "__main__":
    main()
