r"""Talk to the Cozy Pictures ComfyUI on AREA51's RTX 3090 (127.0.0.1:8190 there, its own hidden instance - task CozyPictures,
D:\AI\CozyPictures\start_cozy_pictures.ps1). It listens on Area51's loopback only, so from Rowan / GOLF_SIM the engine reaches
it through an SSH tunnel over the tailnet (key login, no console window); on Area51 itself it is called directly.

The shared ComfyUI on :8188 (the 5090, Piper / Fusion / Resolve share that card) is never used by this module."""
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

SSH_HOST = os.environ.get("COZY_PICTURES_SSH", "jhos1@198.51.100.10")        # Area51 on the tailnet
REMOTE_PORT = int(os.environ.get("COZY_PICTURES_PORT", "8190"))
LOCAL_PORT = int(os.environ.get("COZY_PICTURES_LOCAL_PORT", "18190"))       # the tunnel's end on this machine
TASK = "CozyPictures"
GPU_3090 = "GPU-0de8cb52-980e-c8de-a9cc-5559ab7d1b89"
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0                    # CREATE_NO_WINDOW: never a console popup

_lock = threading.Lock()
_tunnel = None


class Unavailable(RuntimeError):
    """Area51 / its picture engine cannot be reached right now (the reason says why and what to do)."""


def on_area51():
    return socket.gethostname().lower().replace("-", "_") == "area_51"


def _ssh(cmd, timeout=40):
    """one command on Area51 (cmd.exe there); stdout text. BatchMode: a missing key fails at once instead of asking."""
    r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "LogLevel=ERROR", SSH_HOST, cmd],
                       capture_output=True, text=True, timeout=timeout, creationflags=NO_WINDOW)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def base_url():
    return f"http://127.0.0.1:{REMOTE_PORT if on_area51() else LOCAL_PORT}"


def _get(path, timeout=10):
    with urllib.request.urlopen(base_url() + path, timeout=timeout) as r:
        return r.read()


