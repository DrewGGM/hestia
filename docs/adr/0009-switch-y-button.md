# ADR-0009: Enchufes y botones piden confirmación, salvo los que el dueño lista

- **Estado:** aceptada (2026-12-20)
- **Modifica:** [ADR-0004](0004-seguridad-acciones-fisicas.md), en los dominios libres

## Contexto
`switch` y `button` eran libres. Detrás de un enchufe puede haber una estufa, una bomba de agua o el relé de un portón, y un botón puede abrir una puerta o reiniciar el router. Home Assistant no dice qué hay detrás: `device_class: outlet` describe el enchufe, no lo conectado.

## Decisión
- `switch` y `button` pasan a `confirmar`.
- El dueño lista las entidades que no deben preguntar en `HESTIA_GUARD_PERMITIDAS` (`.env`, separadas por comas). Vacía por defecto. Cada entrada es un `entity_id` (`switch.lampara_sala`) o el nombre que usa Assist (`Lámpara sala`), sin distinguir mayúsculas ni tildes. `hestia-init` la copia al `.env` del perfil y el guardián la lee en cada llamada con el alcance de secretos del perfil (ADR-0007).
- La lista solo vale en los dominios de `dominios_con_permitidas` (`switch`, `button`) y solo si **todo** lo que nombra la llamada está listado. Una orden sin nombre, con `all`, o que añade un área, un piso, un dispositivo, una etiqueta o una clase (en los argumentos, en `target` o en `data`) pregunta: Home Assistant suma esos destinos a la entidad listada.
- No gana sobre la marca de contaminación ni sobre las acciones sensibles del [ADR-0008](0008-marca-y-acciones-sensibles.md): un relé que diga portón pregunta en cada turno aunque esté en la lista.
- Va en el `.env` y no en `policy.yaml` porque `hermes profile update` puede reemplazar el plugin, y el `.env` es la fuente de verdad que ya edita el dueño.

## Consecuencias
- ✅ Un enchufe desconocido no se enciende sin un sí. Los de uso diario se liberan con una línea.
- ✅ Probado dentro de Hermes: el enchufe listado llega al servidor MCP falso y el otro no, y el listado pide aprobación en una sesión contaminada.
- ⚠️ "Permitir siempre" en la aprobación de un enchufe también lo libera, pero queda en la lista de aprobaciones de Hermes, no en `HESTIA_GUARD_PERMITIDAS`.
