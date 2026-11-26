"""Cozy Create (plan 3h): picture -> relief with the engine Joe picks -> the heightmap GATE at the real carved size -> into the library.
Shows what an engine costs BEFORE it runs. Joe's budget (10-17): local engines first; NO new Hi3D credits (Hi3D stays listed, held back).
The engine runs as the `cozy_create` plugin (its own worker process); results land in shopdata/relief_created/<name>/ with a sidecar
that records how the relief was made (picture, engine, settings, gate) so it can be re-made or A/B'd later."""
import json
import os
import re
import shutil
import time

from ..libs.shop import SHOPDATA

SCRIPTS = os.path.join(os.path.expanduser("~"), ".claude", "skills", "local-first", "scripts")
CREATED = os.path.join(SHOPDATA, "relief_created")
BUDGET = os.path.join(SHOPDATA, "budget.json")


def _budget():
    try:
        with open(BUDGET) as f:
            return json.load(f)
    except FileNotFoundError:
        return {"hi3d_credits_ok": False}


def options():
    mari = os.path.exists(os.path.join(SCRIPTS, "marigold_relief.py"))
    hi3d_ok = bool(_budget().get("hi3d_credits_ok"))
    return [
        dict(engine="marigold", label="Marigold V2 (Area51 RTX 5090, local)", cost_text="free", local=True, allowed=mari,
             why_not=None if mari else "marigold_relief.py is not on this machine (it lives in Rowan's local-first skill)"),
        dict(engine="hi3d", label="Hi3D (best for carved ornament - won 4 of 4 tests)", cost_text="1 Hi3D credit", local=False, allowed=hi3d_ok,
             why_not=None if hi3d_ok else "Joe's budget 10-17: no new Hi3D credits - use reliefs we already have (library) or Marigold"),
        dict(engine="depth_anything", label="Depth Anything (Piper Studio, local)", cost_text="free", local=True, allowed=False,
             why_not="not wired into Cozy Create yet"),
    ]


def start(cozy, picture, engine, width_in, depth_in, name=None):
    from ..plugins import loader
    opt = {o["engine"]: o for o in options()}
    if engine not in opt:
        raise KeyError(f"no engine {engine!r}; have {sorted(opt)}")
    if not opt[engine]["allowed"]:
        raise PermissionError(f"{opt[engine]['label']}: {opt[engine]['why_not']}")
    if not os.path.isfile(picture):
        raise FileNotFoundError(picture)
    if not (0.25 <= width_in <= 47.5 and 0.01 <= depth_in <= 2.0):
        raise ValueError("width 1/4 .. 47-1/2 in, depth 0.01 .. 2 in")
    name = re.sub(r"[^A-Za-z0-9_-]+", "_", name or os.path.splitext(os.path.basename(picture))[0]).strip("_")[:60] or "relief"

    def work(ctx):
        ctx.progress(2, f"{engine}: starting")
        jid = loader.run(cozy, "cozy_create", dict(picture=picture, engine=engine, width_mm=width_in * 25.4, depth_mm=depth_in * 25.4,
                                                   name=name, scripts=SCRIPTS), time_limit=1800)
        while True:
            st = cozy.jobs.status(jid)
            ctx.progress(5 + 0.9 * st["progress"], st["step"])
            if st["status"] in ("done", "failed", "cancelled", "timeout"):
                break
            time.sleep(1.0)
            if ctx.cancelled:
                cozy.cancel(jid)
        st = cozy.jobs.status(jid, True)
        if st["status"] != "done":
            raise RuntimeError(f"{engine} {st['status']}: {st.get('error')}")
        res = st["result"]["result"]
        dst = os.path.join(CREATED, f"{time.strftime('%Y%m%d-%H%M%S')}_{name}")
        os.makedirs(dst)
        for f in res["files"]:
            shutil.copy2(os.path.join(st["result"]["out_dir"], f), os.path.join(dst, f))
        side = dict(name=name, picture=picture, engine=engine, width_mm=round(width_in * 25.4, 3), depth_mm=round(depth_in * 25.4, 3),
                    made=time.strftime("%Y-%m-%d %H:%M:%S"), by=cozy.caller, gate=res["gate"], cost=opt[engine]["cost_text"])
        hm = next(f for f in res["files"] if f.endswith("_hm16.png"))
        with open(os.path.join(dst, hm.replace("_hm16.png", "_relief.json")), "w") as f:
            json.dump(side, f, indent=1)
        from . import library
        library._INDEX.clear()
        e = next((x for x in library.search(name, 50) if x["path"].startswith(dst)), None)
        return dict(id=e["id"] if e else None, path=os.path.join(dst, hm), gate=res["gate"],
                    preview=os.path.join(dst, next((f for f in res["files"] if f.endswith("GATE.png")), hm)))

    return cozy.submit(work, kind=f"Cozy Create {engine}", time_limit=2400)