def _post(path, obj, timeout=30):
    req = urllib.request.Request(base_url() + path, data=json.dumps(obj).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        b = r.read()
    return json.loads(b) if b else {}


def _answers(timeout=3):
    try:
        return json.loads(_get("/system_stats", timeout))
    except (OSError, ValueError, urllib.error.URLError):
        return None


def _open_tunnel():
    global _tunnel
    if on_area51():
        return
    if _tunnel is not None and _tunnel.poll() is None:
        return
    _tunnel = subprocess.Popen(["ssh", "-N", "-o", "BatchMode=yes", "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=30",
                                "-o", "ConnectTimeout=10", "-o", "LogLevel=ERROR",
                                "-L", f"127.0.0.1:{LOCAL_PORT}:127.0.0.1:{REMOTE_PORT}", SSH_HOST],
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
    time.sleep(1.5)


def gpu_free_mib():
    """free memory on Area51's 3090 (None if it cannot be read)"""
    cmd = f"nvidia-smi --id={GPU_3090} --query-gpu=memory.free,memory.used,utilization.gpu --format=csv,noheader,nounits"
    if on_area51():
        try:
            out = subprocess.run(cmd.split(), capture_output=True, text=True, timeout=15, creationflags=NO_WINDOW).stdout
        except OSError:
            return None
    else:
        rc, out = _ssh(cmd, 25)
        if rc:
            return None
    try:
        free, used, util = [int(x) for x in out.strip().splitlines()[-1].split(",")]
        return dict(free_mib=free, used_mib=used, util=util)
    except (ValueError, IndexError):
        return None


def ensure(start=True, wait_s=150):
    """the picture engine answers (tunnel up, ComfyUI on the 3090 started hidden if it was not running) -> its system stats"""
    with _lock:
        _open_tunnel()
        st = _answers()
        if st:
            return st
        if not start:
            raise Unavailable("the picture engine (Area51 3090, port 8190) is not running")
        if on_area51():
            subprocess.run(["schtasks", "/run", "/tn", TASK], capture_output=True, timeout=30, creationflags=NO_WINDOW)
        else:
            try:
                rc, out = _ssh(f"schtasks /run /tn {TASK}")
            except (OSError, subprocess.TimeoutExpired) as e:
                raise Unavailable(f"Area51 does not answer over the tailnet ({e})")
            if rc:
                raise Unavailable(f"Area51 refused to start the picture engine: {out.strip()[:300]}")
        t0 = time.time()
        while time.time() - t0 < wait_s:
            time.sleep(3)
            _open_tunnel()
            st = _answers()
            if st:
                return st
        raise Unavailable(f"the picture engine did not come up in {wait_s} s (log: Area51 D:\\AI\\CozyPictures\\comfy.err.log)")


def upload(path, name=None):
    """a picture from this machine -> the engine's input folder; the name ComfyUI knows it by"""
    name = name or f"cozy_{uuid.uuid4().hex[:10]}{os.path.splitext(path)[1].lower() or '.png'}"
    bnd = uuid.uuid4().hex
    with open(path, "rb") as f:
        data = f.read()
    body = (f"--{bnd}\r\nContent-Disposition: form-data; name=\"image\"; filename=\"{name}\"\r\nContent-Type: application/octet-stream\r\n\r\n"
            ).encode() + data + f"\r\n--{bnd}\r\nContent-Disposition: form-data; name=\"overwrite\"\r\n\r\ntrue\r\n--{bnd}--\r\n".encode()
    req = urllib.request.Request(base_url() + "/upload/image", data=body, headers={"Content-Type": f"multipart/form-data; boundary={bnd}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())["name"]


def _drop(pid):
    """take our prompt off the engine: out of the queue, and stopped only if it is the one running now"""
    try:
        _post("/queue", dict(delete=[pid]))
        q = json.loads(_get("/queue", 10))
        if any(len(e) > 1 and e[1] == pid for e in q.get("queue_running", [])):
            _post("/interrupt", {})
    except (OSError, ValueError):
        pass


def run(graph, progress=None, cancelled=None, timeout_s=1200):
    """queue one graph, wait for it, return [(png bytes, filename)] of its SaveImage outputs"""
    pid = _post("/prompt", dict(prompt=graph, client_id="cozy-pictures"))["prompt_id"]
    try:
        return _wait(pid, progress, cancelled, timeout_s)
    except BaseException:                                    # cancelled, timed out, the link dropped: never leave it running
        _drop(pid)
        raise


def _wait(pid, progress, cancelled, timeout_s):
    t0 = time.time()
    while True:
        if cancelled and cancelled():
            raise RuntimeError("cancelled")
        h = json.loads(_get(f"/history/{pid}", 15) or b"{}")
        if pid in h:
            e = h[pid]
            st = e.get("status", {})
            if st.get("status_str") == "error":
                msg = next((m[1].get("exception_message") for m in st.get("messages", []) if m[0] == "execution_error"), "failed")
                raise RuntimeError(f"picture engine: {msg}")
            if st.get("completed") or e.get("outputs"):
                out = []
                for node in e.get("outputs", {}).values():
                    for im in node.get("images", []):
                        q = urllib.parse.urlencode(dict(filename=im["filename"], subfolder=im.get("subfolder", ""), type=im.get("type", "output")))
                        out.append((_get(f"/view?{q}", 60), im["filename"]))
                return out
        if time.time() - t0 > timeout_s:
            raise TimeoutError(f"no picture after {timeout_s} s")
        if progress:
            progress(time.time() - t0)
        time.sleep(1.0)


def free():
    """let go of the models (the 3090 is shared with Piper's workers)"""
    try:
        _post("/free", dict(unload_models=True, free_memory=True), 15)
    except OSError:
        pass


def status():
    """engine + GPU state without starting anything"""
    st = None
    try:
        _open_tunnel()
        st = _answers()
    except OSError:
        pass
    return dict(running=bool(st), url=base_url(), via="direct" if on_area51() else f"ssh tunnel to {SSH_HOST}",
                comfyui=(st or {}).get("system", {}).get("comfyui_version"), gpu=gpu_free_mib())
