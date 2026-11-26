"""Plugins like Fusion add-ins and VCarve gadgets (plan 3f).

A plugin is ONE folder:  plugins/<name>/manifest.json + Python that uses only the public API (cozy.public).
manifest.json:
  {"name": "relief_nc", "version": "1.0", "author": "Rowan", "api": "1", "adds": ["cam_strategy"],
   "menu": "CAM", "label": "Relief CAM", "entry": "plugin:run", "permissions": ["read_model", "write_files"], "time_limit_s": 3600}
One menu entry per plugin - set by its manifest, never by how many files it has (the VCarve gadget trap).

Every run is a JOB in its own WORKER PROCESS (python -m cozy.plugins.worker): a crash or a hang cannot freeze the engine or the model;
cancel kills the process tree; the time limit is enforced. Permissions are explicit and enforced inside the worker by an audit hook
(writes only into the job folder, no network without "internet", no programs). NO plugin can ever reach the Masso or the REMOVABLE_USB_DRIVE."""
import json
import os
import subprocess
import sys
import time

from ..core import api as core_api

PLUGIN_DIRS = [os.environ.get("COZY_PLUGINS", os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "plugins"))]
ALLOWED = {"read_model", "write_model", "write_files", "internet", "run_programs"}
FORBIDDEN_WORDS = ("masso", "REMOVABLE_USB_DRIVE", "machine_control", "serial", "spindle", "start_machine", "send_to_machine")
ADDS = {"command", "part_type", "cam_strategy", "check", "importer", "exporter", "post", "library_pack"}
STATE = os.path.join(PLUGIN_DIRS[0], "_state.json")       # enabled / disabled


class PluginError(Exception):
    pass


def validate(man, folder):
    errs, warns = [], []
    for k in ("name", "version", "author", "api", "adds", "entry", "permissions"):
        if k not in man:
            errs.append(f"manifest has no '{k}'")
    if errs:
        return errs, warns
    if man["name"] != os.path.basename(folder):
        errs.append(f"manifest name {man['name']!r} != folder {os.path.basename(folder)!r}")
    bad = [p for p in man["permissions"] if p not in ALLOWED]
    if bad:
        errs.append(f"unknown permissions {bad} (allowed: {sorted(ALLOWED)})")
    asks = json.dumps([man["permissions"], man["adds"], man["entry"], man.get("commands", [])]).lower()   # what it ASKS for, not its prose
    hit = [w for w in FORBIDDEN_WORDS if w in asks]
    if hit:
        errs.append(f"asks for the machine ({hit}) - no plugin can ever talk to the Masso")
    if not set(man["adds"]) <= ADDS:
        errs.append(f"adds {sorted(set(man['adds']) - ADDS)} - not a plugin kind")
    mod, _, fn = man["entry"].partition(":")
    if not os.path.exists(os.path.join(folder, mod + ".py")) or not fn:
        errs.append(f"entry {man['entry']!r}: no {mod}.py or no function")
    major = str(man["api"]).split(".")[0]
    if major != core_api.API_VERSION.split(".")[0]:
        warns.append(f"built for API {man['api']}, engine is {core_api.API_VERSION} - check it before use")
    return errs, warns


def _state():
    try:
        with open(STATE) as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def set_enabled(name, enabled):
    from .. import safefile as SF
    with SF.held(STATE):                                              # T3d: the plugins' on / off, read - change - write alone
        s = _state()
        s[name] = dict(enabled=bool(enabled), when=time.time())
        SF.save_json(STATE, s)


def discover():
    out = {}
    st = _state()
    for root in PLUGIN_DIRS:
        if not os.path.isdir(root):
            continue
        for name in sorted(os.listdir(root)):
            folder = os.path.join(root, name)
            mp = os.path.join(folder, "manifest.json")
            if not os.path.isfile(mp):
                continue
            try:
                with open(mp, encoding="utf-8") as f:
                    man = json.load(f)
            except Exception as e:
                out[name] = dict(folder=folder, ok=False, errors=[f"manifest unreadable: {e}"], warnings=[], enabled=False)
                continue
            errs, warns = validate(man, folder)
            out[name] = dict(folder=folder, manifest=man, ok=not errs, errors=errs, warnings=warns,
                             enabled=(not errs) and st.get(name, {}).get("enabled", True), menu=man.get("menu"), label=man.get("label", name))
    return out


