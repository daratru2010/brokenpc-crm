-- Devoluciones simuladas de pedidos al proveedor. No hay dinero real
CREATE TABLE devoluciones (
    id         integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    pedido_id  integer NOT NULL REFERENCES pedidos,
    unidades   integer NOT NULL CHECK (unidades > 0),
    motivo     text NOT NULL,
    estado     text NOT NULL DEFAULT 'pedida' CHECK (estado IN ('pedida', 'aceptada', 'rechazada')),
    creada     timestamptz NOT NULL DEFAULT now(),
    resuelta   timestamptz
);

ALTER TABLE devoluciones ENABLE ROW LEVEL SECURITY;
CREATE POLICY solo_responsable ON devoluciones TO crm_app USING (es_responsable()) WITH CHECK (es_responsable());

GRANT SELECT, INSERT ON devoluciones TO crm_app;
GRANT UPDATE (estado, resuelta) ON devoluciones TO crm_app;
