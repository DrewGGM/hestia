# ADR-0012: La lectora en su propio contenedor, y redes que no se cruzan

- **Estado:** aceptada (2026-12-20)
- **Completa:** el [ADR-0006](0006-instancia-lectora.md) (el despliegue de la lectora) y el [ADR-0010](0010-gateway-separado-del-agente.md) (el sandbox alcanzaba los puertos del host)

## Contexto
- El plugin `hestia_lectora` estaba listo pero apagado: faltaba la instancia lectora. Mientras tanto la actuadora tenía las herramientas web y los MCP de Google Workspace, GitHub y n8n.
- El sandbox de la terminal llegaba a los puertos que publica el host, y Ollama, Wyoming y `google-workspace-mcp` no piden clave. Con el MCP de Google, un comando podía leer el correo sin pasar por el guardián.
- El saneo de `hestia_lectora` no reemplazaba los dominios con letras no latinas (`еvil.com/x` con "е" cirílica, `пример.рф/путь`), en punycode (`xn--...`) ni separados con "。", y la expresión tardaba un tiempo cuadrático con textos largos hechos a propósito (100 000 caracteres la colgaban).

Lo comprobado en el código de `google_workspace_mcp` v2.10.2:
- En HTTP sin OAuth 2.1 no autentica a sus clientes, y si no se fija `WORKSPACE_MCP_HOST` escucha solo en `127.0.0.1` del contenedor (`main.py`, `resolve_bind_host_for_transport`): con el compose anterior ningún otro contenedor le llegaba.
- Guarda las credenciales en `~/.google_workspace_mcp/credentials` salvo que se fije `WORKSPACE_MCP_CREDENTIALS_DIR`: el volumen montado en `/app/store_creds` no se usaba.
- OAuth 2.1 obliga al cliente MCP a hacer el flujo de Google con un navegador, que un gateway en Docker no tiene.
- La vuelta de Google (`/oauth2callback`) rechaza un `state` que el servidor no haya emitido; solo el modo stdio lo tolera.
- `WORKSPACE_MCP_READ_ONLY=true` pide solo permisos de lectura y quita las herramientas que escriben.

Lo comprobado en el código de Hermes 1.0.7:
- `platform_toolsets.api_server` es una lista cerrada para los turnos de la API, y los nombres que no son toolsets se toman como servidores MCP (`tools/toolsets.py`, `_get_platform_tools` y `_merge_mcp_servers`). `agent.disabled_toolsets` se resta al final.
- La API usa el modelo del perfil: el campo `model` de la petición solo cuenta con `direct_model_requests`. El perfil default toma `API_SERVER_KEY` del entorno.

## Decisión
1. **Servicio `hestia-lectora`:** otro gateway de Hermes con su propio volumen (`lectora-data`). Atiende en `http://hestia-lectora:8642/v1` con `HESTIA_LECTORA_KEY`, que ahora es obligatoria en `.env`. Su configuración es [`config/lectora/config.yaml`](../../config/lectora/config.yaml) y su `SOUL.md`, que `hestia-init` copia en cada arranque. Tiene solo las herramientas web y los MCP de Google Workspace, GitHub y n8n (apagados hasta decidir cómo separarlos de la web; ver abajo), los tres con `trust: untrusted`. No tiene terminal, archivos, código, memoria, skills, cron ni delegación, ni el Curator. No publica puertos.
2. **La actuadora** activa `hestia_lectora`, apaga el toolset `web` y se queda solo con el MCP de Home Assistant. Su `.env` deja de recibir `GITHUB_PAT`, `N8N_MCP_*` y la URL del MCP de Google; `hestia-init` le escribe `HESTIA_LECTORA_URL` y `HESTIA_LECTORA_KEY`.
3. **Google Workspace:** imagen fijada (`ghcr.io/taylorwilsdon/google_workspace_mcp:2.10.2`) en vez de construir `main`; una sola cuenta (`--single-user`), solo lectura, `WORKSPACE_MCP_HOST=0.0.0.0` y las credenciales en su volumen. Delante va **`google-workspace-proxy`** (Caddy 2.11.9, [`config/google-workspace/Caddyfile`](../../config/google-workspace/Caddyfile)), que exige `Authorization: Bearer $GOOGLE_WORKSPACE_MCP_KEY` a todo salvo a `/oauth2callback` y no arranca sin la clave. El MCP solo está en la red `google`, con la puerta.
4. **Redes:** `default` (gateway, LiteLLM, Ollama, Wyoming, `hestia-init`, túnel), `sandbox` (gateway y sandbox), `lectora` (gateway, lectora, LiteLLM y la puerta) y `google` (la puerta y el MCP). Todas salen a Internet.
5. **Puertos publicados:** los del gateway (8642, 9120) y LiteLLM (4000, que usan `doctor.sh` y Hestia en el PC), que piden su clave; el 8000 de la puerta, por donde vuelve Google desde tu navegador; y Wyoming. Ollama deja de publicarse. Wyoming se publica en `HESTIA_VOZ_IP` (por defecto `127.0.0.1`), porque Home Assistant le llega por ahí: con el profile `home` (red del host) basta `127.0.0.1`, y si HA corre en otro equipo hace falta la IP de la LAN. Antes estaba fijo en `127.0.0.1`, así que un HA en otro equipo no le llegaba.
6. **Saneo de la lectora:** un dominio con ruta es un enlace aunque tenga letras de cualquier alfabeto, venga en punycode, use "。" o termine en punto, y "://" marca un enlace con cualquier esquema. Las repeticiones van acotadas y "://" se busca desde el inicio de cada palabra: el tiempo crece en línea con el texto.

