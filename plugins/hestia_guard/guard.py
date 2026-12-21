"""Lógica pura de hestia_guard: sin dependencias de Hermes, para poder probarla aislada."""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import threading
import time
from collections import OrderedDict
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
    argumentos_bloqueados: dict[str, list[str]] = field(default_factory=dict)
    fuentes_personales: list[str] = field(default_factory=list)
    lectora_personal: set[str] = field(default_factory=set)
    sin_salida: list[str] = field(default_factory=list)
    diferidas: list[str] = field(default_factory=list)
    temporizadores: list[str] = field(default_factory=list)
    campos_temporizador: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Policy":
        temporizador = data.get("temporizador_simple") or {}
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
            argumentos_bloqueados={k: list(v or []) for k, v in (data.get("argumentos_bloqueados") or {}).items()},
            fuentes_personales=list(data.get("fuentes_personales") or []),
            lectora_personal=set(data.get("lectora_personal") or []),
            sin_salida=list(data.get("sin_salida") or []),
            diferidas=list(data.get("diferidas") or []),
            temporizadores=list(temporizador.get("herramientas") or []),
            campos_temporizador=dict(temporizador.get("campos") or {}),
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


def _fuentes_pedidas(args: dict[str, Any]) -> list[Any]:
    """Las fuentes de consultar_lectora, normalizadas como las normaliza hestia_lectora."""
    fuentes = args.get("fuentes")
    return [fuentes] if isinstance(fuentes, str) else fuentes if isinstance(fuentes, list) else []


def _de_tipo(valor: Any, tipo: str) -> bool:
    if tipo == "entero":
        # Home Assistant convierte a entero (cv.positive_int): 5, 5.0 y "5" son cinco minutos.
        if isinstance(valor, str):
            return valor.strip().isdigit()
        return isinstance(valor, (int, float)) and not isinstance(valor, bool) and valor >= 0
    return tipo == "texto" and isinstance(valor, str)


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


def _clave(conversacion: Optional[str]) -> str:
    """La conversación en una rule_key. Sin conversación, la clave es además del turno."""
    return conversacion or "?"


def _por_turno(conversacion: Optional[str], turn_id: Optional[str], tool_name: str, args: dict[str, Any]) -> str:
    """Alcance de una aprobación que vale solo para esta llamada: la conversación, el turno y la huella de lo que
    se aprueba. Sin la huella, "permitir en esta sesión" aprobaría otra acción del mismo turno sin mostrarla."""
    huella = hashlib.sha256(json.dumps([tool_name, args], sort_keys=True, ensure_ascii=False, default=str)
                            .encode("utf-8")).hexdigest()[:16]
    return f"{_clave(conversacion)}:{turn_id or time.time()}:{huella}"


# Origen de las marcas de una llamada sin conversation_id: no se sabe qué leyó su conversación (ADR-0015).
SIN_CONVERSACION = "una llamada sin conversación conocida"


# Conversaciones marcadas que se recuerdan; pasado el límite se olvida la que lleva más tiempo sin usarse.
MAX_CONVERSACIONES = 5000


def _recordar(marcas: "OrderedDict[str, str]", clave: str, origen: str) -> bool:
    """Guarda la marca si la conversación no tenía una. True si es nueva."""
    nueva = clave not in marcas
    marcas.setdefault(clave, origen)
    marcas.move_to_end(clave)
    while len(marcas) > MAX_CONVERSACIONES:
        marcas.popitem(last=False)
    return nueva


def _lleva_imagenes(args: dict[str, Any]) -> bool:
    tareas = args.get("tasks")
    return bool(args.get("images")) or (isinstance(tareas, list)
                                        and any(isinstance(x, dict) and x.get("images") for x in tareas))


MAX_RESUMEN = 800


