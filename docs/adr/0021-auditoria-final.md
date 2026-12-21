# ADR-0021: Escenas, ayudantes y controles se confirman, la memoria se trata como una orden diferida, y lo que queda abierto de la auditoría final

- **Estado:** aceptada (2026-12-21)
- **Modifica:** el [ADR-0008](0008-marca-y-acciones-sensibles.md) (dominios libres), el [ADR-0009](0009-switch-y-button.md) (lista del dueño) y el [ADR-0015](0015-puente-y-temporizadores.md) (la memoria)

## Contexto
La pasada final de `find-bugs` y `security-audit` sobre todo el repo, comprobada con el guardián en las pruebas, encontró:
1. `scene`, `input_boolean` y `remote` eran libres en una conversación limpia. Una escena puede fijar `cover.garaje: open`, un ayudante puede disparar una automatización que abre algo, y un control de RF o IR puede mandar `abrir_porton`.
2. Escribir en la memoria tras contenido externo no pedía nada (solo tras datos personales, una vez por conversación). Una memoria envenenada llega a todas las conversaciones que vienen después, sin marcas.
3. Una delegación larga se aprobaba viendo solo el principio y el final del encargo.
4. La aprobación de una acción física no mostraba sus argumentos: `script.hestia_abrir_cerradura` con `cerradura: all` se veía igual que con una sola cerradura, y el script la aceptaba.

## Decisión
1. `scene`, `input_boolean` y `remote` pasan a `confirmar`. Las escenas y los ayudantes de uso diario se pueden dejar libres en `HESTIA_GUARD_PERMITIDAS`, salvo los que digan garaje o portón; los controles no, porque un control permitido mandaría cualquier orden. El mensaje de "permitir siempre" dice que vale para cualquier orden de ese servicio sobre ese destino.
2. `memory` está en `diferidas`: en una conversación con cualquiera de las dos marcas pide aprobación en cada turno, mostrando lo que se guarda. Una revisión automática de la memoria que corra sin nadie que apruebe se denegaría (leído en el código de Hermes para la API y el cron; no probado con la revisión).
3. Un encargo de delegación que no cabe entero en el mensaje de aprobación (`MAX_RESUMEN`) se bloquea: hay que dividirlo.
4. Las aprobaciones de lo físico muestran los argumentos, con los caracteres invisibles escapados. `hestia_abrir_cerradura` solo sigue con un `entity_id` de cerradura que exista.

## Lo que queda abierto
- **El token de Claude Code está al alcance de la terminal.** El sandbox corre como `hermes`, que es dueño de `/opt/data/secrets/claude_code_oauth_token`, y sale a Internet. Tras contenido externo, la terminal no pide aprobación (solo tras datos personales), así que una inyección en un archivo de `/workspace` o en un resumen de la lectora web podría sacarlo. Y el reconocimiento de la delegación es por el texto del comando: `"claude-hestia"`, `cl''aude-hestia` o `execute_code` con `subprocess` no se reconocen. Cerrarlo pide una decisión del dueño: dejar el token fuera del alcance del agente (un `claude-hestia` que lo lea con otro usuario, o en otro contenedor), o pedir aprobación para cada comando en una conversación marcada, que es casi cada comando.
- **El sandbox y la lectora web llegan a la LAN.** El cortafuegos cierra el host, no lo que hay detrás: desde la terminal se alcanza un Home Assistant en otro equipo y cualquier dispositivo de la red sin clave (relés Shelly o Tasmota, ESPHome, MQTT), sin pasar por el guardián. Se cierra con reglas en `DOCKER-USER` que rechacen los rangos privados desde esos bridges, salvo su propia subred, o con un proxy de salida con lista de dominios (las ideas futuras del roadmap). No se hizo aquí porque pide probarlo en el CI con una red que haga de LAN.
- **`/workspace` es tu carpeta de proyectos, con escritura.** Un comando inyectado puede dejar un hook de git o una tarea del editor que corra en tu PC la próxima vez que abras el proyecto. Monta ahí solo lo que delegas en Claude Code.
- **Quien tiene `HESTIA_API_KEY` puede contestar las aprobaciones** que se piden por la API con stream (`/v1/runs/{id}/approval`): esa clave, que tiene Home Assistant, vale lo que el dueño. Leído en el código de Hermes, no probado.
- Bajos, registrados: las imágenes van por etiqueta y no por digest, y las acciones del CI por etiqueta y no por SHA; las lectoras reciben `LITELLM_MASTER_KEY` y no una clave virtual de LiteLLM propia; dos procesos que escriban `marcas.json` a la vez pueden perder una marca del otro hasta la siguiente escritura.

## Consecuencias
- ✅ `tests/test_guard.py`: las escenas, los ayudantes y los controles piden aprobación y la aprobación muestra la entidad; una escena o un ayudante que diga garaje o portón no se deja libre aunque esté en la lista; la memoria pide en cada turno tras cualquier marca; un encargo largo se bloquea.
- ⚠️ `_resumen` escapa los caracteres de control, de formato y bidi, pero no los de relleno visibles como espacio (U+3164, U+2800) ni los homoglifos.
- ⚠️ Más fricción: "activa la escena noche" pide aprobación hasta que la pongas en `HESTIA_GUARD_PERMITIDAS`.
