# ADR-0017: hestia-init recibe los secretos por el entorno, y SOPS los descifra al lanzar compose

- **Estado:** aceptada (2026-12-20)
- **Modifica:** el [ADR-0007](0007-hermes-1-0.md), en cómo llegan las claves del agente al `.env` de su perfil

## Contexto
`docs/06-seguridad.md` recomendaba cifrar el `.env` con SOPS y lanzar `sops exec-env secrets.enc.env 'docker compose up -d'`. No funcionaba: `hestia-init` copiaba las claves del agente leyendo el archivo `.env` del repo, y sin ese archivo salía con error. Con `sops exec-env` las variables están en el entorno de `docker compose`, no en un archivo.

## Decisión
1. `hestia-init` ya no lee el `.env`. Compose le pasa por `environment` la lista cerrada de claves del agente (LiteLLM, Telegram, WhatsApp, Home Assistant, las listas del guardián, ElevenLabs y `TZ`), y el script escribe en el `.env` del perfil las que tienen valor, entre comillas simples (así un `#` no corta el valor). Las demás (panel, túnel, Google, GitHub, n8n) siguen sin llegar al perfil. Un valor con salto de línea (`\n` o `\r`), comilla simple, barra invertida o `${` detiene `hestia-init` con un error: podría añadir otra línea al `.env` del perfil o cambiar al leerse (Hermes expande `${VAR}`), y saltárselo dejaría, por ejemplo, al guardián sin `HESTIA_GUARD_SENSIBLES`.
2. Así, compose toma los secretos de donde estén: del `.env` del repo o del entorno de `sops exec-env`. `scripts/doctor.sh` y `scripts/google-autorizar.sh` también los leen del entorno si no hay `.env`.
3. La receta de SOPS usa age y el formato dotenv (`sops encrypt --age <pública> .env > secrets.enc.env`, que SOPS reconoce por la extensión). `secrets.enc.env` sigue en `.gitignore`: el repo es público.
4. `tests/hermes/probar_sandbox.py` pasa a darle las claves a compose por el entorno, con un `--env-file` vacío para que no lea el `.env` del repo y sin el montaje que lo reemplazaba en `hestia-init`: la prueba de la pila entera corre como con `sops exec-env`.

## Consecuencias
- ✅ El CI instala SOPS 3.13.3 (verificado contra su `checksums.txt`) y age, cifra `.env.example` con una llave de prueba, borra el `.env` y comprueba que `sops exec-env secrets.enc.env 'docker compose config'` le pasa a `hestia-init` el valor cifrado, y que `secrets.enc.env` no lo trae en claro.
- ✅ `probar_sandbox.py` levanta la pila sin ningún `.env`, con las claves en el entorno.
- ⚠️ Una clave nueva del agente hay que agregarla en dos lugares: `environment` de `hestia-init` en `docker-compose.yml` y `del_agente` en `docker/hestia-init.sh`.
- ⚠️ Lo que Hermes guarda queda en claro en sus volúmenes: el `.env` de cada perfil y los entornos de los contenedores. SOPS protege el archivo del repo y sus copias, no un disco en uso.
- ⚠️ Cada `docker compose` (también `ps`, `logs` y `exec`) necesita las variables: va dentro de `sops exec-env`.
- ⚠️ Pendiente de verificación manual: la receta completa en tu equipo, con tu llave de age y tu `.env`.
