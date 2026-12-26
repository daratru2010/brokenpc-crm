# CRM de BrokenPC Solutions

Mini-CRM de una empresa ficticia, para la práctica PI-5 de 2.º de ASIR. Daniel Aranda Trujillo.

Gestiona clientes, notas, incidencias y citas. También es la **pasarela** por la que pasan los agentes de IA: ninguno escribe directamente en la base de datos.

## Arrancar

Con Docker Compose. `PI5-C.ps1` hace estos pasos en el portátil; a mano:

```bash
cp .env.example .env      # rellenar las cuatro claves
docker compose up -d --build --wait
```

Se abre en http://127.0.0.1:8090. Usuarios de prueba: `lucia`, `marcos`, `sara` y `noa`, todos `@brokenpc.example`, con la contraseña `CLAVE_DEMO` del `.env`. Lucía es la responsable.

En Windows: `.\crm.ps1 arrancar`, `.\crm.ps1 parar` y `.\crm.ps1 estado`.

## Pruebas

```bash
docker compose -f compose.pruebas.yaml run --build --rm pruebas
docker compose -f compose.pruebas.yaml down -v
```

Usan una base de datos desechable en memoria.

## Arquitectura

```mermaid
flowchart LR
    P[Personas] -- sesión y CSRF --> W[Flask]
    A[Agentes] -- token --> G[Pasarela] --> W
    W -- rol crm_app --> B[(PostgreSQL con RLS)]
    M[Migraciones y semilla] -- rol crm_dueno --> B
```

La pasarela comprueba, en este orden: credencial, parada de emergencia, revocación, permiso, límite de uso, argumentos y aprobación humana. Después ejecuta, oculta datos personales y credenciales en la respuesta y lo anota en el registro.

| Archivo | Contenido |
|---|---|
| `migraciones/` | Esquema, permisos por fila y cambios posteriores |
| `crm/pasarela.py` | Acciones de los agentes y sus controles |
| `crm/clientes.py`, `crm/panel.py` | Páginas del CRM y panel de control |
| `crm/preparar.py` | Migraciones y datos ficticios; se puede repetir |

## Seguridad

- La aplicación entra con `crm_app`, que no es dueño de las tablas ni puede saltarse las políticas. En cada transacción se indica el usuario y PostgreSQL decide qué filas existen.
- El registro solo admite altas.
- El contenedor web no es root, tiene el sistema de archivos en solo lectura y publica el puerto solo en 127.0.0.1. PostgreSQL no publica ninguno.
- Las claves están en `.env`, que no se versiona.

Límite conocido: quien pudiera ejecutar SQL arbitrario como `crm_app` podría cambiar el usuario de la transacción. Las políticas protegen de un filtro olvidado en una consulta, no de una inyección SQL; para eso todas las consultas van con parámetros.

## Correcciones a la propuesta de la IA

| Qué hizo mal | Cómo se detectó | Corrección |
|---|---|---|
| No tuvo en cuenta el carácter nulo ni los años extremos: error 500 en la web y en la pasarela | Peticiones con valores extremos, antes de la entrega | Prueba que lo reproduce (`fallo-rojo`) y arreglo (`fallo-verde`) |
| Buscaba clientes por teléfono comparando en cada sitio de una forma | Al programar el aviso de repetidos | Una sola función en la base de datos, `ultimas_cifras` |

## Historia de las pruebas

| Etiqueta | Qué demuestra |
|---|---|
| `tdd-rojo` | La prueba del aviso de cliente repetido existe y falla |
| `tdd-verde` | El aviso está programado y la prueba pasa |
| `fallo-rojo` | El error 500 se reproduce |
| `fallo-verde` | El error está corregido |
