-- Lo que un cliente pide desde la web. No es una venta: se anota cuando la responsable lo aprueba
CREATE TABLE encargos (
    id         integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nombre     text NOT NULL,
    correo     text NOT NULL,
    articulo   text NOT NULL,
    unidades   integer NOT NULL CHECK (unidades BETWEEN 1 AND 20),
    mensaje    text NOT NULL DEFAULT '',
    estado     text NOT NULL DEFAULT 'por servir' CHECK (estado IN ('por servir', 'servido', 'anulado')),
    creado     timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE encargos ENABLE ROW LEVEL SECURITY;
CREATE POLICY solo_responsable ON encargos TO crm_app USING (es_responsable()) WITH CHECK (es_responsable());
GRANT SELECT, INSERT ON encargos TO crm_app;
GRANT UPDATE (estado) ON encargos TO crm_app;

-- Última vuelta del vigilante de Moria y estado del servidor. Una fila por hora del vigilante
CREATE TABLE vigilancia (
    momento     timestamptz PRIMARY KEY,
    gravedad    text NOT NULL CHECK (gravedad IN ('ninguna', 'baja', 'media', 'alta')),
    lineas      integer NOT NULL CHECK (lineas >= 0),
    resumen     text NOT NULL,
    horas       numeric(8,1) NOT NULL CHECK (horas >= 0),
    disco       integer NOT NULL CHECK (disco BETWEEN 0 AND 100),
    memoria     integer NOT NULL CHECK (memoria BETWEEN 0 AND 100),
    servicios   text[] NOT NULL,
    recibido    timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE vigilancia ENABLE ROW LEVEL SECURITY;
CREATE POLICY solo_responsable ON vigilancia TO crm_app USING (es_responsable()) WITH CHECK (es_responsable());
GRANT SELECT, INSERT ON vigilancia TO crm_app;
GRANT UPDATE (disco, memoria, servicios, recibido) ON vigilancia TO crm_app;
