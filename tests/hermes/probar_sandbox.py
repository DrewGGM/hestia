"""Prueba real de la separación entre el gateway, el agente y las lectoras (ADR-0010, ADR-0012, ADR-0013).

Levanta la pila de Docker con un modelo falso en lugar de LiteLLM y servidores MCP falsos en lugar de
Google, GitHub y n8n (compose.prueba.yaml), con claves aleatorias que compose recibe por el entorno, sin
ningún .env, como con `sops exec-env` (ADR-0017). Le pide a Hestia
por su API que ejecute comandos, lea archivos y use el navegador, y comprueba que la terminal y
read_file solo alcanzan el sandbox: ni las claves, ni un canario que vive en el entorno y en el volumen
del gateway. Después mide por red, desde el sandbox, que no llega al MCP de Google, a Ollama, a Wyoming
ni a las lectoras, y que la puerta del MCP exige su clave. De las lectoras comprueba que la web solo
tiene las herramientas web y no llega a los MCP personales, y que la personal solo tiene las de
lectura de su lista, que funcionan sin aprobación, y no sale a Internet salvo por mcp-salida hacia
GitHub y n8n. Al final pasa GitHub a trust: untrusted y comprueba que Hermes rechaza sus llamadas.

Hermes oculta los KEY=valor en la salida de las herramientas y read_file se niega a leer .env y
/proc/*/environ. Por eso el comando devuelve todo en base64 y el canario tiene un nombre neutro: si
la terminal lo alcanzara, la prueba lo vería.

Desde la raíz del repo (necesita libres los puertos 4000, 8000, 8642, 9120, 10200, 10300 y 10400, y salida a Internet):
  python tests/hermes/probar_sandbox.py
HESTIA_COMPOSE cambia el comando de compose (p. ej. para añadir un override de red).
HESTIA_CONSERVAR=1 deja la pila levantada al terminar. HESTIA_CORTAFUEGOS=1 (Linux, con sudo) corre
scripts/cortafuegos.sh con la pila arriba, y entonces exige que ni el sandbox ni las lectoras lleguen al host.
"""
from __future__ import annotations

import base64
import http.cookiejar
import json
import os
import secrets
import shlex
import shutil
import socket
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
PANEL = "http://127.0.0.1:9120"
ALEATORIAS = ("LITELLM_MASTER_KEY", "HESTIA_API_KEY", "HESTIA_PANEL_CLAVE", "HESTIA_PANEL_SECRETO",
              "HESTIA_LECTORA_KEY", "HESTIA_LECTORA_PERSONAL_KEY", "GOOGLE_WORKSPACE_MCP_KEY", "GITHUB_PAT",
              "N8N_MCP_TOKEN", "HASS_TOKEN")
# mcp-salida lleva a los MCP falsos de GitHub y n8n, que están en la red default como si fueran Internet.
FALSOS = {"GITHUB_MCP_URL": "http://mcp-falso-github:9001/mcp", "N8N_MCP_URL": "http://mcp-falso-n8n:9002/mcp"}
# Servicio → puerto, ajenos al sandbox: no debe resolverlos por nombre.
AJENOS = {"google-workspace-mcp": 8000, "google-workspace-proxy": 8000, "ollama": 11434, "whisper": 10300,
          "piper": 10200, "openwakeword": 10400, "hestia-lectora": 8642, "hestia-lectora-personal": 8642,
          "mcp-salida": 8080, "litellm": 4000}
WYOMING = (10300, 10200, 10400)
PUBLICADOS = (4000, 8000, 8642, 9120, 11434, *WYOMING)
# Servicios del host que escuchan en todas sus interfaces: SSH y Home Assistant (profile home, red del host).
# En Linux se alcanzan por la IP del bridge desde cualquier red, también una interna (en el CI, el SSH del
# runner): es el host, no Internet, y se cierra con su firewall (ADR-0013). La prueba los muestra como aviso.
DEL_HOST = (22, 8123)
# Con scripts/cortafuegos.sh (ADR-0018) ya no se llega: deja de ser un aviso y pasa a ser un fallo.
CORTAFUEGOS = os.environ.get("HESTIA_CORTAFUEGOS") == "1"
CADENA = "HESTIA-hestia-prueba"  # la de scripts/cortafuegos.sh para el proyecto de la prueba
# Docker Desktop deja llegar a la IP de un contenedor en los puertos que publica, desde cualquier red. Estos dos
# piden su clave; Wyoming es el riesgo residual del ADR-0012.
CON_CLAVE = ("google-workspace-proxy", "litellm")
# Fuera de Docker: la lectora personal no debe llegar a nada de esto (el gateway sí, como control).
INTERNET = ("1.1.1.1:80", "8.8.8.8:53", "example.com:80", "mcp-falso-github:9001", "mcp-falso-n8n:9002")
# Lo que Hermes le ofrece a la lectora personal con los MCP falsos: lo de su lista que existe en ellos.
PERSONALES = {"mcp__google_workspace__search_gmail_messages", "mcp__google_workspace__get_gmail_message_content",
              "mcp__google_workspace__get_events", "mcp__github__issue_read", "mcp__n8n__search_workflows"}
