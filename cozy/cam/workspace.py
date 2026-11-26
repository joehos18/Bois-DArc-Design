"""The hybrid CAM workspace (plan 3j) - the engine side of the CAM tab.

  SETUPS   one choice of setup type: leaf | flat | carving | rotary, with the fixture placed (fences, the 2x3x4 block, chuck LEFT)
  OPS      an operation tree under each setup; every op carries its bit, feeds, the plugin spec and a WHY line per choice
  HELPER   the decision helper builds the setups/ops from the MODEL (per part type; the frame-and-panel door is the proven one)
  JOE      cam_set() changes a bit / feed / plunge / depth: it is stored in the design recipe (versioned + logged), it always wins,
           and it is remembered when the plan is rebuilt
  LIGHTS   green = generated from the CURRENT model + choices, own audit PASS and CozyCheck PASS; yellow = never generated or STALE
           (the model or a choice changed since); red = generated and failed
  ORDER    one piece at a time: a setup can be generated only when every setup before it is green; publish needs all green.

State of the last generation per op: projects/<doc>/cam/workspace/state.json (inputs hash, files, audit, CozyCheck)."""
import copy
import datetime
import math
import tempfile
import threading
import hashlib
import json
import os
import shutil
import time

import numpy as np

from .. import safefile as SF  # T3d: the one safe save for every shared file
from .. import rundate as _RD
from . import door_cam

EDITABLE = {"flat": {"tool", "feed", "plunge", "depth_per_pass"}, "leaf_tenon": {"tool", "feed", "finish_feed", "plunge", "depth_per_pass"},
            "relief": {"tool", "feed", "plunge"}, "relief_rough": {"tool", "feed", "plunge"}}
RELIEF_TOOL = {"R": 2, "F": 7, "D": 8, "E": 9, "C": 5}
GEN_VERSION = "cozy-cam-2"          # bump when a generator/checker changes behaviour without its inputs changing (every light goes yellow)
_LOCKS, _LOCKS_GUARD = {}, threading.Lock()


def doc_lock(doc):
    """one CAM workflow at a time per document: gating, generation, state and publish see ONE consistent state (GPT review 10-17)"""
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(doc, threading.RLock())
SETUP_ORDER = {"leaf": 0, "flat": 1, "carving": 2, "rotary": 3}


