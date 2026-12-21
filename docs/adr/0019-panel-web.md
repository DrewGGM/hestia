# ADR-0019: El panel es la Webapp de Hermes, y la auditoría del guardián se consulta con /guard auditoria

- **Estado:** aceptada (2026-12-20)
- **Completa:** la fase 4 del roadmap ("Webapp: memoria, skills pendientes de aprobar, auditoría y coste por modelo")

## Contexto
Hermes 1.0.7 trae la Webapp en el gateway (`webapp.enabled`, puerto 9120), con inicio de sesión por usuario y contraseña (`plugins/dashboard_auth/basic`: contraseña con scrypt, sesiones firmadas, 10 intentos por minuto y por IP). Leído en sus rutas: la memoria (`/api/memory`), las skills (`/api/skills`), las sesiones y el uso y el costo por modelo (`/api/analytics/models`). No muestra el registro de `hestia_guard` ni las skills pendientes de aprobar. Escribir un panel propio duplicaría la Webapp y su inicio de sesión.

## Decisión
1. El panel de Hestia es la Webapp de Hermes. `hestia-init` la enciende en el perfil default (el gateway), en `0.0.0.0:9120` dentro de Docker y publicada solo en `127.0.0.1`, con `HESTIA_PANEL_USUARIO`, `HESTIA_PANEL_CLAVE` y `HESTIA_PANEL_SECRETO`.
2. La auditoría se consulta con `/guard auditoria`: las últimas 15 entradas de `hestia_audit.jsonl`, en cualquier chat (Telegram, la terminal o el chat del panel).
3. Las skills pendientes se aprueban con `/skills` en el chat, como ya decía la guía.

## Consecuencias
- ✅ `tests/hermes/probar_sandbox.py`, con la pila real: sin sesión, la memoria, las skills y el uso por modelo responden 401 o 403; con una contraseña equivocada, el inicio de sesión responde 401; con la de `.env`, las tres responden 200.
- ✅ `tests/test_guard.py` prueba `/guard auditoria` vacía y con una acción bloqueada.
- ⚠️ El panel ve todo lo que ve el gateway: la clave del panel es tan sensible como la de la API. `doctor.sh` exige al menos 24 caracteres.
- ⚠️ Pendiente de verificación manual: recorrer el panel en un navegador con datos reales.
