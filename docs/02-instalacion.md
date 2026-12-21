# Instalación

Hay dos formas de instalar Hestia y se pueden combinar:

| Modo | Para qué | Comando clave |
|---|---|---|
| **A. Servidor (Docker)** | El cerebro 24/7: Telegram, cron, Home Assistant, API para satélites | `docker compose up -d` |
| **B. Nativo (perfil de Hermes)** | Voz en el PC con micrófono, chat en la terminal | `hermes profile install github.com/DrewGGM/hestia` |

## Requisitos

| | Mínimo | Recomendado |
|---|---|---|
| Servidor | 2 vCPU, 4 GB RAM, Docker 24+ | 4+ núcleos, 16 GB RAM, GPU NVIDIA de 8 GB o más para el modelo local |
| Cuentas | API key de OpenRouter (o de Anthropic) | + bot de Telegram, Claude Pro/Max para delegar programación, Google Cloud (OAuth) |
| Casa | — | Home Assistant + al menos un satélite Voice PE |

## A. Servidor con Docker

```bash
git clone https://github.com/DrewGGM/hestia.git
cd hestia
./scripts/instalar.sh     # crea .env con claves aleatorias y permisos 600
# Edita .env: OPENROUTER_API_KEY, TELEGRAM_*, HASS_* (las claves internas ya están)
./scripts/instalar.sh --arrancar --profile local --profile voice
```

`--arrancar` levanta la pila con los profiles que le pases y, en Linux, corre [`scripts/cortafuegos.sh`](../scripts/cortafuegos.sh) (con `sudo`, solo eso) y `doctor.sh`. Con SOPS no uses `--arrancar`: `sops exec-env secrets.enc.env 'docker compose up -d'` y después `sudo ./scripts/cortafuegos.sh`. A mano: `cp .env.example .env`, cambia cada `cambia-esto` y sigue abajo.

Elige los profiles según tu caso:

```bash
# Solo cerebro (nube), por ejemplo en un VPS
docker compose up -d

# Casa sin GPU: cerebro + modelo local + voz
docker compose --profile local --profile voice up -d

# Casa con GPU NVIDIA
docker compose -f docker-compose.yml -f compose.gpu.yaml --profile local --profile voice up -d

# Todo, incluido Home Assistant y Google Workspace (Linux)
docker compose --profile local --profile voice --profile home --profile workspace up -d
```

Qué pasa al arrancar:
0. La primera vez, Compose construye la imagen `hestia-agent`: la oficial de Hermes más el CLI de Claude Code ([`docker/Dockerfile`](../docker/Dockerfile)).
1. `hestia-init` instala la distribución (este repo) como perfil `hestia` dentro del volumen de Hermes e instala el plugin `homeassistant`.
2. `litellm` levanta el router de modelos en `:4000`.
3. `hestia-sandbox` levanta el contenedor donde corren la terminal y los archivos del agente, con `/workspace`. El gateway entra por SSH con una llave que genera `hestia-init` ([ADR-0010](adr/0010-gateway-separado-del-agente.md)).
4. `hestia-lectora` y `hestia-lectora-personal` arrancan las dos lectoras: otros gateways de Hermes, sin terminal ni casa, que le contestan a Hestia con un resumen. La web lee páginas ([ADR-0012](adr/0012-lectora-y-redes.md), `config/lectora/config.yaml`); la personal, el correo, el calendario, las tareas, Drive, GitHub y n8n, solo con herramientas de lectura y sin salida a Internet salvo `mcp-salida` hacia GitHub y n8n ([ADR-0013](adr/0013-dos-lectoras.md), `config/lectora-personal/config.yaml`).
5. `hestia` arranca el gateway de Hermes, que atiende el perfil `hestia`: Telegram, cron, eventos de HA, la API en `:8642/p/hestia/v1` y la Webapp en `:9120` (usuario y contraseña de `HESTIA_PANEL_*`).

`hestia-init` copia al perfil `hestia` las claves que usa el agente, que compose le pasa desde tu `.env` (o desde `sops exec-env`): edita siempre el `.env` del repo y luego `docker compose up -d --force-recreate hestia-init hestia` ([ADR-0007](adr/0007-hermes-1-0.md), [ADR-0017](adr/0017-secretos-por-el-entorno.md)).

