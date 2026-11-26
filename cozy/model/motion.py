"""Joints and motion (plan 3g-5) + the design pre-flight (plan 3c workflow 2).

Motion joints live in an assembly component's recipe:
  "joints": [{"id": "hinge_1", "kind": "revolute", "use": "door_1", "origin": [x, y, z], "axis": [0, 0, 1], "limits": [0, 110]},
             {"id": "drawer_L", "kind": "slider", "use": "drawer_L", "axis": [0, -1, 0], "limits": [0, 14]}]
(glued woodworking joints - M&T, dados - are Fixed: they come from the part types and never move).

motion_check sweeps a joint through its range in steps and checks the moving use's parts against EVERY other part at rest
(FreeCAD booleans, world shapes through the occurrence chain, mirrors included). It answers clear / the first angle that hits and what.
preflight runs the design checks before any CAM: sketches fully constrained, one wood body per part, no interference, joints touch."""
import math

import numpy as np

from .. import fc


def _parts_under(des, occ):
    return [o for o in occ.walk() if des.defs[o.comp]["kind"] == "part"]


def _world(des, o):
    return des.world_shape(o, des.body(o.comp).Shape)


def motion_joints(des):
    out = []
    for key, d in des.defs.items():
        for j in d.get("joints", []):
            if j.get("kind") in ("revolute", "slider"):
                owner = [o for o in des.occurrences() if o.comp == key]
                out.append(dict(j, assembly=key, paths=[f"{o.path}/{j['use']}" for o in owner]))
    return out


MAX_GAP_IN = 0.05     # no point of the moving part travels more than this between two checked positions


def motion_check(des, joint_id, steps=12, min_hit=1e-4):
    """Sweep the joint through its range for EVERY use of its assembly (GPT review 10-17: only the first use was checked).
    Positions are sampled finely enough that no point travels more than MAX_GAP_IN between samples (more steps than asked if needed),
    so anything thicker than that cannot slip through; the answer says it is a sampled check and how fine it was."""
    FreeCAD = fc.load()
    j = next((x for x in motion_joints(des) if x["id"] == joint_id), None)
    if j is None:
        raise KeyError(f"no motion joint {joint_id}; have {[x['id'] for x in motion_joints(des)]}")
    if not j["paths"]:
        raise ValueError(f"joint {joint_id}: its assembly is not used anywhere in the design")
    if not isinstance(steps, int) or steps < 1:
        raise ValueError("steps must be a whole number >= 1")
    lo, hi = (float(v) for v in j["limits"])
    ax = np.array(j["axis"], float); org = np.array(j.get("origin", (0, 0, 0)), float)
    if not (math.isfinite(lo) and math.isfinite(hi) and np.isfinite(ax).all() and np.isfinite(org).all()) or np.linalg.norm(ax) < 1e-12:
        raise ValueError(f"joint {joint_id}: limits, origin and axis must be finite numbers and the axis not zero")
    if not (math.isfinite(min_hit) and min_hit >= 0):
        raise ValueError("min_hit must be a finite number >= 0")
    occs = {o.path: o for o in des.occurrences()}
    per_use = [_sweep_use(des, FreeCAD, j, occs[p], lo, hi, ax, org, steps, min_hit) for p in j["paths"]]
    unit = "deg" if j["kind"] == "revolute" else "in"
    hits = [u for u in per_use if u["first_hit"]]
    worst = hits[0] if hits else None
    return dict(joint=joint_id, kind=j["kind"], limits=[lo, hi], unit=unit, clear=not hits, sampled=True,
                steps=max(u["steps"] for u in per_use), max_gap_in=MAX_GAP_IN,
                first_hit=dict(worst["first_hit"], use=worst["use"]) if worst else None,
                clear_up_to=worst["clear_up_to"] if worst else hi, uses=per_use)


def _sweep_use(des, FreeCAD, j, use, lo, hi, ax, org, steps, min_hit):
    moving = [(o.path, _world(des, o)) for o in _parts_under(des, use)]
    moving_paths = {p for p, _ in moving}
    others = [(o.path, _world(des, o)) for o in des.occurrences() if des.defs[o.comp]["kind"] == "part" and o.path not in moving_paths]
    # origin/axis are given in the use's PARENT assembly; carry them to world. A hinge axis is an AXIAL vector: under a mirrored
    # parent its turning direction flips (det -1), a slider direction does not (GPT review 10-17).
    origin, axis = org, ax
    if use.parent is not None:
        M = use.parent.matrix()
        R = M[:3, :3]
        origin = (M @ np.append(org, 1.0))[:3]
        axis = R @ ax
        if j["kind"] == "revolute":
            axis = axis * np.sign(np.linalg.det(R))
    O, A = FreeCAD.Vector(*origin), FreeCAD.Vector(*axis)
    # fine enough: the farthest point of the moving parts from the hinge axis (or the slide) moves <= MAX_GAP_IN per step
    if j["kind"] == "revolute":
        a = axis / np.linalg.norm(axis)
        r = 0.0
        for _, s in moving:
            bb = s.BoundBox
            for x in (bb.XMin, bb.XMax):
                for y in (bb.YMin, bb.YMax):
                    for z in (bb.ZMin, bb.ZMax):
                        d = np.array([x, y, z]) - origin
                        r = max(r, float(np.linalg.norm(d - a * (d @ a))))
        travel = abs(hi - lo) * math.pi / 180 * r
    else:
        travel = abs(hi - lo)
    n = max(steps, int(math.ceil(travel / MAX_GAP_IN)))
    results, first, last_clear = [], None, None
    for k in range(n + 1):
        v = lo + (hi - lo) * k / n
        hits = []
        for path, s in moving:
            m = s.copy()
            if j["kind"] == "revolute":
                m.rotate(O, A, v)
            else:
                m.translate(FreeCAD.Vector(*A).normalize() * v)
            for op, os_ in others:
                if not m.BoundBox.intersect(os_.BoundBox):
                    continue
                c = m.common(os_).Volume
                if c > min_hit:
                    hits.append(dict(moving=path, other=op, volume=round(c, 4)))
        if hits:
            results.append(dict(at=round(v, 4), hits=hits))
            first = dict(at=round(v, 4), **max(hits, key=lambda h: h["volume"]))
            break
        last_clear = v                                      # in TRAVERSAL order (works for descending limits too)
    return dict(use=use.path, steps=n, first_hit=first, clear_up_to=None if first and last_clear is None else (round(last_clear, 4) if first else hi),
                hits=results)


