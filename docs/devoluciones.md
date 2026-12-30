# Devoluciones de compras

## Para qué sirve

La responsable pide al proveedor la devolución de unidades ya pedidas.
Es simulado: no se mueve dinero. El importe se calcula al leer la lista; no se guarda.

## Cómo se usa

1. Entra como responsable y abre **Devoluciones** en el menú.
2. En "Pedir una devolución", elige el pedido. Solo salen pedidos simulados de 14 días o menos.
3. Escribe las unidades y el motivo. Pulsa **Pedir devolución**.
4. En la tabla, la devolución queda en `pedida`. Pulsa **Aceptar** o **Rechazar**.

La lista va en páginas de 25, primero las pendientes.
La fecha de resolución se guarda, pero la lista no la muestra.

## Reglas

- El pedido está en `simulado` y se creó hace 14 días o menos.
- Las unidades devueltas, sin contar las rechazadas, no superan las del pedido.
  Se bloquea la fila del pedido: dos peticiones a la vez no se saltan el límite.
- `unidades`: entero de 1 a 9 cifras, mayor que 0.
- `motivo`: se quitan los espacios de los lados y lo que queda tiene entre 5 y 300 caracteres. No se rechaza por llevar espacios.
- Solo se resuelve una devolución en `pedida`. Si no lo está o no existe: 404.
- Si falla una regla al crear, no se guarda nada. Aparece un aviso y vuelves a la lista.
- Importe: `total * unidades / unidades del pedido`, con dos decimales y formato `131,00 €`.
- Al crear o resolver, se añade un apunte en `registro` con decisión `permitida`
  y `datos` con el número de pedido. Al resolver se anota también si se aceptó o se rechazó. Los errores no dejan apunte.

## Rutas

| Ruta | Campos | Respuesta |
|---|---|---|
| `GET /devoluciones` | `pagina`, opcional | 200 con la lista y el formulario |
| `POST /devoluciones` | `pedido`, `unidades`, `motivo` | 302 a la lista. Aviso `error` si falla una regla. 404 si el pedido no existe o no es un número |
| `POST /devoluciones/<id>` | `decision`: `aceptar` o `rechazar` | 302 a la lista. 400 si `decision` no es válida. 404 si no existe o no está en `pedida` |

## Permisos

- Responsable: ve, pide, acepta y rechaza.
- Otros usuarios con sesión (`recepcion`, `tecnico`): 403 en las tres rutas.
- Sin sesión: redirige a `/entrar` (302), como el resto del CRM. El 403 es para quien ha entrado y no es responsable.
- Los formularios llevan `csrf_token`. Sin él, 400.
- Base de datos (`crm_app`): `SELECT` e `INSERT` en `devoluciones`.
  `UPDATE` solo sobre `estado` y `resuelta`. No hay `DELETE`.
  La política `es_responsable()` filtra las filas.

## Cómo se quita

Las migraciones solo avanzan (ver README). Quitar el código no borra la tabla.

1. En `crm/__init__.py`, quita `devoluciones` del import y de la tupla de `register_blueprint`.
2. En `crm/templates/base.html`, quita el enlace `devoluciones.lista`.
3. Borra `crm/devoluciones.py`, `crm/templates/devoluciones.html` y `tests/test_devoluciones.py`.
4. Para borrar la tabla, escribe una migración nueva con `DROP TABLE devoluciones;`.
   Antes, haz copia de la base: se pierden las devoluciones.
   No hace falta borrar `008_devoluciones.sql`.
