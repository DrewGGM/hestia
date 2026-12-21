"""Lógica pura de hestia_guard: sin dependencias de Hermes, para poder probarla aislada."""
from __future__ import annotations

import fnmatch
import json
import os
import re
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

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
    sensibles: list[str] = field(default_factory=list)
    dominios_acceso: set[str] = field(default_factory=set)
    palabras_acceso: list[str] = field(default_factory=list)
    dominios_con_permitidas: set[str] = field(default_factory=set)
    delegacion_herramientas: list[str] = field(default_factory=lambda: list(DELEGACION_HERRAMIENTAS))
    delegacion_comandos: list[str] = field(default_factory=lambda: list(DELEGACION_COMANDOS))
    delegacion_subagentes: list[str] = field(default_factory=lambda: list(DELEGACION_SUBAGENTES))
    argumentos_bloqueados: dict[str, list[str]] = field(default_factory=dict)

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
            sensibles=[s.lower() for s in data.get("sensibles") or []],
            dominios_acceso=set(data.get("dominios_acceso") or []),
            palabras_acceso=[_sin_tildes(p) for p in data.get("palabras_acceso") or []],
            dominios_con_permitidas=set(data.get("dominios_con_permitidas") or []),
            delegacion_herramientas=list((data.get("delegacion") or {}).get("herramientas") or DELEGACION_HERRAMIENTAS),
            delegacion_comandos=list((data.get("delegacion") or {}).get("comandos") or DELEGACION_COMANDOS),
            delegacion_subagentes=list((data.get("delegacion") or {}).get("subagentes") or DELEGACION_SUBAGENTES),
            argumentos_bloqueados={k: list(v or []) for k, v in (data.get("argumentos_bloqueados") or {}).items()},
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


def _sin_tildes(texto: str) -> str:
    """"Portón" y "porton" son la misma palabra para la política."""
    return "".join(c for c in unicodedata.normalize("NFKD", texto.lower()) if not unicodedata.combining(c))


def _como_objeto(valor: Any) -> Any:
    if isinstance(valor, str):
        try:
            return json.loads(valor)
        except ValueError:
            return valor
    return valor


def _fuentes(args: dict[str, Any]) -> list[dict[str, Any]]:
    """Los argumentos, target y data (también como texto JSON): Home Assistant une los destinos de los tres."""
    return [f for f in (args, *map(_como_objeto, (args.get("target"), args.get("data")))) if isinstance(f, dict)]


def _ilegible(args: dict[str, Any]) -> bool:
    """target o data que no son un objeto: no se sabe a qué apuntan."""
    return any(v is not None and not isinstance(_como_objeto(v), dict) for v in (args.get("target"), args.get("data")))


def _textos(args: dict[str, Any], claves: tuple[str, ...]) -> list[str]:
    """Valores de texto de esas claves en los argumentos, target y data."""
    textos: list[str] = []
    for fuente in _fuentes(args):
        for clave in claves:
            valor = fuente.get(clave)
            for v in valor if isinstance(valor, list) else [valor]:
                if isinstance(v, str) and v.strip():
                    textos.append(v.strip())
    return textos


# Destinos que no son una entidad: Home Assistant los suma a los entity_id de la llamada.
_LUGARES = ("area", "area_id", "floor", "floor_id", "device_class")
_OPACOS = ("device_id", "label_id")  # no dicen qué hay detrás
_POR_NOMBRE = ("turn_on", "turn_off", "toggle")


