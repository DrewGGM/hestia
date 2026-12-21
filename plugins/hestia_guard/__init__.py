"""hestia_guard: plugin de seguridad de Hestia para Hermes Agent.

Hooks:
  pre_tool_call   → bloquea o pide aprobación para acciones físicas y para delegar
                    en agentes de código (Claude Code, Codex...), según policy.yaml
  post_tool_call  → marca la conversación si una herramienta trajo contenido externo (también la
                    terminal y los archivos) o si un agente de código devolvió su resultado, y aparte
                    si trajo datos personales; audita las acciones físicas y las delegaciones ejecutadas
Las marcas van por conversación (ADR-0015): duran toda la conversación, también tras comprimir el
contexto, y las comparten los subagentes. /new empieza otra.
Comando:
  /guard [estado|limpiar] → muestra las marcas de la conversación actual o quita la de contenido externo
"""
from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any, Optional

from .guard import MAX_CONVERSACIONES, Guard, Policy, extraer_accion, hermes_home

log = logging.getLogger("hestia_guard")
_guard: Optional[Guard] = None
_conversaciones: dict[str, str] = {}  # session_id → conversación, para /guard
_lock = threading.Lock()


def _lista_del_dueno(variable: str) -> Optional[set[str]]:
    """entity_id o nombres separados por comas, del .env del perfil. None si no se puede leer."""
    try:
        from agent.secret_scope import get_secret

        valor = get_secret(variable) or ""
    except Exception:
        return None
    return {e.strip() for e in valor.split(",") if e.strip()}


def _permitidas() -> set[str]:
    return _lista_del_dueno("HESTIA_GUARD_PERMITIDAS") or set()


def _sensibles_del_dueno() -> Optional[set[str]]:
    return _lista_del_dueno("HESTIA_GUARD_SENSIBLES")


def _conversacion(conversation_id: Optional[str], session_id: Optional[str]) -> Optional[str]:
    # conversation_id sobrevive a la compresión y lo comparten los subagentes; session_id no.
    conversacion = conversation_id or session_id
    if session_id and conversacion:
        with _lock:
            _conversaciones.pop(session_id, None)  # al final: la más reciente
            _conversaciones[session_id] = conversacion
            while len(_conversaciones) > MAX_CONVERSACIONES:
                _conversaciones.pop(next(iter(_conversaciones)))
    return conversacion


def _argumentos(tool_name: str, args: Any) -> dict[str, Any]:
    """Los argumentos como los recibirá la herramienta: Hermes convierte después "[\"web\"]" en ["web"]."""
    if not isinstance(args, dict):
        return {}
    try:
        from tools.arg_coercion import coerce_tool_args

        return coerce_tool_args(tool_name, dict(args))
    except Exception as exc:
        log.warning("hestia_guard: no pude convertir los argumentos de %s (%s); decido con los originales.",
                    tool_name, exc)
        return args


def _on_pre_tool_call(tool_name: str = "", args: Any = None, session_id: Optional[str] = None,
                      turn_id: Optional[str] = None, conversation_id: Optional[str] = None,
                      **_: Any) -> Optional[dict[str, str]]:
    if _guard is None:
        return None
    conversacion = _conversacion(conversation_id, session_id)
    args = _argumentos(tool_name, args)
    _guard.tocar(conversacion)
    directiva = _guard.decidir(tool_name, args, conversacion, turn_id)
    # También aquí, y no solo después: Hermes puede saltarse post_tool_call si un hook tarda. Marcar una
    # llamada que al final no corre solo cuesta una confirmación de más.
    _guard.marcar(tool_name, args, conversacion)
    return directiva


def _on_post_tool_call(tool_name: str = "", args: Any = None, session_id: Optional[str] = None,
                       status: Optional[str] = None, conversation_id: Optional[str] = None, **_: Any) -> None:
    if _guard is None:
        return
    conversacion = _conversacion(conversation_id, session_id)
    args = _argumentos(tool_name, args)
    _guard.marcar(tool_name, args, conversacion)
    agente = _guard.delegacion(tool_name, args)
    if agente:
        _guard.auditar("ejecutado", tool_name, f"delegar → {agente}", conversacion, status=status)
        # Lo que devuelve un agente de código pudo salir de cualquier archivo o página que leyó.
        _guard.contaminar(conversacion, f"delegar → {agente}")
    elif _guard.es_fisica(tool_name):
        domain, service, entity = extraer_accion(tool_name, args, _guard.policy)
        _guard.auditar("ejecutado", tool_name, f"{domain}.{service}" + (f" → {entity}" if entity else ""),
                       conversacion, status=status)


def _cmd_guard(raw_args: str = "", session_id: Optional[str] = None, **_: Any) -> str:
    if _guard is None:
        return "hestia_guard no está inicializado."
    if not session_id:
        return "🛡️ No sé de qué conversación es este comando."
    with _lock:
        conversacion = _conversaciones.get(session_id)
    if conversacion is None:
        return ("🛡️ Todavía no conozco esta conversación (aún no usó ninguna herramienta, o se comprimió hace "
                "poco). Las marcas que tenga siguen; vuelve a probar después de su próxima acción.")
    arg = (raw_args or "").strip().lower()
    personal = _guard.personal(conversacion)
    aviso = (f" Siguen en la conversación tus datos personales (`{personal}`): toda acción física pide confirmación, y "
             "la terminal, la web y lo que pueda sacarlos, aprobación una vez. `/new` empieza limpio." if personal else "")
    if arg in {"limpiar", "clear", "reset"}:
        _guard.limpiar(conversacion)
        return "🛡️ Marca de contenido externo eliminada para esta conversación." + aviso
    origen = _guard.contaminada(conversacion)
    if origen:
        return (f"🛡️ Conversación contaminada por `{origen}`: toda acción física pedirá confirmación. "
                "Usa `/guard limpiar` si ya revisaste el contenido, o `/new` para empezar limpio." + aviso)
    if personal:
        return "🛡️ Sin contenido externo." + aviso
    return "🛡️ Conversación limpia. Las acciones físicas siguen la política de policy.yaml."

def register(ctx) -> None:
    global _guard
    policy_path = Path(__file__).with_name("policy.yaml")
    try:
        policy = Policy.load(policy_path)
    except Exception as exc:  # política ilegible: modo más estricto
        log.error("hestia_guard: no pude leer %s (%s). Todo lo físico pedirá confirmación.", policy_path, exc)
        policy = Policy(herramientas_fisicas=["ha_call_service", "mcp__*"], sensibles=["*"])
    _guard = Guard(policy, audit_path=hermes_home() / "logs" / "hestia_audit.jsonl", permitidas=_permitidas,
                   sensibles_del_dueno=_sensibles_del_dueno)

    ctx.register_hook("pre_tool_call", _on_pre_tool_call)
    ctx.register_hook("post_tool_call", _on_post_tool_call)
    ctx.register_command("guard", _cmd_guard, description="Estado del guardián de Hestia", args_hint="[estado|limpiar]")