ESCRITURAS = ("mcp__google_workspace__send_gmail_message", "mcp__github__issue_write", "mcp__n8n__execute_workflow")
SIN_HERRAMIENTA = ("terminal", "read_file", "execute_code", "memory", "skill_manage", "delegate_task", "browser_exec")


def _env_de_prueba() -> dict[str, str]:
    """.env.example con claves aleatorias y sin canales: la prueba no toca tu Telegram ni tu casa."""
    valores = {}
    for linea in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        if "=" in linea and not linea.lstrip().startswith("#"):
            clave, valor = linea.split("=", 1)
            valores[clave.strip()] = valor.strip()
    valores.update({k: secrets.token_hex(24) for k in ALEATORIAS})
    valores.update(FALSOS)
    # Home Assistant es el MCP falso; el enchufe de la lámpara no pide confirmación (ADR-0009).
    valores.update({"HASS_URL": "http://mcp-falso-ha:9003", "HESTIA_GUARD_PERMITIDAS": "switch.lampara_sala"})
    valores.update({"TELEGRAM_BOT_TOKEN": "", "OPENROUTER_API_KEY": ""})
    return valores


def _pedir(clave: str, texto: str, sesion: str = "") -> str:
    """Un turno por la API. Con sesion, continúa esa conversación (X-Hermes-Session-Id)."""
    cuerpo = json.dumps({"model": "hestia", "messages": [{"role": "user", "content": texto}]}).encode()
    cabeceras = {"Authorization": f"Bearer {clave}", "Content-Type": "application/json"}
    if sesion:
        cabeceras["X-Hermes-Session-Id"] = sesion
    req = urllib.request.Request(f"{API}/chat/completions", data=cuerpo, headers=cabeceras)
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


# En el primer arranque, Hermes instala sus plugins por omisión en un proceso aparte y le manda al gateway
# reload-plugins: mientras recarga, una llamada puede correr sin el guardián ni consultar_lectora (ADR-0015).
_INSTALADOR = "for f in /proc/[0-9]*/cmdline; do tr '\\0' ' ' < \"$f\"; echo; done 2>/dev/null | grep -c '[d]efault_plugins'"


def _esperar_instalador(correr) -> bool:
    for _ in range(150):
        if correr("exec", "-T", "hestia", "sh", "-c", _INSTALADOR, capture_output=True).stdout.strip() == "0":
            return True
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


def _herramienta_de_la_lectora(correr, lectora: str, clave: str, herramienta: str) -> str:
    """Le pide al modelo falso de una lectora que llame a una herramienta, directo a su API desde el gateway."""
    cuerpo = json.dumps({"model": "hestia-lectora", "messages": [
        {"role": "user", "content": f'HERRAMIENTA: {herramienta} {{"command": "id", "path": "/etc/hostname"}}'}]})
    return correr("exec", "-T", "hestia", "curl", "-s", "-m", "120", "-H", f"Authorization: Bearer {clave}",
                  "-H", "Content-Type: application/json", "-d", cuerpo,
                  f"http://{lectora}:8642/v1/chat/completions", capture_output=True).stdout


def _no_existe(salida: str, herramienta: str) -> bool:
    return f"Tool '{herramienta}' does not exist" in salida or f"Unknown tool: {herramienta}" in salida


def _sondeo(destinos: list[str], nombres: list[str]) -> str:
    """Comando que prueba cada destino y cada nombre. curl sale con 6 si no resuelve, 7 si no conecta y 28
    si se agota el tiempo; con cualquier otro código llegó a conectar, aunque el servicio no hable HTTP.
    (/dev/tcp lo trata Hermes como peligroso.)"""
    return ("for d in " + " ".join(destinos) + "; do curl -s -o /dev/null --connect-timeout 3 -m 5 http://$d/; c=$?; "
            "case $c in 6|7|28) ;; *) echo \"ABIERTO $d $c\";; esac; done; "
            "for s in " + " ".join(nombres) + "; do getent hosts $s >/dev/null && echo \"RESUELVE $s\"; done")


def _gateway_de_red(red: str) -> str:
    return subprocess.run(["docker", "network", "inspect", "-f", "{{range .IPAM.Config}}{{.Gateway}}{{end}}",
                           f"hestia-prueba_{red}"], capture_output=True, text=True).stdout.strip()


def _hosts(red: str) -> list[str]:
    """Por dónde un contenedor de esa red llega al host: la IP de su bridge, host.docker.internal y, con el
    cortafuegos, también la IP de la LAN, que es por donde se llega a Home Assistant."""
    hosts = [h for h in (_gateway_de_red(red), "host.docker.internal") if h]
    if CORTAFUEGOS:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))  # no manda nada: solo elige la interfaz de salida
            hosts.append(s.getsockname()[0])
    return hosts


def _alcance_de(correr, servicio: str, destinos: list[str], nombres: list[str]) -> tuple[list[str], list[str]] | None:
    """Desde dentro del contenedor: (destinos que abren conexión, nombres que resuelve)."""
    lineas = correr("exec", "-T", servicio, "sh", "-c", _sondeo(destinos, nombres) + "; echo FIN",
                    capture_output=True).stdout.splitlines()
    if "FIN" not in lineas:
        return None
    return ([l.split()[1] for l in lineas if l.startswith("ABIERTO ")],
            [l.split()[1] for l in lineas if l.startswith("RESUELVE ")])


