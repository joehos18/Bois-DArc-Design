r"""Talk to Piper Studio on Area51 (D:\AI\PiperStudio, 127.0.0.1:80 there) through its Bois D'Arc Design door (engine\cozy_api.py):
Picture -> 3D (TRELLIS.2), Upscale (SeedVR2) and Piper's gallery. Piper binds Area51's loopback only, so from Rowan / GOLF_SIM
the engine opens an SSH tunnel (local 18080, no console window), exactly like the picture engine's. The key Piper made for
Bois D'Arc Design (runtime\cozy-api.key) is read over SSH when first needed and kept in memory only."""
import json
import os
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from . import comfy

REMOTE_PORT = 80
LOCAL_PORT = int(os.environ.get("COZY_PIPER_LOCAL_PORT", "18080"))
KEY_FILE = r"D:\AI\PiperStudio\runtime\cozy-api.key"
_lock = threading.Lock()
_tunnel = None
_key = None


class Unavailable(RuntimeError):
    """Piper cannot be reached or refused (the reason says why)."""


def base_url():
    return f"http://127.0.0.1:{REMOTE_PORT if comfy.on_area51() else LOCAL_PORT}"


def _open_tunnel():
    global _tunnel
    if comfy.on_area51() or (_tunnel is not None and _tunnel.poll() is None):
        return
    _tunnel = subprocess.Popen(["ssh", "-N", "-o", "BatchMode=yes", "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=30",
                                "-o", "ConnectTimeout=10", "-o", "LogLevel=ERROR",
                                "-L", f"127.0.0.1:{LOCAL_PORT}:127.0.0.1:{REMOTE_PORT}", comfy.SSH_HOST],
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               creationflags=comfy.NO_WINDOW)
    time.sleep(1.5)


def key():
    global _key
    if _key:
        return _key
    if comfy.on_area51():
        with open(KEY_FILE, encoding="ascii") as f:
            _key = f.read().strip()
    else:
        rc, out = comfy._ssh(f'type "{KEY_FILE}"', 25)
        k = out.strip().splitlines()[-1].strip() if out.strip() else ""
        if rc or len(k) != 64:
            raise Unavailable("Piper's Bois D'Arc Design door is not installed yet (no runtime\\cozy-api.key on Area51)")
        _key = k
    return _key


def _req(method, path, body=None, data=None, headers=None, timeout=30):
    with _lock:
        _open_tunnel()
    h = {"X-Cozy-Key": key(), **(headers or {})}
    if body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(base_url() + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read(), r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get("detail")
        except (ValueError, AttributeError):
            msg = e.reason
        raise Unavailable(f"Piper: {msg}") from None
    except (urllib.error.URLError, OSError) as e:
        raise Unavailable(f"Piper does not answer on Area51 ({e}) - is Piper Studio running?") from None


def get(path, timeout=30):
    b, _ = _req("GET", path, timeout=timeout)
    return json.loads(b)


def post(path, body):
    b, _ = _req("POST", path, body=body)
    return json.loads(b)


def download(path, dest, timeout=300):
    b, _ = _req("GET", path, timeout=timeout)
    from .. import safefile as SF
    SF.save_bytes(dest, b)                                  # (T3d: the one safe save)
    return dest


def upload(local_path):
    bnd = uuid.uuid4().hex
    with open(local_path, "rb") as f:
        payload = f.read()
    name = os.path.basename(local_path)
    data = (f"--{bnd}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{name}\"\r\n"
            f"Content-Type: application/octet-stream\r\n\r\n").encode() + payload + f"\r\n--{bnd}--\r\n".encode()
    b, _ = _req("POST", "/api/cozy/upload", data=data, headers={"Content-Type": f"multipart/form-data; boundary={bnd}"}, timeout=120)
    return json.loads(b)["name"]


def status():
    try:
        s = get("/api/cozy/status", 15)
        s["running"] = True
        return s
    except Unavailable as e:
        return dict(running=False, why=str(e))


def run_job(kind, local_picture, progress=None, cancelled=None, timeout_s=2400, **extra):
    """upload -> queue -> follow; the finished record (Piper keeps the job if we stop following)"""
    name = upload(local_picture)
    r = post("/api/cozy/jobs", dict(kind=kind, input=name, **extra))
    t0 = time.time()
    while r.get("status") in ("waiting", "running"):
        if cancelled and cancelled():
            raise RuntimeError("stopped following (Piper finishes the job; it is in Piper's gallery)")
        if time.time() - t0 > timeout_s:
            raise TimeoutError(f"Piper job {r['id']} still {r['status']} after {timeout_s} s")
        if progress:
            ahead = r.get("ahead")
            progress(time.time() - t0, r.get("note", "") + (f" ({ahead} ahead)" if ahead else ""))
        time.sleep(2)
        r = get(f"/api/cozy/jobs/{r['id']}")
    if r.get("status") != "completed":
        raise RuntimeError(f"Piper {kind}: {r.get('status')} - {r.get('error', '')}")
    return r
