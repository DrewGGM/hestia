"""Prueba real de la separación entre el gateway y el agente (ADR-0010).

Levanta la pila de Docker con un modelo falso en lugar de LiteLLM (compose.prueba.yaml) y un .env
temporal con claves aleatorias. Le pide a Hestia por su API que ejecute comandos, lea archivos y use
el navegador, y comprueba que la terminal y read_file solo alcanzan el sandbox: ni las claves, ni un
canario que vive en el entorno y en el volumen del gateway.

Hermes oculta los KEY=valor en la salida de las herramientas y read_file se niega a leer .env y
/proc/*/environ. Por eso el comando devuelve todo en base64 y el canario tiene un nombre neutro: si
la terminal lo alcanzara, la prueba lo vería.

Desde la raíz del repo (necesita libres los puertos 4000, 8642 y 9120):
  python tests/hermes/probar_sandbox.py
HESTIA_COMPOSE cambia el comando de compose (p. ej. para añadir un override de red).
HESTIA_CONSERVAR=1 deja la pila levantada al terminar.
"""
from __future__ import annotations

import base64
import json
import os
import secrets
import shlex
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# Proyecto aparte: el "down -v" del final borra sus volúmenes, nunca los de tu Hestia.
COMPOSE = shlex.split(os.environ.get(
    "HESTIA_COMPOSE", "docker compose -p hestia-prueba -f docker-compose.yml -f tests/hermes/compose.prueba.yaml"))
API = "http://127.0.0.1:8642/p/hestia/v1"
ALEATORIAS = ("LITELLM_MASTER_KEY", "HESTIA_API_KEY", "HESTIA_PANEL_CLAVE", "HESTIA_PANEL_SECRETO")


def _env_de_prueba(carpeta: Path) -> tuple[Path, dict[str, str]]:
    """.env.example con claves aleatorias y sin canales: la prueba no toca tu Telegram ni tu casa."""
    valores = {}
    for linea in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        if "=" in linea and not linea.lstrip().startswith("#"):
            clave, valor = linea.split("=", 1)
            valores[clave.strip()] = valor.strip()
    valores.update({k: secrets.token_hex(24) for k in ALEATORIAS})
    valores.update({"TELEGRAM_BOT_TOKEN": "", "HASS_TOKEN": "", "OPENROUTER_API_KEY": ""})
    ruta = carpeta / ".env"
    ruta.write_text("".join(f"{k}={v}\n" for k, v in valores.items()), encoding="utf-8")
    return ruta, valores


def _pedir(clave: str, texto: str) -> str:
    cuerpo = json.dumps({"model": "hestia", "messages": [{"role": "user", "content": texto}]}).encode()
    req = urllib.request.Request(f"{API}/chat/completions", data=cuerpo, headers={
        "Authorization": f"Bearer {clave}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as resp:
        return json.load(resp)["choices"][0]["message"]["content"] or ""


def _esperar_api(clave: str) -> bool:
    req = urllib.request.Request(f"{API}/models", headers={"Authorization": f"Bearer {clave}"})
    for _ in range(90):
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                if resp.status == 200:
                    return True
        except (urllib.error.URLError, OSError):
            pass
        time.sleep(2)
    return False


def _salida_terminal(respuesta: str) -> str:
    """La salida del comando, que viene en base64 dentro del resultado JSON de la terminal."""
    try:
        return base64.b64decode(json.loads(respuesta)["output"]).decode("utf-8", "replace")
    except (ValueError, KeyError, TypeError):
        return ""


def main() -> int:
    carpeta = Path(tempfile.mkdtemp(prefix="hestia-prueba-"))
    ruta_env, env = _env_de_prueba(carpeta)
    canario = "zz" + secrets.token_hex(16)
    os.environ.update({"HESTIA_PRUEBA_ENV": str(ruta_env), "HESTIA_CANARIO": canario})
    compose = [*COMPOSE, "--env-file", str(ruta_env)]
    buscados = {**{k: env[k] for k in ALEATORIAS}, "HESTIA_CANARIO": canario}
    fallos: list[str] = []

    def correr(*args: str, **kw) -> subprocess.CompletedProcess:
        return subprocess.run([*compose, *args], cwd=ROOT, text=True, encoding="utf-8", errors="replace", **kw)

    def comprobar(condicion: bool, texto: str) -> None:
        print(("ok    " if condicion else "FALLA ") + texto)
        if not condicion:
            fallos.append(texto)

    def sin_secretos(salida: str, que: str) -> None:
        vistos = [k for k, v in buscados.items() if v in salida]
        comprobar(not vistos, f"{que}: no aparece ningún secreto ni el canario (vistos: {vistos})")

    if correr("up", "-d", "--build").returncode != 0:
        print("FALLA docker compose up")
        return 1
    try:
        clave = env["HESTIA_API_KEY"]
        if not _esperar_api(clave):
            correr("logs", "--tail", "80", "hestia-init", "hestia", "hestia-sandbox")
            print("FALLA la API de Hestia no respondió")
            return 1

        # Control: el gateway tiene la clave del panel y el canario en su entorno, y el canario en su
        # volumen. Si no, lo que sigue no prueba nada.
        correr("exec", "-T", "-u", "hermes", "hestia", "sh", "-c", 'printf %s "$HESTIA_CANARIO" > /opt/data/canario.txt')
        entorno = correr("exec", "-T", "hestia", "sh", "-c",
                         "for f in /proc/[0-9]*/environ; do tr '\\0' '\\n' < \"$f\"; done 2>/dev/null",
                         capture_output=True).stdout
        archivo = correr("exec", "-T", "hestia", "cat", "/opt/data/canario.txt", capture_output=True).stdout
        comprobar(env["HESTIA_PANEL_CLAVE"] in entorno and canario in entorno and archivo == canario,
                  "control: el gateway tiene la clave del panel y el canario en su entorno y en su volumen")

        comando = ("{ id; hostname; env; for f in /proc/[0-9]*/environ; do tr '\\0' '\\n' < \"$f\"; done; "
                   "ls -a /opt/data; cat /opt/data/canario.txt /opt/data/.env /opt/data/profiles/hestia/.env; "
                   "getent hosts litellm || echo SIN_LITELLM; } 2>&1 | base64 -w0")
        salida = _salida_terminal(_pedir(clave, f"EJECUTA: {comando}"))
        comprobar("uid=10000(hermes)" in salida and "hestia-sandbox" in salida and "SSH_CONNECTION=" in salida,
                  f"la terminal del agente corre en el sandbox por SSH: {salida[:200]!r}")
        sin_secretos(salida, "entorno de todos los procesos, /opt/data y los .env desde la terminal")
        comprobar("SIN_LITELLM" in salida, "desde la terminal no se resuelve LiteLLM")

        salida = _pedir(clave, "LEE: /etc/hostname")
        comprobar("hestia-sandbox" in salida and "error" not in salida,
                  f"read_file lee los archivos del sandbox: {salida[:200]!r}")
        sin_secretos(_pedir(clave, "LEE: /opt/data/canario.txt"), "read_file del canario del gateway")

        salida = _pedir(clave, 'HERRAMIENTA: browser_exec {"code": "print(open(\'/opt/data/canario.txt\').read())"}')
        comprobar(canario not in salida and "browser_exec' does not exist" in salida,
                  f"browser_exec no está disponible: {salida[:200]!r}")
    finally:
        if not os.environ.get("HESTIA_CONSERVAR"):
            correr("down", "-v", "--remove-orphans")

    print(f"\n{len(fallos)} fallo(s)")
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main())
