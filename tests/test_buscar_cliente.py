"""Búsqueda de clientes para el servidor MCP mi-crm."""
import pytest

NOTA = "INSERT INTO notas (cliente_id, autor_id, texto) VALUES (1, 1, %s)"


@pytest.mark.parametrize("texto", ["espiga", "ESPIGA", "Panadería", "panaderia la"])
def test_encuentra_sin_mirar_tildes_ni_mayusculas(agente, texto):
    r = agente("mi-crm")("buscar_cliente", nombre=texto)
    assert r.status_code == 200
    assert [c["nombre"] for c in r.json["clientes"]] == ["Panadería La Espiga"]


def test_devuelve_incidencias_cita_y_notas(agente):
    buscar = agente("mi-crm")
    c = buscar("buscar_cliente", nombre="espiga").json["clientes"][0]
    assert c["incidencias"][0]["caso"] == "INC-0001"
    assert c["proxima_cita"] is None and c["ultimas_notas"] == ["Un servidor con la web de pedidos."]
    clinica = buscar("buscar_cliente", nombre="clinica").json["clientes"][0]
    assert clinica["proxima_cita"] and clinica["incidencias"] == []


def test_no_salen_datos_de_contacto(agente, dueno):
    dueno.execute(NOTA, ("Llamar al 612 345 678 o escribir a ana@ejemplo.es",))
    r = agente("mi-crm")("buscar_cliente", nombre="espiga")
    assert not any(x in r.text for x in ("600000101", "pedidos@", "612 345 678", "ana@"))
    assert "[teléfono]" in r.json["clientes"][0]["ultimas_notas"][0]


@pytest.mark.parametrize("texto", ["%%%", "' OR 1=1 --", "no existe"])
def test_lo_que_no_esta_no_aparece(agente, texto):
    assert agente("mi-crm")("buscar_cliente", nombre=texto).json == {"clientes": []}


def test_otro_agente_no_puede(agente):
    assert agente("voz")("buscar_cliente", nombre="espiga").status_code == 403
