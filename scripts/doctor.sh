#!/usr/bin/env bash
# Hestia · diagnóstico rápido del stack Docker.
# Uso: ./scripts/doctor.sh
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1

ok()   { printf '  \033[32m✔\033[0m %s\n' "$1"; }
warn() { printf '  \033[33m!\033[0m %s\n' "$1"; }
fail() { printf '  \033[31m✘\033[0m %s\n' "$1"; FAILED=1; }
FAILED=0

echo "Hestia doctor"
echo "─ Archivos"
secretos=1
if [ -f .env ]; then
  ok ".env existe"
  # shellcheck disable=SC1091
  set -a; . ./.env; set +a
elif [ -n "${HESTIA_API_KEY:-}" ]; then
  ok "secretos en el entorno (sops exec-env)"
else
  fail "no hay .env ni secretos en el entorno (cp .env.example .env, o sops exec-env secrets.enc.env ./scripts/doctor.sh)"
  secretos=0
fi
if [ "$secretos" = 1 ]; then
  if [ -n "${OPENROUTER_API_KEY:-}" ]; then ok "OPENROUTER_API_KEY definida"
  elif [ -n "${ANTHROPIC_API_KEY:-}" ]; then ok "ANTHROPIC_API_KEY definida (recuerda cambiar los alias en config/litellm/config.yaml)"
  else fail "Falta OPENROUTER_API_KEY (o ANTHROPIC_API_KEY)"; fi
  case "${LITELLM_MASTER_KEY:-}" in ""|*cambia-esto*) fail "LITELLM_MASTER_KEY sin cambiar";; *) ok "LITELLM_MASTER_KEY definida";; esac
  case "${HESTIA_API_KEY:-}" in ""|*cambia-esto*) fail "HESTIA_API_KEY sin cambiar";; *) ok "HESTIA_API_KEY definida";; esac
  case "${HESTIA_PANEL_CLAVE:-}" in ""|*cambia-esto*) fail "HESTIA_PANEL_CLAVE sin cambiar: la Webapp quedaría con la clave publicada";;
    *) if [ "${#HESTIA_PANEL_CLAVE}" -lt 24 ]; then fail "HESTIA_PANEL_CLAVE tiene menos de 24 caracteres: la Webapp solo limita a 10 intentos por minuto y por IP, y tras un túnel todos llegan de la misma"; else ok "HESTIA_PANEL_CLAVE definida"; fi;; esac
  case "${HESTIA_PANEL_SECRETO:-}" in ""|*cambia-esto*) fail "HESTIA_PANEL_SECRETO sin cambiar";; *) ok "HESTIA_PANEL_SECRETO definido";; esac
  for clave in HESTIA_LECTORA_KEY HESTIA_LECTORA_PERSONAL_KEY; do
    case "${!clave:-}" in ""|*cambia-esto*) fail "$clave sin cambiar";; *) ok "$clave definida";; esac
  done
  [ -n "${TELEGRAM_BOT_TOKEN:-}" ] && { [ -n "${TELEGRAM_ALLOWED_USERS:-}" ] && ok "Telegram con allowlist" || fail "TELEGRAM_BOT_TOKEN sin TELEGRAM_ALLOWED_USERS: cualquiera podría hablarle"; } || warn "Telegram no configurado"
  [ -n "${HASS_TOKEN:-}" ] && ok "Home Assistant configurado" || warn "Home Assistant no configurado (fase 2)"
  ws=$(cd "${HESTIA_WORKSPACE:-./workspace}" 2>/dev/null && pwd -P || true)
  case "$(pwd -P)/" in
    "${ws:-/nonexistent}"/*) fail "HESTIA_WORKSPACE contiene este repo: el agente leería .env en /workspace";;
  esac
  if [ -f .env ] && [ "$(stat -c %a .env 2>/dev/null || echo 600)" != "600" ]; then warn ".env debería tener permisos 600 (chmod 600 .env)"; fi
fi

echo "─ Contenedores"
if ! docker compose ps >/dev/null 2>&1; then fail "docker compose no responde"; else
  for s in litellm hestia hestia-sandbox hestia-lectora hestia-lectora-personal mcp-salida; do
    state=$(docker compose ps --format '{{.Service}} {{.State}}' 2>/dev/null | awk -v s="$s" '$1==s{print $2}')
    [ "$state" = "running" ] && ok "$s corriendo" || fail "$s no está corriendo (${state:-ausente})"
  done
  exposed=$(docker compose ps --format '{{.Ports}}' 2>/dev/null | tr ',' '\n' | grep -E '0\.0\.0\.0:|:::' || true)
  [ -z "$exposed" ] && ok "Ningún puerto publicado en 0.0.0.0" || fail "Puertos expuestos a toda la red: $exposed"
fi

echo "─ Servicios"
if curl -fsS -m 5 -H "Authorization: Bearer ${LITELLM_MASTER_KEY:-}" http://127.0.0.1:4000/v1/models >/dev/null 2>&1; then
  ok "LiteLLM responde en :4000"
else fail "LiteLLM no responde en :4000"; fi
code=$(curl -s -o /dev/null -m 5 -w '%{http_code}' -H "Authorization: Bearer ${HESTIA_API_KEY:-}" http://127.0.0.1:8642/p/hestia/v1/models || true)
[ "$code" = "200" ] && ok "API de Hestia responde en :8642/p/hestia/v1" || warn "API de Hestia en :8642/p/hestia/v1 devolvió ${code:-nada}"  # gitleaks:allow (referencia a la variable, no una clave)
if [ "$(docker compose exec -T -u hermes hestia hermes -p hestia config get terminal.backend 2>/dev/null | tr -d '[:space:]')" = ssh ]; then
  ok "la terminal del agente corre en hestia-sandbox"
else fail "la terminal del agente no está en el sandbox (docker compose up -d --force-recreate hestia-init hestia)"; fi
# En el primer arranque Hermes instala sus plugins por omisión y recarga los del gateway: mientras tanto, una
# llamada puede correr sin el guardián (ADR-0015).
if docker compose exec -T hestia sh -c "for f in /proc/[0-9]*/cmdline; do tr '\\0' ' ' < \"\$f\"; echo; done 2>/dev/null | grep -q '[d]efault_plugins'"; then
  warn "Hermes todavía está instalando sus plugins por omisión: espera a que termine antes de usar a Hestia"
