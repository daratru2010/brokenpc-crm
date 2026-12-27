#!/bin/bash
# Validación del CRM. La misma en GitHub Actions y en el portátil (WSL).
# Uso: bash ci/validar.sh lint | pruebas | dependencias | secretos | imagen | todo
# Solo necesita Docker. Las herramientas van fijadas por versión o por huella.
set -euo pipefail
cd "$(dirname "$0")/.."
GITLEAKS=ghcr.io/gitleaks/gitleaks@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f   # 8.30.1
TRIVY=ghcr.io/aquasecurity/trivy@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36      # 0.77.0
PIP_AUDIT=2.10.1
COBERTURA=70
export VERSION_CRM=validacion
IMAGEN=pi5-crm:$VERSION_CRM

en_pruebas() {
    local codigo=0
    docker compose -f compose.pruebas.yaml run --build --rm -T pruebas "$@" </dev/null || codigo=$?
    docker compose -f compose.pruebas.yaml down -v --remove-orphans >/dev/null 2>&1
    return $codigo
}
lint() { en_pruebas python -m ruff check --no-cache .; }
# Falla también si las pruebas dejan de recorrer al menos el 70 % del código
pruebas() {
    en_pruebas sh -c "COVERAGE_FILE=/tmp/cobertura python -m pytest -q -p no:cacheprovider --cov=crm --cov-report=term --cov-fail-under=$COBERTURA"
}
dependencias() {
    docker run --rm -v "$PWD/requirements.txt:/r.txt:ro" python:3.13-slim \
        sh -c "pip install -q --root-user-action=ignore --disable-pip-version-check pip-audit==$PIP_AUDIT && pip-audit --progress-spinner off -r /r.txt"
}
secretos() {
    # Todo el historial, no solo los archivos actuales
    docker run --rm -v "$PWD:/repo:ro" -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory \
        -e GIT_CONFIG_VALUE_0='*' "$GITLEAKS" git --no-banner --redact --log-level info /repo
}
imagen() (
    trabajo=$(mktemp -d)
    arriba() { docker compose -p pi5-crm-validacion --env-file "$trabajo/env" "$@"; }
    trap 'arriba down -v >/dev/null 2>&1 || true; rm -rf "$trabajo"' EXIT
    for clave in CLAVE_BD_DUENO CLAVE_BD_APP FLASK_SECRET_KEY CLAVE_DEMO; do
        echo "$clave=$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')"
    done > "$trabajo/env"
    echo "PUERTO_CRM=8093" >> "$trabajo/env"
    arriba up -d --build --wait --quiet-pull 2>&1 | tail -4
    web=$(arriba ps -q web)
    uid=$(docker exec "$web" id -u)
    echo "Usuario del contenedor: uid $uid"
    [ "$uid" -ne 0 ]
    salud=$(docker inspect -f '{{.State.Health.Status}}' "$web")
    echo "Estado de salud: $salud"
    [ "$salud" = healthy ]
    sobrante=$(docker run --rm -u 0 --entrypoint find "$IMAGEN" / -xdev \( -name '.env*' -o -name .git -o -path '/app/tests' \))
    echo "Archivos .env, .git o pruebas dentro de la imagen: ${sobrante:-ninguno}"
    [ -z "$sobrante" ]
    if docker inspect -f '{{json .Config.Env}}' "$IMAGEN" | grep -qE 'CLAVE|SECRET'; then
        echo "La imagen lleva claves en sus variables"; return 1
    fi
    echo "Claves en las variables de la imagen: ninguna"
    docker save -o "$trabajo/imagen.tar" "$IMAGEN"
    docker run --rm -v "$trabajo/imagen.tar:/imagen.tar:ro" -v pi5-trivy:/root/.cache "$TRIVY" image --quiet \
        --input /imagen.tar --scanners vuln --severity HIGH,CRITICAL --ignore-unfixed --exit-code 1 --table-mode summary
    echo "Vulnerabilidades altas o críticas con arreglo publicado: ninguna"
)
# Sin «||»: así «set -e» sigue activo dentro de cada comprobación
paso() { echo "== $1"; "$1"; echo "== $1: correcto"; }

case "${1:-}" in
    lint|pruebas|dependencias|secretos|imagen) paso "$1" ;;
    todo) for p in lint pruebas dependencias secretos imagen; do paso "$p"; done ;;
    *) sed -n '2,4p' "$0"; exit 2 ;;
esac
