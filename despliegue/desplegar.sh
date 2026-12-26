#!/bin/bash
# Despliega una versión del CRM en este equipo y vuelve a la anterior si no arranca.
# Uso: desplegar.sh <archivo.tar de git archive> <versión>
# Variables: BASE (~/pi5-crm), PROYECTO (pi5-crm), PUERTO (8090)
# Solo toca la carpeta BASE y el proyecto de Compose PROYECTO. No usa sudo.
set -euo pipefail
umask 077
paquete=$1 version=$2
BASE=${BASE:-$HOME/pi5-crm} PROYECTO=${PROYECTO:-pi5-crm} PUERTO=${PUERTO:-8090}
[[ $version =~ ^[0-9a-z.-]{4,40}$ ]] || { echo "versión no válida"; exit 2; }
[[ $PROYECTO == pi5-crm* ]] || { echo "el proyecto debe empezar por pi5-crm"; exit 2; }

compose() {     # compose <versión> órdenes...
    local v=$1; shift
    VERSION_CRM=$v docker compose -p "$PROYECTO" --env-file "$BASE/.env" -f "$BASE/versiones/$v/compose.yaml" "$@" </dev/null
}
arrancar() { compose "$1" up -d --wait --wait-timeout 120 2>&1 | tail -3; }

# 1. Comprobaciones, antes de cambiar nada
docker info >/dev/null 2>&1 || { echo "Docker no responde sin sudo"; exit 3; }
libre=$(awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo)
disco=$(df -Pm "$(dirname "$BASE")" | awk 'NR==2 {print $4}')
[ "$libre" -ge 800 ] || { echo "solo hay $libre MB de memoria disponible"; exit 3; }
[ "$disco" -ge 3000 ] || { echo "solo hay $disco MB de disco libre"; exit 3; }
propios=$(docker ps -q --filter "label=com.docker.compose.project=$PROYECTO" | wc -l)
if [ "$propios" -eq 0 ] && (exec 3<>"/dev/tcp/127.0.0.1/$PUERTO") 2>/dev/null; then
    echo "el puerto $PUERTO lo usa otro programa"; exit 3
fi

# 2. Código y claves. Las claves se crean aquí y no salen del equipo
mkdir -p "$BASE/versiones/$version" "$BASE/copias"
tar -xf "$paquete" -C "$BASE/versiones/$version"
chmod -R a+rX "$BASE/versiones/$version"        # los contenedores leen con otro usuario; BASE sigue cerrada
if [ ! -s "$BASE/.env" ]; then
    if docker volume inspect "${PROYECTO}_datos" >/dev/null 2>&1; then
        echo "hay datos del CRM pero falta $BASE/.env con sus claves"; exit 4
    fi
    for clave in CLAVE_BD_DUENO CLAVE_BD_APP FLASK_SECRET_KEY; do
        echo "$clave=$(od -An -N32 -tx1 /dev/urandom | tr -d ' \n')"
    done > "$BASE/.env.nuevo"
    echo "CLAVE_DEMO=$(od -An -N6 -tx1 /dev/urandom | tr -d ' \n')" >> "$BASE/.env.nuevo"
    echo "PUERTO_CRM=$PUERTO" >> "$BASE/.env.nuevo"
    mv "$BASE/.env.nuevo" "$BASE/.env"
fi
anterior=$(cat "$BASE/actual" 2>/dev/null || true)

# 3. Copia de la base de datos si ya hay una versión en marcha
if [ -n "$anterior" ] && [ -n "$(compose "$anterior" ps -q --status running bd)" ]; then
    compose "$anterior" exec -T bd pg_dump -U crm_dueno -d crm | gzip > "$BASE/copias/$(date +%Y%m%d-%H%M%S).sql.gz"
    ls -1t "$BASE"/copias/*.sql.gz | tail -n +4 | xargs -r rm --
    echo "COPIA hecha"
fi

# 4. Imagen y migraciones con la versión anterior todavía atendiendo
compose "$version" build -q
if [ -n "$anterior" ] && ! salida=$(compose "$version" run --rm --no-deps -T preparar 2>&1); then
    grep -E 'Error|error|psycopg' <<<"$salida" | tail -2
    echo "MIGRACION FALLIDA: sigue la versión $anterior, sin cortes"
    exit 5
fi

# 5. Cambio de versión, con vuelta atrás
if ! arrancar "$version"; then
    compose "$version" logs --no-log-prefix --tail 40 web 2>&1 | grep -E 'Error' | tail -1 || true
    if [ -n "$anterior" ] && [ "$anterior" != "$version" ]; then
        arrancar "$anterior" && echo "VUELTA ATRAS: $version no arranca, vuelve $anterior"
    else
        echo "NO ARRANCA y no hay versión anterior"
    fi
    exit 6
fi
echo "$version" > "$BASE/actual"

# 6. Se conservan la versión actual y la anterior
for v in $(ls -1 "$BASE/versiones"); do
    [ "$v" = "$version" ] || [ "$v" = "${anterior:-$version}" ] && continue
    rm -rf "${BASE:?}/versiones/$v"
    docker image rm "pi5-crm:$v" >/dev/null 2>&1 || true
done
echo "DESPLEGADA $version"
