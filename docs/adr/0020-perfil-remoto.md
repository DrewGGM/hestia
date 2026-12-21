# ADR-0020: El perfil remoto: Tailscale en el host, cloudflared con versión fija y la dirección pública del panel

- **Estado:** aceptada (2026-12-21)
- **Completa:** la fase 5 del roadmap y el [ADR-0019](0019-panel-web.md)

## Contexto
El profile `remote` levanta `cloudflared` para publicar la Webapp detrás de Cloudflare Access, y la guía pone Tailscale en el host del VPS para llegar a Home Assistant. Leído en el código de Hermes 1.0.7 (`hermes_cli/dashboard_auth/middleware.py`): la Webapp rechaza una escritura con cookie que no viene de su propio origen, y detrás de un proxy o un túnel necesita `webapp.public_url` con la dirección que usa el navegador. La arquitectura dibujaba un contenedor de Tailscale que el compose no tiene.

## Decisión
1. `HESTIA_PANEL_URL` en `.env`; `hestia-init` la pone en `webapp.public_url` del perfil default, el del gateway.
2. Tailscale va en el host (no en un contenedor): los contenedores salen por la red del host, y la ACL deja solo `tag:hestia → tag:ha:8123`. La arquitectura dice eso.
3. `cloudflared` con versión fija (`CLOUDFLARED_VERSION`, [ADR-0016](0016-voz-y-home-assistant.md)).

## Consecuencias
- ✅ `docker compose --profile remote config` pasa en el CI.
- ⚠️ Pendiente de verificación manual, porque pide cuentas: el túnel de Cloudflare con Access y tu correo, Tailscale con su ACL entre el VPS y Home Assistant, y el panel por la URL pública.
