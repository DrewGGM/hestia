<div align="center">

# 🔥 Hestia

**Tu asistente personal tipo JARVIS, open source: controla tu casa, escucha y habla en español e inglés, gestiona tu agenda, tu correo y tus proyectos, y aprende habilidades nuevas.**

*Hermes es el mensajero que sale al mundo; Hestia guarda el hogar.*
Hestia está construida sobre [Hermes Agent](https://github.com/NousResearch/hermes-agent) y [Home Assistant](https://www.home-assistant.io/).

[![CI](https://github.com/DrewGGM/hestia/actions/workflows/ci.yml/badge.svg)](https://github.com/DrewGGM/hestia/actions/workflows/ci.yml)
![Hermes](https://img.shields.io/badge/Hermes_Agent-v1.0.7-7c3aed)
![License](https://img.shields.io/badge/license-MIT-green)
![Estado](https://img.shields.io/badge/estado-construido%2C_falta_verificar_con_cuentas-orange)

</div>

---

## ¿Qué hace?

| | |
|---|---|
| 🏠 **Casa** | Luces, enchufes, clima, persianas, escenas y rutinas con *cualquier* marca: Tuya, Xiaomi, Zigbee, Matter, Alexa/Google… a través de Home Assistant |
| 🎙️ **Voz** | Satélites por habitación ("Hey Jarvis" / "Okay Nabu", y pronto "Hey Hestia"), voz en el PC y notas de voz por Telegram/WhatsApp. Bilingüe ES/EN |
| 📅 **Agenda y correo** | Briefing diario, captura rápida de tareas y recordatorios, triage de Gmail y borradores |
| 💼 **Negocios y código** | Estado de repos, builds, sitios y workflows de n8n. Resumen semanal. **Delega programación a Claude Code con tu suscripción Pro/Max** |
| 🎓 **Universidad** | Entregas, notas necesarias y plan de estudio |
| 💰 **Finanzas** | Registro de gastos, vencimientos y resumen mensual |
| 🧠 **Automejora** | Memoria persistente y skills que escribe ella misma, **con tu aprobación** |
| 🛡️ **Seguridad** | Confirmación humana para acciones físicas sensibles y protección contra la inyección de prompts desde correos o webs |

## Cómo está hecha

Hestia **reutiliza** proyectos maduros en lugar de reinventarlos. Su código propio es configuración, skills y un plugin de seguridad.

```mermaid
flowchart LR
  U((Tú)) -->|voz| SAT[Satélites<br/>HA Voice PE]
  U -->|Telegram / WhatsApp| H
  U -->|voz en el PC| H
  SAT --> HA[Home Assistant<br/>Assist + Wyoming]
  HA -->|API OpenAI-compatible| H[🔥 Hestia<br/>Hermes Agent<br/>+ skills + hestia_guard]
  H --> L[LiteLLM]
  L --> C[Claude vía OpenRouter]
  L --> O[Ollama local]
  H -->|delega código| CC[Claude Code<br/>tu suscripción]
  H -->|MCP| HA
  H -->|consultar_lectora| LW[Lectora web<br/>sin datos personales]
  H -->|consultar_lectora| LP[Lectora personal<br/>solo lectura, sin Internet]
  LW --> W[web]
  LP -->|MCP| G[Google Workspace · GitHub · n8n]
  HA --> D[Tuya · Zigbee · Matter · ...]
```

| Capa | Proyecto | Por qué |
|---|---|---|
| Agente | **Hermes Agent** (Nous Research, MIT) | Memoria, skills autogeneradas, más de 21 gateways, voz, cron, MCP y plugins. Unas 252k ★ |
| Casa | **Home Assistant** | Más de 3.000 integraciones, MCP Server nativo y pipeline de voz |
| Modelos | **LiteLLM** + OpenRouter (Claude Haiku/Sonnet/Opus, Gemini) + Ollama | Híbrido: lo privado y rápido en local, lo complejo en la nube. Una sola key |
| Código | **Claude Code** (CLI oficial) | Programación pesada con tu suscripción, de forma permitida ([ADR-0005](docs/adr/0005-modelos-y-suscripcion.md)) |
| Voz | **Wyoming** (Parakeet/Whisper, Piper, openWakeWord) + microWakeWord | Local, con español nativo |

¿Por qué estas piezas y no OpenClaw, Letta o un agente desde cero? Lee la **[investigación completa](docs/00-investigacion.md)**, con fuentes verificadas.

## Inicio rápido

### Opción A: servidor con Docker (recomendado para 24/7)

```bash
git clone https://github.com/DrewGGM/hestia.git && cd hestia
./scripts/instalar.sh         # .env con claves aleatorias; luego pon OPENROUTER_API_KEY y TELEGRAM_*
./scripts/instalar.sh --arrancar   # cerebro (Hermes + LiteLLM), cortafuegos del host y doctor
```

Escríbele a tu bot de Telegram: *"Hola Hestia, ¿quién eres?"* 👋

Añade capacidades con profiles:
```bash
docker compose --profile local --profile voice up -d                               # + modelo local + voz
docker compose -f docker-compose.yml -f compose.gpu.yaml --profile local up -d     # con GPU NVIDIA
```

### Opción B: nativo en tu PC (voz con micrófono)

```bash
# 1. Instala Hermes Agent
curl -fsSL https://hermes-agent.nousresearch.com/install.sh | bash          # Linux/macOS/WSL
# iex (irm https://hermes-agent.nousresearch.com/install.ps1)              # Windows PowerShell

# 2. Instala Hestia como perfil
hermes profile install github.com/DrewGGM/hestia --alias

# 3. Habla con ella
hestia chat        # luego /voice on (Ctrl+B) o /wake on ("Hey Hermes")
```

📖 Guía completa: **[docs/02-instalacion.md](docs/02-instalacion.md)**: Windows, VPS + Tailscale y Cloudflare Tunnel.

## Documentación

| Guía | Contenido |
|---|---|
| [00 · Investigación](docs/00-investigacion.md) | Comparativa de frameworks, voz, domótica y seguridad, con fuentes |
| [01 · Arquitectura](docs/01-arquitectura.md) | Capas, flujos y topologías de despliegue |
| [02 · Instalación](docs/02-instalacion.md) | Docker, nativo, Windows y VPS |
| [03 · Configuración](docs/03-configuracion.md) | Modelos, `USER.md`, integraciones por fase y cron |
| [04 · Voz](docs/04-voz.md) | Satélites, pipelines bilingües y voz en el PC |
| [05 · Domótica](docs/05-domotica.md) | Home Assistant paso a paso y qué comprar |
| [06 · Seguridad](docs/06-seguridad.md) | Modelo de amenazas y checklist ⚠️ **léela** |
| [07 · Skills y plugins](docs/07-skills-y-plugins.md) | Cómo enseñarle cosas nuevas |
| [08 · Roadmap](docs/08-roadmap.md) | Fases del proyecto |
| [ADRs](docs/adr/) | Decisiones de diseño |

## Skills incluidas

| Categoría | Skill | Ejemplo |
|---|---|---|
| Hogar | `control-casa` | "Apaga las luces de la sala" |
| Hogar | `escenas-y-rutinas` | "Me voy a dormir" · "Cada noche a las 11 apaga el calentador" |
| Productividad | `briefing-diario` | "Buenos días, ¿qué tengo hoy?" (también por cron a las 7:00) |
| Productividad | `captura-rapida` | "Recuérdame mañana a las 3 llamar al banco" |
| Productividad | `gestion-correo` | "¿Algo importante en el correo?" |
| Universidad | `universidad` | "¿Cuánto necesito en el final para pasar?" |
| Finanzas | `finanzas-personales` | "Gasté 45 mil en mercado" |
| Negocios | `estado-negocios` | "¿Cómo van los proyectos?" |
| Desarrollo | `delegar-claude-code` | "Usa Claude Code para arreglar el test roto de mi-web" |
| Sistema | `automejora` | "Aprende a…" · revisión semanal de memoria y skills |

## Seguridad en 30 segundos

Un asistente que lee tu correo **y** abre tu puerta es un objetivo. Esto es lo que hace Hestia:
- 🔒 **Cerraduras y alarma nunca se exponen al agente.** Solo funcionan con scripts que te piden confirmación en el celular.
- 🧪 **El contenido externo marca la conversación.** Después de leer un correo o una web, *cualquier* acción física pide aprobación (`hestia_guard`), también en los subagentes.
- 📤 **Hestia no hace de puente.** Después de leer tu correo, tu agenda, GitHub o n8n, la terminal, la búsqueda web y lo que pueda sacar esos datos piden tu aprobación.
- ✋ **Lo irreversible pide aprobación:** comandos peligrosos, skills nuevas, cada encargo a Claude Code y los temporizadores que llevan una orden. Hestia no escribe en Google, GitHub ni n8n.
- 🔑 **Tu suscripción de Claude no se usa como cerebro:** eso va contra los términos de Anthropic. Solo la usa el CLI oficial de Claude Code cuando le delegas programación.
- 🌐 **Nada se expone a Internet:** lo publicado escucha en `127.0.0.1` (Wyoming, en la LAN si tu HA está en otro equipo), y el acceso remoto va por Tailscale o Cloudflare Access.
- 📨 **El contenido ajeno lo leen otras instancias:** la web la lee una lectora sin ningún dato personal; el correo, el calendario, GitHub y n8n, otra con solo herramientas de lectura y sin salida a Internet. Ninguna tiene terminal ni acceso a la casa, y Hestia solo recibe un resumen con forma fija y los enlaces reemplazados.
- 📜 **Auditoría:** cada acción física queda registrada en `logs/hestia_audit.jsonl` (`/guard auditoria`).
- 🔐 **Secretos y copias:** el `.env` puede ir cifrado con SOPS, y las copias de seguridad, con age.

## Estado

🚧 **Construido y probado con falsos; falta verificarlo con cuentas y con la casa.** Están la distribución de Hermes, las skills, el guardián, las dos lectoras, la voz (Wyoming), el panel, SOPS, las copias de seguridad, el instalador y el cortafuegos del host, todo probado en CI con modelos y servidores falsos. Falta la primera conversación con una key real, Home Assistant y los satélites reales, las cuentas de Google, GitHub y n8n, y el acceso remoto: la lista completa está en [Pendiente de verificación manual o con cuentas](docs/08-roadmap.md#pendiente-de-verificación-manual-o-con-cuentas).

## Desarrollo

```bash
pip install pytest pyyaml
pytest -q                  # pruebas del guardián + validación de skills, YAML y compose
python tests/hermes/probar_sandbox.py   # la pila entera con modelos y servidores falsos (Docker)
python tests/voz/probar_wyoming.py      # las imágenes de voz, de verdad (descarga más de 1 GB)
```

## Créditos

Hestia se apoya en el trabajo de [Nous Research](https://github.com/NousResearch/hermes-agent), [Open Home Foundation / Home Assistant](https://www.home-assistant.io/), [Wyoming / Rhasspy](https://github.com/OHF-Voice), [LiteLLM](https://github.com/BerriAI/litellm), [Ollama](https://ollama.com) y la comunidad de [agentskills.io](https://agentskills.io).

Licencia [MIT](LICENSE).
