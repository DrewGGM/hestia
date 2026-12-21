# ADR-0008: Qué marca la sesión y qué se confirma siempre

- **Estado:** aceptada (2026-12-20)
- **Modifica:** [ADR-0004](0004-seguridad-acciones-fisicas.md), en la lista de fuentes que contaminan y en los scripts de cerradura y alarma

## Contexto
`hestia_guard` marca la sesión cuando una herramienta trae contenido que puede escribir otra persona. Con la marca, toda acción física pide confirmación y delegar en un agente de código se bloquea. Quedaban dos huecos:

- La terminal y las lecturas de archivos no marcaban. Ven `/workspace`, que trae README, issues exportados y dependencias de terceros, y lo que un comando haya bajado de Internet. Un `cat` de un archivo con instrucciones dejaba la sesión limpia.
- Marcar también las lecturas de Home Assistant haría que encender una luz pidiera confirmación después de cualquier consulta del estado de la casa. Hestia sería inusable por voz.

## Decisión
1. **Marcan la sesión:** `terminal`, `process_manage` y `read_terminal` (la salida de comandos), `execute_code`, `read_file` y `search_files`, además de las fuentes que ya marcaban. Las herramientas de archivos marcan siempre, no solo bajo `/workspace`: una ruta relativa o un enlace simbólico evitarían la marca, y lo que alcanzan fuera de `/workspace` también lo pudo escribir un comando.
2. **No marcan** las lecturas de Home Assistant (`GetLiveContext`, `ha_get_state`, `ha_list_entities`, `ha_list_services` y las utilidades MCP). El nombre de una entidad lo pone el dueño en su HA, no un tercero.
3. **Acciones sensibles** (`sensibles` en `policy.yaml`): piden aprobación **siempre**, con o sin marca. La clave de aprobación lleva el turno, así que "permitir siempre" no queda como permiso permanente. Son:
   - cerraduras y alarma: directas siguen **prohibidas**. Los scripts `script.hestia_abrir_cerradura`, `hestia_armar_alarma` y `hestia_modo_salir` dejan de ser libres: el guardián los confirma, y abrir la cerradura además confirma en el celular;
   - garajes y portones: en `cover`, `switch` y `button`, si el `entity_id`, el nombre, el área o la clase (`garage`, `gate`) dicen garaje, garage, portón, gate, reja o cancela, o si la orden no nombra cada entidad (sin nombre, `all`, un `device_id` o una etiqueta);
   - `valve` (llaves de gas y agua), `siren` y `camera`;
   - una orden sin dominio, o que enciende un script por su nombre: Assist podría resolverla a una cerradura;
   - lo que el dueño liste en `HESTIA_GUARD_SENSIBLES` (`.env`, por `entity_id` o por nombre). Si no se puede leer, todo lo físico es sensible.
4. El resto de `confirmar` (clima, persianas, scripts con nombre propio) pide aprobación y "permitir siempre" la recuerda para exactamente esos destinos: todas sus entidades, nombres, áreas y clases. Una orden sin destino o con `all`, o una cubierta, enchufe o botón por área, dispositivo o etiqueta, no deja permiso permanente: alcanzaría a lo que se agregue después, un portón incluido.
5. Si `policy.yaml` no se puede leer, todo lo físico es sensible.

## Consecuencias
- ✅ Leer la casa no genera fricción. Abrir algo que da acceso a la casa nunca pasa sin un sí del dueño en ese turno.
- ✅ `tests/hermes/verificar_plugins.py` lo prueba dentro de Hermes: tras `GetLiveContext` la luz pasa; la cerradura y el portón piden aprobación en una sesión limpia y en una contaminada, con una clave distinta en cada turno, y sin aprobación no llegan a Home Assistant; tras `terminal` o `read_file` la luz pide aprobación. También falla si Hermes renombra alguna de las herramientas que contaminan.
- ⚠️ Delegar en Claude Code se bloquea después de cualquier comando en la misma sesión. La skill `delegar-claude-code` ya no mira el repo con la terminal antes de delegar: le pide a Claude Code que revise `git status` y se detenga si hay cambios sin commit. Para un segundo encargo: `/new` o `/guard limpiar`.
- ⚠️ "Gate" también coincide con nombres como `switch.gateway`: pedirá aprobación cada turno. Es un falso positivo barato.
- ⚠️ Un portón con un nombre que no dice nada (`cover.entrada` sin clase) no se reconoce solo: hay que ponerlo en `HESTIA_GUARD_SENSIBLES`.
- Las intenciones de Assist de solo lectura y los temporizadores, salvo `HassStartTimer`, van en `lectura_fisica`, y las demás tienen su dominio en `dominio_por_herramienta`. `HassStartTimer` se confirma cada vez: su `conversation_command` es una orden que Home Assistant ejecuta al vencer, sin pasar por el guardián. Lo prueban `tests/hermes/verificar_plugins.py` dentro de Hermes (pide aprobación en cada turno y, sin ella, no llega a Home Assistant) y `tests/hermes/probar_sandbox.py` por la API del gateway real. Una intención nueva que Home Assistant agregue será sensible hasta clasificarla.
