#!/bin/sh
# Hestia · restaura una copia de scripts/respaldo.sh en el volumen de Hermes (ADR-0018).
# Detiene el gateway, corre `hermes import` en un contenedor aparte con el mismo volumen y vuelve a
# levantar hestia-init y el gateway, también si la importación falla: la configuración vuelve a salir
# del repo, y la memoria, las skills, las sesiones y el cron, de la copia. La copia entra al contenedor
# por la entrada estándar; descifrada no toca el disco del host.
#
# Uso:  ./scripts/restaurar.sh respaldos/hestia-<fecha>.zip      (o .zip.age, con la llave de age en
#       HESTIA_RESPALDO_LLAVE o en ~/.config/sops/age/keys.txt)
# HESTIA_COMPOSE cambia el comando de compose (lo usa tests/hermes/probar_sandbox.py).
set -eu
export MSYS_NO_PATHCONV=1  # Git Bash en Windows: que no convierta /tmp/... en una ruta de Windows
[ $# -eq 1 ] && [ -f "$1" ] || { echo "Uso: $0 respaldos/hestia-<fecha>.zip[.age]"; exit 1; }
copia=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
cd "$(dirname "$0")/.." || exit 1
compose=${HESTIA_COMPOSE:-docker compose}
llave=${HESTIA_RESPALDO_LLAVE:-$HOME/.config/sops/age/keys.txt}

leer() {
  case $copia in
    *.age) age -d -i "$llave" "$copia" ;;
    *) cat "$copia" ;;
  esac
}

# shellcheck disable=SC2086 # $compose es el comando con sus argumentos
$compose stop hestia
# shellcheck disable=SC2086
trap '$compose up -d --force-recreate hestia-init hestia || exit 1' EXIT
trap 'exit 130' INT TERM HUP
# shellcheck disable=SC2086
leer | $compose run --rm --no-deps -T -u hermes -e HOME=/opt/data --entrypoint sh hestia \
  -c 'umask 077 && cat > /tmp/respaldo.zip && exec hermes import /tmp/respaldo.zip --force'
