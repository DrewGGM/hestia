# Configuración

## Mapa de archivos

| Archivo | Qué controla | Se versiona |
|---|---|---|
| [`SOUL.md`](../SOUL.md) | Personalidad, idioma y reglas inquebrantables de Hestia | ✅ |
| [`config.yaml`](../config.yaml) | Modelos, voz, MCP, plugins, aprobaciones (config de Hermes) | ✅ |
| [`config/litellm/config.yaml`](../config/litellm/config.yaml) | Qué modelo real hay detrás de cada alias | ✅ |
| [`plugins/hestia_guard/policy.yaml`](../plugins/hestia_guard/policy.yaml) | Qué acciones físicas son libres, piden confirmación o están prohibidas | ✅ |
| [`cron/jobs.json`](../cron/jobs.json) | Tareas programadas (llegan **pausadas**) | ✅ |
| [`skills/`](../skills/) | Habilidades de Hestia | ✅ |
| `.env` | Secretos y URLs | ❌ nunca |
| `USER.md` / `MEMORY.md` (en el perfil) | Lo que Hestia sabe de ti | ❌ datos personales |

## Tu perfil personal (`USER.md`)

Los datos personales **no** van en el repo, que es público. Viven en la memoria del perfil (`~/.hermes/profiles/hestia/memories/USER.md`, o dentro del volumen `hermes-data` en Docker). La forma más fácil de llenarlos es decírselos a Hestia:

> "Hestia, recuerda: vivo en Medellín, estudio Ingeniería de Software en la universidad X, mis materias son…, mis negocios son A (repo github.com/…, sitio …) y B (…), mi presupuesto mensual de mercado es…"

Plantilla sugerida:
```markdown
## Básico
- Nombre: …  · Ciudad: …  · Zona horaria: America/Bogota
- Idiomas: español (principal), inglés
## Universidad
- Universidad/plataforma: …  · Semestre: …  · Materias y horario: …
## Negocios
- Negocio A: repos …, sitio …, workflows n8n …
## Finanzas
- Hoja de gastos: …  · Pagos recurrentes: arriendo (día 5), internet (día 15)…
## Preferencias
- Respuestas por voz: cortas  · Temperatura para dormir: 20 °C
```

## Cambiar modelos
Todo se hace en `config/litellm/config.yaml`. Hermes solo conoce los alias:

| Alias | Por defecto (vía OpenRouter) | USD por millón de tokens, entrada/salida | Uso |
|---|---|---|---|
| `hestia-smart` | Claude Haiku 5.5 | 0,10 / 0,50 | Modelo principal: chat, casa, briefings |
| `hestia-deep` | Claude Sonnet 5.5 | 2 / 10 | Tareas difíciles: `/model hestia-deep` |
| `hestia-max` | Claude Opus 5.5 | 4 / 20 | Lo máximo, solo cuando lo pidas: `/model hestia-max` |
| `hestia-fast` | Ollama `qwen3.5:4b` (local) | gratis | Títulos, búsqueda de sesiones, compresión |
| `hestia-backup` | Gemini 3.8 Flash | 0,75 / 3,75 | Respaldo si Claude falla (otro proveedor) |

