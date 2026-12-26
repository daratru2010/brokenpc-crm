#!/bin/sh
# Lo ejecuta PostgreSQL la primera vez. Crea el rol limitado que usa la aplicación.
set -eu
psql -v ON_ERROR_STOP=1 -v clave="$CLAVE_BD_APP" -U "$POSTGRES_USER" -d "$POSTGRES_DB" <<'SQL'
CREATE ROLE crm_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD :'clave';
SQL
