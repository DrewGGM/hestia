#!/bin/sh
# Hestia · copia de seguridad del volumen de Hermes: memoria, skills, sesiones, cron y la configuración de
# cada perfil, con su .env y la llave SSH del sandbox (ADR-0018). La hace `hermes backup` dentro del
# gateway, que copia las bases SQLite de forma consistente aunque Hestia esté en uso.
#
# Uso, con la pila arriba:  ./scripts/respaldo.sh [carpeta, por omisión respaldos/ en el directorio actual]
# Con HESTIA_RESPALDO_AGE=<clave pública de age> la cifra (hestia-<fecha>.zip.age): el zip en claro solo
# pasa por el /tmp del gateway, que está en el disco del host como el resto del volumen, y se borra al
# terminar; a la carpeta de copias solo llega cifrado. Con SOPS: sops exec-env secrets.enc.env './scripts/respaldo.sh'.
# Para volver atrás: scripts/restaurar.sh. HESTIA_COMPOSE cambia el comando de compose (lo usa
# tests/hermes/probar_sandbox.py).
set -eu
umask 077
destino=${1:-respaldos}
mkdir -p "$destino"
destino=$(cd "$destino" && pwd)
cd "$(dirname "$0")/.." || exit 1
compose=${HESTIA_COMPOSE:-docker compose}
# Git Bash en Windows convierte /tmp/... en una ruta de Windows: a compose le llega con MSYS_NO_PATHCONV, y a
# age, que sí necesita rutas de Windows, no.
nombre=hestia-$(date +%Y%m%d-%H%M%S).zip
if [ -n "${HESTIA_RESPALDO_AGE:-}" ]; then
  command -v age >/dev/null || { echo "Falta age (https://github.com/FiloSottile/age)"; exit 1; }
  age -r "$HESTIA_RESPALDO_AGE" </dev/null >/dev/null || { echo "HESTIA_RESPALDO_AGE no es una clave pública de age"; exit 1; }
fi

# Fuera de /opt/data: una copia a medias no entra en la siguiente. Si algo falla, no queda nada a medias.
dentro=/tmp/$nombre
fallo=$(mktemp)
listo=""
# shellcheck disable=SC2086 # $compose es el comando con sus argumentos
trap 'MSYS_NO_PATHCONV=1 $compose exec -T -u hermes hestia rm -f "$dentro" >/dev/null 2>&1 || true
      [ -n "$listo" ] || rm -f "$destino/$nombre" "$destino/$nombre.age"; rm -f "$fallo"' EXIT
trap 'exit 130' INT TERM HUP
# shellcheck disable=SC2086
MSYS_NO_PATHCONV=1 $compose exec -T -u hermes hestia hermes backup -o "$dentro" -k 0 >&2
if [ -n "${HESTIA_RESPALDO_AGE:-}" ]; then
  # sh no tiene pipefail: si cat falla a mitad, age cifraría lo que llegó.
  # shellcheck disable=SC2086
  { MSYS_NO_PATHCONV=1 $compose exec -T -u hermes hestia cat "$dentro" || echo cat > "$fallo"; } \
    | age -r "$HESTIA_RESPALDO_AGE" > "$destino/$nombre.age"
  [ ! -s "$fallo" ] || { echo "No pude sacar la copia del contenedor"; exit 1; }
  listo=si
  echo "$destino/$nombre.age"
else
  # shellcheck disable=SC2086
  MSYS_NO_PATHCONV=1 $compose exec -T -u hermes hestia cat "$dentro" > "$destino/$nombre"
  listo=si
  echo "$destino/$nombre"
  echo "Aviso: el zip trae los .env y la llave SSH del sandbox en claro. Cífralo (HESTIA_RESPALDO_AGE) antes de sacarlo de este equipo." >&2
fi