### Cortafuegos del host (Linux)
En Linux, un contenedor llega al host por la IP del bridge de su red, también desde una red interna, y con ella a lo que escuche en todas sus interfaces: el SSH del servidor o Home Assistant con el profile `home`. Docker no lo filtra (es tráfico hacia el host, cadena `INPUT`, no `DOCKER-USER`). Con la pila arriba:
```bash
sudo ./scripts/cortafuegos.sh
```
Rechaza lo que entra al host por los bridges de las redes del sandbox, las lectoras y el MCP de Google (salvo respuestas a conexiones del host), en la cadena `HESTIA-hestia`. El gateway sale por la red `default` (`gw_priority`, de un Docker Engine reciente: se probó con el 29) y sigue llegando a Home Assistant por `host.docker.internal` o la IP de la LAN. Las reglas no sobreviven a un reinicio ni a `docker compose down`, que recrea las redes: no las guardes con `netfilter-persistent` (guardaría también las cadenas de Docker, y en Ubuntu choca con ufw); deja que systemd vuelva a correr el script después de Docker. Que corra una copia de root, no la del repo (quien pueda escribir en el repo tendría root en el siguiente arranque): `sudo install -o root -g root -m 755 scripts/cortafuegos.sh /usr/local/sbin/hestia-cortafuegos`, y repítelo cuando el script cambie.
```ini
# /etc/systemd/system/hestia-cortafuegos.service
[Unit]
After=docker.service
Requires=docker.service
[Service]
Type=oneshot
ExecStartPre=/bin/sleep 20
ExecStart=/usr/local/sbin/hestia-cortafuegos
Restart=on-failure
RestartSec=15
[Install]
WantedBy=multi-user.target
```
`sudo systemctl enable --now hestia-cortafuegos`, y vuelve a correrlo (`sudo systemctl start hestia-cortafuegos`) después de un `docker compose down` y `up`: `sudo -E ./scripts/doctor.sh` avisa si una red quedó sin su regla o si INPUT ya no salta a la cadena (con SOPS: `sops exec-env secrets.enc.env 'sudo -E ./scripts/doctor.sh'`) ([ADR-0018](adr/0018-instalacion-respaldos-y-cortafuegos.md)). Si el DNS de tu red es el propio host (Pi-hole o dnsmasq en su IP), los contenedores de esas redes que le pregunten directo quedan sin respuesta; el DNS de Docker no pasa por ahí. Un `firewalld --reload` con el backend de iptables borra el salto a la cadena: vuelve a correr el script. En Docker Desktop no aplica: el host es la VM de Docker.

### Copias de seguridad
```bash
HESTIA_RESPALDO_AGE=<tu clave pública de age> ./scripts/respaldo.sh      # → respaldos/hestia-<fecha>.zip.age
./scripts/restaurar.sh respaldos/hestia-<fecha>.zip.age
```
`respaldo.sh` corre `hermes backup` en el gateway: memoria, skills, sesiones, cron, el `.env` de cada perfil y la llave SSH con la que el gateway entra al sandbox, con las bases SQLite copiadas de forma consistente. Con `HESTIA_RESPALDO_AGE` el zip pasa cifrado del contenedor al archivo; sin ella queda en claro (trae secretos). `restaurar.sh` detiene el gateway, le pasa la copia a `hermes import` por la entrada estándar en un contenedor aparte y vuelve a levantar `hestia-init` y el gateway, también si la importación falla; la configuración vuelve a salir del repo. `hermes import` sobrescribe lo que trae la copia pero no borra lo que se creó después (una skill nueva, p. ej.): si restauras para deshacer un incidente, revisa y borra eso a mano. No entran el token de Claude Code (`claude-code-login.sh` lo vuelve a poner), los volúmenes de las lectoras (se rehacen solos) ni Home Assistant: usa sus copias automáticas (Ajustes → Sistema → Copias de seguridad). Programa la copia con cron, p. ej. `0 3 * * * cd /ruta/hestia && HESTIA_RESPALDO_AGE=age1... ./scripts/respaldo.sh`; con SOPS, dentro de `sops exec-env secrets.enc.env '...'` y con `SOPS_AGE_KEY_FILE` apuntando a la llave.

