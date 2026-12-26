CREATE TABLE usuarios (
    id          integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    correo      text NOT NULL UNIQUE CHECK (correo = lower(correo)),
    nombre      text NOT NULL,
    rol         text NOT NULL CHECK (rol IN ('recepcion', 'tecnico', 'responsable')),
    clave_hash  text NOT NULL,
    activo      boolean NOT NULL DEFAULT true
);

CREATE TABLE clientes (
    id              integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nombre          text NOT NULL CHECK (length(nombre) BETWEEN 2 AND 120),
    correo          text NOT NULL DEFAULT '',
    telefono        text NOT NULL DEFAULT '',
    estado          text NOT NULL DEFAULT 'potencial' CHECK (estado IN ('potencial', 'activo', 'inactivo')),
    propietario_id  integer NOT NULL REFERENCES usuarios,
    creado          timestamptz NOT NULL DEFAULT now(),
    modificado      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON clientes (propietario_id);

CREATE TABLE notas (
    id          integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    cliente_id  integer NOT NULL REFERENCES clientes ON DELETE CASCADE,
    autor_id    integer NOT NULL REFERENCES usuarios,
    texto       text NOT NULL CHECK (length(texto) BETWEEN 1 AND 2000),
    creada      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON notas (cliente_id);

CREATE TABLE incidencias (
    id           integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    caso         text GENERATED ALWAYS AS ('INC-' || lpad(id::text, 4, '0')) STORED UNIQUE,
    cliente_id   integer NOT NULL REFERENCES clientes ON DELETE CASCADE,
    titulo       text NOT NULL CHECK (length(titulo) BETWEEN 3 AND 160),
    descripcion  text NOT NULL DEFAULT '',
    prioridad    text NOT NULL DEFAULT 'media' CHECK (prioridad IN ('baja', 'media', 'alta')),
    estado       text NOT NULL DEFAULT 'abierta' CHECK (estado IN ('abierta', 'en curso', 'resuelta', 'no resuelta')),
    origen       text NOT NULL DEFAULT 'crm',
    creada       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON incidencias (cliente_id);

CREATE TABLE citas (
    id          integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    cliente_id  integer NOT NULL REFERENCES clientes ON DELETE CASCADE,
    inicio      timestamptz NOT NULL,
    fin         timestamptz NOT NULL,
    motivo      text NOT NULL CHECK (length(motivo) BETWEEN 3 AND 200),
    estado      text NOT NULL DEFAULT 'confirmada' CHECK (estado IN ('confirmada', 'anulada')),
    origen      text NOT NULL DEFAULT 'crm',
    CHECK (fin > inicio),
    -- La base de datos impide dos citas a la vez aunque lleguen juntas
    CONSTRAINT citas_sin_solape EXCLUDE USING gist (tstzrange(inicio, fin) WITH &&) WHERE (estado = 'confirmada')
);

CREATE TABLE agentes (
    id                integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nombre            text NOT NULL UNIQUE,
    descripcion       text NOT NULL DEFAULT '',
    permisos          text[] NOT NULL DEFAULT '{}',
    responsable_id    integer NOT NULL REFERENCES usuarios,
    token_hash        text UNIQUE,
    activo            boolean NOT NULL DEFAULT true,
    ultima_actividad  timestamptz
);

CREATE TABLE ajustes (
    unico              boolean PRIMARY KEY DEFAULT true CHECK (unico),
    parada_emergencia  boolean NOT NULL DEFAULT false
);
INSERT INTO ajustes DEFAULT VALUES;

CREATE TABLE solicitudes (
    id            integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    agente_id     integer NOT NULL REFERENCES agentes,
    accion        text NOT NULL,
    argumentos    jsonb NOT NULL,
    efecto        text NOT NULL,
    clave         text NOT NULL,
    estado        text NOT NULL DEFAULT 'pendiente' CHECK (estado IN ('pendiente', 'aprobada', 'rechazada')),
    creada        timestamptz NOT NULL DEFAULT now(),
    decidida_por  integer REFERENCES usuarios,
    decidida      timestamptz,
    motivo        text NOT NULL DEFAULT '',
    resultado     jsonb,
    CHECK ((estado = 'pendiente') = (decidida_por IS NULL))
);

-- Una respuesta por agente y clave: repetir una petición no repite su efecto
CREATE TABLE respuestas (
    agente_id  integer NOT NULL REFERENCES agentes,
    clave      text NOT NULL,
    huella     text NOT NULL,
    codigo     integer,
    cuerpo     jsonb,
    creada     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (agente_id, clave)
);

CREATE TABLE registro (
    id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    momento   timestamptz NOT NULL DEFAULT now(),
    actor     text NOT NULL,
    accion    text NOT NULL,
    decision  text NOT NULL,
    motivo    text NOT NULL DEFAULT '',
    caso      text,
    datos     jsonb NOT NULL DEFAULT '{}'
);
CREATE INDEX ON registro (actor, momento);

CREATE TABLE consumo (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    momento          timestamptz NOT NULL DEFAULT now(),
    agente_id        integer NOT NULL REFERENCES agentes,
    modelo           text NOT NULL,
    tokens_entrada   integer NOT NULL CHECK (tokens_entrada >= 0),
    tokens_salida    integer NOT NULL CHECK (tokens_salida >= 0),
    latencia_ms      integer NOT NULL CHECK (latencia_ms >= 0),
    medido           boolean NOT NULL
);
