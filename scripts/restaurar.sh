#!/bin/sh
# Hestia · restaura una copia de scripts/respaldo.sh en el volumen de Hermes (ADR-0018).
# Detiene el gateway, corre `hermes import` en un contenedor aparte con el mismo volumen y vuelve a
# levantar hestia-init y el gateway, también si la importación falla: la configuración vuelve a salir
# del repo, y la memoria, las skills, las sesiones y el cron, de la copia. La copia entra al contenedor
# por la entrada estándar: descifrada no queda en la carpeta de copias, solo en el /tmp del contenedor de la
# importación, que se borra con él.
#
# Uso:  ./scripts/restaurar.sh respaldos/hestia-<fecha>.zip      (o .zip.age, con la llave de age en
#       HESTIA_RESPALDO_LLAVE, en ~/.config/sops/age/keys.txt o, en Windows, en %AppData%\sops\age\keys.txt)
# HESTIA_COMPOSE cambia el comando de compose (lo usa tests/hermes/probar_sandbox.py).
set -eu
[ $# -eq 1 ] && [ -f "$1" ] || { echo "Uso: $0 respaldos/hestia-<fecha>.zip[.age]"; exit 1; }
copia=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
cd "$(dirname "$0")/.." || exit 1
compose=${HESTIA_COMPOSE:-docker compose}
llave=${HESTIA_RESPALDO_LLAVE:-$HOME/.config/sops/age/keys.txt}
# En Windows, SOPS guarda la llave en %AppData%\sops\age.
[ -f "$llave" ] || [ -n "${HESTIA_RESPALDO_LLAVE:-}" ] || [ -z "${APPDATA:-}" ] || llave=$APPDATA/sops/age/keys.txt

leer() {
  case $copia in
    *.age) age -d -i "$llave" < "$copia" ;;
    *) cat "$copia" ;;
  esac
}

# Antes de detener nada: que la copia se pueda leer entera.
case $copia in
  *.age)
    command -v age >/dev/null || { echo "Falta age (https://github.com/FiloSottile/age)"; exit 1; }
    leer > /dev/null || { echo "No pude descifrar $copia con la llave $llave (HESTIA_RESPALDO_LLAVE)"; exit 1; } ;;
esac

# Git Bash en Windows convierte /tmp/... en una ruta de Windows: a compose le llega con MSYS_NO_PATHCONV, y a
# age, que sí necesita rutas de Windows, no.
# shellcheck disable=SC2086 # $compose es el comando con sus argumentos
MSYS_NO_PATHCONV=1 $compose stop hestia
# shellcheck disable=SC2086
trap 'MSYS_NO_PATHCONV=1 $compose up -d --force-recreate hestia-init hestia || exit 1' EXIT
trap 'exit 130' INT TERM HUP
# shellcheck disable=SC2086
leer | MSYS_NO_PATHCONV=1 $compose run --rm --no-deps -T -u hermes -e HOME=/opt/data --entrypoint sh hestia \
  -c 'umask 077 && cat > /tmp/respaldo.zip && exec hermes import /tmp/respaldo.zip --force'