def install(source):
    """Install from a folder or a .zip: unpack to a temp folder, VALIDATE the manifest (a broken plugin or one asking for the
    machine is refused), then copy into the plugins folder. An existing plugin of the same name is kept as _replaced/<name>-<time>."""
    import shutil
    import tempfile
    import zipfile
    tmp = tempfile.mkdtemp(prefix="cozy_install_")
    if os.path.isdir(source):
        src = source
    elif source.lower().endswith(".zip"):
        with zipfile.ZipFile(source) as z:
            for n in z.namelist():                                  # no absolute paths, no ".." (zip slip)
                if n.startswith(("/", "\\")) or ".." in n.replace("\\", "/").split("/"):
                    raise PluginError(f"unsafe path in the zip: {n}")
            z.extractall(tmp)
        tops = [d for d in os.listdir(tmp) if os.path.isdir(os.path.join(tmp, d))]
        src = os.path.join(tmp, tops[0]) if len(tops) == 1 and not os.path.exists(os.path.join(tmp, "manifest.json")) else tmp
    else:
        raise PluginError("install from a plugin folder or a .zip (Git: clone it first, then install the folder)")
    with open(os.path.join(src, "manifest.json"), encoding="utf-8") as f:
        man = json.load(f)
    name = man.get("name", "")
    if not name or "/" in name or "\\" in name or name.startswith((".", "_")):
        raise PluginError(f"bad plugin name {name!r}")
    stage = os.path.join(tmp, "_stage", name)
    shutil.copytree(src, stage, ignore=shutil.ignore_patterns("__pycache__"))
    errs, warns = validate(man, stage)
    if errs:
        raise PluginError(f"refused: {errs}")
    dst = os.path.join(PLUGIN_DIRS[0], name)
    if os.path.exists(dst):
        keep = os.path.join(PLUGIN_DIRS[0], "_replaced", f"{name}-{time.strftime('%Y%m%d-%H%M%S')}")
        os.makedirs(os.path.dirname(keep), exist_ok=True)
        shutil.move(dst, keep)
    shutil.copytree(stage, dst)
    shutil.rmtree(tmp, ignore_errors=True)
    return dict(name=name, folder=dst, warnings=warns)


def run(cozy, name, inputs, out_dir=None, time_limit=None):
    """Start plugin `name` as a job for this caller. inputs = JSON-able dict. Returns the job id."""
    reg = discover()
    if name not in reg:
        raise PluginError(f"no plugin {name!r}")
    p = reg[name]
    if not p["ok"]:
        raise PluginError(f"plugin {name} is broken: {p['errors']}")
    if not p["enabled"]:
        raise PluginError(f"plugin {name} is disabled")
    man = p["manifest"]
    if "write_model" in man["permissions"]:
        raise PluginError("write_model plugins return changes that the engine applies under the caller's lock - not in M0")
    out_dir = out_dir or os.path.join(cozy.store.root, ".runs", f"{name}-{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}")
    os.makedirs(out_dir, exist_ok=True)
    tl = float(time_limit or man.get("time_limit_s", 1800))

    def work(ctx):
        inp = os.path.join(out_dir, "_input.json")
        with open(inp, "w", encoding="utf-8") as f:
            json.dump(dict(inputs=inputs, caller=cozy.caller, plugin=name), f, indent=1, default=str)
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        cmd = [sys.executable, "-m", "cozy.plugins.worker", p["folder"], man["entry"], inp, out_dir, ",".join(man["permissions"])]
        proc = subprocess.Popen(cmd, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                creationflags=0x08000000, env={**os.environ, "PYTHONIOENCODING": "utf-8"})   # CREATE_NO_WINDOW: no popup console
        ctx.attach(proc)
        result = None
        for line in proc.stdout:
            line = line.strip()
            if not line.startswith("@cozy "):
                ctx.log(line)
                continue
            msg = json.loads(line[6:])
            if "progress" in msg:
                ctx.progress(msg["progress"], msg.get("step"))
            if "log" in msg:
                ctx.log(msg["log"])
            if "result" in msg:
                result = msg["result"]
        err = proc.stderr.read()
        rc = proc.wait()
        ctx.check()
        if rc != 0:
            raise PluginError(f"plugin {name} failed (exit {rc}): {err.strip()[-1500:]}")
        if err.strip():
            ctx.log("stderr: " + err.strip()[-1500:])
        return dict(plugin=name, out_dir=out_dir, result=result)

    return cozy.submit(work, kind=f"plugin:{name}", time_limit=tl)
