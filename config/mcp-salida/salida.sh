#!/bin/sh
# mcp-salida (ADR-0013): la única salida de la lectora personal hacia fuera de Docker. Arma su
# Caddyfile con los destinos de GITHUB_MCP_URL y N8N_MCP_URL: /github y /n8n van ahí, lo demás es 404.
set -eu

bloque() { # bloque <ruta en mcp-salida> <URL de destino>
  # Una sola línea, sin espacios: lo que sigue se copia tal cual en el Caddyfile.
  case $2 in *[![:graph:]]*) echo "[mcp-salida] $1: URL no válida" >&2; exit 1 ;; esac
  printf '%s\n' "$2" | grep -Eqx 'https?://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9._~/-]*)?' \
    || { echo "[mcp-salida] $1: URL no válida: $2" >&2; exit 1; }
  resto=${2#*://}
  case $resto in */*) ruta=/${resto#*/} ;; *) ruta=/ ;; esac
  printf '\thandle %s {\n\t\trewrite * %s\n\t\treverse_proxy %s {\n\t\t\theader_up Host {upstream_hostport}\n\t\t}\n\t}\n' \
    "$1" "$ruta" "${2%%://*}://${resto%%/*}"
}

{
  printf '{\n\tadmin off\n\tauto_https off\n}\n\n:8080 {\n'
  bloque /github "$GITHUB_MCP_URL"
  [ -z "${N8N_MCP_URL:-}" ] || bloque /n8n "$N8N_MCP_URL"
  printf '\trespond 404\n}\n'
} > /tmp/Caddyfile
exec caddy run --config /tmp/Caddyfile --adapter caddyfile