def interference_check(shapes):
    """the pre-flight's "no parts interfere": every pair of part shapes (path -> world shape) intersected. Never "no overlap" over
    parts it could not check (Sawyer's L14 #160, 10-23: Interference said "no interference" over 0 of 64 mesh bodies): no parts at
    all is "nothing checked" and fails; a part with no closed solid (a mesh brought in as a shell) has no volume to share, so it is
    named and the check fails; one part has nothing to interfere with, and says so"""
    unchecked = sorted(p for p, sh in shapes.items() if not sh.Solids)
    names = sorted(p for p in shapes if p not in unchecked)
    clash = []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if shapes[a].BoundBox.intersect(shapes[b].BoundBox):
                v = shapes[a].common(shapes[b]).Volume
                if v > 1e-7:
                    clash.append(dict(a=a, b=b, volume=round(v, 5)))
    name = "no parts interfere"
    if not shapes:
        return dict(name=name, pass_=False, detail="nothing checked: the design has no wood parts")
    if unchecked:
        why = [f"not checked: {p} has no closed solid (a mesh or an open shell) - convert or repair it" for p in unchecked]
        return dict(name=name, pass_=False, detail=clash + why, checked=len(names), given=len(shapes))
    if len(names) == 1:
        return dict(name=name, pass_=True, detail=f"1 part ({names[0]}): nothing for it to interfere with", checked=1, given=1)
    return dict(name=name, pass_=not clash, detail=clash or f"{len(names)} parts checked, no overlap", checked=len(names), given=len(shapes))


def preflight(des):
    """the design checks that must pass before CAM. Returns {pass, checks: [{name, pass, detail}]}"""
    from .sketch import preflight as sketch_preflight
    checks = []
    loose = sketch_preflight(des.doc)
    checks.append(dict(name="sketches fully constrained", pass_=not loose, detail=loose or "all sketches at 0 degrees of freedom"))
    bad = [k for k, d in des.defs.items() if d["kind"] == "part" and des.proof(k).get("solids") != 1]
    checks.append(dict(name="one wood body per part", pass_=not bad, detail=bad or "every part is one solid"))
    parts = [o for o in des.occurrences() if des.defs[o.comp]["kind"] == "part"]
    shapes = {o.path: _world(des, o) for o in parts}
    checks.append(interference_check(shapes))
    loose_j = []
    for o in des.occurrences():
        d = des.defs[o.comp]
        for j in d.get("joints", []):
            if j.get("kind") in ("revolute", "slider") or not j.get("contact", True):
                continue
            pa, pb = f"{o.path}/{j['a']}", f"{o.path}/{j['b']}"
            missing = [x for x in (pa, pb) if x not in shapes]
            if missing:                                     # a joint naming a part that is not there FAILS (GPT review 10-17)
                loose_j.append(f"{pa} - {pb} ({j['kind']}): no part {', '.join(missing)}")
            elif shapes[pa].distToShape(shapes[pb])[0] > 1e-6:
                loose_j.append(f"{pa} - {pb} ({j['kind']})")
    checks.append(dict(name="every glued joint touches", pass_=not loose_j, detail=loose_j or "all joints touch"))
    try:                                                    # the sketch checker (Fusion SketchChecker's capability, 10-19): open profiles
        from ..addins.sketchcheck import freecad as _open   # are reported, not blocking - a path / construction sketch may be open on purpose
        op_ = _open(des.doc)
        checks.append(dict(name="sketch profiles closed (info)", pass_=True, warn=bool(op_),
                           detail=[f"{a}: {b}" for a, b in op_] or "every sketch profile is closed"))
    except Exception as e:                                  # never let the checker stop a pre-flight
        checks.append(dict(name="sketch profiles closed (info)", pass_=True, warn=True, detail=f"not checked: {e}"))
    return dict(pass_=all(c["pass_"] for c in checks), checks=checks)
