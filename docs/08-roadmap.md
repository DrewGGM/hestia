# Roadmap por fases

Cada fase deja algo **usable**. Hestia sirve desde la fase 1. Las siguientes suman canales, más seguridad y autonomía.

Marcado ✅ solo lo que se ejecutó (en el CI o en la pila de prueba con modelos y servidores falsos). Lo que pide cuentas, hardware o la casa real está construido y queda sin marcar, con *pendiente de verificación manual*.

## Pendiente de verificación manual o con cuentas
Todo esto está construido y probado con falsos; falta hacerlo una vez con lo real. Es la lista completa: las fases de abajo remiten aquí.

1. **Primera conversación con una key real de OpenRouter** (`OPENROUTER_API_KEY`): que Hestia responda, use sus skills y diga por Telegram lo que el guardián bloquea ([03-configuracion.md](03-configuracion.md)).
2. **Home Assistant real** ([05-domotica.md](05-domotica.md), ADR-0014, ADR-0015): que su MCP conecte con el usuario `hestia`, cómo nombra los scripts `script.hestia_*` como herramientas, si expone `HassStartTimer` con los campos de la lista cerrada (puede ocultarlo si ningún dispositivo maneja temporizadores), y la aprobación "por esta sesión" desde Telegram con un modelo real.
3. **Integración llama.cpp de Home Assistant contra Hestia y satélites Voice PE** ([04-voz.md](04-voz.md), ADR-0016): que no inyecte herramientas con "Controlar Home Assistant" vacío, si manda las peticiones con stream o sin él (sin stream, lo que pide aprobación se deniega en el acto; con stream, tras `approvals.timeout`), cuánto espera antes de cortar, y las dos wake words por pipeline.
4. **Voz en el PC**: el voice mode de Hermes nativo, con micrófono ([04-voz.md](04-voz.md#2-pc-voice-mode-de-hermes)).
5. **Cuentas de Google, GitHub y n8n** en la lectora personal, incluida la autorización de Google con el navegador (`scripts/google-autorizar.sh`, [03-configuracion.md](03-configuracion.md#autorizar-tu-cuenta-de-google)) ([ADR-0013](adr/0013-dos-lectoras.md)).
6. **Acceso remoto**: Tailscale en el host con sus ACL, y Cloudflare Tunnel con Access delante de la Webapp y `HESTIA_PANEL_URL` ([ADR-0020](adr/0020-perfil-remoto.md)).
7. **Restaurar una copia en otra máquina** (`scripts/restaurar.sh`; en el CI se probó la ida y vuelta en la misma) ([ADR-0018](adr/0018-instalacion-respaldos-y-cortafuegos.md)).
8. **El cortafuegos en un host con Home Assistant** (`scripts/cortafuegos.sh` con el profile `home` o un HA en el mismo host): que el gateway siga llegando a HA y el sandbox y las lectoras no, y que el servicio de systemd lo rehaga tras reiniciar ([02-instalacion.md](02-instalacion.md#cortafuegos-del-host-linux)).
9. **Delegar en Claude Code con la suscripción** (`scripts/claude-code-login.sh` y la skill `delegar-claude-code`, ADR-0005): pide la cuenta de Claude.

## Fase 0: Fundaciones ✅
- [x] Investigación profunda y verificada ([00-investigacion.md](00-investigacion.md))
- [x] Arquitectura y ADRs
- [x] Repo público, estructura, README y guías

## Fase 1: Cerebro + chat (semana 1)
**Meta:** hablar con Hestia por Telegram (texto y notas de voz) y desde la terminal del PC.
- [x] `docker compose up -d`: Hermes v1.0.7 + LiteLLM v1.114.2 arrancan sanos y la API responde en `/p/hestia/v1` (ADR-0007, ADR-0011), probado en CI con un modelo falso
- [ ] Primera conversación real con una key de OpenRouter
- [ ] Claude vía OpenRouter (Haiku a diario, Sonnet/Opus bajo demanda) y Ollama `qwen3.5:4b` como modelo auxiliar
- [ ] Delegar programación a Claude Code con la suscripción Pro/Max (`delegar-claude-code`, ADR-0005)
- [ ] Personalidad de Hestia (`SOUL.md`) bilingüe
- [ ] Gateway de Telegram con allowlist
- [ ] Skills: `briefing-diario`, `captura-rapida`
- [x] Plugin `hestia_guard` activo, probado en CI dentro de Hermes con servidores MCP falsos (`tests/hermes`). Las marcas duran toda la conversación, también en subagentes, y se guardan en disco (ADR-0015). La terminal y los archivos marcan la conversación; cerraduras, alarma, portones, gas y agua se confirman cada vez; enchufes y botones piden confirmación salvo los que liste el dueño (ADR-0008, ADR-0009)
- [x] La terminal y los archivos del agente corren en `hestia-sandbox`, fuera del gateway: probado en CI que no alcanzan la clave del panel ni el volumen del gateway (ADR-0010)
- [x] Solo se publican los puertos que se usan desde fuera de Docker, y las redes separan el sandbox, la lectora y el MCP de Google: probado en CI que desde el sandbox no se llega al MCP de Google, Ollama ni la lectora, y que la puerta del MCP pide clave. Wyoming queda al alcance como riesgo residual (ADR-0012)
- [ ] Voice mode de Hermes en el PC ("Hey Hermes" mientras se entrena "Hey Hestia"): pendiente de verificación manual, con micrófono
- [x] Instalador (`scripts/instalar.sh`: `.env` con claves aleatorias) y cortafuegos del host (`scripts/cortafuegos.sh`): probado en CI que, con él, ni el sandbox ni las lectoras llegan a nada del host y el gateway sí (ADR-0018)

## Fase 2: Casa (semanas 2–3)
**Meta:** controlar la casa por chat y por voz desde un satélite.
- [ ] Home Assistant (profile `home` con 2026.12.3, o uno existente): construido; pendiente de verificación manual con tu HA
- [ ] Usuario `hestia` no admin, exposición mínima y scripts con confirmación
- [ ] MCP Server de HA conectado a Hermes y plugin `homeassistant`: probado por la API con un MCP falso (ADR-0014); pendiente con un HA real
- [x] Temporizadores: uno simple es libre y uno con una orden diferida se confirma cada vez, por lista cerrada de campos; probado dentro de Hermes y por la API (ADR-0015)
- [x] Wyoming (profile `voice`, versiones fijadas): probado en CI con las imágenes reales que whisper reconoce ES y EN, piper tiene `es_MX-claude-high` y openWakeWord trae `hey_jarvis` y `okay_nabu` (ADR-0016)
- [ ] Primer satélite: HA Voice PE con "Hey Jarvis" (ES) y "Okay Nabu" (EN)
- [ ] Satélites conectados al cerebro de Hestia (integración llama.cpp de HA → API de Hestia, docs/04-voz.md): pendiente de verificación manual
- [ ] Skills: `control-casa`, `escenas-y-rutinas`

## Fase 3: Vida digital (semanas 3–5)
**Meta:** agenda, correo, tareas, negocios, universidad y finanzas.
- [x] Dos lectoras (ADR-0013): la web, sin datos personales, y la personal, con Google, GitHub y n8n, solo herramientas de lectura en lista cerrada y sin salida a Internet salvo `mcp-salida`. Probado en CI con MCP falsos: la lista que Hermes le ofrece, que las de lectura corren sin aprobación y las que escriben no existen, que no abre conexión fuera de su red y que la web no llega a los MCP personales
- [ ] Google Workspace, GitHub y n8n con cuentas reales en la lectora personal (falta la verificación manual, y autorizar Google con el navegador)
- [x] Hestia no hace de puente: tras leer una fuente personal, la terminal, la lectora web y todo lo que no está en la lista cerrada `sin_salida` piden aprobación una vez por conversación. Probado dentro de Hermes y por la API: sin aprobación no salen, tampoco desde un subagente (ADR-0015)
- [ ] Escrituras en Google, GitHub y n8n (crear eventos, tareas y borradores; comentar issues; reintentar flujos). Trabajo futuro: pide diseñar cómo aprueba el dueño cada escritura y en qué instancia se hace, sin darle a la lectora personal nada que escriba
- [ ] Skills: `gestion-correo`, `universidad`, `finanzas-personales`, `estado-negocios`
- [ ] Cron: briefing diario 7:00, resumen semanal y auditoría de memoria
- [x] Separación de privilegios: lectoras y actuadora (ADR-0004, ADR-0006, ADR-0012, ADR-0013). Probado en CI con un modelo falso que Hestia pregunta por `consultar_lectora`, que la web va a la lectora web y lo personal a la personal, y que a la web Hermes solo le ofrece `web_search` y `web_extract`
- [ ] Jev como clasificador de riesgo y complejidad (si hay acceso a la API)

## Fase 4: Voz premium y autonomía (semanas 5–8)
- [ ] Wake word propia **"Hey Hestia"** entrenada con microWakeWord y openWakeWord
- [ ] Voz única ES/EN (ElevenLabs flash o Chatterbox Multilingual clonada)
- [ ] Cliente de voz del PC con Pipecat + Smart Turn (barge-in natural)
- [x] Panel: la Webapp de Hermes (memoria, skills, sesiones y costo por modelo) con usuario y contraseña, probado por la pila real; la auditoría con `/guard auditoria` y las skills pendientes con `/skills` en el chat (ADR-0019)
- [ ] Ciclo de automejora: el Curator de Hermes, revisión semanal de skills y métricas

## Fase 5: Despliegue remoto
- [ ] Profile `remote`: VPS + Tailscale en el host + ACLs, y Cloudflare Tunnel + Access para la Webapp con `HESTIA_PANEL_URL` (ADR-0020): construido; pendiente de verificación manual, pide cuentas
- [x] Secretos con SOPS + age: probado en CI que, sin `.env`, `sops exec-env` le da a compose las claves y la pila entera arranca solo con el entorno (ADR-0017)
- [x] Copias de seguridad del volumen de Hermes (`scripts/respaldo.sh` y `restaurar.sh`, con age): probado en CI la copia de ida y vuelta en la misma máquina (ADR-0018). Pendiente de verificación manual: restaurar en otra máquina. Home Assistant usa sus propias copias automáticas

## Ideas futuras
- Endurecer la salida del sandbox: red `internal` sin salida directa y un proxy con lista de dominios permitidos (git, npm, Claude Code). Cerraría el acceso a la LAN y a Wyoming (ADR-0012, ADR-0021)
- Sacar el token de Claude Code del alcance de la terminal del agente: es la decisión abierta del ADR-0021
- Visión: cámaras de HA con un modelo multimodal ("¿quién está en la puerta?")
- Presencia por habitación (ESPresense) para que responda en el satélite más cercano
- Integración con la plataforma EAM y la DIAN reutilizando las skills existentes del usuario