Precios de octubre de 2026. Los vigentes están en [openrouter.ai/models](https://openrouter.ai/models).

### OpenRouter (por defecto)
[OpenRouter](https://openrouter.ai) da acceso a cientos de modelos (Claude, Gemini, GPT, DeepSeek…) con **una sola key** y pago por uso, sin mensualidad.
1. Crea una cuenta en openrouter.ai y recarga créditos (con 5–10 USD alcanza para empezar).
2. Crea una key en [openrouter.ai/keys](https://openrouter.ai/keys) y ponle un **límite de crédito**. Es tu tope de gasto real.
3. Ponla en `.env` como `OPENROUTER_API_KEY`.

### API de Anthropic directa (alternativa)
En `config/litellm/config.yaml`, en cada alias de Claude, comenta las líneas de OpenRouter, descomenta las de *Anthropic directo* y llena `ANTHROPIC_API_KEY`. Pagas un poco menos que por OpenRouter, pero solo tienes Claude.

### ¿Y mi suscripción de Claude Pro/Max?
**No se usa como cerebro de Hestia.** Los términos de Anthropic reservan el login de la suscripción para Claude Code y sus apps, y usarlo en un agente de terceros puede hacer que te suspendan la cuenta. Hestia incluso le impide a Hermes tomar prestado tu login de Claude Code (`auth.adopt_external_logins: false`). Detalles en el [ADR-0005](adr/0005-modelos-y-suscripcion.md).

Lo que sí puedes hacer es **delegarle programación a Claude Code** con tu suscripción. Ver la sección siguiente.

Para que Hestia use un modelo **solo local**, cambia `hestia-smart` a `ollama_chat/qwen3.6:27b` (necesitas 24 GB de VRAM). Hermes recomienda 64k de contexto o más para el modelo principal.

**Enrutamiento por complejidad (opcional):** LiteLLM trae un *auto router* que clasifica cada petición (SIMPLE/MEDIUM/COMPLEX) y la envía al modelo adecuado. Ver la [documentación del auto router](https://docs.litellm.ai/docs/auto_router/). Jev (TypeSafe AI) puede reemplazar al clasificador cuando haya acceso a su API (roadmap, fase 3).

## Claude Code con tu suscripción (programación)
Con esto, cuando le pidas a Hestia *"usa Claude Code para arreglar el test roto de mi-web"*, ella le pasa el encargo al **CLI oficial de Claude Code**, que trabaja en el repo con tu plan Pro/Max. Te pide aprobación antes de cada encargo (skill [`delegar-claude-code`](../skills/desarrollo/delegar-claude-code/SKILL.md)).

**Docker**
1. En `.env`, apunta `HESTIA_WORKSPACE` a la carpeta de tus proyectos (en Windows, con barras normales: `C:/Users/tu-usuario/proyectos`) y reinicia con `docker compose up -d`. Se monta en `/workspace` del sandbox, el contenedor donde corren la terminal del agente y Claude Code. Que no contenga la carpeta de Hestia: el agente leería el `.env` (`scripts/doctor.sh` lo revisa).
2. En tu PC, en una terminal aparte, corre `claude setup-token`. Inicias sesión en el navegador y te muestra un token `sk-ant-oat01-…` válido por un año.
3. Corre `./scripts/claude-code-login.sh` y pega el token (no se muestra). El script lo guarda en el volumen con permisos 600 y prueba que funciona.

**Nativo (Linux, macOS o WSL)**: instala Claude Code (`npm install -g @anthropic-ai/claude-code`), inicia sesión con `claude` y copia `scripts/claude-hestia` a tu `PATH`. Sin archivo de token, el wrapper usa el login que ya tienes. En Windows nativo usa Docker o WSL para esta función.

**Reglas**
- **Nunca pegues el token en un chat**, tampoco con Hestia.
- Cada encargo pide tu aprobación y muestra el texto exacto que recibirá Claude Code. Si la conversación leyó correos o webs, la delegación se bloquea: revisa y usa `/guard limpiar`, o abre `/new`.
- Claude Code no recibe credenciales de push: los commits quedan locales y el push lo haces tú.
- Si Claude Code se queda sin cupo del plan, Hestia te avisa y no reintenta.
- Para revocar el acceso: borra el token (`docker compose exec -u hermes hestia-sandbox rm /opt/data/secrets/claude_code_oauth_token`) y revócalo en claude.ai.

## Activar integraciones por fase
En Docker no edites `enabled`: `hestia-init` enciende cada servidor cuando su credencial está en `.env`. En una instalación nativa no hay `hestia-init`: cambia `enabled` a `true` a mano. Home Assistant va en `config.yaml`. Lo que trae contenido ajeno lo leen las lectoras ([ADR-0013](adr/0013-dos-lectoras.md)): la web, `config/lectora/config.yaml`, y Google, GitHub y n8n, la **lectora personal**, `config/lectora-personal/config.yaml`.

| Servidor | Dónde | Fase | Requiere |
|---|---|---|---|
| `home_assistant` | `config.yaml` | 2 | `HASS_URL`, `HASS_TOKEN`, la integración MCP Server en HA |
| `google_workspace` | `config/lectora-personal/config.yaml` | 3 | profile `workspace`, `GOOGLE_OAUTH_*`, `USER_GOOGLE_EMAIL`, `GOOGLE_WORKSPACE_MCP_KEY` |
| `github` | `config/lectora-personal/config.yaml` | 3 | `GITHUB_PAT` (fine-grained, solo lectura) |
| `n8n` | `config/lectora-personal/config.yaml` | 3 | MCP de instancia activado en n8n 2.34 o más nueva, `N8N_MCP_URL`, `N8N_MCP_TOKEN` |

Después: `docker compose up -d --force-recreate hestia-init hestia-lectora-personal mcp-salida` (o `hestia` si cambiaste `config.yaml`). Hestia no lee esas fuentes: le pregunta a la lectora con `consultar_lectora` y recibe un resumen con los enlaces reemplazados.

La lectora personal solo tiene las herramientas de lectura que lista su `config.yaml` (`tools.include`) y está en una red sin salida a Internet: llega a GitHub y a n8n por `mcp-salida`, que no reenvía a nada más. Si agregas una herramienta a la lista, que sea de lectura, y que no traiga ni mande nada a una URL. Crear eventos, tareas o borradores, comentar en GitHub o reintentar en n8n todavía no están disponibles.

### Autorizar tu cuenta de Google
1. En Google Cloud Console crea un ID de cliente OAuth de tipo *App de escritorio* y llena `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET` y `USER_GOOGLE_EMAIL` en `.env`. Genera `GOOGLE_WORKSPACE_MCP_KEY` con `openssl rand -hex 32`.
2. `docker compose --profile workspace up -d`.
3. `./scripts/google-autorizar.sh` le pide tus calendarios al MCP; sin cuenta autorizada, imprime la URL de Google. Ábrela en el navegador de este equipo y acepta: Google vuelve a `http://localhost:8000/oauth2callback`. Corre el script otra vez: ahora lista tus calendarios. En un VPS, abre antes un túnel (`ssh -L 8000:localhost:8000 vps`).
4. Con `GOOGLE_WORKSPACE_MCP_KEY` en `.env`, la lectora personal ya tiene Google encendido. Pregúntale a Hestia por tu agenda.

El MCP no pide clave a sus clientes; la pide `google-workspace-proxy`, la única puerta hacia él. Solo `/oauth2callback` pasa sin clave, porque llega desde tu navegador.

## Cron
Las tareas de `cron/jobs.json` llegan **pausadas**. Actívalas:
```bash
hermes -p hestia cron list
hermes -p hestia cron resume hestia-briefing
# o desde Telegram: /cron
```
Crea las tuyas en lenguaje natural: *"Hestia, todos los viernes a las 6 pm recuérdame revisar las finanzas"*.

## Panel web
El panel es la Webapp de Hermes, en `http://127.0.0.1:9120` (desde fuera de casa, por el túnel del profile `remote`). Entra con `HESTIA_PANEL_USUARIO` y `HESTIA_PANEL_CLAVE`; sin sesión no da nada ([ADR-0019](adr/0019-panel-web.md)). Ahí están las conversaciones, la memoria, las skills y el uso y el costo por modelo. Lo que no trae:
- la auditoría del guardián: escribe `/guard auditoria` en cualquier chat, también el del panel (las últimas 15 entradas de `hestia_audit.jsonl`);
- las skills que Hestia escribió y esperan tu aprobación: `/skills` en el chat (`skills.write_approval: true`).

## Política del guardián
Enchufes (`switch`) y botones (`button`) piden confirmación. Para los de uso diario, lístalos en el `.env` por `entity_id` o por el nombre que usa Assist, y recrea el contenedor:
```bash
HESTIA_GUARD_PERMITIDAS=switch.lampara_sala,Ventilador cuarto
```
Sirve también para las escenas (`scene`) y los ayudantes (`input_boolean`) de uso diario, que sin ella piden confirmación ([ADR-0021](adr/0021-auditoria-final.md)). La lista solo vale cuando la orden dice que es un `switch`, un `button`, una escena o un ayudante. Un relé cuyo nombre, área o clase diga garaje o portón pregunta siempre, esté o no en la lista ([ADR-0009](adr/0009-switch-y-button.md)). Si tu portón tiene un nombre genérico, ponlo en `HESTIA_GUARD_SENSIBLES` (por `entity_id` y por nombre) y pedirá aprobación cada vez. El resto de la política está en [`plugins/hestia_guard/policy.yaml`](../plugins/hestia_guard/policy.yaml).
Ver el estado en el chat: `/guard`. Después de leer un correo sospechoso: `/new` para empezar limpio, o `/guard limpiar` si ya lo revisaste. `/guard limpiar` no quita la marca de datos personales: tras preguntar por tu correo, la terminal y la búsqueda web piden aprobación una vez en esa conversación ("permitir en esta sesión") ([ADR-0015](adr/0015-puente-y-temporizadores.md)).

### Una conversación marcada pide aprobación hasta `/new`
El guardián marca la **conversación**, no el mensaje, y la marca dura hasta que empiezas otra: también tras comprimir el contexto, tras reiniciar el gateway y en los subagentes. Es a propósito: lo que Hestia leyó sigue en su contexto, y una instrucción escondida ahí puede esperar al turno siguiente.

| Qué marca la conversación | Qué cambia después |
|---|---|
| **Contenido externo:** un comando de terminal, leer o buscar archivos, `execute_code`, la lectora (web o personal), el resultado de un subagente o de Claude Code, buscar en conversaciones pasadas, una imagen | Cada acción física (también una luz) pide aprobación **en cada turno**; delegar en Claude Code se bloquea; programar una tarea o escribir en la memoria pide aprobación en cada turno |
| **Datos personales:** preguntar por el correo, el calendario, las tareas, Drive, GitHub o n8n, o buscar en conversaciones pasadas | Además, la terminal, la lectora web y lo que pueda sacar datos piden aprobación **una vez** por conversación y herramienta; lo físico, programar una tarea y escribir en la memoria, en cada turno ("permitir en esta sesión" vale el resto de esa conversación) |

Leer el estado de la casa (`GetLiveContext`, las lecturas del plugin `homeassistant`) no marca. Un temporizador simple (duración y nombre) sigue libre.

**Cómo se ve.** En Telegram, la aprobación de Hermes trae el motivo: `⚠️ Hestia quiere ejecutar light.turn_off, pero en esta conversación se leyó contenido externo o tus datos (terminal)…`, o `📤 En esta conversación Hestia leyó tus datos personales (consultar_lectora) y quiere usar terminal…` con lo que va a salir. `/guard` dice qué marcó la conversación, y `/guard auditoria` lista las últimas decisiones.

**Cómo empezar limpio.** `/new` en Telegram o en el chat del panel abre otra conversación, sin marcas. Para no pedir aprobación a cada rato, separa: una conversación para la casa y otra para el correo, la terminal o el código. `/guard limpiar` quita solo la marca de contenido externo y solo si ya revisaste lo que se leyó; la de datos personales no se quita.

**Por voz no se puede aprobar.** La voz llega por la API, y Home Assistant no contesta las aprobaciones: lo que pide aprobación se **deniega** y Hestia te dice que lo pidas por Telegram ([04-voz.md](04-voz.md#aprobaciones-desde-la-voz)). Home Assistant reconoce una conversación de voz por cómo empieza: dos conversaciones que empiezan con la misma frase son la misma para el guardián. Si una quedó marcada (p. ej. "¿qué tengo hoy?" lee el calendario), las siguientes que empiecen igual también lo están; para limpiarla, borra esa conversación en el panel. Las órdenes simples ("apaga la luz de la sala") las resuelve Home Assistant sin Hestia si activaste "Preferir gestionar comandos localmente", y no pasan por el guardián.