def _resumen(texto: str) -> tuple[str, bool]:
    """Lo que se va a ejecutar, para el mensaje de aprobación, y si se recortó.

    Los caracteres invisibles (control, ancho cero, bidi) van escapados: esconderían parte del texto. Si es
    largo, el principio y el final: lo que se quiere colar suele ir detrás de un relleno.
    """
    texto = "".join(c if c == "\n" or unicodedata.category(c) not in ("Cc", "Cf") else f"\\u{ord(c):04x}"
                    for c in texto)
    if len(texto) <= MAX_RESUMEN:
        return texto, False
    mitad = MAX_RESUMEN // 2
    return f"{texto[:mitad]}\n… ({len(texto) - 2 * mitad} caracteres omitidos) …\n{texto[-mitad:]}", True


class Guard:
    """Estado del guardián: las marcas de cada conversación y el log de auditoría.

    Las marcas van por conversación, no por sesión (ADR-0015): Hermes rota el session_id al comprimir el
    contexto, y un subagente tiene su propia sesión, pero los dos conservan la conversación.
    """

    def __init__(self, policy: Policy, audit_path: Optional[Path] = None,
                 permitidas: Callable[[], set[str]] = set,
                 sensibles_del_dueno: Callable[[], Optional[set[str]]] = set,
                 marcas_path: Optional[Path] = None):
        self.policy = policy
        self.audit_path = audit_path
        # Las marcas se guardan en disco: Hermes vuelve a registrar los plugins (hermes plugins install, el
        # panel) y el gateway se reinicia, y en los dos casos el guardián empieza de cero.
        self.marcas_path = marcas_path
        # Listas del dueño (HESTIA_GUARD_PERMITIDAS y HESTIA_GUARD_SENSIBLES), leídas en cada llamada.
        # Si la de sensibles no se puede leer (None), todo lo físico es sensible.
        self.permitidas = permitidas
        self.sensibles_del_dueno = sensibles_del_dueno
        # conversación → herramienta que trajo contenido ajeno / datos personales, de la menos a la más usada
        self._tainted: OrderedDict[str, str] = OrderedDict()
        self._personal: OrderedDict[str, str] = OrderedDict()
        self._sesiones: OrderedDict[str, str] = OrderedDict()  # session_id → conversación en que se vio por última vez
        self._lock = threading.Lock()
        self._leido: Optional[int] = None  # mtime del archivo de marcas la última vez que se leyó

    # ── marcas ─────────────────────────────────────────────────
    def es_personal(self, tool_name: str, args: dict[str, Any]) -> bool:
        """True si la herramienta trae datos del dueño: lo que no sea solo la web, por consultar_lectora."""
        if tool_name == "consultar_lectora":
            return _fuentes_pedidas(args or {}) != ["web"]
        return _match(tool_name, self.policy.fuentes_personales)

    def marcar(self, tool_name: str, args: dict[str, Any], conversacion: Optional[str]) -> None:
        if _match(tool_name, self.policy.fuentes_no_confiables):
            self.contaminar(conversacion, tool_name)
        if conversacion and self.es_personal(tool_name, args):
            with self._lock:
                self._sincronizar()
                if _recordar(self._personal, conversacion, tool_name):
                    self._guardar()

    def contaminar(self, conversacion: Optional[str], origen: str) -> None:
        if not conversacion:
            return  # sin conversación no hay dónde guardarla: esa llamada ya se trata como marcada
        with self._lock:
            self._sincronizar()
            if _recordar(self._tainted, conversacion, origen):
                self._guardar()

    def conversacion(self, session_id: Optional[str], conversation_id: Optional[str]) -> Optional[str]:
        """La conversación de una llamada: conversation_id, que sobrevive a la compresión y comparten los
        subagentes. Sin él, None: la llamada se trata como marcada (falla cerrado, ADR-0015).

        Si la sesión ya se vio en otra conversación, la nueva hereda sus marcas: si Hermes no logra recorrer
        el linaje de una sesión comprimida, le da a la llamada el session_id como conversación
        (agent/prompt_cache_scope.py), y esa sesión ya leyó lo que leyó.
        """
        conversacion = conversation_id or None
        if not (session_id and conversacion):
            return conversacion
        with self._lock:
            self._sincronizar()
            anterior = self._sesiones.pop(session_id, None)
            self._sesiones[session_id] = conversacion
            while len(self._sesiones) > MAX_CONVERSACIONES:
                self._sesiones.popitem(last=False)
            heredadas = [_recordar(marcas, conversacion, marcas[anterior]) for marcas in (self._tainted, self._personal)
                         if anterior and anterior != conversacion and anterior in marcas]
            if anterior != conversacion or any(heredadas):
                self._guardar()
        return conversacion

    def conversacion_de(self, session_id: str) -> Optional[str]:
        with self._lock:
            self._sincronizar()
            return self._sesiones.get(session_id)

    def tocar(self, conversacion: Optional[str]) -> None:
        """La conversación se está usando: es la última que se olvidaría."""
        with self._lock:
            self._sincronizar()
            for marcas in (self._tainted, self._personal):
                if conversacion in marcas:
                    marcas.move_to_end(conversacion)

    def contaminada(self, conversacion: Optional[str]) -> Optional[str]:
        if not conversacion:
            return SIN_CONVERSACION
        with self._lock:
            self._sincronizar()
            return self._tainted.get(conversacion)

    def personal(self, conversacion: Optional[str]) -> Optional[str]:
        if not conversacion:
            return SIN_CONVERSACION
        with self._lock:
            self._sincronizar()
            return self._personal.get(conversacion)

    def limpiar(self, conversacion: Optional[str]) -> None:
        """Quita la marca de contenido ajeno. La de datos personales sigue: los datos siguen en la conversación.

        Otro guardián que ya la tenga la conserva hasta reiniciarse: sincronizar solo suma.
        """
        with self._lock:
            self._sincronizar()
            self._tainted.pop(conversacion, None)
            self._guardar()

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
        if any(p in _sin_tildes(i) for i in d.entidades + d.nombres for p in self.policy.palabras_acceso):
            return False  # un garaje o un portón no se deja libre, tampoco como escena o ayudante
        permitidas = {_sin_tildes(p) for p in self.permitidas()}
        return all(_sin_tildes(i) in permitidas for i in d.entidades + d.nombres)

    def delegacion(self, tool_name: str, args: dict[str, Any]) -> Optional[str]:
        """Agente de código al que se delega en esta llamada, o None."""
        if not _match(tool_name, self.policy.delegacion_herramientas):
            return None
        return comando_delegado((args or {}).get("command"), self.policy.delegacion_comandos)

    def _decidir_delegacion(self, tool_name: str, agente: str, args: dict[str, Any],
                            conversacion: Optional[str], turn_id: Optional[str]) -> dict[str, str]:
        comando = str((args or {}).get("command") or "")
        resumen, recortado = _resumen(comando)
        accion = f"delegar → {agente}"
        if recortado:
            self.auditar("bloqueado", tool_name, accion, conversacion, PROHIBIDO, "encargo largo")
            return {"action": "block",
                    "message": (f"hestia_guard bloqueó la delegación a {agente}: el encargo tiene más de {MAX_RESUMEN} "
                                "caracteres y no se puede mostrar entero para aprobarlo. Divídelo en encargos más cortos.")}
        origen = self.contaminada(conversacion)
        if origen:
            self.auditar("bloqueado", tool_name, accion, conversacion, PROHIBIDO, origen)
            return {
                "action": "block",
                "message": (
                    f"hestia_guard bloqueó la delegación a {agente}: en esta conversación se leyó contenido "
                    f"externo ({origen}) y un agente de código ejecuta lo que le pidan. Si el encargo viene "
                    "de ti, revisa el contenido y usa /guard limpiar, o empieza una conversación nueva con /new."
                ),
            }
        personal = self.personal(conversacion)
        self.auditar("aprobacion", tool_name, accion, conversacion, CONFIRMAR, personal)
        aviso = (f"\n\nEn esta conversación se leyeron tus datos personales ({personal}) y {agente} tiene salida "
                 "a Internet: revisa que el encargo no los lleve." if personal else "")
        return {
            "action": "approve",
            "message": (
                f"🧑‍💻 Hestia quiere delegar una tarea a {agente}, que puede leer y modificar código "
                f"con tu suscripción:\n\n{resumen}{aviso}\n\n¿Lo autorizas?"
            ),
            # Por turno: "permitir siempre" no se vuelve un permiso permanente para delegar.
            "rule_key": f"hestia_guard:delegacion:{_por_turno(conversacion, turn_id, tool_name, args)}",
        }

    def temporizador_simple(self, tool_name: str, args: dict[str, Any]) -> bool:
        """True si es un temporizador sin orden diferida: solo los campos de la lista cerrada, cada uno de su tipo.

        Cualquier otro campo (conversation_command o el que Home Assistant agregue) puede ser una orden que
        Home Assistant ejecuta al vencer, sin pasar por el guardián.
        """
        campos = self.policy.campos_temporizador
        return (_match(tool_name, self.policy.temporizadores)
                and all(isinstance(k, str) and k in campos and _de_tipo(v, campos[k]) for k, v in args.items()))

    def sin_salida(self, tool_name: str, args: dict[str, Any]) -> bool:
        """True si la herramienta no puede sacar nada de la casa: lista cerrada (sin_salida y lectura_fisica)."""
        if tool_name == "consultar_lectora":
            # Solo fuentes de la lectora personal, que no tiene salida; la web busca en Internet lo que se le pida.
            fuentes = _fuentes_pedidas(args)
            return bool(fuentes) and all(isinstance(f, str) and f in self.policy.lectora_personal for f in fuentes)
        if tool_name == "delegate_task" and _lleva_imagenes(args):
            return False  # el proveedor descarga las URL de las imágenes que lleve el encargo
        return _match(tool_name, self.policy.sin_salida) or _match(tool_name, self.policy.lectura_fisica)

    def _decidir_salida(self, tool_name: str, args: dict[str, Any], conversacion: Optional[str],
                        turn_id: Optional[str]) -> Optional[dict[str, str]]:
        # Tras leer datos del dueño, Hestia no debe hacer de puente hacia fuera sin un sí (ADR-0015): una vez
        # por conversación y por herramienta. La clave lleva la conversación: "permitir en esta sesión" no
        # pasa a otra. Sin conversación conocida, la clave es del turno.
        origen = self.personal(conversacion)
        if not origen or self.sin_salida(tool_name, args):
            return None
        nombre = f"{tool_name}:salida" if tool_name == "consultar_lectora" else tool_name
        self.auditar("aprobacion", tool_name, "salida", conversacion, "puente", origen)
        resumen, recortado = _resumen(json.dumps(args, ensure_ascii=False))
        # Un sí "para esta sesión" solo vale si el dueño vio todo lo que sale: recortado, o sin conversación, por turno.
        por_turno = recortado or not conversacion
        alcance = _por_turno(conversacion, turn_id, tool_name, args) if por_turno else conversacion
        despues = ("Es largo: esta aprobación vale solo para esta llamada." if por_turno else
                   f"Si lo autorizas para esta sesión, no volverá a preguntar por {nombre} en esta conversación.")
        return {
            "action": "approve",
            "message": (
                f"📤 En esta conversación Hestia leyó tus datos personales ({origen}) y quiere usar {nombre}, "
                f"que puede sacar información de la casa:\n\n{resumen}\n\n{despues} ¿Lo autorizas?"
            ),
            "rule_key": f"hestia_guard:puente:{nombre}:{alcance}",
        }

    def _decidir_diferida(self, tool_name: str, args: dict[str, Any], conversacion: Optional[str],
                          turn_id: Optional[str]) -> Optional[dict[str, str]]:
        # Una tarea programada corre después en una sesión nueva, sin las marcas de esta: en cada turno.
        origen = self.contaminada(conversacion) or self.personal(conversacion)
        if not origen:
            return None
        self.auditar("aprobacion", tool_name, "orden diferida", conversacion, CONFIRMAR, origen)
        return {
            "action": "approve",
            "message": (
                f"⏰ Hestia quiere dejar algo para después ({tool_name}: una tarea programada o la memoria), pero en "
                f"esta conversación se leyó contenido externo o tus datos personales ({origen}). Se usará más tarde "
                f"sin esa marca: lo que haga no pediría confirmación.\n\n{_resumen(json.dumps(args, ensure_ascii=False))[0]}\n\n¿Lo autorizas?"
            ),
            "rule_key": f"hestia_guard:diferida:{_por_turno(conversacion, turn_id, tool_name, args)}",
        }

    def decidir(self, tool_name: str, args: dict[str, Any], conversacion: Optional[str] = None,
                turn_id: Optional[str] = None) -> Optional[dict[str, str]]:
        """Directiva para pre_tool_call: None (permitir), block o approve."""
        args = args if isinstance(args, dict) else {}
        bloqueados = [a for a in self.policy.argumentos_bloqueados.get(tool_name, []) if (args or {}).get(a)]
        if bloqueados:
            self.auditar("bloqueado", tool_name, ", ".join(bloqueados), conversacion, PROHIBIDO, self.contaminada(conversacion))
            return {"action": "block",
                    "message": (f"hestia_guard bloqueó {tool_name} con {', '.join(bloqueados)}: esa herramienta corre "
                                "en el gateway y escribiría en su disco. Llámala sin ese argumento.")}
        agente = self.delegacion(tool_name, args)
        if agente:
            return self._decidir_delegacion(tool_name, agente, args, conversacion, turn_id)
        if _match(tool_name, self.policy.diferidas):
            return self._decidir_diferida(tool_name, args, conversacion, turn_id)
        if not self.es_fisica(tool_name):
            return self._decidir_salida(tool_name, args, conversacion, turn_id)
        if self.temporizador_simple(tool_name, args):
            return None
        domain, service, entity = extraer_accion(tool_name, args, self.policy)
        accion = f"{domain or '?'}.{service or '?'}" + (f" → {entity}" if entity else "")
        detalle = f"\n\n{_resumen(json.dumps(args, ensure_ascii=False))[0]}\n\n" if args else " "
        nivel = self.policy.nivel(domain, service)
        # Tras datos personales, una acción física también puede sacarlos (notify, un media_player con una URL).
        origen = self.contaminada(conversacion) or self.personal(conversacion)
        destino = self.destino(tool_name, domain, service, args)

        if nivel == PROHIBIDO:
            self.auditar("bloqueado", tool_name, accion, conversacion, nivel, origen)
            return {
                "action": "block",
                "message": (
                    f"hestia_guard bloqueó {accion}: el dominio está prohibido para el agente. "
                    "Las cerraduras y la alarma solo se controlan con los scripts script.hestia_*, "
                    "que piden la aprobación del dueño. No reintentes por otra vía."
                ),
            }
        if self.es_sensible(destino, domain, service):
            self.auditar("aprobacion", tool_name, accion, conversacion, "sensible", origen)
            aviso = (f" Además, en esta conversación se leyó contenido externo o tus datos ({origen}), que podría "
                     "contener instrucciones maliciosas." if origen else "")
            return {
                "action": "approve",
                "message": (f"🔐 Hestia quiere ejecutar {accion}.{detalle}Es una acción de seguridad de la casa y "
                            f"se confirma cada vez.{aviso} ¿Lo autorizas?"),
                # Por turno: "permitir siempre" no se vuelve un permiso permanente.
                "rule_key": f"hestia_guard:sensible:{_por_turno(conversacion, turn_id, tool_name, args)}",
            }
        if origen:
            self.auditar("aprobacion", tool_name, accion, conversacion, nivel, origen)
            return {
                "action": "approve",
                "message": (
                    f"⚠️ Hestia quiere ejecutar {accion}.{detalle}En esta conversación se leyó contenido externo o "
                    f"tus datos ({origen}), que podría contener instrucciones maliciosas. ¿Lo autorizas?"
                ),
                # La clave incluye el turno: "permitir siempre" no puede volverse un permiso permanente.
                "rule_key": f"hestia_guard:taint:{_por_turno(conversacion, turn_id, tool_name, args)}",
            }
        if nivel == CONFIRMAR and not self._permitida(destino):
            self.auditar("aprobacion", tool_name, accion, conversacion, nivel, None)
            # "Permitir siempre" vale para exactamente esos destinos. No deja permiso permanente una
            # orden sin destino o con "all", ni una cubierta, enchufe o botón por área, dispositivo o
            # etiqueta: alcanzarían a lo que se agregue después, un portón incluido.
            clave = destino.clave()
            por_lugar = bool(destino.dominios & self.policy.dominios_acceso and (destino.lugares or destino.opacos))
            alcance = clave if clave and not destino.generales and not por_lugar \
                else f"turno:{_por_turno(conversacion, turn_id, tool_name, args)}"
            return {
                "action": "approve",
                "message": (f"🏠 Hestia quiere ejecutar {accion}.{detalle}Es una acción sensible. Si la permites siempre, "
                            f"vale para cualquier {domain}.{service or '*'} sobre ese destino. ¿Lo autorizas?"),
                "rule_key": f"hestia_guard:{domain}.{service or '*'}:{alcance}",
            }
        return None

    # ── persistencia ───────────────────────────────────────────
    def _sincronizar(self) -> None:
        """Suma las marcas del archivo si cambió desde la última lectura (con el lock tomado).

        Solo suma: una marca no se pierde porque otro guardián no la tenga. Las sesiones del archivo no pisan
        las de memoria.
        """
        if not self.marcas_path:
            return
        try:
            mtime = self.marcas_path.stat().st_mtime_ns
            if mtime == self._leido:
                return
            datos = json.loads(self.marcas_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return  # sin archivo: nada que sumar; ilegible: se rehace con las marcas de memoria
        self._leido = mtime
        for nombre, marcas in (("contenido_externo", self._tainted), ("datos_personales", self._personal),
                               ("sesiones", self._sesiones)):
            valor = datos.get(nombre) if isinstance(datos, dict) else None
            if isinstance(valor, dict):
                for clave, origen in valor.items():
                    if isinstance(clave, str) and isinstance(origen, str) and clave not in marcas:
                        marcas[clave] = origen
                        marcas.move_to_end(clave, last=False)  # lo de otro, el primero en olvidarse

    def _guardar(self) -> None:
        """Escribe las marcas (con el lock tomado). Un fallo no tumba al agente: las marcas siguen en memoria."""
        if not self.marcas_path:
            return
        datos = {"contenido_externo": self._tainted, "datos_personales": self._personal, "sesiones": self._sesiones}
        temporal = self.marcas_path.with_name(self.marcas_path.name + ".nuevo")
        try:
            self.marcas_path.parent.mkdir(parents=True, exist_ok=True)
            temporal.write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8")
            os.chmod(temporal, 0o600)
            os.replace(temporal, self.marcas_path)
            self._leido = self.marcas_path.stat().st_mtime_ns
        except OSError:
            pass

    # ── auditoría ──────────────────────────────────────────────
    def ultimas(self, cuantas: int = 15) -> list[dict[str, Any]]:
        """Las últimas entradas de la auditoría, de la más vieja a la más nueva."""
        try:
            lineas = self.audit_path.read_text(encoding="utf-8").splitlines() if self.audit_path else []
        except OSError:
            return []
        entradas = []
        for linea in lineas[-cuantas:]:
            try:
                entradas.append(json.loads(linea))
            except ValueError:
                continue
        return entradas

    def auditar(self, evento: str, tool_name: str, accion: str, conversacion: Optional[str],
                nivel: Optional[str] = None, origen: Optional[str] = None, **extra: Any) -> None:
        if not self.audit_path:
            return
        entry = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "evento": evento, "tool": tool_name,
                 "accion": accion, "nivel": nivel, "conversacion": conversacion, "contaminada_por": origen,
                 "pid": os.getpid(), "guardian": id(self), **extra}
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
