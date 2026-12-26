# Plan del CRM

Mini-CRM de BrokenPC Solutions, empresa ficticia de soporte informático. Es también el punto por el que pasan todas las acciones de los agentes de la PI-5.

## Fases

1. Esquema, permisos por fila y semilla.
2. Sesión, clientes, notas, incidencias y citas.
3. Pasarela de acciones para agentes: credencial, permisos, validación, aprobación, registro y filtro de salida.
4. Panel de control.
5. Una función por TDD y corrección de un fallo con su prueba.

## Modelo de datos

```mermaid
erDiagram
    usuarios ||--o{ clientes : lleva
    clientes ||--o{ notas : tiene
    clientes ||--o{ incidencias : tiene
    clientes ||--o{ citas : tiene
    usuarios ||--o{ agentes : responde_de
    agentes ||--o{ solicitudes : pide
    usuarios ||--o{ solicitudes : decide
    agentes ||--o{ consumo : gasta
```

`registro` guarda cada decisión y no se puede modificar. `respuestas` evita que repetir una petición repita su efecto. `ajustes` guarda la parada de emergencia.

## Quién ve qué

| Rol | Clientes y lo que cuelga de ellos | Panel de la IA |
|---|---|---|
| recepcion, tecnico | Solo los suyos | No |
| responsable | Todos | Sí |
