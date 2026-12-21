#!/bin/sh
# Hestia · instala o actualiza la distribución dentro del volumen de Hermes (servicio hestia-init).
# Corre como hermes, sin el arranque s6 de la imagen: ese arranque levanta un gateway, y aquí solo
# se instala. Recibe del compose API_SERVER_KEY, las claves de las lectoras y HESTIA_CON_* (qué MCP
# personales tienen credenciales).
set -eu

src=/opt/hestia-src
# HESTIA_ENV solo lo cambia tests/hermes/probar_sandbox.py, para no usar tu .env.
envfile=${HESTIA_ENV:-$src/.env}
perfil=/opt/data/profiles/hestia
[ -f "$envfile" ] || { echo "[hestia-init] falta .env (cp .env.example .env)"; exit 1; }

hermes profile install "$src" --force --yes

# Del .env del repo pasan al perfil hestia solo las claves que el agente usa. Las del panel, el túnel,
# Google, GitHub y n8n se quedan fuera: el perfil es del agente y no necesita verlas (ADR-0007). Los
# MCP de contenido ajeno son de las lectoras (ADR-0012, ADR-0013).
umask 077
{
  grep -E '^(LITELLM_MASTER_KEY|TELEGRAM_[A-Z_]+|WHATSAPP_[A-Z_]+|HASS_[A-Z_]+|HESTIA_GUARD_[A-Z_]+|ELEVENLABS_API_KEY|TZ)=' "$envfile" || true
  printf '%s\n' "LITELLM_BASE_URL=http://litellm:4000/v1" \
    "HESTIA_LECTORA_URL=http://hestia-lectora:8642" \
    "HESTIA_LECTORA_KEY=$HESTIA_LECTORA_KEY" \
    "HESTIA_LECTORA_PERSONAL_URL=http://hestia-lectora-personal:8642" \
    "HESTIA_LECTORA_PERSONAL_KEY=$HESTIA_LECTORA_PERSONAL_KEY" \
    "API_SERVER_KEY=$API_SERVER_KEY"
} > "$perfil/.env.nuevo"
mv "$perfil/.env.nuevo" "$perfil/.env"

# Cada lectora es otro gateway con su propio volumen (ADR-0012, ADR-0013): su config.yaml y su SOUL.md
# salen del repo en cada arranque, como el perfil de Hestia. Sus claves le llegan por el entorno del compose.
for lectora in lectora lectora-personal; do
  install -m 600 "$src/config/$lectora/config.yaml" "/opt/$lectora/config.yaml"
  install -m 644 "$src/config/$lectora/SOUL.md" "/opt/$lectora/SOUL.md"
done

# La terminal y los archivos del agente corren en hestia-sandbox por SSH (ADR-0010). La llave privada
# se queda en este volumen; al sandbox solo van la pública y su llave de host.
install -d -m 700 /opt/data/ssh /opt/data/.ssh
for llave in /opt/data/ssh/sandbox_ed25519 /opt/sandbox-ssh/host_ed25519; do
  [ -f "$llave" ] || ssh-keygen -q -t ed25519 -N '' -C hestia -f "$llave"
  [ -f "$llave.pub" ] || ssh-keygen -y -f "$llave" > "$llave.pub"
done
printf 'restrict,pty %s\n' "$(cat /opt/data/ssh/sandbox_ed25519.pub)" > /opt/sandbox-ssh/authorized_keys
printf '[hestia-sandbox]:2222 %s\n' "$(cut -d' ' -f1,2 /opt/sandbox-ssh/host_ed25519.pub)" > /opt/data/.ssh/known_hosts

# Un proceso por perfil con la misma función que `hermes config set`: llamar al CLI una vez por clave
# tarda minutos. La terminal va al sandbox también en el perfil default, aunque no tenga modelo:
# ningún perfil ejecuta comandos en el gateway.
configurar() {
  home=$1
  shift
  (cd /opt/hermes && HERMES_HOME="$home" "$HERMES_PYTHON" -c '
import sys
sys.path.insert(0, ".")
from hermes_cli.config import set_config_value
for par in sys.argv[1:]:
    set_config_value(*par.split("=", 1), force=True)  # ssh_host/user/port/key no están en el esquema, pero Hermes las lee
' "$@")
}
terminal="terminal.backend=ssh terminal.ssh_host=hestia-sandbox terminal.ssh_port=2222 terminal.ssh_user=hermes
  terminal.ssh_key=/opt/data/ssh/sandbox_ed25519 terminal.ssh_sync_files=false terminal.ssh_passthrough_env=false
  terminal.cwd=/workspace"
# El MCP de Home Assistant viene apagado; se enciende si HASS_TOKEN está en .env. Solo en el perfil hestia:
# el default no tiene al guardián.
casa=""
[ -z "${HESTIA_CON_HA:-}" ] || casa="mcp_servers.home_assistant.enabled=true"
# shellcheck disable=SC2086 # $terminal es una lista de clave=valor sin espacios
configurar "$perfil" $terminal $casa

# Los MCP de la lectora personal vienen apagados; se enciende el que tiene su credencial en .env.
encender=""
[ -z "${HESTIA_CON_GOOGLE:-}" ] || encender="$encender mcp_servers.google_workspace.enabled=true"
[ -z "${HESTIA_CON_GITHUB:-}" ] || encender="$encender mcp_servers.github.enabled=true"
[ -z "${HESTIA_CON_N8N:-}" ] || encender="$encender mcp_servers.n8n.enabled=true"
# shellcheck disable=SC2086
[ -z "$encender" ] || configurar /opt/lectora-personal $encender

if [ ! -d "$perfil/plugins/homeassistant" ]; then
  hermes -p hestia plugins install homeassistant --enable --yes-deps \
    || echo "[hestia-init] AVISO: no pude instalar el plugin homeassistant (¿sin red?)"
fi

# Perfil default: la misma terminal, sin navegador ni web (como config.yaml) y la Webapp, que es del
# gateway.
# shellcheck disable=SC2086
configurar /opt/data $terminal 'agent.disabled_toolsets=["browser","web"]' webapp.enabled=true webapp.host=0.0.0.0 webapp.port=9120
echo "[hestia-init] perfil hestia listo"
