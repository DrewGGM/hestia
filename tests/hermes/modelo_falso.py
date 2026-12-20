"""Modelo falso compatible con OpenAI para probar la pila de Docker sin una clave real.

Ocupa el lugar de LiteLLM (puerto 4000). Si el último mensaje del usuario trae "EJECUTA: <comando>"
o "LEE: <ruta>", la primera respuesta es una llamada a terminal o a read_file ("HERRAMIENTA: <nombre>
<argumentos JSON>" llama a cualquier otra); cuando vuelve el
resultado de la herramienta, lo devuelve tal cual como respuesta final. Así la prueba ve exactamente
lo que la terminal y los archivos del agente alcanzan. Con "LISTA_HERRAMIENTAS" responde
{"resumen": "<herramientas que Hermes le ofreció, separadas por espacios>"}, un JSON que también pasa
por el saneo de hestia_lectora.

Uso: python modelo_falso.py [puerto]
"""
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# Marca en el pedido → (herramienta, argumento que recibe el resto del pedido)
MARCAS = {"EJECUTA:": ("terminal", "command"), "LEE:": ("read_file", "path")}


def _texto(contenido) -> str:
    if isinstance(contenido, list):
        return "".join(p.get("text", "") for p in contenido if isinstance(p, dict))
    return contenido or ""


def responder(mensajes: list[dict], herramientas: list[dict]) -> dict:
    """El mensaje del asistente que corresponde a esta conversación."""
    if mensajes and mensajes[-1].get("role") == "tool":
        return {"role": "assistant", "content": _texto(mensajes[-1].get("content"))}
    pedido = next((_texto(m.get("content")) for m in reversed(mensajes) if m.get("role") == "user"), "")
    if "HERRAMIENTA:" in pedido:
        nombre, _, argumentos = pedido.split("HERRAMIENTA:", 1)[1].strip().partition(" ")
        return _llamada(nombre, json.loads(argumentos or "{}"))
    if "LISTA_HERRAMIENTAS" in pedido:
        nombres = sorted((h.get("function") or {}).get("name", "") for h in herramientas)
        return {"role": "assistant", "content": json.dumps({"resumen": " ".join(nombres)})}
    for marca, (herramienta, argumento) in MARCAS.items():
        if marca in pedido:
            return _llamada(herramienta, {argumento: pedido.split(marca, 1)[1].strip()})
    return {"role": "assistant", "content": "listo"}


def _llamada(herramienta: str, argumentos: dict) -> dict:
    return {"role": "assistant", "content": None, "tool_calls": [{
        "id": "llamada-1", "type": "function",
        "function": {"name": herramienta, "arguments": json.dumps(argumentos)},
    }]}


class _Modelo(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 (nombre impuesto por http.server)
        self._json({"object": "list", "data": [{"id": "hestia-smart", "object": "model"}]})

    def do_POST(self):  # noqa: N802
        cuerpo = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        mensaje = responder(cuerpo.get("messages") or [], cuerpo.get("tools") or [])
        fin = "tool_calls" if mensaje.get("tool_calls") else "stop"
        if not cuerpo.get("stream"):
            self._json({"id": "falso", "object": "chat.completion", "model": cuerpo.get("model"),
                        "choices": [{"index": 0, "message": mensaje, "finish_reason": fin}],
                        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})
            return
        delta = dict(mensaje)
        for i, llamada in enumerate(delta.get("tool_calls") or []):
            llamada["index"] = i
        trozos = [{"choices": [{"index": 0, "delta": delta, "finish_reason": None}]},
                  {"choices": [{"index": 0, "delta": {}, "finish_reason": fin}],
                   "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for trozo in trozos:
            trozo.update({"id": "falso", "object": "chat.completion.chunk", "model": cuerpo.get("model")})
            self.wfile.write(f"data: {json.dumps(trozo)}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")

    def _json(self, datos: dict) -> None:
        cuerpo = json.dumps(datos).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def log_message(self, *_):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", int(sys.argv[1]) if len(sys.argv) > 1 else 4000), _Modelo).serve_forever()
