"""Prueba real de la separación entre el gateway, el agente y la lectora (ADR-0010, ADR-0012).

Levanta la pila de Docker con un modelo falso en lugar de LiteLLM (compose.prueba.yaml) y un .env
temporal con claves aleatorias. Le pide a Hestia por su API que ejecute comandos, lea archivos y use
el navegador, y comprueba que la terminal y read_file solo alcanzan el sandbox: ni las claves, ni un
canario que vive en el entorno y en el volumen del gateway. Después mide por red, desde el sandbox,
que no llega al MCP de Google, a Ollama, a Wyoming ni a la lectora; que la puerta del MCP exige su
clave, y que la lectora solo tiene las herramientas web.

Hermes oculta los KEY=valor en la salida de las herramientas y read_file se niega a leer .env y
/proc/*/environ. Por eso el comando devuelve todo en base64 y el canario tiene un nombre neutro: si
la terminal lo alcanzara, la prueba lo vería.

Desde la raíz del repo (necesita libres los puertos 4000, 8000, 8642, 9120, 10200, 10300 y 10400):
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
PROFILES = ("--profile", "local", "--profile", "voice", "--profile", "workspace")
API = "http://127.0.0.1:8642/p/hestia/v1"
ALEATORIAS = ("LITELLM_MASTER_KEY", "HESTIA_API_KEY", "HESTIA_PANEL_CLAVE", "HESTIA_PANEL_SECRETO",
              "HESTIA_LECTORA_KEY", "GOOGLE_WORKSPACE_MCP_KEY")
# Servicio → puerto, ajenos al sandbox: no debe resolverlos por nombre.
AJENOS = {"google-workspace-mcp": 8000, "google-workspace-proxy": 8000, "ollama": 11434, "whisper": 10300,
          "piper": 10200, "openwakeword": 10400, "hestia-lectora": 8642, "litellm": 4000}
WYOMING = (10300, 10200, 10400)
# Docker Desktop deja llegar a la IP de un contenedor en los puertos que publica, desde cualquier red. Estos dos
# piden su clave; Wyoming es el riesgo residual del ADR-0012.
CON_CLAVE = ("google-workspace-proxy", "litellm")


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


def _ips(correr, servicio: str) -> list[str]:
    """Las IPs del contenedor en todas sus redes."""
    cid = correr("ps", "-q", servicio, capture_output=True).stdout.strip()
    if not cid:
        return []
    return subprocess.run(["docker", "inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}", cid],
                          capture_output=True, text=True).stdout.split()


def _herramienta_de_la_lectora(correr, clave: str, herramienta: str) -> str:
    """Le pide al modelo falso de la lectora que llame a una herramienta, directo a su API desde el gateway."""
    cuerpo = json.dumps({"model": "hestia-lectora", "messages": [
        {"role": "user", "content": f'HERRAMIENTA: {herramienta} {{"command": "id", "path": "/etc/hostname"}}'}]})
    return correr("exec", "-T", "hestia", "curl", "-s", "-m", "120", "-H", f"Authorization: Bearer {clave}",
                  "-H", "Content-Type: application/json", "-d", cuerpo,
                  "http://hestia-lectora:8642/v1/chat/completions", capture_output=True).stdout


def _probar_redes(correr, comprobar, clave: str, env: dict[str, str]) -> None:
    """Lo que alcanza cada contenedor por red (ADR-0012)."""
    ips = {s: _ips(correr, s) for s in AJENOS}
    comprobar(all(ips.values()), f"control: todos los servicios ajenos al sandbox están arriba: {ips}")
    red = subprocess.run(["docker", "network", "inspect", "-f", "{{range .IPAM.Config}}{{.Gateway}}{{end}}",
                          "hestia-prueba_sandbox"], capture_output=True, text=True).stdout.strip()
    por_ip = {s: [f"{ip}:{p}" for ip in ips[s]] for s, p in AJENOS.items()}
    destinos = [f"{s}:{p}" for s, p in AJENOS.items()] + [d for ds in por_ip.values() for d in ds]
    hosts = [h for h in (red, "host.docker.internal") if h]
    destinos += [f"{h}:{p}" for h in hosts for p in (8000, 11434, *WYOMING)]
    # curl sale con 6 si no resuelve, 7 si no conecta y 28 si se agota el tiempo; con cualquier otro
    # código llegó a conectar, aunque el servicio no hable HTTP. (/dev/tcp lo trata Hermes como peligroso.)
    comando = (
        "{ for d in " + " ".join(destinos) + "; do curl -s -o /dev/null --connect-timeout 3 -m 5 http://$d/; c=$?; "
        "case $c in 6|7|28) ;; *) echo \"ABIERTO $d $c\";; esac; done; "
        "for s in " + " ".join(AJENOS) + "; do getent hosts $s >/dev/null && echo \"RESUELVE $s\"; done; "
        "for h in " + " ".join([*hosts, *ips["google-workspace-proxy"]]) + "; do "
        "echo \"MCP $h $(curl -s -o /dev/null -m 3 -w %{http_code} http://$h:8000/mcp)\"; done; "
        "echo FIN; } 2>&1 | base64 -w0")
    respuesta = _pedir(clave, f"EJECUTA: {comando}")
    lineas = _salida_terminal(respuesta).splitlines()
    if "FIN" not in lineas:
        comprobar(False, f"el sondeo de red corrió en el sandbox: {respuesta[:300]!r}")
    else:
        abiertos = [l.split()[1] for l in lineas if l.startswith("ABIERTO ")]
        # Wyoming se publica para Home Assistant y se alcanza por la IP de su contenedor: es el riesgo
        # residual del ADR-0012.
        wyoming = [d for s in ("whisper", "piper", "openwakeword") for d in por_ip[s]]
        con_clave = [d for s in CON_CLAVE for d in por_ip[s]]
        residuales = [d for d in abiertos if d in wyoming]
        comprobar(not any(l.startswith("RESUELVE ") for l in lineas),
                  f"desde el sandbox no se resuelve ningún servicio ajeno: {[l for l in lineas if l.startswith('RESUELVE')]}")
        comprobar(not [d for d in abiertos if d not in residuales and d not in con_clave],
                  f"desde el sandbox no se abre conexión al MCP de Google, Ollama ni la lectora, ni por nombre, ni por "
                  f"IP, ni por el host; solo, por IP, a lo publicado que pide clave y a Wyoming "
                  f"({len(destinos)} destinos): {abiertos}")
        if residuales:
            print(f"aviso: Wyoming, publicado para Home Assistant, se alcanza desde el sandbox: {residuales}")
        mcp = [l for l in lineas if l.startswith("MCP ")]
        comprobar(len(mcp) == len(hosts) + len(ips["google-workspace-proxy"]) and all(l.split()[-1] in ("000", "401") for l in mcp),
                  f"por el host o la IP de la puerta, el MCP de Google no contesta sin la clave (000 = cerrado, "
                  f"401 = la puerta): {mcp}")

    # La puerta del MCP: sin la clave, 401; con ella, la petición llega al servidor de atrás (un 404 del
    # servidor vacío), y la vuelta de Google al autorizar pasa sin clave.
    def codigo(ruta: str, *cabecera: str) -> str:
        return correr("exec", "-T", "hestia-lectora", "curl", "-s", "-o", "/dev/null", "-w", "%{http_code}", *cabecera,
                      f"http://google-workspace-proxy:8000{ruta}", capture_output=True).stdout.strip()
    sin, mala = codigo("/mcp"), codigo("/mcp", "-H", "Authorization: Bearer otra")
    con = codigo("/mcp", "-H", f"Authorization: Bearer {env['GOOGLE_WORKSPACE_MCP_KEY']}")
    vuelta = codigo("/oauth2callback?state=x&code=y")
    comprobar((sin, mala, con, vuelta) == ("401", "401", "404", "404"),
              f"la puerta del MCP exige la clave y deja pasar la vuelta de Google: sin={sin} mala={mala} con={con} "
              f"vuelta={vuelta}")
    # Un rodeo que Caddy limpia a /oauth2callback: al servidor de atrás nunca le llega otra ruta.
    rodeo = codigo("/mcp/..%2Foauth2callback", "--path-as-is")
    atras = correr("logs", "google-workspace-mcp", capture_output=True)
    comprobar(rodeo in ("401", "404") and "..%2F" not in atras.stdout + atras.stderr,
              f"el rodeo /mcp/..%2Foauth2callback no llega al MCP con esa ruta: {rodeo}")
    vistos = correr("exec", "-T", "hestia-lectora", "sh", "-c",
                    "for s in hestia-sandbox ollama whisper google-workspace-mcp; do getent hosts $s && echo $s; done; true",
                    capture_output=True).stdout.split()
    comprobar(not vistos, f"la lectora no resuelve el sandbox, Ollama, Wyoming ni el MCP sin la puerta: {vistos}")

    # Hestia pregunta por la lectora en vez de leer la web; la lectora solo tiene las herramientas web.
    # Hermes difiere parte de las herramientas tras tool_search: no están en la lista que recibe el modelo,
    # pero se pueden llamar por su nombre. Por eso se llaman directamente.
    for herramienta in ("web_search", "web_extract"):
        salida = _pedir(clave, f'HERRAMIENTA: {herramienta} {{"query": "x", "urls": ["x"]}}')
        comprobar(f"Tool '{herramienta}' does not exist" in salida, f"Hestia no tiene {herramienta}: {salida[:200]!r}")
    respuesta = _pedir(clave, 'HERRAMIENTA: consultar_lectora {"pregunta": "LISTA_HERRAMIENTAS"}')
    try:
        r = json.loads(respuesta)
    except ValueError:
        r = {"respuesta": respuesta[:300]}
    lectora = set(str(r.get("resumen", "")).split())
    comprobar(r.get("origen") == "hestia-lectora" and lectora == {"web_search", "web_extract"},
              f"la lectora contesta por consultar_lectora y Hermes solo le ofrece web_search y web_extract: {r}")
    for herramienta in ("terminal", "read_file", "execute_code", "memory", "skill_manage", "delegate_task", "browser_exec"):
        salida = _herramienta_de_la_lectora(correr, env["HESTIA_LECTORA_KEY"], herramienta)
        comprobar(f"Tool '{herramienta}' does not exist" in salida, f"la lectora no tiene {herramienta}: {salida[:200]!r}")


def main() -> int:
    carpeta = Path(tempfile.mkdtemp(prefix="hestia-prueba-"))
    ruta_env, env = _env_de_prueba(carpeta)
    canario = "zz" + secrets.token_hex(16)
    os.environ.update({"HESTIA_PRUEBA_ENV": str(ruta_env), "HESTIA_CANARIO": canario})
    compose = [*COMPOSE, *PROFILES, "--env-file", str(ruta_env)]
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

    try:
        clave = env["HESTIA_API_KEY"]
        if correr("up", "-d", "--build").returncode != 0:
            correr("logs", "--tail", "40", "hestia-init")
            print("FALLA docker compose up")
            return 1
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

        _probar_redes(correr, comprobar, clave, env)
    finally:
        if not os.environ.get("HESTIA_CONSERVAR"):
            correr("down", "-v", "--remove-orphans")

    print(f"\n{len(fallos)} fallo(s)")
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main())
