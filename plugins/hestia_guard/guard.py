"""Lógica pura de hestia_guard: sin dependencias de Hermes, para poder probarla aislada."""
from __future__ import annotations

import fnmatch
import json
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

LIBRE, CONFIRMAR, PROHIBIDO = "libre", "confirmar", "prohibido"
_ORDEN = {PROHIBIDO: 0, CONFIRMAR: 1, LIBRE: 2}

_ENTITY_RE = re.compile(r"^([a-z_][a-z0-9_]*)\.[a-z0-9_]+$")

# Valores por defecto de la delegación: se usan también si policy.yaml no se puede leer.
DELEGACION_HERRAMIENTAS = ["terminal"]
DELEGACION_COMANDOS = ["claude-hestia", "claude", "codex", "opencode"]
DELEGACION_SUBAGENTES = ["delegate_task"]


@dataclass
class Policy:
    libre: set[str] = field(default_factory=set)
    confirmar: set[str] = field(default_factory=set)
    prohibido: set[str] = field(default_factory=set)
    fuentes_no_confiables: list[str] = field(default_factory=list)
    herramientas_fisicas: list[str] = field(default_factory=list)
    lectura_fisica: list[str] = field(default_factory=list)
    dominio_por_herramienta: dict[str, Optional[str]] = field(default_factory=dict)
    delegacion_herramientas: list[str] = field(default_factory=lambda: list(DELEGACION_HERRAMIENTAS))
    delegacion_comandos: list[str] = field(default_factory=lambda: list(DELEGACION_COMANDOS))
    delegacion_subagentes: list[str] = field(default_factory=lambda: list(DELEGACION_SUBAGENTES))

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Policy":
        return cls(
            libre=set(data.get("libre") or []),
            confirmar=set(data.get("confirmar") or []),
            prohibido=set(data.get("prohibido") or []),
            fuentes_no_confiables=list(data.get("fuentes_no_confiables") or []),
            herramientas_fisicas=list(data.get("herramientas_fisicas") or []),
            lectura_fisica=list(data.get("lectura_fisica") or []),
            dominio_por_herramienta=dict(data.get("dominio_por_herramienta") or {}),
            delegacion_herramientas=list((data.get("delegacion") or {}).get("herramientas") or DELEGACION_HERRAMIENTAS),
            delegacion_comandos=list((data.get("delegacion") or {}).get("comandos") or DELEGACION_COMANDOS),
            delegacion_subagentes=list((data.get("delegacion") or {}).get("subagentes") or DELEGACION_SUBAGENTES),
        )

    @classmethod
    def load(cls, path: Path) -> "Policy":
        import yaml  # Hermes ya depende de PyYAML

        with open(path, encoding="utf-8") as fh:
            return cls.from_dict(yaml.safe_load(fh) or {})

    def nivel(self, domain: Optional[str], service: Optional[str] = None) -> str:
        """Nivel de riesgo de domain.service. La regla más específica gana y, a igual especificidad, la más estricta."""
        if not domain:
            return CONFIRMAR
        if service:
            full = f"{domain}.{service}"
            for nivel, reglas in ((PROHIBIDO, self.prohibido), (CONFIRMAR, self.confirmar), (LIBRE, self.libre)):
                if full in reglas:
                    return nivel
        for nivel, reglas in ((PROHIBIDO, self.prohibido), (CONFIRMAR, self.confirmar), (LIBRE, self.libre)):
            if domain in reglas:
                return nivel
        return CONFIRMAR


def _match(name: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatchcase(name, p) for p in patterns)


def _minusculas(valor: Any) -> Optional[str]:
    # Home Assistant acepta "Lock" o "UNLOCK" y los pasa a minúsculas: la política también.
    if not isinstance(valor, str):
        return None
    return valor.strip().lower() or None


def _entidades(args: dict[str, Any]) -> list[str]:
    """Todas las entidades que nombra la llamada: en los argumentos, en target y en data.

    data.entities y data.snapshot_entities son de scene.apply y scene.create, que fijan el estado de
    cualquier entidad: {"lock.puerta": "unlocked"} es abrir la puerta.
    """
    encontradas: list[str] = []
    data = args.get("data")
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except ValueError:
            data = None
    for fuente in (args, args.get("target"), data):
        if not isinstance(fuente, dict):
            continue
        for clave in ("entity_id", "entity", "entities", "snapshot_entities"):
            valor = fuente.get(clave)
            if isinstance(valor, dict):
                valor = list(valor)
            elif isinstance(valor, str):
                valor = valor.split(",")
            if isinstance(valor, list):
                encontradas += [e.strip().lower() for e in valor if isinstance(e, str) and e.strip()]
    return encontradas


def _dominios_de(entidades: list[str]) -> list[str]:
    return [m.group(1) for m in map(_ENTITY_RE.match, entidades) if m]