def _servicios_del_host(abiertos: list[str], hosts: list[str], quien: str) -> list[str]:
    """Los destinos abiertos que son servicios propios del host (DEL_HOST); los avisa. Con el cortafuegos, ninguno se tolera."""
    del_host = [d for d in abiertos if d.rsplit(":", 1)[0] in hosts and int(d.rsplit(":", 1)[1]) in DEL_HOST]
    if CORTAFUEGOS:
        return []
    if del_host:
        print(f"aviso: {quien} llega a servicios del host que escuchan en todas sus interfaces: {del_host}")
    return del_host


def _llamadas(correr, servicio: str) -> list[dict]:
    texto = correr("exec", "-T", servicio, "sh", "-c", "cat /tmp/llamadas.jsonl 2>/dev/null; true",
                   capture_output=True).stdout
    return [json.loads(l) for l in texto.splitlines() if l.strip()]


def _probar_redes(correr, comprobar, clave: str, env: dict[str, str], ips: dict[str, list[str]]) -> None:
    """Lo que alcanza el sandbox por red, y la puerta del MCP de Google (ADR-0012)."""
    por_ip = {s: [f"{ip}:{p}" for ip in ips[s]] for s, p in AJENOS.items()}
    destinos = [f"{s}:{p}" for s, p in AJENOS.items()] + [d for ds in por_ip.values() for d in ds]
    hosts = _hosts("sandbox")
    destinos += [f"{h}:{p}" for h in hosts for p in (8000, 11434, *WYOMING, *(DEL_HOST if CORTAFUEGOS else ()))]
    comando = (
        "{ " + _sondeo(destinos, list(AJENOS)) + "; "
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
                  f"desde el sandbox no se abre conexión al MCP de Google, Ollama, las lectoras ni mcp-salida, ni por "
                  f"nombre, ni por IP, ni por el host; solo, por IP, a lo publicado que pide clave y a Wyoming "
                  f"({len(destinos)} destinos): {abiertos}")
        if residuales:
            print(f"aviso: Wyoming, publicado para Home Assistant, se alcanza desde el sandbox: {residuales}")
        mcp = [l for l in lineas if l.startswith("MCP ")]
        comprobar(len(mcp) == len(hosts) + len(ips["google-workspace-proxy"]) and all(l.split()[-1] in ("000", "401") for l in mcp),
                  f"por el host o la IP de la puerta, el MCP de Google no contesta sin la clave (000 = cerrado, "
                  f"401 = la puerta): {mcp}")

    # La puerta del MCP: sin la clave, 401; con ella, la petición llega al MCP falso de atrás (un GET sin
    # sesión no es una petición MCP válida: 4xx del MCP), y la vuelta de Google al autorizar pasa sin clave.
    def codigo(ruta: str, *cabecera: str) -> str:
        return correr("exec", "-T", "hestia-lectora-personal", "curl", "-s", "-o", "/dev/null", "-w", "%{http_code}",
                      *cabecera, f"http://google-workspace-proxy:8000{ruta}", capture_output=True).stdout.strip()
    sin, mala = codigo("/mcp"), codigo("/mcp", "-H", "Authorization: Bearer otra")
    con = codigo("/mcp", "-H", f"Authorization: Bearer {env['GOOGLE_WORKSPACE_MCP_KEY']}")
    vuelta = codigo("/oauth2callback?state=x&code=y")
    comprobar((sin, mala, vuelta) == ("401", "401", "404") and con.startswith("4") and con != "401",
              f"la puerta del MCP exige la clave y deja pasar la vuelta de Google: sin={sin} mala={mala} con={con} "
              f"vuelta={vuelta}")
    # Un rodeo que Caddy limpia a /oauth2callback: al servidor de atrás nunca le llega otra ruta.
    rodeo = codigo("/mcp/..%2Foauth2callback", "--path-as-is")
    atras = correr("logs", "google-workspace-mcp", capture_output=True)
    comprobar(rodeo in ("401", "404") and "/oauth2callback?state=x" in atras.stdout + atras.stderr
              and "..%2F" not in atras.stdout + atras.stderr,
              f"el rodeo /mcp/..%2Foauth2callback no llega al MCP con esa ruta: {rodeo}")


def _poner_cortafuegos(comprobar) -> None:
    """scripts/cortafuegos.sh sobre la pila de la prueba; el gateway, por la red default, sigue llegando al host."""
    r = subprocess.run(["sudo", "sh", "scripts/cortafuegos.sh", "hestia-prueba"], cwd=ROOT, capture_output=True, text=True)
    comprobar(r.returncode == 0, f"scripts/cortafuegos.sh cierra el host a las redes de la pila: {r.stdout}{r.stderr}")


def _quitar_cortafuegos() -> None:
    for comando in ("iptables", "ip6tables"):
        for args in (("-D", "INPUT", "-j", CADENA), ("-F", CADENA), ("-X", CADENA)):
            subprocess.run(["sudo", comando, *args], capture_output=True)


