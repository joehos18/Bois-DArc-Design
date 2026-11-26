"""Client for the local Cozy engine service (stdlib only - safe to import inside the FreeCAD GUI).
    c = Client("Joe"); c.tree(doc="Dresser Door"); c.call("set_parameter", doc=..., name=..., value=...)
Errors come back as CozyError with the engine's message (e.g. "Dresser Door is locked by GPT since 16:19")."""
import json
import os
import subprocess
import time
import urllib.error
import urllib.request

URL = f"http://127.0.0.1:{os.environ.get('COZY_PORT', '8765')}"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PYTHONW = os.environ.get("COZY_PYTHONW", r"/path/to/workspace\AppData\Local\Programs\Python\Python311\pythonw.exe")


class CozyError(Exception):
    def __init__(self, msg, kind=""):
        super().__init__(msg)
        self.kind = kind


def _get(path, timeout=5, url=None):
    with urllib.request.urlopen((url or URL) + path, timeout=timeout) as r:
        return json.loads(r.read())


def running():
    try:
        return bool(_get("/health", 10).get("ok"))
    except Exception:
        return False


def ensure_engine(wait=60):
    """start the engine service hidden (pythonw, no console) if it is not answering. An engine still running OLDER code than the
    disk (a commit or a lockstep push since it started) is restarted - but only when it has no job running."""
    try:
        h = _get("/health", 10)
    except Exception:
        h = None
    if h and h.get("ok"):
        if not h.get("stale") or h.get("jobs_running") or not h.get("pid"):
            return True
        subprocess.run(["taskkill", "/PID", str(int(h["pid"])), "/T", "/F"], capture_output=True, creationflags=0x08000000)
        t = time.time()
        while running() and time.time() - t < 15:
            time.sleep(0.3)
    subprocess.Popen([PYTHONW, "-m", "cozy.server"], cwd=ROOT, creationflags=0x08000000 | 0x00000008)   # NO_WINDOW | DETACHED
    t = time.time()
    while time.time() - t < wait:
        if running():
            return True
        time.sleep(0.5)
    raise CozyError("the Cozy engine did not start (see projects/server.log)")


class Client:
    def __init__(self, caller, timeout=600, url=None):
        self.caller, self.timeout, self.url = caller, timeout, url or URL

    def call(self, command, **args):
        body = json.dumps(dict(caller=self.caller, command=command, args=args)).encode()
        req = urllib.request.Request(self.url + "/call", data=body, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                out = json.loads(r.read())
        except urllib.error.HTTPError as e:          # the engine still answers in JSON
            out = json.loads(e.read() or b"{}")
        if not out.get("ok"):
            raise CozyError(out.get("error", "?"), out.get("type", ""))
        return out["result"]

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return lambda **kw: self.call(name, **kw)

    def api(self):
        return _get("/api", url=self.url)

    def health(self):
        return _get("/health", 30, url=self.url)