def _mas_estricto(dominios: list[Optional[str]], service: Optional[str], policy: "Policy") -> Optional[str]:
    candidatos = [d for d in dominios if d]
    return min(candidatos, key=lambda d: _ORDEN[policy.nivel(d, service)], default=None)


def comando_delegado(command: Any, comandos: list[str]) -> Optional[str]:
    """Si el comando de shell invoca un agente de código (claude, codex...), devuelve cuál.

    Reconoce el comando al inicio, tras ; && || | ( o un espacio, y también con ruta (/usr/local/bin/claude).
    Ante la duda prefiere reconocerlo: un falso positivo solo cuesta una confirmación de más.
    """
    if not isinstance(command, str) or not comandos:
        return None
    nombres = "|".join(re.escape(c) for c in sorted(comandos, key=len, reverse=True))
    m = re.search(rf"(?:^|[\s;&|(`$])(?:[\w./~-]*/)?({nombres})(?=$|[\s;&|)`])", command)
    return m.group(1) if m else None


def extraer_accion(tool_name: str, args: dict[str, Any], policy: Policy) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """Devuelve (domain, service, entity) de una llamada física. Si no se puede saber, cada valor queda en None."""
    args = args or {}
    entidades = _entidades(args)
    entity = entidades[0] if entidades else None
    if tool_name == "ha_call_service":
        # Manda el más estricto entre el dominio pedido y el de cada entidad: scene.apply sobre una
        # cerradura es una cerradura.
        service = _minusculas(args.get("service"))
        domain = _mas_estricto([_minusculas(args.get("domain"))] + _dominios_de(entidades), service, policy)
        return domain, service, entity

    # MCP: Hermes registra mcp__<servidor>__<herramienta> (tests/hermes/nombres.json)
    short = tool_name.split("__")[-1]
    # Los scripts expuestos a Assist aparecen como herramientas con su propio nombre.
    if short.startswith("hestia_") or short.startswith("script_"):
        return "script", short.removeprefix("script_"), None
    # Las intenciones sin servicio equivalente conservan su nombre: el mensaje de aprobación dice qué se pidió.
    service = {"HassTurnOn": "turn_on", "HassTurnOff": "turn_off", "HassToggle": "toggle"}.get(short, short)
    raw_domain = args.get("domain")
    pedidos = raw_domain if isinstance(raw_domain, list) else [raw_domain]
    # Manda el más estricto entre los dominios pedidos, los de las entidades y el que la herramienta
    # controla: ["light", "lock"] se trata como lock, y HassClimateSetTemperature siempre es climate.
    candidatos = [_minusculas(d) for d in pedidos] + _dominios_de(entidades)
    candidatos.append(policy.dominio_por_herramienta.get(short))
    domain = _mas_estricto(candidatos, service, policy)
    return domain, service, args.get("name") or entity