## Consecuencias
- ✅ `tests/hermes/probar_sandbox.py` lo prueba en CI con la pila real (Ollama, Wyoming y el MCP de Google son servidores vacíos en sus puertos; la puerta es Caddy de verdad). Desde la terminal del agente no se resuelve ningún servicio ajeno al sandbox, y no se abre conexión al MCP de Google, a Ollama ni a la lectora: ni por nombre, ni por IP, ni por el host. Por IP solo llega a lo que se publica (ver abajo), y la puerta del MCP le responde 401. La puerta responde 401 sin la clave, con otra o con un rodeo por `/oauth2callback/../mcp`, deja pasar la petición con la clave y la vuelta de Google sin ella. La lectora no resuelve el sandbox, Ollama, Wyoming ni el MCP. Hestia no tiene `web_search` ni `web_extract`; la lectora contesta por `consultar_lectora`, Hermes solo le ofrece `web_search` y `web_extract`, y si se le pide `terminal`, `read_file`, `execute_code`, `memory`, `skill_manage`, `delegate_task` o `browser_exec`, no existen.
- ✅ Probado en local con la imagen real del MCP (2.10.2) y un cliente OAuth falso: detrás de la puerta, `hermes mcp test` en la lectora conecta y descubre 11 herramientas, todas de lectura; `scripts/google-autorizar.sh` devuelve la URL de Google con permisos de solo lectura y vuelta a `localhost:8000`, y una vuelta con un `state` inventado se rechaza.
- ✅ `tests/test_lectora.py` cubre los dominios Unicode, el punycode, "。", el punto final, los puertos, las IP, más esquemas y los textos largos.
- ⚠️ El saneo no reconoce IPs en otras notaciones (`2130706433/x`, `127.1/x`), y toma por IP una versión de cuatro números (`1.2.3.4`). Conserva a propósito los dominios sueltos (`example.com`, como `factura.pdf`): un subdominio puede llevar datos (`secreto.evil.com`) y Telegram arma vista previa de un dominio. Y da algún falso positivo nuevo (`día.Después?` se vuelve `[enlace]`).
- ⚠️ Docker deja llegar a la IP de un contenedor en los puertos que publica desde cualquier red, aunque el contenedor no esté en la red de quien llama (lo mide la prueba en Docker Desktop con Docker 29.5). Publicar un puerto equivale a abrirlo al sandbox: por eso solo se publica lo que pide clave (la API y la Webapp, LiteLLM, la puerta del MCP) y Wyoming.
- ⚠️ **Riesgo residual, Wyoming:** el sandbox llega a Wyoming por la IP de su contenedor, y con `HESTIA_VOZ_IP` en la IP de la LAN, también por la IP del host. La prueba lo muestra como aviso. Con `127.0.0.1`, ni la IP del host ni `host.docker.internal` le llegaron en la prueba. Wyoming no guarda datos ni actúa sobre la casa: convierte audio en texto, texto en audio y detecta la palabra de activación. Lo peor que hace un comando es gastar CPU.
- ⚠️ En solo lectura el MCP no ofrece `start_google_auth`: la URL de Google la da la primera herramienta que se usa sin cuenta, y como el saneo de la lectora quita los enlaces, `scripts/google-autorizar.sh` la pide directo al MCP.
- ⚠️ La vuelta de Google se alcanza sin clave, también desde el sandbox por la IP de la puerta. Sin un `state` emitido por el MCP no hace nada. El puerto 8000 se publica siempre, aunque solo haga falta al autorizar la cuenta.
- ⚠️ **Escrituras pendientes:** la lectora es de solo lectura (Google en solo lectura, GitHub con `X-MCP-Readonly`) y la actuadora ya no tiene esos MCP. Crear eventos, tareas o borradores, comentar en GitHub y reintentar en n8n quedan fuera hasta diseñar cómo los hace la actuadora con aprobación. Las skills lo dicen.
- ⚠️ **No actives todavía Google, GitHub ni n8n en la lectora. Pendiente de decisión del dueño:**
  - Con `trust: untrusted`, Hermes pide aprobación para cualquier herramienta del servidor, también las de lectura (`tools/mcp/policy.py`), y una llamada a la API sin streaming no tiene quién apruebe: la lectora rechazaría todas sus llamadas MCP. Visto en el código de Hermes, no ejecutado.
  - La lectora tendría a la vez el correo y salida a Internet (`web_extract` y `web_search`): una inyección en un correo podría hacer que lea otros correos y los mande en la URL de una página. El saneo protege a la actuadora, no a la lectora.
  - Las opciones (separar una lectora web y una de datos personales sin web, o quitar la web mientras haya un MCP personal activo) cambian lo que Hestia puede hacer y lo que consume. Mientras tanto los tres MCP vienen apagados y la prueba solo cubre la lectora con la web.
- ⚠️ n8n: sus herramientas pueden ejecutar flujos.
- ⚠️ Buscar en la web pasa por la lectora: una vuelta más de modelo. Es más lento y cuesta un poco más.
- ⚠️ Otro gateway de Hermes: más memoria (límite de 2 GB). Si la lectora cae, Hestia arranca igual y `consultar_lectora` responde con un error.
- ⚠️ La lectora recibe `LITELLM_MASTER_KEY`, la clave maestra de LiteLLM. Una clave virtual limitada a sus modelos pide la base de datos de LiteLLM, que Hestia no usa.
- ⚠️ Un Ollama fuera del compose (`OLLAMA_API_BASE` por Tailscale) no pide clave y el sandbox le llega.
- ⚠️ Pendiente de verificación manual: la lectora con una cuenta real de Google, GitHub o n8n, y la autorización de Google a través de la puerta.
- Cerrar del todo la salida del sandbox (red `internal` y un proxy de salida con lista de dominios permitidos) queda como endurecimiento futuro en el roadmap.
