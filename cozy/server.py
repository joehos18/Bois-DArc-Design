"""The local HTTP door to the Cozy engine (plan 3d-1). One engine process, headless FreeCAD inside, separate from any screen:
the FreeCAD workbench, scripts, Claude and GPT all call it the same way. Bound to 127.0.0.1 only.

  GET  /health                         -> engine health (it COMPUTES, not just answers)
  GET  /api                            -> every command, read/write, arguments, help (a new caller learns it on connect)
  POST /call  {"caller": "Joe", "command": "tree", "args": {"doc": "Dresser Door"}}  -> {"ok": true, "result": ...}
                                          or {"ok": false, "error": "...", "type": "Locked"}
There is no route to the Masso or the REMOVABLE_USB_DRIVE.   Run: pythonw -m cozy.server   (no console window)"""
import json
import os
import sys
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST, PORT = "127.0.0.1", int(os.environ.get("COZY_PORT", "8765"))


def handler_for(engine):
    from .core.api import COMMANDS, Cozy

    class H(BaseHTTPRequestHandler):
        def _send(self, code, obj):
            try:
                b = json.dumps(obj, default=str).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                return

        def log_message(self, *a):
            pass

        def _foreign(self):
            """a browser page from another site (CSRF) or a DNS-rebinding name: refused. Our own clients (urllib, the window, the
            workbench, MCP) send no Origin and a 127.0.0.1 / localhost Host (10-19 security review)"""
            host = (self.headers.get("Host") or "127.0.0.1").rsplit(":", 1)[0].strip("[]").lower()
            if host not in ("127.0.0.1", "localhost", "::1"):
                return f"Host {host!r} is not this machine"
            origin = self.headers.get("Origin")
            if origin is not None:                            # a browser sent it: only a page served from this machine may call
                from urllib.parse import urlsplit
                try:
                    u = urlsplit(origin.strip())
                    ok = u.scheme in ("http", "https") and (u.hostname or "") in ("127.0.0.1", "localhost", "::1") and not u.path.strip("/")
                except ValueError:
                    ok = False
                if not ok:                                    # includes "null" (sandboxed frames, file pages)
                    return f"a web page from {origin!r} may not call the engine"
            return None

        def do_GET(self):
            bad = self._foreign()
            if bad:
                return self._send(403, dict(ok=False, error=bad, type="PermissionError"))
            try:
                c = Cozy("http", engine)
                if self.path == "/health":
                    return self._send(200, c.health())
                if self.path == "/api":
                    return self._send(200, c.api())
                self._send(404, dict(ok=False, error="unknown path"))
            except Exception as e:
                self._send(500, dict(ok=False, error=str(e), type=type(e).__name__))

        def do_POST(self):
            bad = self._foreign()
            if bad:
                return self._send(403, dict(ok=False, error=bad, type="PermissionError"))
            try:
                n = int(self.headers.get("Content-Length", "0"))
                req = json.loads(self.rfile.read(n) or b"{}")
                caller, cmd, args = req.get("caller"), req.get("command"), req.get("args", {})
                if self.path != "/call" or cmd not in COMMANDS:
                    return self._send(404, dict(ok=False, error=f"unknown command {cmd!r}", type="KeyError"))
                c = Cozy(caller, engine)
                res = getattr(c, cmd)(**args)
                self._send(200, dict(ok=True, result=res))
            except Exception as e:
                self._send(200, dict(ok=False, error=str(e), type=type(e).__name__, trace=traceback.format_exc()[-1500:]))
    return H


class _OnePerPort(ThreadingHTTPServer):
    """ONE engine per port. Python's HTTPServer asks for SO_REUSEADDR, and on Windows that lets a second process bind a port that is
    already listening - every "the engine is stale, start a fresh one" then ADDED an engine (10-19: 402 engines, 12 on 8765 at once,
    ~200 GB). Here the port is taken exclusively; a second engine fails to bind and exits."""
    allow_reuse_address = False

    def server_bind(self):
        import socket
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def serve(port=PORT, engine=None):
    from .core.api import Engine
    eng = engine or Engine.get()
    srv = _OnePerPort((HOST, port), handler_for(eng))
    return srv


if __name__ == "__main__":
    if sys.executable.lower().endswith("pythonw.exe"):
        # an engine with its own projects folder (a test's, a proof's: COZY_PROJECTS) logs THERE - never into the code tree's
        # projects\server.log, which lockstep must be able to replace (10-20: a walk engine on Area51 held it open)
        log = os.path.join(os.environ.get("COZY_PROJECTS") or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                                                            "projects"), "server.log")
        os.makedirs(os.path.dirname(log), exist_ok=True)   # 10-23: a new lesson's projects folder is not made yet - the engine died
        sys.stdout = sys.stderr = open(log, "a", buffering=1)
    try:
        s = serve()
    except OSError as e:                                       # another engine already has the port: it serves, this one leaves
        print(f"Cozy engine: port {PORT} is taken ({e}) - another engine is already running; exiting", flush=True)
        sys.exit(0)
    print(f"Cozy engine on http://{HOST}:{s.server_port}", flush=True)
    s.serve_forever()
