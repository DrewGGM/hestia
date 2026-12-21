"""Validación estructural del repo: YAML/JSON parsean, skills bien formadas, distribución coherente."""
import fnmatch
import json
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SKILLS = sorted(ROOT.glob("skills/**/SKILL.md"))
YAMLS = [p for p in ROOT.rglob("*.y*ml") if ".git" not in p.parts and "data" not in p.parts]


class _Loader(yaml.SafeLoader):
    """Acepta los tags propios de ESPHome/HA (!secret, !include…)."""


_Loader.add_multi_constructor("!", lambda loader, suffix, node: None)


@pytest.mark.parametrize("path", YAMLS, ids=lambda p: str(p.relative_to(ROOT)))
def test_yaml_valido(path):
    yaml.load(path.read_text(encoding="utf-8"), Loader=_Loader)


def test_cron_jobs():
    data = json.loads((ROOT / "cron" / "jobs.json").read_text(encoding="utf-8"))
    ids = [j["id"] for j in data["jobs"]]
    assert len(ids) == len(set(ids))
    skill_names = {_frontmatter(p)["name"] for p in SKILLS}
    for job in data["jobs"]:
        assert job.get("prompt") and job.get("schedule")
        for s in job.get("skills", []):
            assert s in skill_names, f"cron {job['id']} usa la skill inexistente {s}"


def _frontmatter(path: Path) -> dict:
    m = re.match(r"^---\n(.*?)\n---\n", path.read_text(encoding="utf-8"), re.S)
    assert m, f"{path} sin frontmatter"
    return yaml.safe_load(m.group(1))


@pytest.mark.parametrize("path", SKILLS, ids=lambda p: p.parent.name)
def test_skill_frontmatter(path):
    fm = _frontmatter(path)
    assert fm["name"] == path.parent.name, "name debe coincidir con la carpeta"
    assert re.fullmatch(r"[a-z0-9-]+", fm["name"])
    assert len(fm.get("description", "")) >= 60, "description demasiado corta para que el agente la elija"
    assert fm.get("version")


def test_nombres_de_skill_unicos():
    names = [_frontmatter(p)["name"] for p in SKILLS]
    assert len(names) == len(set(names))


def test_distribucion_coherente():
    dist = yaml.safe_load((ROOT / "distribution.yaml").read_text(encoding="utf-8"))
    assert dist["name"] == "hestia"
    for rel in dist["distribution_owned"]:
        assert (ROOT / rel).exists(), f"distribution_owned apunta a {rel}, que no existe"
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    assert {"hestia_guard", "hestia_lectora"} <= set(cfg["plugins"]["enabled"])
    assert cfg["skills"]["write_approval"] is True
    assert cfg["approvals"]["mode"] == "manual"


def test_contenido_ajeno_solo_en_las_lectoras():
    """La actuadora no lee web, correo, GitHub ni n8n; las lectoras no tienen terminal, archivos ni memoria, la
    web no tiene datos personales y la personal no tiene web (ADR-0012, ADR-0013)."""
    actuadora = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    assert {"browser", "web"} <= set(actuadora["agent"]["disabled_toolsets"])
    assert set(actuadora["mcp_servers"]) == {"home_assistant"}
    web = yaml.safe_load((ROOT / "config" / "lectora" / "config.yaml").read_text(encoding="utf-8"))
    personal = yaml.safe_load((ROOT / "config" / "lectora-personal" / "config.yaml").read_text(encoding="utf-8"))
    for lectora in (web, personal):
        assert {"terminal", "file", "code_execution", "memory", "skills", "delegation", "cronjob", "browser"} <= set(
            lectora["agent"]["disabled_toolsets"])
        assert lectora["memory"]["memory_enabled"] is False
    assert web["platform_toolsets"]["api_server"] == ["web"] and "mcp_servers" not in web
    assert personal["platform_toolsets"]["api_server"] == list(personal["mcp_servers"])
    assert "web" in personal["agent"]["disabled_toolsets"]
    assert personal["tools"]["tool_search"]["enabled"] == "off"
    for nombre, mcp in personal["mcp_servers"].items():
        # Apagados en el repo: hestia-init enciende los que tienen credencial. trust: full solo con la lista
        # cerrada y revisada de abajo, sin resources, prompts, sampling ni elicitation.
        assert mcp["enabled"] is False and mcp["trust"] == "full", nombre
        assert mcp["tools"]["include"] == _LECTURA[nombre], f"{nombre}: revisa que cada herramienta nueva sea de lectura"
        assert mcp["tools"]["resources"] is False and mcp["tools"]["prompts"] is False
        assert mcp["sampling"] == {"enabled": False} and mcp["elicitation"] == {"enabled": False}


# Herramientas de solo lectura revisadas una por una (ADR-0013): ninguna escribe, ni trae o manda a una URL.
_LECTURA = {
    "google_workspace": ["search_gmail_messages", "get_gmail_message_content", "get_gmail_messages_content_batch",
                         "list_calendars", "get_events", "list_tasks", "get_task", "search_drive_files",
                         "get_drive_file_content"],
    "github": ["get_file_contents", "list_commits", "get_commit", "search_code", "search_repositories", "list_branches",
               "list_tags", "list_releases", "get_latest_release", "issue_read", "list_issues", "search_issues",
               "pull_request_read", "list_pull_requests", "search_pull_requests", "actions_list", "actions_get",
               "get_job_logs"],
    "n8n": ["search_workflows", "get_workflow_details", "list_executions", "get_workflow_execution"],
}


