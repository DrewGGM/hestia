#!/bin/sh
# Hestia · autoriza tu cuenta de Google en el MCP de Workspace (ADR-0012).
# Con la pila arriba y el profile workspace:  ./scripts/google-autorizar.sh
# Desde la lectora personal, a través de la puerta del MCP y con su clave, lista tus calendarios. Sin cuenta
# autorizada, el MCP contesta con la URL de Google: ábrela en el navegador de este equipo (Google vuelve
# a http://localhost:8000/oauth2callback) y corre el script otra vez para comprobarlo. En solo lectura el
# MCP no ofrece start_google_auth, y la lectora no puede mostrarte la URL: hestia_lectora quita los enlaces.
set -eu
cd "$(dirname "$0")/.." || exit 1
# Del entorno (sops exec-env) o del .env.
correo=${USER_GOOGLE_EMAIL:-$(sed -n 's/^USER_GOOGLE_EMAIL=//p' .env 2>/dev/null | tail -n 1 | tr -d "\r\"'")}
[ -n "$correo" ] || { echo "Define USER_GOOGLE_EMAIL en .env"; exit 1; }

docker compose exec -T hestia-lectora-personal /opt/hermes/.venv/bin/python - "$correo" <<'EOF'
import asyncio
import os
import sys

from mcp import ClientSession
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client


async def main() -> None:
    cabeceras = {"Authorization": f"Bearer {os.environ['GOOGLE_WORKSPACE_MCP_KEY']}"}
    async with create_mcp_http_client(headers=cabeceras) as http, \
            streamable_http_client(os.environ["GOOGLE_WORKSPACE_MCP_URL"], http_client=http) as flujos, \
            ClientSession(flujos[0], flujos[1]) as sesion:
        await sesion.initialize()
        resultado = await sesion.call_tool("list_calendars", {"user_google_email": sys.argv[1]})
        print("\n".join(c.text for c in resultado.content if getattr(c, "text", None)))


asyncio.run(main())
EOF
