"""Reticulum + LXMF inside the PocketAP app (process :mesh, see service/MeshService.kt).

Same node as the Linux edition (pocketap_mesh = linux/pocketapd/mesh.py). The app talks to it over a
small JSON API on 127.0.0.1 with a random token (same paths as the Linux web API under /api/mesh).
"""
import json
import secrets
import signal
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pocketap_mesh

LOG = []
_mesh = None
_token = ""


def log(msg):
    LOG.append({"time": time.time(), "msg": str(msg)})
    del LOG[:-200]


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _do(self, method):
        if self.headers.get("X-Token") != _token:
            return self._send(403, {"error": "token"})
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        body = {}
        n = int(self.headers.get("Content-Length") or 0)
        if n:
            body = json.loads(self.rfile.read(n) or b"{}")
        try:
            self._send(200, handle(method, u.path, q, body))
        except (ValueError, LookupError) as e:
            self._send(400, {"error": str(e)})
        except Exception as e:
            log(f"Reticulum: {type(e).__name__}: {e}")
            self._send(500, {"error": str(e)})

    def do_GET(self):
        self._do("GET")

    def do_POST(self):
        self._do("POST")


def handle(method, path, q, body):
    """Same paths as /api/mesh/* of the Linux web API; account = user name ("" = the node itself)."""
    m = _mesh
    acc = q.get("account", "")
    if path == "/logs":
        since = float(q.get("since", 0))
        return {"logs": [l for l in LOG if l["time"] > since]}
    if path == "/accounts" and method == "POST":  # web GUI users: {"accounts": {name: display name}}
        if m:
            m.set_accounts(dict(body.get("accounts") or {}))
        return {"ok": True}
    if path == "/accounts":
        return {"accounts": {n: a.address for n, a in (m.accounts.items() if m else []) if n}}
    if path == "/status":
        return m.status(acc) if m else {"running": False, "error": "startet …"}
    if not m or not m.running:
        raise LookupError((m and m.error) or "Reticulum läuft nicht")
    if acc not in m.accounts:
        raise LookupError("LXMF-Konto wird noch erstellt")
    if path == "/conversations":
        return {"conversations": m.conversations(acc), "address": m.account(acc).address}
    if path == "/messages":
        peer = q.get("peer", "")
        return {"messages": m.messages(peer, acc), "name": m.names.get(peer, "")}
    if path == "/peers":
        return {"peers": m.peers()}
    if path == "/send" and method == "POST":
        content = str(body.get("content", "")).strip()
        if not content:
            raise ValueError("Nachricht ist leer")
        return m.send(str(body.get("to", "")), content, str(body.get("title", "")), acc)
    if path == "/announce" and method == "POST":
        m.announce(acc)
        return {"ok": True}
    raise LookupError("unbekannt")


def start(statedir, settings_json, ifaces_json, port=0, token=""):
    """Starts the HTTP bridge at once and Reticulum in the background. Returns {"port", "token"} as JSON."""
    global _token
    _token = token or secrets.token_hex(16)
    srv = ThreadingHTTPServer(("127.0.0.1", int(port)), _Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    s = json.loads(settings_json)
    ifaces = json.loads(ifaces_json)

    def run():
        global _mesh
        # Reticulum installs SIGINT/SIGTERM handlers, which Python only allows in its main thread.
        # The app ends this process itself, so the handlers are not needed.
        orig = signal.signal
        signal.signal = lambda *a, **k: None
        try:
            m = pocketap_mesh.Mesh(statedir, log)
            m.wanted = dict(s.get("accounts") or {})
            _mesh = m
            m.start(s, ifaces)
        finally:
            signal.signal = orig
    threading.Thread(target=run, daemon=True).start()
    return json.dumps({"port": srv.server_address[1], "token": _token})