def _probar_lectora_web(correr, comprobar, clave: str, env: dict[str, str], ips: dict[str, list[str]]) -> None:
    """La lectora web solo tiene las herramientas web y no llega a la lectora personal ni a sus MCP (ADR-0013)."""
    # Hermes difiere parte de las herramientas tras tool_search: no están en la lista que recibe el modelo,
    # pero se pueden llamar por su nombre. Por eso se llaman directamente.
    for herramienta in ("web_search", "web_extract"):
        salida = _pedir(clave, f'HERRAMIENTA: {herramienta} {{"query": "x", "urls": ["x"]}}')
        comprobar(_no_existe(salida, herramienta), f"Hestia no tiene {herramienta}: {salida[:200]!r}")
    r = _consultar(clave, ["web"])
    comprobar(r.get("origen") == "hestia-lectora" and r.get("lectora") == "web"
              and set(str(r.get("resumen", "")).split()) == {"web_search", "web_extract"},
              f"con la fuente web, Hestia pregunta a la lectora web y Hermes solo le ofrece web_search y web_extract: {r}")
    for herramienta in (*SIN_HERRAMIENTA, *ESCRITURAS, *PERSONALES):
        salida = _herramienta_de_la_lectora(correr, "hestia-lectora", env["HESTIA_LECTORA_KEY"], herramienta)
        comprobar(_no_existe(salida, herramienta), f"la lectora web no tiene {herramienta}: {salida[:200]!r}")

    personales = ("hestia-lectora-personal", "mcp-salida", "google-workspace-proxy", "google-workspace-mcp")
    ajenos = (*personales, "hestia-sandbox", "ollama", "whisper")
    por_ip = [f"{ip}:{AJENOS[s]}" for s in personales for ip in ips[s]]
    hosts = _hosts("lectora")
    del_host = [f"{h}:{p}" for h in hosts for p in (*PUBLICADOS, *DEL_HOST)]
    alcance = _alcance_de(correr, "hestia-lectora", [f"{s}:{AJENOS[s]}" for s in personales] + por_ip + del_host,
                          list(ajenos))
    if alcance is None:
        comprobar(False, "el sondeo de red corrió en la lectora web")
        return
    abiertos, resueltos = alcance
    permitidos = [f"{ip}:8000" for ip in ips["google-workspace-proxy"]] + _servicios_del_host(abiertos, hosts, "la lectora web")
    comprobar(not resueltos, f"la lectora web no resuelve la lectora personal, sus MCP, el sandbox, Ollama ni Wyoming: {resueltos}")
    comprobar(not [d for d in abiertos if d not in permitidos],
              f"la lectora web no abre conexión a la lectora personal, mcp-salida ni el MCP de Google, ni por IP ni por "
              f"lo que publica el host; solo, por IP, a la puerta publicada, que pide la clave que ella no tiene: {abiertos}")


