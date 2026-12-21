"""Prueba real de la voz: levanta whisper, piper y openwakeword del profile voice y les pregunta qué ofrecen.

Habla Wyoming (github.com/OHF-Voice/wyoming): manda un evento describe y lee el info. Comprueba que
whisper reconoce español e inglés, que piper tiene la voz de PIPER_VOICE y que openWakeWord trae
hey_jarvis y okay_nabu, las palabras de los pipelines de docs/04-voz.md. Descarga las imágenes y los
modelos (más de 1 GB).

Desde la raíz del repo (necesita libres los puertos 10200, 10300 y 10400):
  python tests/voz/probar_wyoming.py
HESTIA_COMPOSE cambia el comando de compose (p. ej. para añadir un override de red).
"""
from __future__ import annotations

import json
import os
import shlex
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = shlex.split(os.environ.get("HESTIA_COMPOSE", "docker compose -p hestia-voz -f docker-compose.yml"))
SERVICIOS = {"whisper": 10300, "piper": 10200, "openwakeword": 10400}
# Las claves que docker-compose.yml exige; aquí no se usan.
ENTORNO = {k: "prueba" for k in ("HESTIA_API_KEY", "HESTIA_LECTORA_KEY", "HESTIA_LECTORA_PERSONAL_KEY",
                                  "LITELLM_MASTER_KEY", "HESTIA_PANEL_USUARIO", "HESTIA_PANEL_CLAVE",
                                  "HESTIA_PANEL_SECRETO")}
VOZ = "es_MX-claude-high"


def describir(puerto: int) -> dict | None:
    """El info del servicio Wyoming en ese puerto, o None si todavía no contesta."""
    try:
        with socket.create_connection(("127.0.0.1", puerto), timeout=10) as s:
            s.sendall(b'{"type": "describe"}\n')
            lector = s.makefile("rb")
            while True:
                cabecera = json.loads(lector.readline())
                datos = dict(cabecera.get("data") or {})
                if cabecera.get("data_length"):
                    datos.update(json.loads(lector.read(cabecera["data_length"])))
                if cabecera.get("payload_length"):
                    lector.read(cabecera["payload_length"])
                if cabecera.get("type") == "info":
                    return datos
    except (OSError, ValueError):
        return None


def _instalados(info: dict, seccion: str, campo: str) -> set[str]:
    return {m.get("name") for s in info.get(seccion) or [] for m in s.get(campo) or [] if m.get("installed")}


def _idiomas(info: dict) -> set[str]:
    return {i.split("-")[0].split("_")[0] for s in info.get("asr") or [] for m in s.get("models") or []
            for i in m.get("languages") or []}


def main() -> int:
    entorno = {**os.environ, **ENTORNO, "PIPER_VOICE": VOZ}
    compose = [*COMPOSE, "--profile", "voice"]
    fallos: list[str] = []

    def comprobar(condicion: bool, texto: str) -> None:
        print(("ok    " if condicion else "FALLA ") + texto)
        if not condicion:
            fallos.append(texto)

    try:
        if subprocess.run([*compose, "up", "-d", *SERVICIOS], cwd=ROOT, env=entorno).returncode != 0:
            print("FALLA docker compose up")
            return 1
        infos: dict[str, dict | None] = dict.fromkeys(SERVICIOS)
        # La primera vez descargan los modelos: whisper puede tardar varios minutos en contestar.
        for _ in range(180):
            for servicio, puerto in SERVICIOS.items():
                infos[servicio] = infos[servicio] or describir(puerto)
            if all(infos.values()):
                break
            time.sleep(5)
        for servicio, info in infos.items():
            comprobar(info is not None, f"{servicio} contesta describe por Wyoming")
        if not all(infos.values()):
            subprocess.run([*compose, "logs", "--tail", "40", *SERVICIOS], cwd=ROOT, env=entorno)
            return 1
        idiomas = _idiomas(infos["whisper"])
        comprobar({"es", "en"} <= idiomas, f"whisper reconoce español e inglés: {sorted(idiomas)[:20]}")
        voces = _instalados(infos["piper"], "tts", "voices")
        comprobar(VOZ in voces, f"piper tiene instalada la voz {VOZ}: {sorted(voces)[:10]}")
        palabras = _instalados(infos["openwakeword"], "wake", "models")
        comprobar({"hey_jarvis", "okay_nabu"} <= palabras, f"openWakeWord trae hey_jarvis y okay_nabu: {sorted(palabras)}")
    finally:
        subprocess.run([*compose, "down", "-v", "--remove-orphans"], cwd=ROOT, env=entorno)

    print(f"\n{len(fallos)} fallo(s)")
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main())
