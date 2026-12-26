-- La aplicación entra como crm_app, que no es dueño de nada. En cada transacción
-- indica qué usuario actúa (app.usuario); el rol se lee siempre de la tabla.

CREATE FUNCTION usuario_actual() RETURNS integer LANGUAGE sql STABLE AS
$$ SELECT nullif(current_setting('app.usuario', true), '')::integer $$;

CREATE FUNCTION es_responsable() RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS
$$ SELECT EXISTS (SELECT 1 FROM usuarios WHERE id = usuario_actual() AND activo AND rol = 'responsable') $$;

CREATE FUNCTION usuario_activo() RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS
$$ SELECT EXISTS (SELECT 1 FROM usuarios WHERE id = usuario_actual() AND activo) $$;

-- Únicas vías para leer un hash: hace falta conocer el correo o el token completos
CREATE FUNCTION buscar_acceso(p_correo text) RETURNS TABLE (id integer, clave_hash text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS
$$ SELECT id, clave_hash FROM usuarios WHERE correo = lower(p_correo) AND activo $$;

CREATE FUNCTION buscar_agente(p_hash text)
RETURNS TABLE (id integer, nombre text, permisos text[], responsable_id integer, activo boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS
$$ SELECT id, nombre, permisos, responsable_id, activo FROM agentes WHERE token_hash = p_hash $$;

ALTER TABLE clientes ENABLE ROW LEVEL SECURITY;
ALTER TABLE clientes FORCE ROW LEVEL SECURITY;
CREATE POLICY clientes_propios ON clientes TO crm_app
    USING (usuario_activo() AND (propietario_id = usuario_actual() OR es_responsable()))
    WITH CHECK (usuario_activo() AND (propietario_id = usuario_actual() OR es_responsable()));

-- Lo que cuelga de un cliente se ve si se ve el cliente: la subconsulta aplica su política
DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['notas', 'incidencias', 'citas'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('CREATE POLICY %I ON %I TO crm_app USING (cliente_id IN (SELECT id FROM clientes))
                        WITH CHECK (cliente_id IN (SELECT id FROM clientes))', t || '_de_clientes_visibles', t);
    END LOOP;
END $$;

-- El dueño gestiona migraciones y semilla
DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['clientes', 'notas', 'incidencias', 'citas'] LOOP
        EXECUTE format('CREATE POLICY dueno ON %I TO crm_dueno USING (true) WITH CHECK (true)', t);
    END LOOP;
END $$;

-- Huecos ocupados de toda la agenda, sin decir de quién son
CREATE FUNCTION horas_ocupadas(p_desde timestamptz, p_hasta timestamptz) RETURNS TABLE (inicio timestamptz, fin timestamptz)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS
$$ SELECT inicio, fin FROM citas WHERE estado = 'confirmada' AND inicio < p_hasta AND fin > p_desde $$;

REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA public FROM PUBLIC;
GRANT EXECUTE ON FUNCTION usuario_actual(), es_responsable(), usuario_activo(), buscar_acceso(text),
    buscar_agente(text), horas_ocupadas(timestamptz, timestamptz) TO crm_app;

GRANT SELECT (id, correo, nombre, rol, activo) ON usuarios TO crm_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON clientes TO crm_app;
GRANT SELECT, INSERT ON notas TO crm_app;
GRANT SELECT, INSERT ON incidencias, citas TO crm_app;
GRANT UPDATE (estado) ON incidencias, citas TO crm_app;
GRANT SELECT (id, nombre, descripcion, permisos, responsable_id, activo, ultima_actividad) ON agentes TO crm_app;
GRANT UPDATE (activo, ultima_actividad) ON agentes TO crm_app;
GRANT SELECT, UPDATE (parada_emergencia) ON ajustes TO crm_app;
GRANT SELECT, INSERT ON solicitudes TO crm_app;
GRANT UPDATE (estado, decidida_por, decidida, motivo, resultado) ON solicitudes TO crm_app;
GRANT SELECT, INSERT, DELETE ON respuestas TO crm_app;
GRANT UPDATE (codigo, cuerpo) ON respuestas TO crm_app;
GRANT SELECT, INSERT ON consumo TO crm_app;
GRANT SELECT, INSERT ON registro TO crm_app;      -- sin UPDATE ni DELETE: solo se añade

-- Agentes, parada, aprobaciones y registro: solo el responsable, también en la base de datos
ALTER TABLE agentes ENABLE ROW LEVEL SECURITY;
CREATE POLICY ver ON agentes FOR SELECT TO crm_app USING (usuario_activo());
CREATE POLICY cambiar ON agentes FOR UPDATE TO crm_app USING (es_responsable());
ALTER TABLE ajustes ENABLE ROW LEVEL SECURITY;
CREATE POLICY ver ON ajustes FOR SELECT TO crm_app USING (true);
CREATE POLICY cambiar ON ajustes FOR UPDATE TO crm_app USING (es_responsable());
ALTER TABLE solicitudes ENABLE ROW LEVEL SECURITY;
CREATE POLICY responsable ON solicitudes TO crm_app USING (es_responsable()) WITH CHECK (es_responsable());
ALTER TABLE consumo ENABLE ROW LEVEL SECURITY;
CREATE POLICY responsable ON consumo TO crm_app USING (es_responsable()) WITH CHECK (es_responsable());
ALTER TABLE registro ENABLE ROW LEVEL SECURITY;
CREATE POLICY ver ON registro FOR SELECT TO crm_app USING (es_responsable());
CREATE POLICY anotar ON registro FOR INSERT TO crm_app WITH CHECK (true);

-- El límite de intentos se consulta antes de saber quién entra
CREATE FUNCTION fallos_recientes(p_correo text) RETURNS bigint
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS
$$ SELECT count(*) FROM registro WHERE actor = 'acceso:' || p_correo AND decision = 'denegada'
   AND momento > now() - interval '5 minutes' $$;
REVOKE EXECUTE ON FUNCTION fallos_recientes(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION fallos_recientes(text) TO crm_app;