class Guard:
    """Estado del guardián: sesiones contaminadas y log de auditoría."""

    def __init__(self, policy: Policy, audit_path: Optional[Path] = None):
        self.policy = policy
        self.audit_path = audit_path
        self._tainted: dict[str, str] = {}  # session_id → herramienta que la contaminó
        self._lock = threading.Lock()

    # ── contaminación ──────────────────────────────────────────
    def marcar_si_no_confiable(self, tool_name: str, session_id: Optional[str]) -> None:
        if _match(tool_name, self.policy.fuentes_no_confiables):
            self.contaminar(session_id, tool_name)

    def contaminar(self, session_id: Optional[str], origen: str) -> None:
        if session_id:
            with self._lock:
                self._tainted.setdefault(session_id, origen)

    def contaminada(self, session_id: Optional[str]) -> Optional[str]:
        with self._lock:
            return self._tainted.get(session_id or "")

    def limpiar(self, session_id: Optional[str]) -> None:
        with self._lock:
            self._tainted.pop(session_id or "", None)

    # ── decisión ───────────────────────────────────────────────
    def es_fisica(self, tool_name: str) -> bool:
        return _match(tool_name, self.policy.herramientas_fisicas) and not _match(tool_name, self.policy.lectura_fisica)

    def delegacion(self, tool_name: str, args: dict[str, Any]) -> Optional[str]:
        """Agente de código al que se delega en esta llamada, o None."""
        if not _match(tool_name, self.policy.delegacion_herramientas):
            return None
        return comando_delegado((args or {}).get("command"), self.policy.delegacion_comandos)

    def _decidir_delegacion(self, tool_name: str, agente: str, args: dict[str, Any],
                            session_id: Optional[str], turn_id: Optional[str]) -> dict[str, str]:
        comando = str((args or {}).get("command") or "")
        resumen = comando if len(comando) <= 400 else comando[:400] + "…"
        accion = f"delegar → {agente}"
        origen = self.contaminada(session_id)
        if origen:
            self.auditar("bloqueado", tool_name, accion, session_id, PROHIBIDO, origen)
            return {
                "action": "block",
                "message": (
                    f"hestia_guard bloqueó la delegación a {agente}: en esta conversación se leyó contenido "
                    f"externo ({origen}) y un agente de código ejecuta lo que le pidan. Si el encargo viene "
                    "de ti, revisa el contenido y usa /guard limpiar, o empieza una conversación nueva con /new."
                ),
            }
        self.auditar("aprobacion", tool_name, accion, session_id, CONFIRMAR, None)
        return {
            "action": "approve",
            "message": (
                f"🧑‍💻 Hestia quiere delegar una tarea a {agente}, que puede leer y modificar código "
                f"con tu suscripción:\n\n{resumen}\n\n¿Lo autorizas?"
            ),
            # Por turno: "permitir siempre" no se vuelve un permiso permanente para delegar.
            "rule_key": f"hestia_guard:delegacion:{session_id}:{turn_id or time.time()}",
        }

    def _decidir_subagente(self, tool_name: str, session_id: Optional[str],
                           turn_id: Optional[str]) -> Optional[dict[str, str]]:
        # Un subagente corre con su propia sesión: no hereda la marca y sus acciones libres no preguntan.
        origen = self.contaminada(session_id)
        if not origen:
            return None
        self.auditar("aprobacion", tool_name, "subagente", session_id, CONFIRMAR, origen)
        return {
            "action": "approve",
            "message": (
                f"⚠️ Hestia quiere lanzar un subagente, pero en esta conversación se leyó contenido externo "
                f"({origen}). El subagente no hereda esa marca: sus acciones en la casa no pedirían "
                "confirmación. ¿Lo autorizas?"
            ),
            "rule_key": f"hestia_guard:subagente:{session_id}:{turn_id or time.time()}",
        }

    def decidir(self, tool_name: str, args: dict[str, Any], session_id: Optional[str] = None,
                turn_id: Optional[str] = None) -> Optional[dict[str, str]]:
        """Directiva para pre_tool_call: None (permitir), block o approve."""
        agente = self.delegacion(tool_name, args)
        if agente:
            return self._decidir_delegacion(tool_name, agente, args, session_id, turn_id)
        if _match(tool_name, self.policy.delegacion_subagentes):
            return self._decidir_subagente(tool_name, session_id, turn_id)
        if not self.es_fisica(tool_name):
            return None
        domain, service, entity = extraer_accion(tool_name, args, self.policy)
        accion = f"{domain or '?'}.{service or '?'}" + (f" → {entity}" if entity else "")
        nivel = self.policy.nivel(domain, service)
        origen = self.contaminada(session_id)

        if nivel == PROHIBIDO:
            self.auditar("bloqueado", tool_name, accion, session_id, nivel, origen)
            return {
                "action": "block",
                "message": (
                    f"hestia_guard bloqueó {accion}: el dominio está prohibido para el agente. "
                    "Las cerraduras y la alarma solo se controlan con los scripts script.hestia_* "
                    "(piden confirmación en el celular). No reintentes por otra vía."
                ),
            }
        if origen:
            self.auditar("aprobacion", tool_name, accion, session_id, nivel, origen)
            return {
                "action": "approve",
                "message": (
                    f"⚠️ Hestia quiere ejecutar {accion}, pero en esta conversación se leyó contenido "
                    f"externo ({origen}) que podría contener instrucciones maliciosas. ¿Lo autorizas?"
                ),
                # La clave incluye el turno: "permitir siempre" no puede volverse un permiso permanente.
                "rule_key": f"hestia_guard:taint:{session_id}:{turn_id or time.time()}",
            }
        if nivel == CONFIRMAR:
            self.auditar("aprobacion", tool_name, accion, session_id, nivel, None)
            return {
                "action": "approve",
                "message": f"🏠 Hestia quiere ejecutar {accion}. Es una acción sensible. ¿Lo autorizas?",
                "rule_key": f"hestia_guard:{domain}.{service or '*'}:{entity or '*'}",
            }
        return None

    # ── auditoría ──────────────────────────────────────────────
    def auditar(self, evento: str, tool_name: str, accion: str, session_id: Optional[str],
                nivel: Optional[str] = None, origen: Optional[str] = None, **extra: Any) -> None:
        if not self.audit_path:
            return
        entry = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "evento": evento, "tool": tool_name,
                 "accion": accion, "nivel": nivel, "session": session_id, "contaminada_por": origen, **extra}
        try:
            self.audit_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.audit_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            pass  # la auditoría nunca debe tumbar al agente


def hermes_home() -> Path:
    try:
        from hermes_constants import get_hermes_home  # type: ignore

        return Path(get_hermes_home())
    except Exception:
        return Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes")