Verifica:
```bash
./scripts/doctor.sh                      # chequeo completo
docker compose logs -f hestia            # logs del agente
docker compose exec hestia hermes -p hestia doctor
```

Escríbele a tu bot de Telegram: *"Hola Hestia, ¿quién eres?"*.

**Actualizar Hestia** (después de `git pull`): `docker compose up -d --force-recreate hestia-init hestia`. En Docker, el `config.yaml` del repo es la fuente de verdad.

**Actualizar Hermes:** cambia `HERMES_VERSION` en `.env` (revisa antes el changelog) y `docker compose up -d`.

### Windows (Docker Desktop)
- Usa WSL2 como backend. Para la GPU: Docker Desktop + driver NVIDIA reciente; `compose.gpu.yaml` funciona igual.
- El profile `home` (Home Assistant con `network_mode: host`) **no** funciona bien en Docker Desktop. Usa HA OS en otra máquina.
- Los datos de Hermes van en un volumen con nombre (`hermes-data`) y no en una carpeta de Windows: un bind mount en Windows corrompe la base SQLite de Hermes.

## B. Nativo (PC con micrófono)

1. Instala Hermes Agent: https://hermes-agent.nousresearch.com/docs/getting-started/installation
   ```powershell
   # Windows (PowerShell)
   iex (irm https://hermes-agent.nousresearch.com/install.ps1)
   ```
   ```bash
   # Linux / macOS / WSL2
   curl -fsSL https://hermes-agent.nousresearch.com/install.sh | bash
   ```
2. Instala Hestia como perfil:
   ```bash
   hermes profile install github.com/DrewGGM/hestia --alias
   ```
3. Llena `~/.hermes/profiles/hestia/.env` (el instalador deja un `.env.EXAMPLE`). Lo mínimo es `LITELLM_BASE_URL` y `LITELLM_MASTER_KEY`, apuntando al LiteLLM de tu servidor o a uno local (`docker compose up -d litellm`).
4. Plugin de Home Assistant: `hestia plugins install homeassistant --enable`
5. Usa la voz:
   ```bash
   hestia chat
   /voice on     # Ctrl+B para hablar
   /wake on      # "Hey Hermes"
   ```
6. Actualizar: `hermes profile update hestia` (tu `config.yaml` local se conserva; `--force-config` lo reemplaza).

## C. VPS + casa (remoto)

1. **Tailscale** en el VPS (en el host, no en un contenedor) y en la máquina de Home Assistant. Los contenedores salen por la red del host.
2. En `.env` del VPS: `HASS_URL=http://<nombre-magicdns-de-ha>:8123`.
3. ACL de Tailscale mínima:
   ```json
   { "grants": [ { "src": ["tag:hestia"], "dst": ["tag:ha"], "ip": ["tcp:8123"] } ] }
   ```
4. Webapp: `--profile remote` con `CLOUDFLARE_TUNNEL_TOKEN` y, en `HESTIA_PANEL_URL`, la URL pública (`https://hestia.tu-dominio.com`): la Webapp rechaza las escrituras que no vienen de su propia dirección. En Cloudflare Zero Trust, crea la ruta pública hacia `http://hestia:9120` **protegida con Access** (tu correo). La Webapp sigue pidiendo su usuario y contraseña detrás de Access ([ADR-0020](adr/0020-perfil-remoto.md)).
5. Si quieres el modelo local de tu PC con GPU: `OLLAMA_API_BASE=http://<ip-tailscale-del-pc>:11434`.
6. Google OAuth en un VPS: haz el primer login con un túnel SSH (`ssh -L 8000:localhost:8000 vps`) y abre la URL de autorización en tu navegador.

## Siguientes pasos
- [Configuración](03-configuracion.md): personalizar a Hestia y tu `USER.md`
- [Domótica](05-domotica.md)
- [Voz](04-voz.md)
- [Seguridad](06-seguridad.md): **léela antes de exponer nada**
