# Voz: satélites, PC y notas de voz

Hestia escucha por tres caminos. Los tres terminan en el mismo cerebro.

| Camino | Wake word | STT → TTS | Dónde se configura |
|---|---|---|---|
| **Satélites por habitación** (HA Voice PE, ESP32-S3) | En el dispositivo: "Hey Jarvis" (ES), "Okay Nabu" (EN). Fase 4: "Hey Hestia" | Wyoming (profile `voice`) | Home Assistant → Asistentes de voz |
| **PC** | "Hey Hermes" (fase 4: "Hey Hestia") o push-to-talk `Ctrl+B` | faster-whisper local en Hermes → Edge/Piper/ElevenLabs | `config.yaml` → `stt`, `tts`, `wake_word` |
| **Telegram / WhatsApp** | — (nota de voz) | faster-whisper en Hermes → respuesta en texto o audio | `config.yaml` → `stt`, `tts` |

## 1. Satélites (Home Assistant)

### Servicios Wyoming
```bash
docker compose --profile voice up -d
```
En HA: **Ajustes → Dispositivos y servicios → Añadir → Wyoming Protocol**, tres veces:

| Servicio | Host | Puerto |
|---|---|---|
| STT (whisper/Parakeet) | IP del host de Docker | 10300 |
| TTS (Piper) | IP del host de Docker | 10200 |
| Wake word (openWakeWord) | IP del host de Docker | 10400 |

> Los puertos se publican en `HESTIA_VOZ_IP` (por defecto `127.0.0.1`, lo que necesita el profile `home`). Si HA corre en otra máquina, pon en `.env` la IP LAN de este host, o usa los add-ons equivalentes de HA OS (*Whisper*, *Piper*, *openWakeWord*). Con la IP de la LAN llega a Wyoming cualquier equipo de tu red, y también la terminal del agente (en Docker Desktop, le llega en todo caso): Wyoming no guarda datos ni actúa sobre la casa ([ADR-0012](adr/0012-lectora-y-redes.md)).

**STT:** sin opciones, wyoming-faster-whisper 3.13 elige el modelo por el idioma que pide cada pipeline. En español e inglés usa Fluid Speech Pro (Parakeet TDT v3 afinado) con sherpa-onnx: rápido en CPU, también en una Raspberry Pi. Con `WHISPER_ARGS` en `.env` lo cambias:

| Caso | `WHISPER_ARGS` |
|---|---|
| Por omisión (CPU, ES y EN) | vacío |
| Whisper en vez de Parakeet | `--stt-library faster-whisper --model small-int8` |
| GPU NVIDIA | Construye la imagen GPU (`Dockerfile.gpu` de [wyoming-faster-whisper](https://github.com/OHF-Voice/wyoming-faster-whisper)) y usa `--model large-v3-turbo --device cuda`. Con 8 GB de VRAM, mejor deja la GPU al LLM y quédate con el de omisión |

Un modelo fijo (`--model`) pasa todo a faster-whisper. Opcional: `--hass-token` sesga el reconocimiento hacia los nombres de tus dispositivos ("prende la *Govee* del estudio").

Las versiones de las imágenes están fijadas en `docker-compose.yml` (whisper 3.13.0, piper 2.5.7, openWakeWord 2.1.0; [ADR-0016](adr/0016-voz-y-home-assistant.md)). `tests/voz/probar_wyoming.py` levanta los tres en el CI y comprueba por Wyoming que whisper reconoce español e inglés, que piper tiene instalada `es_MX-claude-high` y que openWakeWord trae `hey_jarvis` y `okay_nabu`.

### Pipelines bilingües
HA usa **un idioma por pipeline**. Crea dos (Ajustes → Asistentes de voz):

| Pipeline | Idioma | STT | TTS | Agente de conversación | Wake word |
|---|---|---|---|---|---|
| **Hestia ES** | Español | Wyoming whisper (es) | Piper `es_MX-claude-high` | **Hestia** (ver abajo) | "Hey Jarvis" |
| **Hestia EN** | English | Wyoming whisper (en) | Piper `en_US-lessac-high` | **Hestia** | "Okay Nabu" |

Desde HA 2025.10 cada satélite puede tener **dos wake words, cada una con su pipeline**. Así dices "Hey Jarvis" para hablar en español y "Okay Nabu" para inglés. openWakeWord 2.x carga la palabra que pide cada pipeline; ya no se elige al arrancar.

### Conectar los satélites al cerebro de Hestia
Hestia expone una **API compatible con OpenAI** en `:8642` (el API server de Hermes). Para que los satélites hablen con Hestia y no con un LLM suelto, usa la integración oficial **llama.cpp** de Home Assistant (desde la 2026.8), que habla con cualquier API de *chat completions* compatible con OpenAI:

1. Ajustes → Dispositivos y servicios → Añadir integración → **llama.cpp**:
   - **URL:** `http://<host-docker>:8642/p/hestia/v1` (con el profile `home`, `http://127.0.0.1:8642/p/hestia/v1`)
   - **API key:** el valor de `HESTIA_API_KEY`
   - **Modelo:** `hestia`
2. En el agente que crea, deja **vacío "Controlar Home Assistant"** (las herramientas de IA): así HA no le manda sus propias funciones. Hestia controla la casa con las suyas (MCP de HA y plugin), con el guardián activo.
3. En cada pipeline, elige ese agente y activa **"Preferir gestionar comandos localmente"**. Las órdenes simples ("apaga la luz de la sala") las resuelve HA al instante y sin LLM. Lo demás ("¿qué tengo mañana y apaga todo cuando me vaya?") llega a Hestia.

HA guarda la conversación (5 minutos sin uso) y manda el historial completo en cada petición; Hermes la sigue como una sola sesión. Extended OpenAI Conversation (HACS) también sirve: para que no mande funciones hay que escribir `[]` en *Functions*, porque vacío vuelve a las de omisión.

#### Aprobaciones desde la voz
Una petición de voz llega por la API, y Home Assistant no contesta aprobaciones: lo que `hestia_guard` manda a confirmar (la cerradura, un enchufe, la terminal tras leer tu correo, una luz en una conversación marcada) se **deniega**. Es intencional: nadie abre nada gritando cerca de un micrófono. Hestia te lo dice en una frase ("eso necesita tu confirmación, pídemelo por Telegram", `SOUL.md`), y por Telegram Hermes te pregunta en el chat. Qué marca una conversación y cómo empezar otra: [03-configuracion.md](03-configuracion.md#una-conversación-marcada-pide-aprobación-hasta-new).

Si la petición llega sin stream, Hermes la deniega en el acto (la API sin nadie que apruebe: `approvals.unattended_mode`, que por omisión deniega); así lo mide la prueba de la pila. Con stream, Hermes ofrece la aprobación al cliente y espera `approvals.timeout` (300 s) antes de denegar, y Home Assistant puede cortar antes y decir que hubo un error. Cuál de los dos usa la integración llama.cpp está pendiente de verificar con tu Home Assistant.

> 🔎 **Pendiente de verificar con tu Home Assistant:** la integración llama.cpp contra Hestia, que no inyecte herramientas con "Controlar Home Assistant" vacío, y cuánto espera HA antes de cortar una respuesta que tarda. Prueba primero con "¿qué hora es?" y "¿qué tengo hoy?".

### Hardware de satélites
| Opción | Precio aprox. | Notas |
|---|---|---|
| **Home Assistant Voice PE** | 59 USD | ✅ Recomendado. Cancelación de eco (XMOS), wake word en el dispositivo, buen micrófono |
| ESP32-S3-BOX-3 | 50 USD | Con pantalla. Firmware ESPHome oficial |
| ESP32-S3 + INMP441 + MAX98357 (DIY) | 10–15 USD | Barato, requiere soldar y ajustar |
| Raspberry Pi + ReSpeaker | 60–100 USD | `linux-voice-assistant` (experimental). `wyoming-satellite` está archivado |

Firmware: [`voice/esphome/hestia-satelite-voice-pe.yaml`](../voice/esphome/hestia-satelite-voice-pe.yaml).

## 2. PC (voice mode de Hermes)

La voz en el PC necesita un micrófono, así que Hermes debe correr **nativo** en el PC, no en Docker:

```bash
# Windows (PowerShell) o Linux/macOS: instala Hermes
#   https://hermes-agent.nousresearch.com/docs/getting-started/installation
hermes profile install github.com/DrewGGM/hestia --alias
hestia chat
# dentro del chat:
/voice on        # push-to-talk con Ctrl+B
/wake on         # escucha continua con "Hey Hermes"
```

El Hestia del PC puede usar el mismo LiteLLM del servidor (`LITELLM_BASE_URL=http://<servidor>:4000/v1` en `~/.hermes/profiles/hestia/.env`, por Tailscale). Hay que tener presente que **la memoria es por instalación**: el PC y el servidor son dos instancias con memoria propia. En la fase 4 el cliente de voz Pipecat se conectará directo a la API del servidor y habrá una sola memoria.

## 3. Notas de voz (Telegram/WhatsApp)
Funcionan desde la fase 1: mándale un audio al bot y Hermes lo transcribe con faster-whisper, que detecta solo si hablas español o inglés.
- Para que **responda con audio**, activa `voice.auto_tts: true` o pídeselo ("respóndeme en audio").
- Para las burbujas de voz de Telegram con Piper o Edge hace falta **ffmpeg**. La imagen Docker ya lo trae.

## 4. Voz única ES/EN (fase 4)
Con Piper, el español y el inglés son dos voces distintas. Para una sola identidad vocal:
- **ElevenLabs** `eleven_flash_v2_5`: unos 200 ms, la misma voz en 32 idiomas. `tts.provider: elevenlabs`.
- **Chatterbox Multilingual** (MIT, local): clona una voz de referencia en 23 idiomas. Añade marca de agua.
- **Edge** `en-US-AvaMultilingualNeural`: gratis y multilingüe, aunque con acento neutro.
