"""Pont local entre l'application ouverte et le serveur MCP.

L'application démarre un petit serveur HTTP sur 127.0.0.1 (port aléatoire) protégé
par un jeton, et écrit {port, token, pid} dans %APPDATA%\\PDUtil\\bridge.json.
Le serveur MCP (ou une 2e instance de l'appli) lit ce fichier pour piloter l'appli.
"""
from __future__ import annotations

import json
import os
import secrets
import threading
from typing import Any, Callable

from .paths import bridge_file


class BridgeError(Exception):
    pass


# --------------------------------------------------------------------------- serveur (dans l'appli)
class BridgeServer:
    def __init__(self, dispatcher: Callable[[str, dict], Any]):
        self.dispatcher = dispatcher
        self.token = secrets.token_urlsafe(24)
        self.httpd = None

    def start(self) -> int:
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer  # côté appli seulement
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):  # silence
                pass

            def do_POST(self):  # noqa: N802
                if self.path != "/rpc" or self.headers.get("Authorization") != f"Bearer {outer.token}":
                    self._send(403, {"error": "forbidden"})
                    return
                try:
                    n = int(self.headers.get("Content-Length", "0"))
                    req = json.loads(self.rfile.read(n) or b"{}")
                    result = outer.dispatcher(req.get("method", ""), req.get("params") or {})
                    self._send(200, {"result": result})
                except Exception as e:  # noqa: BLE001
                    self._send(200, {"error": str(e)})

            def _send(self, code, obj):
                body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        bridge_file().write_text(json.dumps({"port": port, "token": self.token, "pid": os.getpid()}),
                                 encoding="utf-8")
        return port

    def stop(self):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd = None
        try:
            data = json.loads(bridge_file().read_text(encoding="utf-8"))
            if data.get("pid") == os.getpid():
                bridge_file().unlink()
        except Exception:  # noqa: BLE001
            pass


# --------------------------------------------------------------------------- client (MCP)
def _conn_info() -> dict | None:
    try:
        return json.loads(bridge_file().read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def call(method: str, params: dict | None = None, timeout: float = 120) -> Any:
    info = _conn_info()
    if not info:
        raise BridgeError("L'application PDUtil n'est pas ouverte.")
    import http.client  # léger : PDUtil.exe le charge avant Qt pour confier un fichier à l'appli déjà ouverte
    body = json.dumps({"method": method, "params": params or {}}).encode("utf-8")
    try:
        conn = http.client.HTTPConnection("127.0.0.1", int(info["port"]), timeout=timeout)
        try:
            conn.request("POST", "/rpc", body, {"Content-Type": "application/json",
                                                "Authorization": f"Bearer {info['token']}"})
            r = conn.getresponse()
            resp = json.loads(r.read().decode("utf-8"))
        finally:
            conn.close()
    except (OSError, http.client.HTTPException, ValueError) as e:
        raise BridgeError(f"L'application PDUtil ne répond pas ({e}).") from e
    if "error" in resp:
        raise BridgeError(resp["error"])
    return resp.get("result")


def is_running() -> bool:
    try:
        call("ping", timeout=3)
        return True
    except Exception:  # noqa: BLE001
        return False