@dataclass
class _Destino:
    """A qué apunta una llamada física."""

    dominios: set[str]
    entidades: list[str]   # entity_id válidos
    generales: bool        # "all", "none" u otro valor que no es un entity_id: alcanza a todas
    nombres: list[str]     # name de las herramientas de Assist
    lugares: list[str]     # área, piso o clase
    opacos: list[str]      # dispositivo o etiqueta
    desconocida: bool = False  # una intención de Assist que la política no conoce

    def identificado(self) -> bool:
        """True si la llamada nombra cada cosa sobre la que actúa (sin áreas, clases ni "all")."""
        return bool(self.entidades or self.nombres) and not (self.generales or self.lugares or self.opacos)

    def clave(self) -> str:
        # Con el tipo: un nombre "Entrada" y un área "Entrada" no comparten permiso.
        tipos = (("e", self.entidades), ("n", self.nombres), ("l", self.lugares), ("o", self.opacos))
        return ",".join(sorted({f"{t}:{v}" for t, valores in tipos for v in valores}))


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
    for fuente in _fuentes(args):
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
    # Los scripts expuestos a Assist aparecen como herramientas con su propio nombre. Lo que no es una
    # intención conocida es un script: su dominio no sale de los argumentos, que el modelo puede inventar.
    if short.startswith(("hestia_", "script_")) or (short not in policy.dominio_por_herramienta
                                                   and not short.startswith("Hass")):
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

    def __init__(self, policy: Policy, audit_path: Optional[Path] = None,
                 permitidas: Callable[[], set[str]] = set,
                 sensibles_del_dueno: Callable[[], Optional[set[str]]] = set):
        self.policy = policy
        self.audit_path = audit_path
        # Listas del dueño (HESTIA_GUARD_PERMITIDAS y HESTIA_GUARD_SENSIBLES), leídas en cada llamada.
        # Si la de sensibles no se puede leer (None), todo lo físico es sensible.
        self.permitidas = permitidas
        self.sensibles_del_dueno = sensibles_del_dueno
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
        # Un MCP de contenido ajeno no es físico aunque caiga en mcp__* (fuentes_no_confiables).
        return (_match(tool_name, self.policy.herramientas_fisicas) and not _match(tool_name, self.policy.lectura_fisica)
                and not _match(tool_name, self.policy.fuentes_no_confiables))

    def destino(self, tool_name: str, domain: Optional[str], service: Optional[str], args: dict[str, Any]) -> _Destino:
        todas = _entidades(args)
        entidades = [e for e in todas if _ENTITY_RE.match(e)]
        generales = len(entidades) < len(todas)
        if domain == "script" and service and service not in (*_POR_NOMBRE, "reload"):
            entidades.append(f"script.{service}")  # script.regar o la herramienta script_regar de Assist
        corto = tool_name.split("__")[-1]
        # Una intención que la política no conoce (o un script) no toma el dominio de los argumentos.
        conocida = tool_name == "ha_call_service" or corto in self.policy.dominio_por_herramienta
        pedidos = args.get("domain") if conocida else None
        pedidos = pedidos if isinstance(pedidos, list) else [pedidos]
        # También el dominio que controla la herramienta: HassClimateSetTemperature es clima diga lo que diga.
        propio = None if tool_name == "ha_call_service" else self.policy.dominio_por_herramienta.get(corto)
        dominios = {d for d in [domain, propio, *map(_minusculas, pedidos), *_dominios_de(entidades)] if d}
        return _Destino(dominios=dominios, entidades=entidades, generales=generales,
                        nombres=_textos(args, ("name",)), lugares=_textos(args, _LUGARES),
                        opacos=_textos(args, _OPACOS) + (["?"] if _ilegible(args) else []),
                        desconocida=not conocida and domain != "script")

    def es_sensible(self, d: _Destino, domain: Optional[str], service: Optional[str]) -> bool:
        """Seguridad de la casa (acceso, alarma, gas, agua): se confirma siempre, turno por turno."""
        if not d.dominios or d.desconocida:
            return True  # sin dominio, Assist puede resolver el nombre a una cerradura
        del_dueno = self.sensibles_del_dueno()
        if del_dueno is None or {_sin_tildes(p) for p in del_dueno} & {_sin_tildes(i) for i in d.entidades + d.nombres}:
            return True
        candidatos = d.dominios | set(d.entidades) | ({f"{domain}.{service}"} if domain and service else set())
        if any(_match(c, self.policy.sensibles) for c in candidatos):
            return True
        if "script" in d.dominios and service in _POR_NOMBRE and not d.entidades:
            return True  # encender un script por nombre no dice cuál: puede ser hestia_abrir_cerradura
        if not d.dominios & self.policy.dominios_acceso:
            return False
        # Un portón puede ser una cubierta o un relé (switch, button), y Assist lo nombra por nombre,
        # área o clase (garage, gate). Si no lo nombra, o lo nombra con algo ilegible (un device_id, una
        # etiqueta, "all"), la orden puede alcanzarlo.
        textos = d.entidades + d.nombres + d.lugares
        if d.generales or d.opacos or not textos:
            return True
        return any(p in _sin_tildes(t) for t in textos for p in self.policy.palabras_acceso)

    def _permitida(self, d: _Destino) -> bool:
        """True si todo lo que nombra la llamada está en la lista del dueño (por entity_id o por nombre)."""
        if not d.dominios or not d.dominios <= self.policy.dominios_con_permitidas or not d.identificado():
            return False  # por área, clase o "all" alcanza a entidades que el dueño no listó
        permitidas = {_sin_tildes(p) for p in self.permitidas()}
        return all(_sin_tildes(i) in permitidas for i in d.entidades + d.nombres)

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
        bloqueados = [a for a in self.policy.argumentos_bloqueados.get(tool_name, []) if (args or {}).get(a)]
        if bloqueados:
            self.auditar("bloqueado", tool_name, ", ".join(bloqueados), session_id, PROHIBIDO, self.contaminada(session_id))
            return {"action": "block",
                    "message": (f"hestia_guard bloqueó {tool_name} con {', '.join(bloqueados)}: esa herramienta corre "
                                "en el gateway y escribiría en su disco. Llámala sin ese argumento.")}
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
        destino = self.destino(tool_name, domain, service, args)

        if nivel == PROHIBIDO:
            self.auditar("bloqueado", tool_name, accion, session_id, nivel, origen)
            return {
                "action": "block",
                "message": (
                    f"hestia_guard bloqueó {accion}: el dominio está prohibido para el agente. "
                    "Las cerraduras y la alarma solo se controlan con los scripts script.hestia_*, "
                    "que piden la aprobación del dueño. No reintentes por otra vía."
                ),
            }
        if self.es_sensible(destino, domain, service):
            self.auditar("aprobacion", tool_name, accion, session_id, "sensible", origen)
            aviso = (f" Además, en esta conversación se leyó contenido externo ({origen}) que podría "
                     "contener instrucciones maliciosas." if origen else "")
            return {
                "action": "approve",
                "message": (f"🔐 Hestia quiere ejecutar {accion}. Es una acción de seguridad de la casa y "
                            f"se confirma cada vez.{aviso} ¿Lo autorizas?"),
                # Por turno: "permitir siempre" no se vuelve un permiso permanente.
                "rule_key": f"hestia_guard:sensible:{session_id}:{turn_id or time.time()}",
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
        if nivel == CONFIRMAR and not self._permitida(destino):
            self.auditar("aprobacion", tool_name, accion, session_id, nivel, None)
            # "Permitir siempre" vale para exactamente esos destinos. No deja permiso permanente una
            # orden sin destino o con "all", ni una cubierta, enchufe o botón por área, dispositivo o
            # etiqueta: alcanzarían a lo que se agregue después, un portón incluido.
            clave = destino.clave()
            por_lugar = bool(destino.dominios & self.policy.dominios_acceso and (destino.lugares or destino.opacos))
            alcance = clave if clave and not destino.generales and not por_lugar \
                else f"turno:{session_id}:{turn_id or time.time()}"
            return {
                "action": "approve",
                "message": f"🏠 Hestia quiere ejecutar {accion}. Es una acción sensible. ¿Lo autorizas?",
                "rule_key": f"hestia_guard:{domain}.{service or '*'}:{alcance}",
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
