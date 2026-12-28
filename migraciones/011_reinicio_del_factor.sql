-- Al reiniciar el segundo factor desde la consola, los fallos anteriores dejan de bloquear la cuenta
CREATE OR REPLACE FUNCTION fallos_de_codigo(p_correo text) RETURNS bigint
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS
$$ SELECT count(*) FROM registro WHERE actor = 'acceso:' || p_correo AND decision = 'denegada'
   AND accion LIKE '%segundo factor%'
   AND momento > greatest(now() - interval '1 day', (SELECT max(momento) FROM registro WHERE actor = 'consola'
       AND accion = 'reiniciar segundo factor' AND motivo = replace(p_correo, 'exterior:', ''))) $$;
