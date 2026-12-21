# ADR-0014: El MCP de Home Assistant se llama home_assistant, y el guardián se prueba con el gateway real

- **Estado:** aceptada (2026-12-20)
- **Completa:** el [ADR-0007](0007-hermes-1-0.md) (un gateway para todos los perfiles) y el [ADR-0008](0008-marca-y-acciones-sensibles.md)

## Contexto
`hestia_guard` lee `HESTIA_GUARD_PERMITIDAS` y `HESTIA_GUARD_SENSIBLES` con `get_secret` de Hermes, que lanza un error fuera del alcance de secretos de un perfil cuando un gateway atiende varios (`agent/secret_scope.py`). Si fallara, el guardián trataría todo lo físico como sensible: hasta la luz pediría aprobación. `tests/hermes/verificar_plugins.py` corre con un solo perfil y no lo vería.

Al probarlo con el gateway real y un MCP falso de Home Assistant apareció otro problema: por la API, Hestia no tenía ninguna herramienta del MCP de Home Assistant. El servidor se llamaba `homeassistant`, igual que el toolset del plugin `homeassistant` (`ha_call_service` y las demás). Hermes toma el nombre de un servidor MCP de la lista de toolsets de la plataforma como su alias (`tools/toolsets.py`, `_merge_mcp_servers` y `_get_registry_toolset_aliases`), y un toolset registrado con ese nombre gana: el agente recibía las herramientas del plugin y no las del servidor, aunque Hermes lo conectaba y registraba sus herramientas.

## Decisión
1. El servidor MCP de la actuadora se llama `home_assistant`; sus herramientas, `mcp__home_assistant__<herramienta>`.
2. **El guardián no depende del nombre:** `herramientas_fisicas` es `mcp__*`, salvo los MCP de `fuentes_no_confiables`, también en la política de respaldo. Un MCP nuevo de la actuadora, o el de Home Assistant con el nombre de antes, pide aprobación en vez de pasar libre. `lectura_fisica` solo lista nombres exactos: las cuatro utilidades que Hermes añade a cada servidor y las intenciones de lectura de Assist; ya no `get_*`, `list_*` ni `search_*`, que un script expuesto podría llevar en su nombre.
3. **Un script no toma el dominio de los argumentos:** Assist expone cada script con su propio nombre, y el modelo puede mandarle `domain: ["light"]`. Lo que no es una intención conocida se trata como script (`script.<nombre>`, que se confirma), y una intención `Hass*` que la política no conoce es sensible. Antes, las dos pasaban libres si decían que eran una luz.
4. `tests/test_repo.py` exige que las herramientas de cada MCP de la actuadora sean físicas y no de lectura, y que ningún MCP se llame como un plugin activo.
5. `hestia-init` enciende el MCP de Home Assistant cuando `HASS_TOKEN` está en `.env`, como los de la lectora personal ([ADR-0013](0013-dos-lectoras.md)), solo en el perfil `hestia` (el default no tiene al guardián). En el repo sigue apagado.
6. `tests/hermes/probar_sandbox.py` prueba el guardián por la API, con el gateway real (perfiles default y `hestia`) y un MCP falso de Home Assistant, antes de que la sesión use la terminal.

## Consecuencias
- ✅ Por la API, apagar la luz de la sala y encender el enchufe que lista `HESTIA_GUARD_PERMITIDAS` llegan a Home Assistant sin aprobación: el guardián lee las listas del dueño dentro del turno del perfil. Encender otro enchufe y abrir la cerradura con el script no llegan, y la auditoría del guardián registra la aprobación pedida: Hermes espera una aprobación que la API no puede dar y no los ejecuta.
- ✅ Hestia tiene por fin las herramientas del MCP de Home Assistant (las intenciones de Assist y los scripts expuestos), además de las del plugin.
- ⚠️ Quien tenga una configuración propia con `mcp_servers.homeassistant` (instalación nativa) debe renombrarlo: con el plugin instalado el agente no ve el servidor. Sin el plugin sí lo ve, y el guardián lo trata como físico, pero cada lectura (`GetLiveContext` y las demás) pide aprobación, porque `lectura_fisica` nombra el servidor nuevo.
- ⚠️ Un script expuesto pide confirmación aunque solo encienda una luz; "permitir siempre" lo recuerda para ese script.
- ⚠️ Pendiente de verificación manual: con un Home Assistant real.