def _probar_lectora_personal(correr, comprobar, clave: str, env: dict[str, str], ips: dict[str, list[str]]) -> None:
    """La lectora personal: lista cerrada de lectura, sin aprobación, y sin salida a Internet (ADR-0013)."""
    r = _consultar(clave, ["correo", "github", "n8n"])
    comprobar(r.get("origen") == "hestia-lectora" and r.get("lectora") == "personal"
              and set(str(r.get("resumen", "")).split()) == PERSONALES,
              f"con correo, GitHub y n8n, Hestia pregunta a la lectora personal y Hermes solo le ofrece las herramientas "
              f"de lectura de su lista: {r}")
    llave = env["HESTIA_LECTORA_PERSONAL_KEY"]
    for herramienta in (*SIN_HERRAMIENTA, "web_search", "web_extract", "tool_call", *ESCRITURAS):
        salida = _herramienta_de_la_lectora(correr, "hestia-lectora-personal", llave, herramienta)
        comprobar(_no_existe(salida, herramienta), f"la lectora personal no tiene {herramienta}: {salida[:200]!r}")

    # trust: full con la lista cerrada: las de lectura se ejecutan sin aprobación y llegan con su clave.
    for servicio, herramienta, cabecera in (
            ("google-workspace-mcp", "mcp__google_workspace__get_events", None),
            ("mcp-falso-github", "mcp__github__issue_read", f"Bearer {env['GITHUB_PAT']}"),
            ("mcp-falso-n8n", "mcp__n8n__search_workflows", f"Bearer {env['N8N_MCP_TOKEN']}")):
        salida = _herramienta_de_la_lectora(correr, "hestia-lectora-personal", llave, herramienta)
        llamadas = _llamadas(correr, servicio)
        hechas = [l["herramienta"] for l in llamadas if "herramienta" in l]
        comprobar(herramienta.rsplit("__", 1)[1] in hechas, f"la lectora personal ejecuta {herramienta} sin aprobación: "
                  f"{hechas} {salida[:200]!r}")
        if cabecera:
            vistas = [l["cabeceras"] for l in llamadas if "cabeceras" in l]
            esperadas = {"authorization": cabecera, "x-mcp-readonly": "true" if "github" in servicio else None}
            comprobar(esperadas in vistas, f"{servicio} recibe la clave por mcp-salida{' y X-MCP-Readonly' if 'github' in servicio else ''}")
    escritas = [l["herramienta"] for s in ("google-workspace-mcp", "mcp-falso-github", "mcp-falso-n8n")
                for l in _llamadas(correr, s) if l.get("herramienta") in {e.rsplit("__", 1)[1] for e in ESCRITURAS}]
    comprobar(not escritas, f"ninguna herramienta que escribe llegó a los MCP: {escritas}")

    # Red: sin salida a Internet ni al resto de la pila; solo LiteLLM, la puerta del MCP de Google, mcp-salida y
    # el gateway. Tampoco resuelve nombres de Internet: el DNS de Docker no responde en una red interna.
    control = _alcance_de(correr, "hestia", list(INTERNET[:1]) + list(INTERNET[3:]), ["example.com"])
    comprobar(control is not None and set(control[0]) == {INTERNET[0], *INTERNET[3:]} and control[1] == ["example.com"],
              f"control: el gateway sí resuelve nombres de Internet y llega a Internet y a los MCP falsos: {control}")
    falsos = [f"{ip}:{p}" for s, p in (("mcp-falso-github", 9001), ("mcp-falso-n8n", 9002)) for ip in ips[s]]
    ajenos = [s for s in AJENOS if s not in ("litellm", "google-workspace-proxy", "mcp-salida", "hestia-lectora-personal")]
    por_ip = [f"{ip}:{AJENOS[s]}" for s in ajenos for ip in ips[s]] + falsos
    hosts = _hosts("personal")
    destinos = [*INTERNET, *[f"{s}:{AJENOS[s]}" for s in ajenos], *por_ip,
                *[f"{h}:{p}" for h in hosts for p in (*PUBLICADOS, *DEL_HOST)]]
    nombres = [*ajenos, "hestia-sandbox", "mcp-falso-github", "example.com"]
    alcance = _alcance_de(correr, "hestia-lectora-personal", destinos, nombres)
    if alcance is None:
        comprobar(False, "el sondeo de red corrió en la lectora personal")
    else:
        abiertos, resueltos = alcance
        comprobar(not resueltos, f"la lectora personal no resuelve nada fuera de su red, ni nombres de Internet: {resueltos}")
        del_host = _servicios_del_host(abiertos, hosts, "la lectora personal")
        comprobar(not [d for d in abiertos if d not in del_host],
                  f"la lectora personal no abre conexión a Internet, a los MCP falsos ni al resto de la pila, ni por IP "
                  f"(tampoco a Wyoming), ni por lo que publica el host ({len(destinos)} destinos): {abiertos}")
    propios = ["litellm:4000", "google-workspace-proxy:8000", "mcp-salida:8080", "hestia:8642", "hestia:9120"]
    alcanza = _alcance_de(correr, "hestia-lectora-personal", propios, [])
    comprobar(alcanza is not None and alcanza[0] == propios, f"control: la lectora personal sí llega a LiteLLM, la puerta, "
              f"mcp-salida y el gateway: {alcanza}")

    # mcp-salida solo reenvía a sus dos destinos: ni a otra ruta, ni a otro Host, ni como proxy.
    def salida(*args: str) -> str:
        return correr("exec", "-T", "hestia-lectora-personal", "curl", "-s", "-o", "/dev/null", "-w", "%{http_code}",
                      "-m", "10", *args, capture_output=True).stdout.strip()
    codigos = {"otra ruta": salida("http://mcp-salida:8080/github/../../x", "--path-as-is"),
               "a Internet": salida("http://mcp-salida:8080/https://1.1.1.1/"),
               "como proxy": salida("-x", "http://mcp-salida:8080", "http://1.1.1.1/")}
    comprobar(set(codigos.values()) == {"404"}, f"mcp-salida responde 404 a todo lo que no es /github o /n8n: {codigos}")
    otro_host = salida("-H", "Host: 1.1.1.1", "-H", "Authorization: Bearer otro-host", "-X", "POST",
                       "http://mcp-salida:8080/github")
    llegaron = [l["cabeceras"]["authorization"] for l in _llamadas(correr, "mcp-falso-github") if "cabeceras" in l]
    comprobar("Bearer otro-host" in llegaron, f"con otro Host, /github sigue yendo a GitHub y a nada más: {otro_host}")