fi
if docker compose exec -T -u hermes hestia hermes -p hestia plugins list 2>/dev/null | grep hestia_guard >/dev/null; then
  ok "plugin hestia_guard cargado"
else warn "no pude confirmar el plugin hestia_guard (docker compose exec -u hermes hestia hermes -p hestia plugins list)"; fi
if docker compose exec -T -u hermes hestia-sandbox test -s /opt/data/secrets/claude_code_oauth_token 2>/dev/null; then
  ok "Claude Code con tu suscripción configurado (prueba: docker compose exec -u hermes hestia-sandbox claude-hestia --check)"
else warn "Claude Code sin token (opcional): ./scripts/claude-code-login.sh"; fi

# Las reglas de scripts/cortafuegos.sh siguen a las interfaces de las redes: un docker compose down y up las
# recrea, y quedan sin regla hasta volver a correrlo (ADR-0018). Revisa IPv4; las reglas de IPv6 las pone el
# mismo script en la misma pasada.
if [ "$(uname -s)" = Linux ]; then
  echo "─ Cortafuegos del host"
  proyecto=${COMPOSE_PROJECT_NAME:-hestia}
  interfaz_de() {
    local id nombre
    id=$(docker network inspect -f '{{.Id}}' "${proyecto}_$1" 2>/dev/null) || return 1
    nombre=$(docker network inspect -f '{{with index .Options "com.docker.network.bridge.name"}}{{.}}{{end}}' "$id")
    echo "${nombre:-br-${id:0:12}}"
  }
  ipt=()
  if [ "$(id -u)" = 0 ]; then ipt=(iptables); elif sudo -n true 2>/dev/null; then ipt=(sudo -n iptables); fi
  sandbox=$(interfaz_de sandbox || true)
  if [ -z "$sandbox" ]; then warn "no encuentro la red ${proyecto}_sandbox: ¿la pila está arriba?"
  elif [ ! -e "/sys/class/net/$sandbox" ]; then warn "las redes no están en este host (Docker Desktop o rootless): el cortafuegos no aplica"
  elif [ ${#ipt[@]} = 0 ]; then warn "sin root no puedo revisar el cortafuegos: sudo -E ./scripts/doctor.sh"
  elif ! reglas=$("${ipt[@]}" -S "HESTIA-$proyecto" 2>/dev/null); then fail "no está la cadena HESTIA-$proyecto: sudo ./scripts/cortafuegos.sh"
  elif [ "$("${ipt[@]}" -S INPUT 2>/dev/null | sed -n 2p)" != "-A INPUT -j HESTIA-$proyecto" ]; then
    fail "INPUT no salta primero a HESTIA-$proyecto (¿firewalld --reload?): sudo ./scripts/cortafuegos.sh"
  else
    for red in sandbox lectora personal google; do
      interfaz=$(interfaz_de "$red") || continue  # google solo con el profile workspace
      if grep -q -- "-i $interfaz -m conntrack" <<<"$reglas"; then ok "la red $red no abre conexiones al host"
      else fail "la red $red ($interfaz) no tiene su regla: sudo ./scripts/cortafuegos.sh (¿recreaste las redes?)"; fi
    done
  fi
fi

echo
[ "$FAILED" = 0 ] && echo "Todo bien ✔" || { echo "Hay problemas que resolver ✘"; exit 1; }
