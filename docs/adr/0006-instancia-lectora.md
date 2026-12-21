# ADR-0006: La actuadora solo recibe resúmenes de la lectora

- **Estado:** aceptada (2026-12-20). La instancia lectora se despliega en el [ADR-0012](0012-lectora-y-redes.md).

## Contexto
ADR-0004 separa dos instancias. La **lectora** lee lo que escribe cualquiera (correo, calendario, web, GitHub, n8n) y no tiene acceso a la casa. La **actuadora** controla la casa y nunca lee ese contenido. Faltaba decidir cómo hablan entre ellas sin que el texto de un correo llegue tal cual al modelo que puede abrir una puerta.

## Decisión
- La actuadora tiene una sola herramienta para ese contenido: `consultar_lectora(pregunta, fuentes)` (plugin `hestia_lectora`). Llama a la API compatible con OpenAI de la lectora con `HESTIA_LECTORA_URL` y `HESTIA_LECTORA_KEY`, leídas del `.env` del perfil.
- La respuesta se reduce a un esquema fijo: `resumen`, hasta 20 `elementos` (`tipo`, `titulo`, `de`, `cuando`, `requiere_accion`, `detalle`) y hasta 5 `sospechoso`. Lo que no encaja se descarta, los textos se recortan, se quitan los caracteres invisibles (control, ancho cero, bidi, etiquetas Unicode) y los enlaces (con esquema, `www.`, `//` o un dominio con ruta) se reemplazan por `[enlace]`. Un correo suelto se conserva: es el remitente.
- La lectora informa en `sospechoso` cualquier instrucción que el contenido le dé a un asistente.
- `consultar_lectora` contamina la sesión en `hestia_guard`, igual que leer un correo: aunque el resumen esté saneado, sigue escrito a partir de contenido ajeno.

## Consecuencias
- ✅ Una inyección en un correo no puede llamar herramientas de la casa: la lectora no las tiene, y la actuadora recibe datos con forma fija y pide confirmación antes de actuar.
- ⚠️ Un texto libre dentro de `resumen` o `detalle` todavía puede intentar convencer al modelo. Por eso se mantiene la contaminación de la sesión.
- ✅ El contenedor `hestia-lectora`, la actuadora sin esos MCP ni las herramientas web, y `hestia_lectora` activo: [ADR-0012](0012-lectora-y-redes.md). Desde el [ADR-0013](0013-dos-lectoras.md) son dos lectoras: la web y la personal.