def _h(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _file_hash(p):
    if not p or not os.path.exists(p):
        return None
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()[:16]


# ---------------------------------------------------------------------------------------------------- the decision helper
def _is_door(cozy, doc, comp):
    """our door part type, or a SolidCraft design whose shop data says it is one (cozy.sc.door_script; the import proved it)"""
    if comp.get("type") == "frame_panel_door":
        return True
    if comp.get("type") == "solidcraft":
        from ..model import partlib
        pt = partlib.get(partlib.resolve(comp, cozy.store.dir(doc)))
        return pt.data["meta"].get("part_type") == "frame_panel_door"
    return False


def helper(cozy, doc, work=None):
    """setups + ops from the model. Returns (setups, context) - setups is a list of dicts with ops; context holds the plugin inputs.
    Every call gets its OWN prep folder (no shared heightfield file another caller could overwrite); callers remove ctx["work"]."""
    r = cozy.store.recipe(doc)
    kind = "rotary" if r.get("rotary") else r.get("kind", "design")
    if r.get("kind") in ("vector_job", "nest_job"):
        raise ValueError(f"this job is a {kind} job: its tree comes from vector_tree (or mfg_state), not the door helper")
    cam = r.get("cam", {})
    date = cam.get("date") or _RD.job_date()                # (DATE-1: the run's date)
    door = next((k for k, c in r.get("components", {}).items() if _is_door(cozy, doc, c)), None)
    if door is None:
        raise NotImplementedError("the decision helper knows the frame-and-panel door so far; other part types come with their part types")
    from . import mixed_door
    if mixed_door.is_mixed(cozy, doc):                  # 10-23 #142: the joinery here, the exact-body parts in their body jobs
        progs, meta = mixed_door.door_setups(cozy, doc, door, date, cam.get("piece", doc), cam.get("job", "COZY CAD - " + r.get("name", doc).upper()))
        jin = dict(job=cam.get("job", "COZY CAD - " + r.get("name", doc).upper()), programs=progs)
        setups = sorted(_joinery_setups(jin), key=lambda s: SETUP_ORDER[s["type"]])
        return setups, dict(jin=jin, rin=None, meta=meta, date=date, piece=cam.get("piece", doc), relief_map=None, map_hash=None, hf_hash=None,
                            work=work)
    work = work or tempfile.mkdtemp(prefix="cozy_prep_")
    from ..relief.assets import resolve
    relief_map = resolve(cozy.store, doc, r.get("reliefs", {}).get("door_field"))
    jin, rin, meta = door_cam.plan(cozy, doc, door=door, date=date, piece=cam.get("piece", doc),
                                   job_title=cam.get("job", "COZY CAD - " + r.get("name", doc).upper()), relief_map=relief_map, work=work)
    hf = np.load(rin["hf"])
    z = hf["z"]
    hf_hash = hashlib.sha256(z.tobytes() + str((z.shape, str(z.dtype), float(hf["res"]))).encode()).hexdigest()[:16]   # the surface itself
    setups = _joinery_setups(jin)
    rel_ops = []
    for k in ("R", "F", "D", "E", "C"):
        t = RELIEF_TOOL[k]
        rel_ops.append(dict(id=f"S-panel/{k}", kind="relief_rough" if k == "R" else "relief", step=k, label=rin["names"][k][11:-3],
                            file=rin["names"][k], tool=t if k != "R" else rin["rough_tool"],
                            feeds=dict(feed=rin["feeds"][str(t if k != "R" else rin["rough_tool"])][0], plunge=rin["feeds"][str(t if k != "R" else rin["rough_tool"])][1]),
                            why=dict(tool=rin["why"][k]), spec=dict(hf_hash=hf_hash)))
    setups.append(dict(id="S-panel", type="carving", label="Door Panel (carving blank)", parts=[f"{door}/panel"],
                       zero="X0 Y0 = the BLANK front-left corner, Z0 = blank top", setup=rin["header"]["SETUP"], ops=rel_ops))
    setups.sort(key=lambda s: SETUP_ORDER[s["type"]])
    return setups, dict(jin=jin, rin=rin, meta=meta, date=date, piece=cam.get("piece", doc), relief_map=relief_map, map_hash=_file_hash(relief_map), hf_hash=hf_hash, work=work)


def _joinery_setups(jin):
    """one setup per joinery program: the leaf (the rails' tenons) and each part on edge"""
    setups = []
    for p in jin["programs"]:
        leaf = p["kind"] == "leaf_tenon"
        sid = "S-tenons" if leaf else "S-" + p["name"].split("/")[-1].replace("_", "-")
        label = p["fname"][11:-3]
        op = dict(id=sid + "/1", kind="leaf_tenon" if leaf else "flat", label=label, file=p["fname"], tool=p["tool"],
                  feeds=dict(feed=p["feeds"][0][0], finish_feed=p["feeds"][2][0], plunge=p["feeds"][0][1], depth_per_pass=p["step"]) if leaf
                  else dict(feed=p["feed"], plunge=p["plunge"], depth_per_pass=p["step"]),
                  why=p["why"], spec=p)
        setups.append(dict(id=sid, type="leaf" if leaf else "flat", label=label, parts=[] if leaf else [p["name"]],
                           zero=p.get("datum", "X0 = rail EDGE, Y0 = rail FACE, Z0 = the END face"), setup=p.get("setup", p.get("runs")), ops=[op]))
    return setups


def _mixed(cozy, doc):
    """a door some of whose parts are exact bodies (cozy/cam/mixed_door.py)"""
    from . import mixed_door
    return mixed_door if mixed_door.is_mixed(cozy, doc) else None


def _done(ctx):
    shutil.rmtree(ctx.get("work") or "", ignore_errors=True)


def apply_overrides(setups, ctx, overrides):
    """Joe's choices win: rewrite the op + its plugin spec, and say so in the Why line."""
    for s in setups:
        for op in s["ops"]:
            o = overrides.get(op["id"])
            if not o:
                continue
            for f, v in o.items():
                old = op["tool"] if f == "tool" else op["feeds"].get(f)
                if f == "tool":
                    op["tool"] = int(v)
                else:
                    op["feeds"][f] = float(v)
                op["why"][f] = f"Joe's choice: {v} (the helper said {old})"
            if op["kind"] == "flat":
                sp = op["spec"]
                sp.update(tool=op["tool"], feed=op["feeds"]["feed"], plunge=op["feeds"]["plunge"], step=op["feeds"]["depth_per_pass"])
            elif op["kind"] == "leaf_tenon":
                sp = op["spec"]
                f, ff, pl = op["feeds"]["feed"], op["feeds"]["finish_feed"], op["feeds"]["plunge"]
                sp.update(tool=op["tool"], step=op["feeds"]["depth_per_pass"], feeds=[[f, pl], [f, pl], [ff, pl]])
            else:
                rin = ctx["rin"]
                if op["kind"] == "relief_rough" and "tool" in o:
                    rin["rough_tool"] = op["tool"]
                if op["kind"] == "relief" and "tool" in o:
                    rin["finish_tool"] = op["tool"]
                rin["feeds"][str(op["tool"])] = [op["feeds"]["feed"], op["feeds"]["plunge"]]
    return setups


# ---------------------------------------------------------------------------------------------------- state + lights
def _state_path(cozy, doc):
    return cozy.store.p(doc, "cam", "workspace", "state.json")


def load_state(cozy, doc):
    p = _state_path(cozy, doc)
    if os.path.exists(p):
        with open(p) as f:
            return json.load(f)
    return {}


def _save_state(cozy, doc, st):
    SF.save_json(_state_path(cozy, doc), st, default=str)  # readers never see a half-written file (T3d: the one safe save)


def _inputs_hash(op, ctx):
    """a fingerprint of everything the generator + checker will really get (GPT review 10-17: the job title, the relief env, margins,
    names and the surface itself were missing). GEN_VERSION covers code changes."""
    if op["kind"].startswith("relief"):
        rin = {k: v for k, v in ctx["rin"].items() if k != "hf"}       # the heightfield path is temporary: hash its CONTENT instead
        eff = dict(rin=rin, hf=ctx["hf_hash"], map=ctx["map_hash"], panel=ctx["meta"]["panel"], blank=ctx["meta"]["blank"], op=op["id"])
    else:
        eff = dict(spec={k: v for k, v in op["spec"].items() if k != "why"}, job=ctx["jin"]["job"])
    return _h([GEN_VERSION, ctx["date"], eff])


def _body(cozy, doc):
    """a SolidCraft design that is not the door: its CAM is its parts' body jobs (cozy/cam/body_jobs.py)"""
    from . import body_jobs
    return body_jobs if body_jobs.is_body_design(cozy, doc) else None


def tree(cozy, doc):
    """setups -> ops with the current lights. Read-only."""
    if cozy.store.recipe(doc).get("kind") in ("vector_job", "nest_job"):
        return cozy.vector_tree(doc, wait=False)
    bj = _body(cozy, doc) or _mixed(cozy, doc)
    if bj:
        return bj.tree(cozy, doc)
    with doc_lock(doc):
        setups, ctx = helper(cozy, doc)
        try:
            return _tree(cozy, doc, setups, ctx)
        finally:
            _done(ctx)


def _tree(cozy, doc, setups, ctx):
    setups = apply_overrides(setups, ctx, cozy.store.recipe(doc).get("cam", {}).get("overrides", {}))
    st = load_state(cozy, doc)
    out = []
    for s in setups:
        ops = []
        for op in s["ops"]:
            h = _inputs_hash(op, ctx)
            rec = st.get(op["id"])
            if rec is None:
                light, why = "yellow", "not generated yet"
            elif rec["inputs_hash"] != h:
                light, why = "yellow", "STALE - the model or a choice changed since it was generated"
            elif rec.get("pass") and _file_hash(rec.get("file")) != rec.get("sha"):
                light, why = "yellow", "the checked program file is missing or changed on disk - regenerate"
            elif rec.get("pass"):
                light, why = "green", "PASS (own audit + CozyCheck)"
            else:
                light, why = "red", "; ".join(rec.get("fails", [])[:3]) or "FAILED"
            ops.append(dict({k: v for k, v in op.items() if k != "spec"}, light=light, status=why, inputs_hash=h,
                            masso_min=(rec or {}).get("masso_min"), generated=(rec or {}).get("time")))
        lights = [o["light"] for o in ops]
        pics = _pictures([st.get(op["id"], {}).get("folder") for op in s["ops"]])
        sl = "red" if "red" in lights else "yellow" if "yellow" in lights else "green"
        out.append(dict({k: v for k, v in s.items() if k != "ops"}, light=sl, ops=ops, picture=pics[0] if pics else None, pictures=pics))
    return dict(doc=doc, date=ctx["date"], setups=out, all_green=all(s["light"] == "green" for s in out))


# ---------------------------------------------------------------------------------------------------- Joe's choices
def _pictures(folders):
    """the simulation: CozyCheck's simulated-wood pictures from the setup's latest generation (newest last). Only when every op of the
    setup came from the SAME generation - a picture never mixes runs."""
    import glob
    if not folders or None in folders or len(set(folders)) != 1 or not os.path.isdir(folders[0]):
        return []
    return sorted(glob.glob(os.path.join(folders[0], "cozycheck_run", "**", "*.png"), recursive=True))


def set_choice(cozy, doc, op_id, field, value):
    """store Joe's change (recipe -> versioned + logged by the API layer)"""
    if _body(cozy, doc) or (" :: " in op_id and _mixed(cozy, doc)):
        job, _, prog = op_id.partition(" :: ")
        raise ValueError(f"{op_id}: a body job's choices live in its own vector job - vector_set({job!r}, {prog.split('/')[0]!r}, field, value)")
    setups, ctx = helper(cozy, doc)
    _done(ctx)
    op = next((o for s in setups for o in s["ops"] if o["id"] == op_id), None)
    if op is None:
        raise KeyError(f"no operation {op_id}")
    if field not in EDITABLE[op["kind"]]:
        raise ValueError(f"{op_id}: {field} is not a choice here (can change: {sorted(EDITABLE[op['kind']])})")
    if field == "tool":
        from . import ncgen
        t = cozy.shop.tool(int(value))
        if int(value) not in ncgen.TOOLS:
            raise ValueError(f"T{value} has no proven rpm / flute length in the library yet - measure it first (set_tool)")
        if op["kind"] in ("flat", "leaf_tenon", "relief_rough") and t.get("shape") != "flat":
            raise ValueError(f"T{value} ({t.get('label') or t.get('model')}) is not a flat end mill - this operation needs one")
        if op["kind"] == "relief_rough" and int(value) not in (1, 2):
            raise ValueError("the relief rough runs the 1/2 SPXL (T1) or the 1/4 E218 (T2)")
        if op["kind"] == "relief" and op.get("step") == "F" and int(value) not in (7, 8, 9):
            raise ValueError("the relief finish runs the 1/4 ball (T7) or a tapered ball (T8/T9)")
        value = int(value)
    else:
        from ..units import parse
        value = parse(value) if field == "depth_per_pass" else float(value)
        if not math.isfinite(value):
            raise ValueError(f"{field} = {value} is not a number")
        if value <= 0 or (field in ("feed", "finish_feed") and value > 600) or (field == "plunge" and value > 300) or (field == "depth_per_pass" and value > 1.0):
            raise ValueError(f"{field} = {value} is outside the machine's limits")
    r = cozy.store.recipe(doc)
    cam = r.setdefault("cam", {})
    cam.setdefault("overrides", {}).setdefault(op_id, {})[field] = value
    return r


# ---------------------------------------------------------------------------------------------------- generate one setup
@_RD.run                                                     # DATE-1: one job date for the whole run
def generate(cozy, doc, setup_id, ctx_log=print):
    """Run the plugins for ONE setup from the current model + choices, CozyCheck it, update the lights.
    Refused while any earlier setup is not green (one piece at a time). The whole thing holds the design's CAM lock, writes into a
    FRESH folder, marks the setup unverified first, and records a FAIL if anything goes wrong - an old green can never survive."""
    bj = _body(cozy, doc) or (" :: " in setup_id and _mixed(cozy, doc))
    if bj:
        return bj.generate(cozy, doc, setup_id, ctx_log)
    with doc_lock(doc):
        t = tree(cozy, doc)
        ids = [x["id"] for x in t["setups"]]
        if setup_id not in ids:
            raise KeyError(f"no setup {setup_id}; have {ids}")
        blocked = [x["id"] for x in t["setups"][:ids.index(setup_id)] if x["light"] != "green"]
        if blocked:
            raise RuntimeError(f"one piece at a time: {', '.join(blocked)} must PASS before {setup_id}")
        setups, ctx = helper(cozy, doc)
        try:
            setups = apply_overrides(setups, ctx, cozy.store.recipe(doc).get("cam", {}).get("overrides", {}))
            s = next(x for x in setups if x["id"] == setup_id)
            st = load_state(cozy, doc)
            now = time.strftime("%Y-%m-%d %H:%M:%S")
            for op in s["ops"]:                              # unverified from this moment on
                st[op["id"]] = {"inputs_hash": None, "pass": False, "pass_": False, "fails": ["being generated"], "time": now}
            _save_state(cozy, doc, st)
            try:
                res = _generate(cozy, doc, s, ctx)
            except Exception as e:
                st = load_state(cozy, doc)
                for op in s["ops"]:
                    st[op["id"]] = {"inputs_hash": _inputs_hash(op, ctx), "pass": False, "pass_": False, "fails": [f"generation failed: {e}"],
                                    "time": time.strftime("%Y-%m-%d %H:%M:%S"), "tool": op["tool"]}
                _save_state(cozy, doc, st)
                raise
            st = load_state(cozy, doc)
            st.update(res["records"])
            _save_state(cozy, doc, st)
            ctx_log(f"{setup_id}: " + ", ".join(f"{op['label']} {'PASS' if st[op['id']]['pass'] else 'FAIL'}" for op in s["ops"]))
            return dict(setup=setup_id, ops={op["id"]: dict(pass_=st[op["id"]]["pass"], fails=st[op["id"]]["fails"]) for op in s["ops"]},
                        folder=res["folder"])
        finally:
            _done(ctx)


def _generate(cozy, doc, s, ctx):
    from ..plugins import loader
    run = cozy.store.p(doc, "cam", "workspace", s["id"].replace("/", "_") + "-" + time.strftime("%Y%m%d-%H%M%S"))
    nc = os.path.join(run, "NC")
    os.makedirs(nc)
    jin, rin, meta = ctx["jin"], ctx["rin"], ctx["meta"]
    if s["type"] == "carving":
        j = cozy.wait(loader.run(cozy, "relief_nc", rin, out_dir=os.path.join(run, "relief_run")), 3600)
        if j["status"] != "done":
            raise RuntimeError(f"relief {j['status']}: {j.get('error')}")
        audit_ok = bool(j["result"]["result"]["audit"].get("pass"))
        own = {f["file"]: audit_ok for f in j["result"]["result"]["files"]}
    else:
        specs = [op["spec"] for op in s["ops"]]
        j = cozy.wait(loader.run(cozy, "joinery", dict(job=jin["job"], programs=specs), out_dir=os.path.join(run, "joinery_run")), 1800)
        if j["status"] != "done":
            raise RuntimeError(f"joinery {j['status']}: {j.get('error')}")
        own = {p["file"]: bool(p["audit"].get("pass")) for p in j["result"]["result"]["programs"]}
    src = j["result"]["out_dir"]
    missing = [op["file"] for op in s["ops"] if op["file"] not in own or not os.path.exists(os.path.join(src, op["file"]))]
    if missing:
        raise RuntimeError(f"the generator did not write {missing}")
    for op in s["ops"]:
        shutil.copy2(os.path.join(src, op["file"]), os.path.join(nc, op["file"]))
    # CozyCheck jobs are built AFTER the files are in place (GPT review 10-17: the carving job used to be built empty)
    if s["type"] == "carving":
        jobs = [door_cam.cozycheck_jobs(nc, dict(programs=[]), rin, meta)[-1]]
    else:
        jobs = door_cam.cozycheck_jobs(nc, dict(programs=[op["spec"] for op in s["ops"]]), dict(names={}), meta)
    listed = {os.path.basename(p["file"]) for jb in jobs for p in jb["programs"]}
    if listed != {op["file"] for op in s["ops"]}:
        raise RuntimeError(f"CozyCheck job does not list every program: {sorted(listed)}")
    c = cozy.wait(loader.run(cozy, "cozycheck", dict(jobs=jobs), out_dir=os.path.join(run, "cozycheck_run")), 3600)
    if c["status"] != "done":
        raise RuntimeError(f"cozycheck {c['status']}: {c.get('error')}")
    cc = {p["program"]: p for jb in c["result"]["result"]["jobs"] for p in jb["programs"]}
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    recs = {}
    for op in s["ops"]:
        p = cc.get(op["file"])
        fails = []
        if not own.get(op["file"]):
            fails.append("own audit FAIL")
        if p is None:
            fails.append("no CozyCheck result")
        elif p.get("pass_") is not True:                    # an explicit PASS is needed (a FAIL with no details is still a FAIL)
            fails += (p.get("fails") or ["CozyCheck FAIL"])
        f = os.path.join(nc, op["file"])
        recs[op["id"]] = dict(inputs_hash=_inputs_hash(op, ctx), file=f, sha=_file_hash(f), own_pass=bool(own.get(op["file"])),
                              cozycheck_pass=bool(p and p.get("pass_") is True), fails=fails, masso_min=(p or {}).get("masso_est_min"),
                              tool=op["tool"], time=now, why=op["why"], gen=GEN_VERSION, folder=run)
        recs[op["id"]]["pass"] = recs[op["id"]]["pass_"] = not fails
    return dict(records=recs, folder=run)


@_RD.run                                                     # DATE-1: one job date for the whole run
def generate_all(cozy, doc, log=print):
    """every setup in order, stopping at the first that fails (one piece at a time)"""
    bj = _body(cozy, doc) or _mixed(cozy, doc)
    if bj:
        return bj.generate_all(cozy, doc, log)
    out = []
    for s in tree(cozy, doc)["setups"]:
        if s["light"] == "green":
            out.append(dict(setup=s["id"], skipped="already green"))
            continue
        r = generate(cozy, doc, s["id"], log)
        out.append(r)
        if not all(v["pass_"] for v in r["ops"].values()):
            break
    return out


# ---------------------------------------------------------------------------------------------------- publish (all green)
@_RD.run                                                     # DATE-1: one job date for the whole run
def publish(cozy, doc, dest_nc):
    """every setup green -> one NC folder + READ FIRST (with the job time + Why lines) + CUT LIST, copied with a hash check"""
    bj = _body(cozy, doc) or _mixed(cozy, doc)
    if bj:
        return bj.publish(cozy, doc, dest_nc)
    with doc_lock(doc):
        setups, ctx = helper(cozy, doc)
        try:
            return _publish(cozy, doc, dest_nc, setups, ctx)
        finally:
            _done(ctx)


def _publish(cozy, doc, dest_nc, setups, ctx):
    from .. import publish as pub
    from . import read_first
    t = _tree(cozy, doc, setups, ctx)                       # ONE model read for the lights, the files and the summary
    if not t["all_green"]:
        bad = [f"{x['id']} ({x['light']})" for x in t["setups"] if x["light"] != "green"]
        raise RuntimeError(f"not every setup is green: {bad} - nothing published")
    st = load_state(cozy, doc)
    out = cozy.store.p(doc, "cam", "workspace", "publish-" + time.strftime("%Y%m%d-%H%M%S"))
    nc = os.path.join(out, "NC")
    os.makedirs(nc)
    files, jobs = [], []
    for s in t["setups"]:
        for op in s["ops"]:
            rec = st[op["id"]]
            if _file_hash(rec["file"]) != rec["sha"]:
                raise RuntimeError(f"{op['file']} changed on disk after it was checked - regenerate {s['id']}")
            shutil.copy2(rec["file"], os.path.join(nc, op["file"]))
            if _file_hash(os.path.join(nc, op["file"])) != rec["sha"]:       # the STAGED bytes are what gets released
                raise RuntimeError(f"{op['file']}: the staged copy does not match the checked file - nothing published")
            files.append(op["file"])
    # a summary in the shape the READ FIRST writer + publisher know
    progs = [dict(program=op["file"], tool=st[op["id"]]["tool"], pass_=True, masso_est_min=st[op["id"]]["masso_min"], fails=[])
             for s in t["setups"] for op in s["ops"]]
    summary = dict(doc=doc, piece=ctx["piece"], date=ctx["date"], nc_dir=nc, files=files, meta=ctx["meta"], all_pass=True,
                   cozycheck=dict(jobs=[dict(programs=progs)], pass_all=True),
                   joinery=dict(programs=[dict(file=op["file"], audit={"pass": True}) for s in t["setups"] if s["type"] != "carving" for op in s["ops"]], all_pass=True),
                   relief=dict(audit={"pass": True}, files=[dict(file=op["file"]) for s in t["setups"] if s["type"] == "carving" for op in s["ops"]]),
                   why={op["file"]: op["why"] for s in t["setups"] for op in s["ops"]})
    summary["time"] = door_cam.job_time(summary, ctx["jin"], ctx["rin"])
    with open(os.path.join(out, "cam_summary.json"), "w") as f:
        json.dump(summary, f, indent=1, default=str)
    from ..core.api import FC_LOCK
    with FC_LOCK:
        cl = cozy.engine.design(doc).cut_list()
    read_first.write(summary, cl, out, None, doc_title=doc)
    man = pub.publish(summary, dest_nc, [os.path.join(out, "READ FIRST.md"), os.path.join(out, "CUT LIST.md")], cozy.caller)
    man["machine_hours"] = summary["time"]["total_h"]
    return man
