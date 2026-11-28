"""CozyCheck + V-bit shapes. inputs: jobs [CozyCheck job dicts without 'out'], extra_tools {"25": {"shape": "v", "dia": 0.25, "angle": 90,
"load_limit": 0.03, "peck_max": 0.125}}. cozycheck.py itself is imported read-only and never edited: only its tool table is extended
IN THIS PROCESS (tool_shape falls back to the extra tools, LOAD_LIMIT / PECK_MAX get their limits). Same report shape as plugins/cozycheck."""
import math
import os
import sys

import numpy as np

COZYCHECK = os.environ.get("COZYCHECK_DIR", r"/path/to/workspace\Claude\cozycheck")


def _shape(t):
    if t["shape"] == "v":
        r, tan = t["dia"] / 2.0, math.tan(math.radians(t["angle"] / 2.0))
        return (lambda rho, r=r, tan=tan: np.where(rho <= r, rho / tan, np.inf)), r
    if t["shape"] == "flat":
        r = t["dia"] / 2.0
        return (lambda rho, r=r: np.where(rho <= r, 0.0, np.inf)), r
    if t["shape"] == "ball":
        r = t["dia"] / 2.0
        return (lambda rho, r=r: np.where(rho <= r, r - np.sqrt(np.clip(r * r - rho * rho, 0, None)), np.inf)), r
    raise ValueError(t["shape"])


def run(ctx):
    sys.path.insert(0, COZYCHECK)
    if ctx.inputs.get("rotary"):                               # M4: the rotary simulation (CozyCheck M4)
        from cozy.cam import cozycheck_m4 as cc4
        reps = []
        for k, job in enumerate(ctx.inputs["jobs"]):
            job = dict(job, out=ctx.path(job.get("slug", f"job{k + 1}")))
            rep = cc4.run_rotary(job)
            reps.append(dict(name=job["name"], out=job["out"], pass_all=rep["pass_all"], masso_est_h=rep["masso_est_h"],
                             programs=[dict(program=p["program"], tool=p["tool"], pass_=p["pass_"], fails=p["fails"], masso_est_min=p["masso_est_min"],
                                            programmed_min=p["programmed_min"]) for p in rep["programs"]]))
        return dict(jobs=reps, pass_all=all(r["pass_all"] for r in reps), rotary=True)
    if ctx.inputs.get("m4"):                                   # M4: the CozyCheck COPY that can start a side from earlier wood
        from cozy.cam import cozycheck_m4 as cozycheck
        for j in ctx.inputs["jobs"]:
            f = j["stock"].pop("initial_from", None)
            if f:
                j["stock"]["initial"] = cozycheck.load_initial(f)
    else:
        try:
            import cozycheck
        except ModuleNotFoundError:
            from cozy.cam import cozycheck_m4 as cozycheck
        from cozy.post import redline as _RL                    # TASK_011: a Tango .ngc is read through its checker view (same
        for k, j in enumerate(ctx.inputs["jobs"]):              # cut, same name; G53 machine-top retract + G4 seconds said in
            for pj in j.get("programs", []):                    # Masso words) - cozycheck.py stays untouched
                if str(pj.get("file", "")).lower().endswith(".ngc"):
                    pj["file"] = _RL.checker_view(pj["file"], ctx.path(f"tango_view{k + 1}")).replace("\\", "/")
    extra ={int(k): v for k, v in (ctx.inputs.get("extra_tools") or {}).items()}
    base = cozycheck.tool_shape

    def tool_shape(t):
        if t in extra:
            return _shape(extra[t])
        return base(t)
    cozycheck.tool_shape = tool_shape
    for n, t in extra.items():
        if t.get("load_limit") is not None:
            cozycheck.LOAD_LIMIT[n] = t["load_limit"]
        if t.get("peck_max") is not None:
            cozycheck.PECK_MAX[n] = t["peck_max"]
    reps = []
    jobs = ctx.inputs["jobs"]
    for k, job in enumerate(jobs):
        ctx.progress(100.0 * k / len(jobs), job["name"])
        job = dict(job, out=ctx.path(job.get("slug", f"job{k + 1}")))
        rep = cozycheck.run_job(job)
        reps.append(dict(name=job["name"], out=job["out"], pass_all=rep["pass_all"], masso_est_h=rep["masso_est_h"],
                         programs=[dict(program=p["program"], tool=p["tool"], pass_=p["pass_"], fails=p["fails"], masso_est_min=p["masso_est_min"],
                                        programmed_min=p["programmed_min"], max_load_in2=p.get("max_load_in2"), lowest_cut_z=p.get("lowest_cut_z"),
                                        warnings=p.get("warnings", []))
                                   for p in rep["programs"]]))
    return dict(jobs=reps, pass_all=all(r["pass_all"] for r in reps), extra_tools=sorted(extra))