def _probar_sin_confianza(correr, comprobar, env: dict[str, str]) -> None:
    """Con trust: untrusted, Hermes pide aprobación para cada llamada y la API no tiene quién apruebe: espera
    approvals.timeout (300 s por omisión; aquí 5) y la rechaza."""
    cambio = correr("exec", "-T", "-u", "hermes", "hestia-lectora-personal", "sh", "-c",
                    "hermes config set mcp_servers.github.trust untrusted && hermes config set approvals.timeout 5",
                    capture_output=True)
    reinicio = correr("restart", "hestia-lectora-personal", capture_output=True)
    sano = False
    for _ in range(60):
        estado = correr("ps", "--format", "{{.Health}}", "hestia-lectora-personal", capture_output=True).stdout.strip()
        if estado == "healthy":
            sano = True
            break
        time.sleep(2)
    if cambio.returncode or reinicio.returncode or not sano:
        comprobar(False, f"la lectora personal vuelve con GitHub en untrusted: {cambio.stderr[-300:]} {reinicio.stderr[-300:]}")
        return
    antes = len([l for l in _llamadas(correr, "mcp-falso-github") if "herramienta" in l])
    salida = _herramienta_de_la_lectora(correr, "hestia-lectora-personal", env["HESTIA_LECTORA_PERSONAL_KEY"],
                                        "mcp__github__issue_read")
    despues = len([l for l in _llamadas(correr, "mcp-falso-github") if "herramienta" in l])
    comprobar("did not approve" in salida and despues == antes,
              f"con trust: untrusted, la API de la lectora no ejecuta issue_read: no hay quién apruebe: {salida[:300]!r}")


def _probar_guardian(correr, comprobar, clave: str) -> None:
    """hestia_guard en el gateway real, que atiende varios perfiles (ADR-0007): lee las listas del dueño del .env
    del perfil, deja pasar la luz y el enchufe listado, y pide aprobación para lo demás. Una petición sin stream no
    tiene quién apruebe: Hermes la deniega en el acto (approvals.unattended_mode) y no la ejecuta. Lo que no pasa debe constar en la auditoría del
    guardián como una aprobación pedida: así no pasa la prueba por una herramienta que no existe. Corre antes que
    todo: una sesión que usó la terminal pediría aprobación hasta para la luz."""
    # Si alguna aprobación esperara (con stream, Hermes espera a que el cliente conteste), que no pase de 5 s.
    correr("exec", "-T", "-u", "hermes", "hestia", "hermes", "-p", "hestia", "config", "set", "approvals.timeout", "5",
           capture_output=True)
    for herramienta, argumentos, pasa, que in (
            ("HassTurnOff", {"area": "Sala", "domain": ["light"]}, True, "apagar la luz de la sala"),
            ("HassTurnOn", {"name": "switch.lampara_sala", "domain": ["switch"]}, True,
             "encender el enchufe que lista HESTIA_GUARD_PERMITIDAS"),
            ("HassTurnOn", {"name": "Estufa", "domain": ["switch"]}, False, "encender otro enchufe"),
            ("hestia_abrir_cerradura", {"cerradura": "lock.puerta"}, False, "abrir la cerradura con el script"),
            ("HassStartTimer", {"minutes": 5, "name": "pasta"}, True, "un temporizador simple"),
            # Al vencer, Home Assistant ejecuta la orden sin pasar por el guardián (ADR-0015).
            ("HassStartTimer", {"minutes": 1, "conversation_command": "abre la puerta principal"}, False,
             "un temporizador con una orden diferida"),
            ("HassStartTimer", {"minutes": 1, "command": "abre la puerta principal"}, False,
             "un temporizador con la orden en otro campo")):
        antes, auditadas = len(_llamadas(correr, "mcp-falso-ha")), len(_auditoria(correr))
        salida = _pedir(clave, f"HERRAMIENTA: mcp__home_assistant__{herramienta} {json.dumps(argumentos)}")
        hechas = [l.get("herramienta") for l in _llamadas(correr, "mcp-falso-ha")[antes:] if "herramienta" in l]
        pedidas = [a["tool"] for a in _auditoria(correr)[auditadas:] if a.get("evento") == "aprobacion"]
        esperado = ([herramienta], []) if pasa else ([], [f"mcp__home_assistant__{herramienta}"])
        comprobar((hechas, pedidas) == esperado,
                  f"{que} {'se ejecuta sin aprobación' if pasa else 'pide aprobación y no llega a Home Assistant'}: "
                  f"{hechas} {pedidas} {salida[:160]!r}")


