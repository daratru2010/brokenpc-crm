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

## Validación y despliegue

`bash ci/validar.sh todo` pasa el lint, las pruebas, el escaneo de dependencias (pip-audit), el de secretos en todo el historial (gitleaks) y el de la imagen (Trivy). También comprueba que el contenedor no es root, que está sano y que la imagen no lleva claves. GitHub Actions ejecuta lo mismo en cada PR y en `main`.

`despliegue/desplegar.sh` instala una versión en un servidor con Docker, sin sudo:

1. Comprueba memoria, disco y puerto antes de cambiar nada.
2. Crea las claves en el propio servidor la primera vez.
3. Guarda una copia de la base de datos y aplica las migraciones con la versión anterior en marcha.
4. Cambia de versión. Si la nueva no arranca, vuelve sola a la anterior.

Volver atrás una versión no deshace las migraciones: tienen que ser compatibles con la versión anterior. Para eso está la copia.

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
| `crm/agentes.py` | Alta de agentes y emisión de sus credenciales |
| `.claude/agents/` | Subagentes de Claude Code: coordinador, desarrollo, pruebas y revisión |
| `crm/documentar.py`, `docs/` | Documentación de la API, generada del código |
| `crm/preparar.py` | Migraciones y datos ficticios; se puede repetir |

## Seguridad

- La aplicación entra con `crm_app`, que no es dueño de las tablas ni puede saltarse las políticas. En cada transacción se indica el usuario y PostgreSQL decide qué filas existen.
- El registro solo admite altas. De cada petición guarda qué campos llegaron y su longitud, no lo que decían.
- El contenedor web no es root, tiene el sistema de archivos en solo lectura y publica el puerto solo en 127.0.0.1. PostgreSQL no publica ninguno.
- Las claves están en `.env`, que no se versiona.
- Segundo factor con aplicación de autenticación (TOTP) y ocho códigos de recuperación. Con `CRM_DOBLE_FACTOR=1` es obligatorio, como en la copia pública. El secreto se deriva de `FLASK_SECRET_KEY`: con una copia de la base de datos no se generan códigos, y si esa clave cambia hay que activarlo otra vez, desde «Cambiar de móvil» con un código de recuperación.
- Para dejar la demostración como al principio: `python -m crm.limpiar_demo --si`, con el rol dueño. Conserva cuentas, credenciales y registro.
- Si alguien pierde el móvil y los códigos: `python -m crm.reiniciar_factor correo`, con la conexión del rol dueño. También quita el bloqueo diario por códigos fallidos. Queda anotado en el registro.
- `docker compose --profile exterior up -d` abre una segunda puerta en 127.0.0.1:8091 para publicarla con HTTPS: exige el segundo factor, no deja activarlo ni cambiarlo desde fuera, no tiene API y sus intentos fallidos no bloquean la entrada interior.
- Las migraciones se aplican antes de publicar el código que las usa.

Límite conocido: quien pudiera ejecutar SQL arbitrario como `crm_app` podría cambiar el usuario de la transacción. Las políticas protegen de un filtro olvidado en una consulta, no de una inyección SQL; para eso todas las consultas van con parámetros.

## Correcciones a la propuesta de la IA

| Qué hizo mal | Cómo se detectó | Corrección |
|---|---|---|
| No tuvo en cuenta el carácter nulo ni los años extremos: error 500 en la web y en la pasarela | Peticiones con valores extremos, antes de la entrega | Prueba que lo reproduce (`fallo-rojo`) y arreglo (`fallo-verde`) |
| Buscaba clientes por teléfono comparando en cada sitio de una forma | Al programar el aviso de repetidos | Una sola función en la base de datos, `ultimas_cifras` |
| Dejaba `pip` en la imagen final, con cinco avisos altos en sus bibliotecas internas | Escaneo con Trivy | Se desinstala: la web no lo necesita |

## Historia de las pruebas

| Etiqueta | Qué demuestra |
|---|---|
| `tdd-rojo` | La prueba del aviso de cliente repetido existe y falla |
| `tdd-verde` | El aviso está programado y la prueba pasa |
| `fallo-rojo` | El error 500 se reproduce |
| `fallo-verde` | El error está corregido |
