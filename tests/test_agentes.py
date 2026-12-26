import secrets

import pytest

from crm.agentes import emitir


def llamar(app, token, accion, **argumentos):
    return app.test_client().post("/api/acciones", headers={"Authorization": f"Bearer {token}"},
                                  json={"accion": accion, "argumentos": argumentos, "clave": secrets.token_hex(8)})


def test_alta_y_renovacion_de_la_credencial(app, dueno):
    viejo = emitir(dueno, "comercial", ["consultar_disponibilidad"], "Atiende solicitudes")
    assert llamar(app, viejo, "consultar_disponibilidad", dia="2027-01-11").status_code == 200
    assert llamar(app, viejo, "crear_lead", nombre="Ana", correo="ana@x.example").status_code == 403
    nuevo = emitir(dueno, "comercial", ["crear_lead"])
    assert llamar(app, viejo, "consultar_disponibilidad", dia="2027-01-11").status_code == 401
    assert llamar(app, nuevo, "consultar_disponibilidad", dia="2027-01-12").status_code == 403
    fila = dueno.execute("SELECT permisos, descripcion, token_hash FROM agentes WHERE nombre = 'comercial'").fetchall()
    assert fila[0][:2] == (["crear_lead"], "Atiende solicitudes") and len(fila) == 1
    assert nuevo not in fila[0][2]


@pytest.mark.parametrize("nombre, permisos", [("Con Espacios", ["crear_lead"]), ("bien", ["borrar_todo"])])
def test_alta_no_valida(dueno, nombre, permisos):
    with pytest.raises(ValueError):
        emitir(dueno, nombre, permisos)
