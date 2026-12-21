#!/bin/sh
# Hestia · instala o actualiza la distribución dentro del volumen de Hermes (servicio hestia-init).
# Corre como hermes, sin el arranque s6 de la imagen: ese arranque levanta un gateway, y aquí solo
# se instala. Recibe del compose API_SERVER_KEY, las claves de las lectoras, las del agente y HESTIA_CON_*
# (qué MCP tienen credenciales). No lee el .env: los secretos llegan por el entorno de compose, venga de
# .env o de `sops exec-env` (ADR-0017).
set -eu

src=/opt/hestia-src
perfil=/opt/data/profiles/hestia

# Tras el túnel (profile remote), la Webapp necesita saber su dirección pública: solo acepta escrituras que
# vengan de ella. Sin espacios ni comillas: va como un argumento de clave=valor.
panel=""
case "${HESTIA_PANEL_URL:-}" in
  "") ;;
  http://?*|https://?*)
    case "${HESTIA_PANEL_URL#*://}" in
      *[!A-Za-z0-9.:/_-]*)
        echo "[hestia-init] HESTIA_PANEL_URL solo puede tener letras, números y . : / _ -: corrígelo en .env" >&2
        exit 1 ;;
    esac
    panel="webapp.public_url=$HESTIA_PANEL_URL" ;;
  *)
    echo "[hestia-init] HESTIA_PANEL_URL debe empezar con https:// (o http://): corrígelo en .env" >&2
    exit 1 ;;
esac

hermes profile install "$src" --force --yes

# Al .env del perfil hestia pasan solo las claves que el agente usa, y solo si tienen valor. Las del panel,
# el túnel, Google, GitHub y n8n se quedan fuera: el perfil es del agente y no necesita verlas (ADR-0007).
# Los MCP de contenido ajeno son de las lectoras (ADR-0012, ADR-0013). La lista es la de environment en
# docker-compose.yml.
del_agente="LITELLM_MASTER_KEY TELEGRAM_BOT_TOKEN TELEGRAM_ALLOWED_USERS TELEGRAM_HOME_CHANNEL
  WHATSAPP_ENABLED WHATSAPP_ALLOWED_USERS WHATSAPP_CLOUD_PHONE_NUMBER_ID WHATSAPP_CLOUD_ACCESS_TOKEN
  WHATSAPP_CLOUD_APP_SECRET WHATSAPP_CLOUD_VERIFY_TOKEN HASS_URL HASS_TOKEN HASS_HOME_CHANNEL
  HESTIA_GUARD_PERMITIDAS HESTIA_GUARD_SENSIBLES ELEVENLABS_API_KEY TZ"
# Entre comillas simples, para que un # no corte el valor. Un valor con salto de línea, comilla simple,
# barra invertida o ${ detiene la instalación: podría agregar otra línea al .env del perfil o cambiar al
# leerse, y saltárselo dejaría, p. ej., sin HESTIA_GUARD_SENSIBLES al guardián.
cr=$(printf '\r')
nl='
'
linea() {  # $1: clave, $2: valor; sin valor, no escribe nada
  case "$2" in
    "") ;;
    *"$nl"*|*"$cr"*|*"'"*|*\\*|*'${'*)
      echo "[hestia-init] $1 tiene un salto de línea, una comilla simple, una barra invertida o \${: corrígelo en .env" >&2
      exit 1 ;;
    *) printf "%s='%s'\n" "$1" "$2" ;;
  esac
}
umask 077
trap 'rm -f "$perfil/.env.nuevo"' EXIT  # si se detiene a medias, no deja claves en un archivo suelto
{
  for clave in $del_agente; do
    linea "$clave" "$(printenv "$clave" || true)"
  done
  linea LITELLM_BASE_URL http://litellm:4000/v1
  linea HESTIA_LECTORA_URL http://hestia-lectora:8642
  linea HESTIA_LECTORA_KEY "$HESTIA_LECTORA_KEY"
  linea HESTIA_LECTORA_PERSONAL_URL http://hestia-lectora-personal:8642
  linea HESTIA_LECTORA_PERSONAL_KEY "$HESTIA_LECTORA_PERSONAL_KEY"
  linea API_SERVER_KEY "$API_SERVER_KEY"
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
# El MCP de Home Assistant viene apagado; se enciende si hay HASS_TOKEN. Solo en el perfil hestia:
# el default no tiene al guardián.
casa=""
[ -z "${HESTIA_CON_HA:-}" ] || casa="mcp_servers.home_assistant.enabled=true"
# shellcheck disable=SC2086 # $terminal es una lista de clave=valor sin espacios
configurar "$perfil" $terminal $casa

# Los MCP de la lectora personal vienen apagados; se enciende el que tiene su credencial.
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
configurar /opt/data $terminal 'agent.disabled_toolsets=["browser","web"]' webapp.enabled=true webapp.host=0.0.0.0 webapp.port=9120 $panel
echo "[hestia-init] perfil hestia listo"
