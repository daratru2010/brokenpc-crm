"""La tarea nocturna solo sube lo que tiene un aviso, y a la menor versión que lo arregla."""
import importlib.util
from pathlib import Path

ruta = Path(__file__).parents[1] / "ci/dependencias.py"
espec = importlib.util.spec_from_file_location("dependencias", ruta)
dependencias = importlib.util.module_from_spec(espec)
espec.loader.exec_module(dependencias)

REQUISITOS = "Flask==3.1.3\npsycopg[binary]==3.3.11\nflask_wtf==1.2.0\n"


def informe(nombre, version, *arreglos):
    return {"dependencies": [{"name": nombre, "version": version,
                              "vulns": [{"id": f"A-{i}", "fix_versions": a} for i, a in enumerate(arreglos)]}]}


def test_sin_avisos_no_cambia_nada():
    assert dependencias.subir(informe("flask", "3.1.3"), REQUISITOS) == (REQUISITOS, [], [])


def test_sube_a_la_menor_version_que_arregla_todos_los_avisos():
    r = informe("psycopg", "3.3.11", ["3.2.99", "3.3.12", "4.0.0"], ["3.10.0", "3.4.0rc1"])
    nuevos, cambios, _ = dependencias.subir(r, REQUISITOS)
    assert "psycopg[binary]==3.10.0\n" in nuevos and "Flask==3.1.3\n" in nuevos
    assert cambios == [("psycopg", "3.3.11", "3.10.0", ["A-0", "A-1"])]


def test_encuentra_el_nombre_aunque_se_escriba_de_otra_forma():
    assert "flask_wtf==1.2.1\n" in dependencias.subir(informe("flask-wtf", "1.2.0", ["1.2.1"]), REQUISITOS)[0]


def test_lo_que_no_sabe_arreglar_lo_dice():
    for r in (informe("flask", "3.1.3", []), informe("jinja2", "3.0.0", ["3.1.0"])):
        nuevos, cambios, sin_arreglo = dependencias.subir(r, REQUISITOS)
        assert nuevos == REQUISITOS and not cambios and len(sin_arreglo) == 1
