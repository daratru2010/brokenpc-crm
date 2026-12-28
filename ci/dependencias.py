#!/usr/bin/env python3
"""Sube en requirements.txt las dependencias con fallos de seguridad conocidos. Solo biblioteca estándar.

Uso: python3 ci/dependencias.py informe-de-pip-audit.json requirements.txt
Escribe los cambios en el archivo y, por la salida, el texto de la PR. Si no hay nada que subir, no escribe nada.
"""
import json
import re
import sys
from pathlib import Path


def version(texto):
    return tuple(int(x) for x in re.findall(r"\d+", texto))


def subir(informe, requisitos):
    """Devuelve los requisitos nuevos y una lista de (paquete, antes, después, avisos)."""
    cambios, sin_arreglo = [], []
    for d in informe["dependencies"]:
        if not d.get("vulns"):
            continue
        actual = version(d["version"])
        # La menor versión que arregla cada aviso; de todas ellas, la mayor. Las versiones previas no cuentan
        arreglos = [min((v for v in x["fix_versions"] if re.fullmatch(r"[\d.]+", v) and version(v) > actual),
                        key=version, default=None) for x in d["vulns"]]
        avisos = [x["id"] for x in d["vulns"]]
        nombre = re.escape(d["name"]).replace(r"\-", "[-_.]")
        linea = re.search(rf"^({nombre}(?:\[[\w,]+\])?)==(\S+)", requisitos, re.M | re.I)
        if None in arreglos or not linea:
            sin_arreglo.append((d["name"], d["version"], avisos))
            continue
        nueva = max(arreglos, key=version)
        requisitos = requisitos[:linea.start()] + f"{linea[1]}=={nueva}" + requisitos[linea.end():]
        cambios.append((d["name"], d["version"], nueva, avisos))
    return requisitos, cambios, sin_arreglo


def texto_pr(cambios, sin_arreglo):
    filas = [f"| {n} | {a} | {b} | {', '.join(ids)} |" for n, a, b, ids in cambios]
    partes = ["Revisión nocturna con pip-audit. Las pruebas han pasado con estas versiones.", "",
              "| Paquete | Antes | Después | Avisos |", "|---|---|---|---|", *filas]
    if sin_arreglo:
        partes += ["", "Sin arreglo automático: " + "; ".join(f"{n} {v} ({', '.join(i)})" for n, v, i in sin_arreglo)]
    return "\n".join([*partes, "", "Antes de integrar, revisa las notas de cada versión."])


def main():
    ruta = Path(sys.argv[2])
    nuevos, cambios, sin_arreglo = subir(json.loads(Path(sys.argv[1]).read_text()), ruta.read_text())
    if cambios:
        ruta.write_text(nuevos)
        print(texto_pr(cambios, sin_arreglo))
    for nombre, v, avisos in sin_arreglo:
        print(f"::warning::{nombre} {v} no tiene arreglo automático: {', '.join(avisos)}", file=sys.stderr)


if __name__ == "__main__":
    main()
