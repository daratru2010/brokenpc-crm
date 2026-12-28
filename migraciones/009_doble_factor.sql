-- Segundo factor: código de una aplicación de autenticación (TOTP) y códigos de recuperación de un solo uso.
-- El número 008 lo usa la rama «devoluciones»
CREATE TABLE segundo_factor (
    usuario_id   integer PRIMARY KEY REFERENCES usuarios ON DELETE CASCADE,
    semilla      text NOT NULL,              -- el secreto sale de ella y de la clave de la aplicación
    intento      text NOT NULL,              -- huella del alta que la pidió: otra sesión no puede aprovecharla
    activado     timestamptz,                -- vacío hasta que se escribe bien el primer código
    ultimo_paso  bigint NOT NULL DEFAULT 0   -- un código ya usado no vale otra vez
);

CREATE TABLE codigos_recuperacion (
    usuario_id  integer NOT NULL REFERENCES usuarios ON DELETE CASCADE,
    huella      text NOT NULL,
    usado       timestamptz,
    PRIMARY KEY (usuario_id, huella)
);

-- Cada persona solo llega a lo suyo, también la responsable
ALTER TABLE segundo_factor ENABLE ROW LEVEL SECURITY;
CREATE POLICY propio ON segundo_factor TO crm_app USING (usuario_id = usuario_actual() AND usuario_activo())
    WITH CHECK (usuario_id = usuario_actual() AND usuario_activo());
ALTER TABLE codigos_recuperacion ENABLE ROW LEVEL SECURITY;
CREATE POLICY propio ON codigos_recuperacion TO crm_app USING (usuario_id = usuario_actual() AND usuario_activo())
    WITH CHECK (usuario_id = usuario_actual() AND usuario_activo());

GRANT SELECT, INSERT, UPDATE, DELETE ON segundo_factor TO crm_app;
GRANT SELECT, INSERT, DELETE ON codigos_recuperacion TO crm_app;
GRANT UPDATE (usado) ON codigos_recuperacion TO crm_app;

-- Quien prueba códigos ya sabe la contraseña: además del límite de cinco minutos tiene uno diario
CREATE FUNCTION fallos_de_codigo(p_correo text) RETURNS bigint
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS
$$ SELECT count(*) FROM registro WHERE actor = 'acceso:' || p_correo AND decision = 'denegada'
   AND accion LIKE '%segundo factor%' AND momento > now() - interval '1 day' $$;
REVOKE EXECUTE ON FUNCTION fallos_de_codigo(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION fallos_de_codigo(text) TO crm_app;