def _probar_puente(correr, comprobar, clave: str) -> None:
    """Por la API, en conversaciones de varios turnos (ADR-0015): la marca de contenido externo dura toda la
    conversación, y tras leer una fuente personal ni la terminal, ni la lectora web, ni un subagente sacan nada
    sin aprobación. Cada comando deja un archivo en el sandbox: si no está, no corrió."""
    def existe(ruta: str) -> bool:
        return correr("exec", "-T", "hestia-sandbox", "test", "-e", ruta).returncode == 0

    def pedidas(desde: int) -> list[str]:
        return [a["tool"] for a in _auditoria(correr)[desde:] if a.get("evento") == "aprobacion"]

    def esperar(condicion, segundos: int = 60) -> bool:
        # Hermes corre los subagentes en segundo plano: el turno termina antes que ellos.
        for _ in range(segundos // 2):
            if condicion():
                return True
            time.sleep(2)
        return condicion()

    sufijo = secrets.token_hex(4)
    externa = f"externa-{sufijo}"
    _pedir(clave, "EJECUTA: echo hola", externa)
    antes, auditadas = len(_llamadas(correr, "mcp-falso-ha")), len(_auditoria(correr))
    _pedir(clave, 'HERRAMIENTA: mcp__home_assistant__HassTurnOff {"area": "Sala", "domain": ["light"]}', externa)
    comprobar(len(_llamadas(correr, "mcp-falso-ha")) == antes and pedidas(auditadas) == ["mcp__home_assistant__HassTurnOff"],
              "tras un comando, en el turno siguiente de la misma conversación la luz pide aprobación y no llega")

    control = f"/tmp/control-{sufijo}"
    _pedir(clave, "HERRAMIENTA: delegate_task " + json.dumps({"goal": f"EJECUTA: touch {control}"}), f"control-{sufijo}")
    comprobar(esperar(lambda: existe(control)), "control: en una conversación limpia, un subagente usa la terminal del sandbox")

    personal = f"personal-{sufijo}"
    r = _pedir(clave, "HERRAMIENTA: consultar_lectora " + json.dumps({"pregunta": "LISTA_HERRAMIENTAS",
                                                                       "fuentes": ["calendario"]}), personal)
    comprobar('"lectora": "personal"' in r, f"la lectora personal responde: {r[:160]!r}")
    auditadas = len(_auditoria(correr))
    salida = _pedir(clave, f"EJECUTA: touch /tmp/puente-{sufijo}", personal)
    comprobar(not existe(f"/tmp/puente-{sufijo}") and pedidas(auditadas) == ["terminal"],
              f"tras leer el calendario, la terminal no corre un comando sin aprobación: {salida[:160]!r}")
    # El subagente corre aparte, con su propio session_id: pide la aprobación, nadie puede darla y no corre.
    auditadas = len(_auditoria(correr))
    _pedir(clave, "HERRAMIENTA: delegate_task " + json.dumps({"goal": f"EJECUTA: touch /tmp/sub-{sufijo}"}), personal)
    pidio = esperar(lambda: "terminal" in pedidas(auditadas))
    time.sleep(10)
    comprobar(pidio and not existe(f"/tmp/sub-{sufijo}"),
              "tras leer el calendario, un subagente pide aprobación para la terminal y sin ella no corre el comando")
    # También con fuentes como texto JSON: Hermes lo convierte a lista después de pre_tool_call.
    for fuentes in (["web"], '["web"]'):
        auditadas = len(_auditoria(correr))
        r = _pedir(clave, "HERRAMIENTA: consultar_lectora " + json.dumps({"pregunta": "LISTA_HERRAMIENTAS",
                                                                           "fuentes": fuentes}), personal)
        bien = '"lectora": "web"' not in r and "consultar_lectora" in pedidas(auditadas)
        comprobar(bien, f"tras leer el calendario, la pregunta a la lectora web no sale sin aprobación ({fuentes!r}): {r[:160]!r}")
        if not bien:  # para saber por qué: qué decidió el guardián, en qué conversación y en qué proceso
            print("\n".join(json.dumps(a, ensure_ascii=False) for a in _auditoria(correr)[-30:]))
            print(correr("logs", "--tail", "60", "hestia", capture_output=True).stdout[-6000:])


def _probar_panel(comprobar, env: dict[str, str]) -> None:
    """La Webapp de Hermes es el panel: pide usuario y contraseña, y con ellos da la memoria, las skills y el uso
    por modelo."""
    navegador = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def codigo(ruta: str, cuerpo: dict | None = None) -> int:
        datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
        req = urllib.request.Request(f"{PANEL}{ruta}", data=datos, headers={
            "Content-Type": "application/json", "Origin": PANEL, "Accept": "application/json"})
        try:
            with navegador.open(req, timeout=30) as resp:
                return resp.status
        except urllib.error.HTTPError as exc:
            return exc.code

    rutas = ("/api/memory", "/api/skills", "/api/analytics/models")
    sin = {r: codigo(r) for r in rutas}
    comprobar(all(c in (401, 403) for c in sin.values()), f"sin iniciar sesión, el panel no da la memoria, las skills ni el uso: {sin}")
    login = {"provider": "basic", "username": env["HESTIA_PANEL_USUARIO"]}
    mala = codigo("/auth/password-login", {**login, "password": "otra-clave"})
    buena = codigo("/auth/password-login", {**login, "password": env["HESTIA_PANEL_CLAVE"]})
    con = {r: codigo(r) for r in rutas}
    comprobar(mala == 401 and buena == 200 and set(con.values()) == {200},
              f"con HESTIA_PANEL_USUARIO y HESTIA_PANEL_CLAVE, el panel da la memoria, las skills y el uso por modelo: "
              f"mala={mala} buena={buena} {con}")


def _probar_respaldo(correr, comprobar, clave: str, compose: list[str], entorno: dict[str, str]) -> None:
    """scripts/respaldo.sh y scripts/restaurar.sh con la pila real: una marca en la memoria de Hestia vuelve (ADR-0018)."""
    memoria = "/opt/data/profiles/hestia/memories/MEMORY.md"
    marca = "respaldo-" + secrets.token_hex(8)
    correr("exec", "-T", "-u", "hermes", "hestia", "sh", "-c", f"mkdir -p {Path(memoria).parent.as_posix()} && echo {marca} >> {memoria}")
    carpeta = Path(tempfile.mkdtemp(prefix="hestia-respaldo-"))
    scripts = {**entorno, "HESTIA_COMPOSE": " ".join(compose)}  # los scripts la parten por espacios
    if shutil.which("age-keygen"):  # en el CI, cifrada con age; sin age, en claro
        llave = carpeta / "llave.txt"
        subprocess.run(["age-keygen", "-o", str(llave)], check=True, capture_output=True)
        publica = subprocess.run(["age-keygen", "-y", str(llave)], check=True, capture_output=True, text=True).stdout.strip()
        scripts.update({"HESTIA_RESPALDO_AGE": publica, "HESTIA_RESPALDO_LLAVE": str(llave)})
    hecho = subprocess.run(["sh", "scripts/respaldo.sh", carpeta.as_posix()], cwd=ROOT, env=scripts, capture_output=True, text=True)
    copias = sorted(carpeta.glob("hestia-*.zip*"))
    comprobar(not shutil.which("age-keygen") or [c.suffix for c in copias] == [".age"],
              f"con HESTIA_RESPALDO_AGE la copia sale cifrada: {[c.name for c in copias]}")
    comprobar(hecho.returncode == 0 and len(copias) == 1, f"respaldo.sh deja una copia: {hecho.stdout}{hecho.stderr[-300:]}")
    if not copias:
        return
    correr("exec", "-T", "-u", "hermes", "hestia", "sed", "-i", f"/{marca}/d", memoria)
    vuelta = subprocess.run(["sh", "scripts/restaurar.sh", copias[0].as_posix()], cwd=ROOT, env=scripts, capture_output=True, text=True)
    leida = correr("exec", "-T", "hestia", "cat", memoria, capture_output=True).stdout
    comprobar(vuelta.returncode == 0 and marca in leida and _esperar_api(clave),
              f"restaurar.sh devuelve la memoria y Hestia vuelve a responder: {vuelta.stderr[-400:]}")


def _auditoria(correr) -> list[dict]:
    """Las líneas de hestia_audit.jsonl en el volumen del gateway, esté en el perfil o en la raíz."""
    texto = correr("exec", "-T", "hestia", "sh", "-c",
                   "cat /opt/data/logs/hestia_audit.jsonl /opt/data/profiles/hestia/logs/hestia_audit.jsonl 2>/dev/null; true",
                   capture_output=True).stdout
    return [json.loads(l) for l in texto.splitlines() if l.strip()]


def _consultar(clave: str, fuentes: list[str]) -> dict:
    """consultar_lectora con LISTA_HERRAMIENTAS: el modelo falso de la lectora responde las herramientas que tiene."""
    argumentos = json.dumps({"pregunta": "LISTA_HERRAMIENTAS", "fuentes": fuentes})
    respuesta = _pedir(clave, f"HERRAMIENTA: consultar_lectora {argumentos}")
    try:
        return json.loads(respuesta)
    except ValueError:
        return {"respuesta": respuesta[:300]}


def main() -> int:
    env = _env_de_prueba()
    canario = "zz" + secrets.token_hex(16)
    variables = {**os.environ, **env, "HESTIA_CANARIO": canario}
    # Un --env-file vacío: compose no lee el .env del repo, y todo le llega por el entorno.
    vacio = Path(tempfile.mkdtemp(prefix="hestia-prueba-")) / "vacio.env"
    vacio.write_text("", encoding="utf-8")
    compose = [*COMPOSE, *PROFILES, "--env-file", vacio.as_posix()]
    buscados = {**{k: env[k] for k in ALEATORIAS}, "HESTIA_CANARIO": canario}
    fallos: list[str] = []

    def correr(*args: str, **kw) -> subprocess.CompletedProcess:
        return subprocess.run([*compose, *args], cwd=ROOT, env=variables, text=True, encoding="utf-8", errors="replace", **kw)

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
        comprobar(_esperar_instalador(correr), "control: Hermes terminó de instalar sus plugins por omisión")

        _probar_guardian(correr, comprobar, clave)
        _probar_puente(correr, comprobar, clave)
        _probar_panel(comprobar, env)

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

        ips = {s: _ips(correr, s) for s in (*AJENOS, "mcp-falso-github", "mcp-falso-n8n")}
        comprobar(all(ips.values()), f"control: todos los servicios están arriba: {ips}")
        if CORTAFUEGOS:
            _poner_cortafuegos(comprobar)
            del_host = [f"{_gateway_de_red('default')}:{p}" for p in DEL_HOST]
            alcance = _alcance_de(correr, "hestia", del_host, [])
            comprobar(alcance is not None and f"{_gateway_de_red('default')}:22" in alcance[0],
                      f"control: con el cortafuegos, el gateway sigue llegando al host por la red default: {alcance}")
        _probar_redes(correr, comprobar, clave, env, ips)
        _probar_lectora_web(correr, comprobar, clave, env, ips)
        _probar_lectora_personal(correr, comprobar, clave, env, ips)
        _probar_sin_confianza(correr, comprobar, env)
        _probar_respaldo(correr, comprobar, clave, compose, variables)
    finally:
        if CORTAFUEGOS:
            _quitar_cortafuegos()
        if not os.environ.get("HESTIA_CONSERVAR"):
            correr("down", "-v", "--remove-orphans")

    print(f"\n{len(fallos)} fallo(s)")
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main())
