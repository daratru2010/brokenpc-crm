"""Indicador de riesgo de abandono en la ficha."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest


@pytest.fixture
def servicio(monkeypatch):
    """Servicio de mentira que guarda lo que recibe."""
    recibido, respuesta = [], {"probabilidad": 0.62, "version": 3}

    class Manejador(BaseHTTPRequestHandler):
        def do_POST(self):
            recibido.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(respuesta).encode())

        def log_message(self, *_):
            pass

    s = HTTPServer(("127.0.0.1", 0), Manejador)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setenv("RIESGO_URL", f"http://127.0.0.1:{s.server_port}")
    yield recibido, respuesta
    s.shutdown()


def cliente(dueno, nombre):
    return dueno.execute("SELECT id FROM clientes WHERE nombre = %s", (nombre,)).fetchone()[0]


def test_la_ficha_ensena_el_riesgo_y_solo_salen_cinco_datos(dueno, entrar, servicio):
    recibido, _ = servicio
    ident = cliente(dueno, "Panadería La Espiga")
    dueno.execute("UPDATE clientes SET cliente_desde = current_date - 400 WHERE id = %s", (ident,))
    dueno.execute("UPDATE notas SET creada = now() - interval '100 days' WHERE cliente_id = %s", (ident,))
    dueno.execute("UPDATE incidencias SET creada = now() - interval '40 days' WHERE cliente_id = %s", (ident,))
    html = entrar("marcos").get(f"/clientes/{ident}").text
    assert "Riesgo de abandono" in html and "62 %" in html and "alto" in html
    assert "no decide nada" in html
    assert set(recibido[0]) == {"antiguedad_meses", "notas", "dias_sin_contacto", "sector", "estado"}
    assert recibido[0]["dias_sin_contacto"] == 40 and recibido[0]["antiguedad_meses"] == 13
    assert "Espiga" not in json.dumps(recibido)


def test_sin_servicio_la_ficha_se_abre_igual(dueno, entrar, monkeypatch):
    monkeypatch.setenv("RIESGO_URL", "http://127.0.0.1:9")
    r = entrar("marcos").get(f"/clientes/{cliente(dueno, 'Panadería La Espiga')}")
    assert r.status_code == 200 and "Riesgo de abandono" not in r.text


@pytest.mark.parametrize("mala", [{"probabilidad": 7, "version": 1}, {"probabilidad": "x"}, {}])
def test_una_respuesta_rara_no_se_ensena(dueno, entrar, servicio, mala):
    servicio[1].clear()
    servicio[1].update(mala)
    r = entrar("marcos").get(f"/clientes/{cliente(dueno, 'Panadería La Espiga')}")
    assert r.status_code == 200 and "Riesgo de abandono" not in r.text


def test_un_cliente_inactivo_no_se_puntua(dueno, entrar, servicio):
    entrar("noa").get(f"/clientes/{cliente(dueno, 'Gestoría Alameda')}")
    assert servicio[0] == []


def test_sector_y_fecha_se_editan_y_se_validan(dueno, entrar):
    ident = cliente(dueno, "Panadería La Espiga")
    base = {"nombre": "Panadería La Espiga", "correo": "", "telefono": "", "estado": "activo"}
    n = entrar("marcos")
    ruta = f"/clientes/{ident}/editar"
    assert n.enviar(ruta, **base, sector="comercio", cliente_desde="2024-02-01").status_code == 302
    fila = dueno.execute("SELECT sector, cliente_desde::text FROM clientes WHERE id = %s", (ident,)).fetchone()
    assert fila == ("comercio", "2024-02-01")
    assert n.enviar(ruta, **base, sector="minería").status_code == 422
    for fecha in ("2999-01-01", "0001-01-01", "ayer"):
        assert n.enviar(ruta, **base, cliente_desde=fecha).status_code == 422
