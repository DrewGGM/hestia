---
name: estado-negocios
description: Supervisar los negocios y proyectos de software del usuario (repos de GitHub, releases, issues, deploys, workflows de n8n, sitios web, redes sociales). Úsala cuando el usuario pregunte "¿cómo va X?", "¿hay issues nuevos?", "¿pasó el build?", "¿el sitio está arriba?", "resume la semana de los proyectos".
version: 1.0.0
metadata:
  hermes:
    tags: [negocios, desarrollo, github, n8n]
---

# Estado de negocios y proyectos

La lista de negocios, repos, URLs y workflows vive en **`USER.md`** (sección *Negocios*), no aquí.

## Chequeos
GitHub, n8n y los sitios los leen las lectoras: pregúntales con `consultar_lectora` en dos llamadas: **primero** `fuentes: ["web"]` para los sitios, con solo sus URLs públicas, y cuando responda, en otra llamada aparte (no en el mismo lote), `fuentes: ["github", "n8n"]`. En ese orden: tras leer GitHub o n8n, preguntarle a la web pide la aprobación del dueño, y en el resumen programado no hay quién apruebe.

Si la lectora responde que no tiene acceso a una fuente, díselo al usuario: no completes con suposiciones.

| Qué | Qué pedirle |
|---|---|
| Repos | PRs abiertos, issues nuevos, el último release y el estado de los checks de `main` |
| Builds y deploys | Estado del último workflow de GitHub Actions |
| Sitios web | Si cada URL responde y si el certificado vence pronto |
| Automatizaciones | Ejecuciones fallidas de n8n en las últimas 24 h |
| Redes | Solo si existe un flujo de publicación configurado. Hestia **no publica** sin aprobación |

## Formato
- "¿Cómo va todo?" → una línea por negocio con un semáforo 🟢🟡🔴 y solo los detalles de lo que no está en verde.
- Resumen semanal (cron, lunes 8:00): qué se movió, qué está bloqueado y qué vence.

## Permisos
- Por ahora todo es de solo lectura: comentar o crear issues en GitHub y reintentar en n8n todavía no están disponibles. Dile al usuario qué haría falta.
- **Mergear, borrar ramas, crear releases o hacer push nunca** sin orden explícita y confirmación.
