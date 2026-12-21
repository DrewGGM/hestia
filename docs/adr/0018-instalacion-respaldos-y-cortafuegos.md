# ADR-0018: Instalador, copias de seguridad con hermes backup y cortafuegos del host

- **Estado:** aceptada (2026-12-20)
- **Completa:** el [ADR-0013](0013-dos-lectoras.md), que dejó como aviso que en Linux las lectoras llegan a los servicios del host

## Contexto
- Instalar pedía copiar `.env.example` e inventar siete claves a mano; con una de ejemplo, la pila arranca con un secreto publicado.
- No había copias de seguridad. El volumen `hermes-data` guarda la memoria, las skills, las sesiones, el cron, el `.env` de cada perfil y la llave SSH del sandbox, con bases SQLite que no se pueden copiar en caliente con `tar`. Hermes 1.0.7 trae `hermes backup` (zip con las bases copiadas con `sqlite3.backup()`) y `hermes import`.
- En Linux, un contenedor llega al host por la IP del bridge de su red, también desde una red `internal`, y con ella a lo que escuche en todas sus interfaces: en el CI, las dos lectoras abren el SSH del runner. Es tráfico hacia el host (cadena `INPUT`), que la cadena `DOCKER-USER` no ve.

## Decisión
1. **`scripts/instalar.sh`:** comprueba Docker y Compose, crea `.env` desde `.env.example` con claves aleatorias (`sk-` para LiteLLM) y permisos 600, y no toca un `.env` que ya existe. Con `--arrancar` levanta la pila con los profiles que le pasen y, en Linux, corre el cortafuegos (con `sudo` solo para eso) y `doctor.sh`.
2. **`scripts/cortafuegos.sh`:** en la cadena `HESTIA-<proyecto>`, al principio de `INPUT`, rechaza lo que entra al host por el bridge de las redes `sandbox`, `lectora`, `personal` y, si existe (profile `workspace`), `google`, salvo las respuestas a conexiones del propio host. Va por interfaz y no por subred: cubre también IPv6 y direcciones fuera de la subred. Rehace la cadena cada vez. No toca el tráfico hacia Internet ni entre contenedores. El gateway y LiteLLM tienen `gw_priority: 1` en la red `default` (su ruta hacia el host va por ella), y el gateway, `host.docker.internal`, que en Linux no existe sin `extra_hosts`. En IPv6 deja pasar el descubrimiento de vecinos, que no es una conexión establecida.
3. **`scripts/respaldo.sh`:** `hermes backup` dentro del gateway, en su `/tmp` (una copia a medias no entra en la siguiente), y de ahí a `respaldos/` (en `.gitignore`) con permisos 600. Con `HESTIA_RESPALDO_AGE` pasa por age camino al archivo: a la carpeta de copias solo llega cifrado. El zip en claro pasa por el `/tmp` del contenedor, que está en el disco del host (como el volumen, que ya tiene los mismos secretos), y se borra al terminar. **`scripts/restaurar.sh`:** detiene el gateway, le pasa la copia (descifrada por age si es `.age`) a `hermes import --force` por la entrada estándar, en un contenedor aparte con el mismo volumen, y vuelve a levantar `hestia-init` y el gateway, también si algo falla.
4. Quedan fuera de la copia: el token de Claude Code del sandbox (se vuelve a poner con `claude-code-login.sh`), los volúmenes de las lectoras (su configuración sale del repo) y Home Assistant, que tiene sus propias copias automáticas.

## Consecuencias
- ✅ `tests/hermes/probar_sandbox.py`, en el CI (Linux), corre el cortafuegos con la pila arriba: desde las dos lectoras y el sandbox ya no se llega a nada del host, ni por la IP de su bridge, ni por `host.docker.internal`, ni por la IP de la LAN; el gateway sí llega al SSH del runner. Antes era un aviso.
- ✅ `probar_sandbox.py` escribe una marca en la memoria de Hestia, hace la copia, borra la marca, restaura y comprueba que la marca volvió y que la API responde.
- ✅ El CI corre `instalar.sh` en una copia del repo: el `.env` queda con permisos 600, sin ningún `cambia-esto` y con la clave de LiteLLM en `sk-`.
- ⚠️ Las reglas no sobreviven a un reinicio del host y no siguen a una red recreada con `docker compose down`. La guía propone un servicio de systemd que corre el script después de Docker y lo reintenta si las redes aún no están; `netfilter-persistent` guardaría también las cadenas de Docker. `doctor.sh` no lo revisa.
- ⚠️ Con el profile `home`, `HASS_URL` debe llegar al host por la red `default` (`host.docker.internal` o la IP de la LAN), no por la IP del bridge de otra red de Hestia.
- ⚠️ Solo iptables (o iptables-nft). Un host con firewalld o reglas nftables propias puede necesitar la regla equivalente a mano.
- ⚠️ La copia trae secretos (los `.env` de los perfiles y la llave SSH del sandbox): sin `HESTIA_RESPALDO_AGE` queda en claro.
- ⚠️ Pendiente de verificación manual: restaurar una copia en otra máquina, y el cortafuegos en un host con Home Assistant real.
