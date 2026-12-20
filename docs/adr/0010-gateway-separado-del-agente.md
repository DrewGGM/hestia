# ADR-0010: La terminal del agente corre en un sandbox aparte del gateway

- **Estado:** aceptada (2026-12-20)
- **Resuelve:** el riesgo que dejó abierto el [ADR-0007](0007-hermes-1-0.md)

## Contexto
En Hermes el agente vive dentro del proceso del gateway, y la terminal con el backend `local` abre comandos como el mismo usuario. Un comando del agente podía leer `/proc/<pid>/environ` del gateway, donde están la clave, el usuario y el secreto de sesión de la Webapp en la que se aprueban las acciones, y todo el volumen de Hermes: el `.env` de cada perfil, la llave del API, `state.db`, el código y la política de `hestia_guard`.

Lo comprobado en el código de Hermes 1.0.7:
- Las herramientas de archivos (`read_file`, `write_file`, `patch`, `search_files`) y `execute_code` usan el mismo entorno que la terminal (`ShellFileOperations` sobre el backend). Con un backend remoto no leen el disco del gateway; las imágenes que no están en la caché de medios también se leen en el sandbox.
- El backend `ssh` existe y es el que no pide nada más: el backend `docker` necesita el socket de Docker en el gateway, que equivale a root en el host.
- En un gateway con varios perfiles, la sección `terminal` del `config.yaml` de cada perfil se aplica a sus turnos (`terminal_scope`); un perfil secundario no hereda la del default.
- Con `ssh_sync_files: false` Hermes no sube skills, credenciales ni caché al remoto, y con `ssh_passthrough_env: false` no reenvía variables.
- Las aprobaciones de comandos peligrosos siguen activas con `ssh`: Hermes solo se las salta en contenedores aislados (`docker` sin montajes, `modal`, `daytona`).

## Decisión
- Servicio nuevo **`hestia-sandbox`**: la misma imagen `hestia-agent` (con `openssh-server`), sin el arranque s6, con `sshd` como el usuario `hermes`, sin root, en el puerto 2222 ([`docker/sshd_config`](../../docker/sshd_config)). Tiene su propio volumen (`sandbox-data`, el `HOME` con el token de Claude Code) y `/workspace`. No monta `hermes-data` ni recibe ningún secreto.
- El gateway (`hestia`) deja de montar `/workspace`.
- `hestia-init` genera una llave ed25519 del gateway (queda en `hermes-data`) y la llave de host del sandbox, y deja en el volumen `sandbox-ssh` la pública con `restrict,pty` y la llave de host. Escribe `known_hosts` del gateway, así que la conexión no confía en la primera llave que aparezca.
- `hestia-init` configura `terminal.backend: ssh` hacia `hestia-sandbox`, con `cwd: /workspace`, sin sincronizar archivos ni reenviar variables, en el perfil `hestia` y en el default.
- Red `sandbox` solo entre el gateway y el sandbox: desde la terminal no se resuelve LiteLLM ni ningún otro servicio del compose. El sandbox sí sale a Internet (git, npm, Claude Code), a la red de la casa y al host.
- Claude Code corre en el sandbox: `claude-code-login.sh` guarda ahí el token.
- Las herramientas de Hermes que corren en el gateway y podrían leer o escribir su disco se cierran: el toolset `browser` queda apagado en `config.yaml` (`browser_exec` ejecuta Python del agente en el gateway), y `hestia_guard` bloquea `text_to_speech` con `output_path` (escribiría donde el agente diga dentro de `/opt/data`).

## Consecuencias
- ✅ `tests/hermes/probar_sandbox.py` lo prueba con la pila real, un `.env` temporal con claves aleatorias y un modelo falso que pide herramientas por la API de Hestia. Corre en CI. Pone un canario (un valor con nombre neutro, que Hermes no oculta) en el entorno y en el volumen del gateway, y comprueba primero que ahí están. Después, la terminal lista el entorno de **todos** los procesos que ve, `/opt/data` y los `.env`, y devuelve todo en base64 para que la redacción de Hermes no lo esconda: no aparecen ni el canario ni las claves, el comando corre como `hermes` en `hestia-sandbox` por SSH y no resuelve LiteLLM. `read_file` lee el `hostname` del sandbox y no encuentra el canario, y `browser_exec` no está disponible.
- ✅ La terminal y los archivos del agente no pueden editar la política de `hestia_guard`, su `.env` ni su `config.yaml`.
- ⚠️ Desde el sandbox se llega por red a la API (`hestia:8642`) y a la Webapp (`hestia:9120`) del gateway. Las dos piden su clave, que el sandbox no tiene.
- ⚠️ Otras herramientas siguen corriendo en el gateway: `web_search` y `web_extract`, visión sobre la caché de medios, voz, memoria, skills (con `skills.write_approval`) y cron. Ninguna ejecuta código del agente ni lee rutas arbitrarias. Quitar las web de la actuadora llega con la lectora ([ADR-0006](0006-instancia-lectora.md)).
- ⚠️ **Pendiente de decisión:** el sandbox llega a los puertos que el host publica. En Docker Desktop, `host.docker.internal` alcanza incluso los publicados en `127.0.0.1`; en Linux, los servicios que escuchan en las interfaces del host y Home Assistant con `network_mode: host`. Los que piden clave (LiteLLM, la API, la Webapp, Home Assistant) no se ven afectados, pero Ollama, Wyoming y `google-workspace-mcp` no piden: con este último, un comando podría leer el correo sin pasar por el guardián. Cerrarlo del todo exige una red `internal` y un proxy de salida con una lista de dominios permitidos, que limita lo que el agente puede descargar.
- ⚠️ Una skill con scripts propios no los encuentra en el sandbox, porque Hermes no sincroniza archivos. Las skills de Hestia no traen scripts.
- ⚠️ El `HOME` del agente es otro volumen: lo que Claude Code o la terminal dejen fuera de `/workspace` vive en `sandbox-data`.
