-- Seguridad por filas también en las tablas que se protegían solo con permisos (GRANT).
-- En Supabase, una tabla de «public» sin RLS puede quedar al alcance de su API si alguien le da permiso por error.
-- El número 008 lo usa la rama «devoluciones» y el 009, el segundo factor.
DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['usuarios', 'respuestas', 'proveedores', 'productos', 'limites_compra'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('CREATE POLICY aplicacion ON %I TO crm_app USING (true) WITH CHECK (true)', t);
    END LOOP;
END $$;
-- «migraciones» no tiene política: solo la usa el dueño
ALTER TABLE migraciones ENABLE ROW LEVEL SECURITY;
