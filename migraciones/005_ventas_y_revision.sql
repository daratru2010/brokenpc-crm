-- Solicitudes que la automatización no puede dar por buenas: las mira una persona
CREATE TABLE entradas (
    id            integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    agente_id     integer NOT NULL REFERENCES agentes,
    resultado     text NOT NULL CHECK (resultado IN ('incompleta', 'rechazada')),
    motivo        text NOT NULL,
    texto         text NOT NULL,
    creada        timestamptz NOT NULL DEFAULT now(),
    atendida_por  integer REFERENCES usuarios,
    atendida      timestamptz
);

-- Mensajes a clientes ya aprobados. El CRM no los envía
CREATE TABLE mensajes (
    id          integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    cliente_id  integer NOT NULL REFERENCES clientes ON DELETE CASCADE,
    tipo        text NOT NULL CHECK (tipo IN ('propuesta', 'seguimiento')),
    asunto      text NOT NULL,
    cuerpo      text NOT NULL,
    aprobado    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON mensajes (cliente_id);

ALTER TABLE entradas ENABLE ROW LEVEL SECURITY;
CREATE POLICY recepcion_y_responsable ON entradas TO crm_app
    USING (EXISTS (SELECT 1 FROM usuarios WHERE id = usuario_actual() AND activo AND rol IN ('recepcion', 'responsable')))
    WITH CHECK (EXISTS (SELECT 1 FROM usuarios WHERE id = usuario_actual() AND activo AND rol IN ('recepcion', 'responsable')));
ALTER TABLE mensajes ENABLE ROW LEVEL SECURITY;
CREATE POLICY mensajes_de_clientes_visibles ON mensajes TO crm_app
    USING (cliente_id IN (SELECT id FROM clientes)) WITH CHECK (cliente_id IN (SELECT id FROM clientes));

GRANT SELECT, INSERT ON entradas, mensajes TO crm_app;
GRANT UPDATE (atendida_por, atendida) ON entradas TO crm_app;
