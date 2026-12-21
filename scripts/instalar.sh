#!/bin/sh
# Hestia · instalación en un servidor Linux con Docker (docs/02-instalacion.md, ADR-0018).
# 1. Comprueba Docker y Compose.
# 2. Si no hay .env, lo crea desde .env.example con claves aleatorias y permisos 600. Las cuentas
#    (OpenRouter, Telegram, Home Assistant...) las pones tú después.
# 3. Con --arrancar, levanta la pila con los profiles que le pases y, en Linux, cierra el host a las
#    redes de Docker del agente y las lectoras (scripts/cortafuegos.sh, con sudo solo para eso).
#
# Uso:  ./scripts/instalar.sh                                  # solo prepara el .env
#       ./scripts/instalar.sh --arrancar [--profile voice ...]
set -eu
cd "$(dirname "$0")/.." || exit 1

arrancar=""
if [ "${1:-}" = "--arrancar" ]; then
  arrancar=si
  shift
fi

command -v docker >/dev/null || { echo "Falta Docker: https://docs.docker.com/engine/install/"; exit 1; }
docker compose version >/dev/null 2>&1 || { echo "Falta el plugin docker compose v2"; exit 1; }

aleatoria() {
  od -An -N32 -tx1 /dev/urandom | tr -d ' \n'
}

if [ -f .env ]; then
  echo "Ya hay un .env: no lo toco."
else
  umask 077
  while IFS= read -r linea; do
    case $linea in
      *=sk-*cambia-esto*) printf '%s=sk-%s\n' "${linea%%=*}" "$(aleatoria)" ;;  # LiteLLM exige sk-
      *=*cambia-esto*) printf '%s=%s\n' "${linea%%=*}" "$(aleatoria)" ;;
      *) printf '%s\n' "$linea" ;;
    esac
  done < .env.example > .env
  chmod 600 .env
  echo "Creé .env con claves aleatorias. Pon tu OPENROUTER_API_KEY y, si los usas, Telegram y Home Assistant."
fi

[ -n "$arrancar" ] || { echo "Cuando esté listo: ./scripts/instalar.sh --arrancar [--profile ...]"; exit 0; }

docker compose "$@" up -d --build
if [ "$(uname -s)" = Linux ]; then
  if [ "$(id -u)" = 0 ]; then
    ./scripts/cortafuegos.sh
  elif command -v sudo >/dev/null; then
    sudo ./scripts/cortafuegos.sh
  else
    echo "Aviso: sin root no cerré el host a las redes de Docker. Corre como root: ./scripts/cortafuegos.sh"
  fi
fi
./scripts/doctor.sh
