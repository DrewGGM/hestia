# ADR-0016: Voz con versiones fijadas, modelo por idioma, y Home Assistant habla con Hestia por la integración llama.cpp

- **Estado:** aceptada (2026-12-20)
- **Completa:** el [ADR-0002](0002-home-assistant-hub.md) (Home Assistant como capa de domótica) y el [ADR-0012](0012-lectora-y-redes.md) (Wyoming publicado para Home Assistant)

## Contexto
- Las imágenes de Wyoming, Home Assistant, Ollama y cloudflared iban en `latest` o `stable`, contra lo que promete `docs/06-seguridad.md` ("versión fijada").
- Lo verificado en el código y las versiones de diciembre de 2026: wyoming-faster-whisper 3.13.0, sin `--model`, elige el modelo por el idioma de cada petición (en español e inglés, Fluid Speech Pro, un Parakeet TDT v3 afinado, con sherpa-onnx); con `--model` fijo pasa todo a faster-whisper, y el compose le daba `small-int8` y `--language es`. wyoming-openwakeword 2.x ignora `--preload-model` y carga la palabra que pide Home Assistant. wyoming-piper 2.5.7 descarga la voz de `--voice` al arrancar.
- La guía recomendaba Extended OpenAI Conversation (HACS) para que los satélites hablen con Hestia. Home Assistant trae desde la 2026.8 la integración **llama.cpp**, que habla con cualquier API de chat completions compatible con OpenAI (URL, clave y modelo), sin herramientas si "Controlar Home Assistant" queda vacío. La integración OpenAI oficial no acepta otra URL.
- La guía decía que una aprobación pedida durante una petición de voz se podía dar desde Telegram o la Webapp. Leído en el código de Hermes 1.0.7: una petición por la API solo expone su aprobación al mismo cliente (evento `approval.request` del stream y `POST /v1/runs/{id}/approval`), y Home Assistant no la contesta. Se deniega al vencer `approvals.timeout`.

## Decisión
1. Versiones fijadas en `docker-compose.yml`: wyoming-whisper 3.13.0, wyoming-piper 2.5.7, wyoming-openwakeword 2.1.0, Home Assistant 2026.12.3, Ollama 0.40.25 y cloudflared 2026.12.2. Cada una se cambia con su variable (`WYOMING_WHISPER_VERSION` y las demás).
2. whisper arranca sin `--model` ni `--language`: un solo servicio sirve a los pipelines en español y en inglés. `WHISPER_ARGS` agrega opciones (otro modelo, GPU). Se quitan `WHISPER_MODEL`, `WHISPER_LANGUAGE`, `WHISPER_LIBRARY` y `WAKE_WORD_MODEL`.
3. openWakeWord solo recibe `--custom-model-dir /custom`.
4. La guía de voz usa la integración llama.cpp, con "Controlar Home Assistant" vacío, contra `http://<host>:8642/p/hestia/v1`. Extended OpenAI Conversation queda como alternativa, con `[]` en *Functions* (vacío vuelve a las de omisión).
5. La guía dice la verdad sobre las aprobaciones por voz: lo que pide confirmación se deniega; para eso está Telegram.

## Consecuencias
- ✅ `tests/voz/probar_wyoming.py`, en un job aparte del CI, levanta las tres imágenes con sus modelos y les pregunta por Wyoming (`describe`/`info`): whisper reconoce español e inglés, piper tiene instalada `es_MX-claude-high` y openWakeWord trae `hey_jarvis` y `okay_nabu`.
- ⚠️ La primera vez whisper descarga su modelo (cientos de MB) antes de contestar.
- ⚠️ Por voz no se puede aprobar nada, y la petición espera `approvals.timeout` (300 s) antes de denegarse: Home Assistant puede cortar antes y decir que hubo un error.
- ⚠️ Pendiente de verificación manual: la integración llama.cpp contra Hestia con un Home Assistant real, los satélites (Voice PE con "Hey Jarvis" y "Okay Nabu"), el reconocimiento real en español, y cuánto espera Home Assistant una respuesta lenta.
