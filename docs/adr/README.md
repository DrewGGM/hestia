# Architecture Decision Records

| ADR | Decisión |
|---|---|
| [0001](0001-hermes-como-dependencia.md) | Hermes Agent como dependencia, no fork |
| [0002](0002-home-assistant-hub.md) | Home Assistant como capa única de domótica |
| [0003](0003-litellm-router-hibrido.md) | Router híbrido local/nube con LiteLLM |
| [0004](0004-seguridad-acciones-fisicas.md) | Confirmación humana y separación de privilegios |
| [0005](0005-modelos-y-suscripcion.md) | OpenRouter para el cerebro; la suscripción de Claude solo a través de Claude Code |
| [0006](0006-instancia-lectora.md) | La actuadora solo recibe resúmenes de la lectora |
| [0007](0007-hermes-1-0.md) | Hermes 1.0 y un solo gateway para todos los perfiles |
| [0008](0008-marca-y-acciones-sensibles.md) | La terminal y los archivos marcan la sesión; la seguridad de la casa se confirma siempre |
| [0009](0009-switch-y-button.md) | Enchufes y botones piden confirmación, salvo los que el dueño lista |
| [0010](0010-gateway-separado-del-agente.md) | La terminal del agente corre en un sandbox aparte del gateway |
| [0011](0011-litellm-1-114.md) | LiteLLM v1.114.2, solo con sus claves, y healthchecks |
| [0012](0012-lectora-y-redes.md) | La lectora en su propio contenedor, y redes que no se cruzan |
| [0013](0013-dos-lectoras.md) | Dos lectoras: la web, sin datos personales, y la personal, sin salida a Internet |
| [0014](0014-mcp-home-assistant.md) | El MCP de Home Assistant se llama home_assistant, y el guardián se prueba con el gateway real |
| [0015](0015-puente-y-temporizadores.md) | Hestia no hace de puente tras leer datos personales, y los temporizadores se validan por lista cerrada |
| [0016](0016-voz-y-home-assistant.md) | Voz con versiones fijadas, modelo por idioma, y Home Assistant habla con Hestia por la integración llama.cpp |
| [0017](0017-secretos-por-el-entorno.md) | hestia-init recibe los secretos por el entorno, y SOPS los descifra al lanzar compose |
| [0018](0018-instalacion-respaldos-y-cortafuegos.md) | Instalador, copias de seguridad con hermes backup y cortafuegos del host |
| [0019](0019-panel-web.md) | El panel es la Webapp de Hermes, y la auditoría del guardián se consulta con /guard auditoria |
| [0020](0020-perfil-remoto.md) | El perfil remoto: Tailscale en el host, cloudflared con versión fija y la dirección pública del panel |
| [0021](0021-auditoria-final.md) | Escenas, ayudantes y controles se confirman, la memoria se trata como una orden diferida, y lo que queda abierto de la auditoría final |
