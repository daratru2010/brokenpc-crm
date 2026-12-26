-- Compara teléfonos escritos de distinta forma: +34 600 000 101 y 600000101
CREATE FUNCTION ultimas_cifras(p_telefono text) RETURNS text LANGUAGE sql IMMUTABLE AS
$$ SELECT right(regexp_replace(p_telefono, '\D', '', 'g'), 9) $$;
REVOKE EXECUTE ON FUNCTION ultimas_cifras(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION ultimas_cifras(text) TO crm_app;
CREATE INDEX ON clientes (ultimas_cifras(telefono));
