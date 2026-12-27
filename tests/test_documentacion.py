"""La documentación de la API no se puede quedar atrás: sale del código y se compara con lo guardado."""
from pathlib import Path

import pytest

from crm.documentar import archivos, openapi
from crm.pasarela import ACCIONES

DOCS = Path(__file__).resolve().parent.parent / "docs"


@pytest.mark.parametrize("nombre", ["openapi.json", "api.md"])
def test_al_dia(nombre):
    assert (DOCS / nombre).read_text(encoding="utf-8") == archivos()[nombre], "ejecuta python -m crm.documentar"


def test_estan_todas_las_acciones():
    cuerpo = openapi()["paths"]["/api/acciones"]["post"]["requestBody"]["content"]["application/json"]["schema"]
    assert [v["title"] for v in cuerpo["oneOf"]] == list(ACCIONES)