def test_mcp_de_la_actuadora_bajo_el_guardian():
    """Cada MCP de la actuadora cae en una regla de hestia_guard, y ninguno se llama como un plugin: Hermes
    resolvería el toolset del plugin y el agente no vería el servidor (ADR-0014)."""
    actuadora = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    politica = yaml.safe_load((ROOT / "plugins" / "hestia_guard" / "policy.yaml").read_text(encoding="utf-8"))
    for nombre in actuadora["mcp_servers"]:
        for herramienta in ("HassTurnOn", "HassLightSet", "hestia_abrir_cerradura", "regar_jardin"):
            completa = f"mcp__{nombre}__{herramienta}"
            assert any(fnmatch.fnmatchcase(completa, r) for r in politica["herramientas_fisicas"]), completa
            assert not any(fnmatch.fnmatchcase(completa, r)
                           for r in politica["lectura_fisica"] + politica["fuentes_no_confiables"]), completa
        # Los plugins registran su toolset con su propio nombre (homeassistant).
        assert nombre not in actuadora["plugins"]["enabled"], nombre


def test_compose_puertos_y_redes():
    """Solo publica lo que se usa desde fuera de Docker, en 127.0.0.1; Wyoming, donde diga HESTIA_VOZ_IP (ADR-0012).
    La lectora personal solo está en una red sin salida, y la web no comparte red con ella ni con sus MCP (ADR-0013)."""
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    servicios = compose["services"]
    publican = {n for n, s in servicios.items() if s.get("ports")}
    assert publican == {"hestia", "litellm", "google-workspace-proxy", "whisper", "piper", "openwakeword"}
    for name in publican:
        prefijo = "${HESTIA_VOZ_IP:-127.0.0.1}:" if name in ("whisper", "piper", "openwakeword") else "127.0.0.1:"
        for port in servicios[name]["ports"]:
            assert str(port).startswith(prefijo), f"{name} publica {port}"
    assert servicios["hestia-sandbox"]["networks"] == ["sandbox"]
    assert servicios["hestia-lectora"]["networks"] == ["lectora"]
    assert servicios["hestia-lectora-personal"]["networks"] == ["personal"]
    assert compose["networks"]["personal"] == {"internal": True}
    assert servicios["google-workspace-mcp"]["networks"] == ["google"]
    en_personal = {n for n, s in servicios.items() if "personal" in s.get("networks", [])}
    assert en_personal == {"hestia", "hestia-lectora-personal", "litellm", "google-workspace-proxy", "mcp-salida"}
    en_lectora = {n for n, s in servicios.items() if "lectora" in s.get("networks", [])}
    assert en_lectora == {"hestia", "hestia-lectora", "litellm"}
    # La lectora web no recibe ninguna credencial de los MCP personales.
    assert not {"GOOGLE_WORKSPACE_MCP_KEY", "GOOGLE_WORKSPACE_MCP_URL", "GITHUB_PAT", "N8N_MCP_URL", "N8N_MCP_TOKEN"} & set(
        servicios["hestia-lectora"]["environment"])


def test_env_example_sin_secretos():
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert not re.search(r"sk-ant-[A-Za-z0-9]", text)
    assert not re.search(r"\d{8,10}:[A-Za-z0-9_-]{30,}", text)  # token de Telegram


def test_versiones_fijadas_coinciden():
    """HERMES_VERSION y CLAUDE_CODE_VERSION iguales en Dockerfile, compose y .env.example."""
    env = dict(re.findall(r"^([A-Z_]+)=(.*)$", (ROOT / ".env.example").read_text(encoding="utf-8"), re.M))
    dockerfile = (ROOT / "docker" / "Dockerfile").read_text(encoding="utf-8")
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    for var in ("HERMES_VERSION", "CLAUDE_CODE_VERSION"):
        assert f"ARG {var}={env[var]}" in dockerfile, var
        assert f"${{{var}:-{env[var]}}}" in compose, var


def test_suscripcion_aislada():
    """La suscripción de Claude nunca se usa como modelo de Hermes (ADR-0005)."""
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    assert cfg["auth"]["adopt_external_logins"] is False
    env_example = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert not re.search(r"^\s*#?\s*(CLAUDE_CODE_OAUTH_TOKEN|ANTHROPIC_TOKEN)=", env_example, re.M)


def test_version_de_hermes_coherente():
    """Dockerfile, compose, .env.example y el badge del README fijan la misma versión, y nombres.json salió de ella."""
    dockerfile = re.search(r"ARG HERMES_VERSION=(\S+)", (ROOT / "docker" / "Dockerfile").read_text(encoding="utf-8"))[1]
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    env = re.search(r"^HERMES_VERSION=(\S+)", (ROOT / ".env.example").read_text(encoding="utf-8"), re.M)[1]
    nombres = json.loads((ROOT / "tests" / "hermes" / "nombres.json").read_text(encoding="utf-8"))["hermes"]
    assert set(re.findall(r"\$\{HERMES_VERSION:-([^}]+)\}", compose)) == {dockerfile}
    assert env == dockerfile
    assert f"Hermes_Agent-{dockerfile}-" in (ROOT / "README.md").read_text(encoding="utf-8")
    assert nombres == dockerfile, "regenera tests/hermes/nombres.json con verificar_plugins.py --nombres"
