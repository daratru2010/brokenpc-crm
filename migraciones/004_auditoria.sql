-- Salir invalida las sesiones abiertas, también las copias de la cookie
ALTER TABLE usuarios ADD COLUMN sesion integer NOT NULL DEFAULT 0;
GRANT SELECT (sesion) ON usuarios TO crm_app;

CREATE FUNCTION cerrar_sesiones() RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS
$$ UPDATE usuarios SET sesion = sesion + 1 WHERE id = usuario_actual() $$;

-- Accesos recientes con una credencial que no existe
CREATE FUNCTION accesos_desconocidos() RETURNS bigint LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS
$$ SELECT count(*) FROM registro WHERE actor = 'desconocido' AND momento > now() - interval '1 minute' $$;

REVOKE EXECUTE ON FUNCTION cerrar_sesiones(), accesos_desconocidos() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION cerrar_sesiones(), accesos_desconocidos() TO crm_app;
