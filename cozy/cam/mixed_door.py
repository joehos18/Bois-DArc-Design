"""MIXED DOOR (10-23, ladder #142): CAM for a frame-and-panel door whose parts arrive by different routes - Sawyer's arched L11 door:
the panel and the top rail come as their EXACT bodies (cozy/sc/body_route.py), the stiles and the bottom rail by the named route.

  JOINERY  the door's own programs (door_cam.joinery): the stiles' mortises + stopped rabbets and the bottom rail's rabbet ON EDGE, and
           ONE leaf program for the tenons of both rails. A body-route rail's tenons are read from its exact body (body_tenons) and
           go on that leaf only when they are the named rail's to the thou, centred in the same end
  SHAPES   the body-route parts' body jobs (body_jobs.py), prepared here (prepare):
             a rail with tenons keeps its tenon ends FULL (the end strip the tenon is cut from): the leaf cuts the tenon, the body job
             cuts the shape (the arch horns, the rabbet, the outline) and never a tenon cheek from the face
             a panel with a carving gets the relief map in its seat - the New Door way (fm.heightfield): the carving REPLACES the seat,
             it is never cut as an empty pocket
  ORDER    a rail's body jobs first (the leaf needs its end cut to the rail's width), then the leaf, the joinery on edge, then the
           other body jobs (the panel) - one piece at a time across all of them
Nothing is approximated: what no program cuts is BLOCKED or HAND WORK with its size (body_jobs)."""
import copy
import datetime
import hashlib
import json
import os
import shutil
import time

import numpy as np

from .. import rundate as _RD

MM = 25.4
RAILS = ("rail_bot", "rail_top")


# ------------------------------------------------------------------------------------------------ which doors
def _door_data(cozy, doc):
    from . import body_jobs
    try:
        export, pt = body_jobs._source(cozy, doc)
    except Exception:
        return None, None
    if export is None or pt.data["meta"].get("part_type") != "frame_panel_door":
        return None, None
    return export, pt.data


def body_parts(data):
    """the door's parts that went the body route, in the shop data's order"""
    routes = data.get("routes") or {}
    return [o["name"] for o in data["occurrences"] if routes.get(o["name"], {}).get("route") == "body"]


def is_mixed(cozy, doc):
    _, data = _door_data(cozy, doc)
    return bool(data and body_parts(data))


def _defn(data, part):
    occ = next(o for o in data["occurrences"] if o["name"] == part)
    return data["definitions"][occ["component"]]


# ------------------------------------------------------------------------------------------------ the exact body's frames
def to_machine(body, local):
    """a point in the definition's local frame (inches) -> the analysis' machine frame (inches, the part's box min at 0)"""
    lo = body["origin_in"]
    out = []
    for k, ax in enumerate(body["axes"]):
        i = "xyz".index(ax[1])
        out.append((-1.0 if ax[0] == "-" else 1.0) * (local[i] + lo[i]) + body["shift_mm"][k] / MM)
    return out


def machine_box(body, corner, size):
    """a local box -> (x0, y0, x1, y1, z0, z1) in the machine frame"""
    P = [to_machine(body, [corner[0] + a * size[0], corner[1] + b * size[1], corner[2] + c * size[2]])
         for a in (0, 1) for b in (0, 1) for c in (0, 1)]
    return (min(p[0] for p in P), min(p[1] for p in P), max(p[0] for p in P), max(p[1] for p in P),
            min(p[2] for p in P), max(p[2] for p in P))


def _step(export, body):
    from .. import fc
    from ..sc import body_route
    fc.load()
    import Part
    p = os.path.join(body_route.art_dir(export), body["step"])
    if not os.path.exists(p):
        raise FileNotFoundError(f"{body['name']}: its exact body {p} is missing - Send the design again")
    return Part.read(p)                                     # design millimetres (SolidCraft's file.export)


# ------------------------------------------------------------------------------------------------ tenons on an exact body
def body_tenons(export, defn):
    """the tenons of a body-route rail, read from its EXACT body where its timeline's tenon shoulders say they are (fm.tenons' way:
    the wood in the shoulders' end slab must be one plain box). Also checked: right past the shoulder the rail is its full end section
    (the slab is the rail's own end, so the leaf program's W x t is real wood). -> [dict(end, W, t, tw, tt, tl, centred, slab)]"""
    from .. import fc
    FreeCAD = fc.load()
    import Part
    b = defn["body"]
    sh = [h for h in b.get("hints", []) if h["kind"] == "tenon_shoulder"]
    if not sh:
        return []
    shape = _step(export, b)
    org = b["origin_in"]
    sx = defn["stock"][0]
    ends = {}
    for h in sh:
        e = "left" if h["corner"][0] < sx / 2 else "right"
        lo, hi = ends.get(e, ([1e9] * 3, [-1e9] * 3))
        ends[e] = ([min(lo[i], h["corner"][i]) for i in range(3)], [max(hi[i], h["corner"][i] + h["size"][i]) for i in range(3)])
    out = []
    for e, (lo, hi) in sorted(ends.items()):
        D = lambda v, i: (v + org[i]) * MM                                     # local inches -> design mm
        region = Part.makeBox(D(hi[0], 0) - D(lo[0], 0), 1e4, 1e4, FreeCAD.Vector(D(lo[0], 0), -5e3, -5e3))
        ten = shape.common(region)
        tb = ten.BoundBox
        if ten.Volume <= 1e-6 or abs(ten.Volume - tb.XLength * tb.YLength * tb.ZLength) > 1e-6 * MM ** 3:
            raise RuntimeError(f"{b['name']}: its {e} tenon is not one plain box on the exact body - the leaf cannot cut it")
        # right past the shoulder the rail's wood spans at least the slab, edge to edge and face to face (its rabbet may already run
        # there; an arched rail's horn starts AT the shoulder and spans more): the shoulder is real wood across the whole end strip
        # the leaf works in, and the leaf, cutting only to the shoulder plane, never reaches what lies past it
        x_sh = D(hi[0], 0) if e == "left" else D(lo[0], 0)
        eps = 0.02 * MM
        probe = Part.makeBox(eps, 1e4, 1e4, FreeCAD.Vector(x_sh if e == "left" else x_sh - eps, -5e3, -5e3))
        pb = shape.common(probe).BoundBox
        if pb.YMin > D(lo[1], 1) + 1e-4 or pb.YMax < D(hi[1], 1) - 1e-4 or pb.ZMin > D(lo[2], 2) + 1e-4 or pb.ZMax < D(hi[2], 2) - 1e-4:
            raise RuntimeError(f"{b['name']}: past its {e} shoulder the rail does not span its end strip "
                               f"({lo[2]:.4f}..{hi[2]:.4f} x {lo[1]:.4f}..{hi[1]:.4f}) - the leaf program needs the tenon on the rail's own end")
        W, t = hi[2] - lo[2], hi[1] - lo[1]
        tw, tt, tl = tb.ZLength / MM, tb.YLength / MM, tb.XLength / MM
        cz, cy = (tb.ZMin + tb.ZMax) / 2 / MM - org[2], (tb.YMin + tb.YMax) / 2 / MM - org[1]
        out.append(dict(end=e, W=round(W, 6), t=round(t, 6), tw=round(tw, 6), tt=round(tt, 6), tl=round(tl, 6),
                        centred=bool(abs(cz - (lo[2] + hi[2]) / 2) < 1e-6 and abs(cy - (lo[1] + hi[1]) / 2) < 1e-6),
                        slab=dict(corner=lo, size=[hi[i] - lo[i] for i in range(3)])))
    return out


# ------------------------------------------------------------------------------------------------ the body jobs' inputs
def _rings(region):
    """a shapely region (machine inches) -> analysis rings (mm, even-odd)"""
    out = []
    for p in getattr(region, "geoms", [region]):
        if p.is_empty:
            continue
        out.append([[x * MM, y * MM] for x, y in p.exterior.coords])
        out += [[[x * MM, y * MM] for x, y in r.coords] for r in p.interiors]
    return out


def _fill_ends(a, rects):
    """the analysis with the tenon ends left full: each end strip joins the outline and the top floor of both sides; no floor below
    it (no cheek is cut from the face - the leaf cuts the tenon)"""
    from shapely.geometry import box
    from shapely.ops import unary_union
    from .body_jobs import _region
    a = copy.deepcopy(a)
    fill = unary_union([box(*r) for r in rects])
    for face in ("top", "bottom"):
        v = a[face]
        v["outline"] = _rings(unary_union([_region(v["outline"]), fill]).buffer(0))
        top = min(v["floors"], key=lambda f: f["depth_mm"]) if v["floors"] else None
        if top is None or top["depth_mm"] > 1e-3:
            raise RuntimeError(f"the {face} of a tenoned rail has no face at depth 0 to leave the tenon ends on")
        for f in v["floors"]:
            g = _region(f["rings"])
            g = unary_union([g, fill]) if f is top else g.difference(fill)
            g = g.buffer(0)
            f["rings"], f["area_mm2"] = (_rings(g), g.area * MM * MM) if g.area > 1e-6 else ([], 0.0)   # a hair the difference left: no floor
        v["floors"] = [f for f in v["floors"] if f["rings"]]
    return a


def _carving(cozy, doc, export, defn, a, art):
    """the panel's carving in its seat: the relief map composited into the side's depth map exactly where fm.heightfield puts it on a
    New Door panel (depth below the field = rise x (1 - map)); the seat becomes part of that side's 3D region, with the detail and fine
    balls only inside it. No map yet: the seat is filled to the field (the New Door CAM's way - no carving, no empty pocket)."""
    from shapely.geometry import box
    from shapely.ops import unary_union
    from .body_jobs import _region
    b, rl = defn["body"], defn["body"].get("relief")
    if not rl:
        return a, None
    cw, ch = rl["size"]
    cx0, cz0 = rl["center"][0] - cw / 2, rl["center"][1] - rl["size"][1] / 2
    mb = machine_box(b, [cx0, rl["face_y"], cz0], [cw, rl["depth"], ch])
    seat = box(mb[0], mb[1], mb[2], mb[3])
    # the side the seat opens on: the machine Z of its open face is that side's extreme
    zf = to_machine(b, [cx0, rl["face_y"], cz0])[2]
    T = a["size_mm"][2] / MM
    face = "top" if abs(zf - 0.0) < abs(zf + T) else "bottom"
    dm = next((m for m in a.get("depths", []) if m.get("view") == face and m.get("file")), None)
    if dm is None:
        raise RuntimeError(f"{b['name']}: no depth map of the {face} to put the carving in - Send again")
    sp = dm["spacing_mm"] / MM
    gx0, gy0 = dm["origin_mm"][0] / MM, dm["origin_mm"][1] / MM
    if not box(gx0, gy0, gx0 + (dm["nx"] - 1) * sp, gy0 + (dm["ny"] - 1) * sp).contains(seat):
        raise RuntimeError(f"{b['name']}: the {face} depth map does not cover the carving's seat - Send again")
    z = np.fromfile(os.path.join(art, dm["file"]), dtype="<f4").astype(np.float64).reshape(dm["ny"], dm["nx"])
    X, Y = np.meshgrid(gx0 + np.arange(dm["nx"]) * sp, gy0 + np.arange(dm["ny"]) * sp)
    # every map cell -> the definition's local (x, z): invert the machine frame per axis (axes are a signed permutation)
    loc = {}
    for k, ax in enumerate(b["axes"][:2]):
        i = "xyz".index(ax[1])
        M = X if k == 0 else Y
        loc[i] = (-1.0 if ax[0] == "-" else 1.0) * (M - b["shift_mm"][k] / MM) - b["origin_in"][i]
    if set(loc) != {0, 2}:
        raise RuntimeError(f"{b['name']}: the carving's face is not the side the analysis looked at - not cut")
    u, w = loc[0] - cx0, loc[2] - cz0
    m = (u >= -1e-9) & (u <= cw + 1e-9) & (w >= -1e-9) & (w <= ch + 1e-9)
    floor = float(np.nanmedian(z[m]))                                       # the seat floor (mm below the side's extreme)
    top_mm = floor - rl["depth"] * MM                                       # the field the seat was cut from
    key = (cozy.store.recipe(doc).get("reliefs") or {}).get(rl["key"])
    from ..relief.assets import resolve
    path = resolve(cozy.store, doc, key)
    if path:
        from scipy import ndimage
        from ..model import relief as rlm
        res = 0.01
        cnx, cny = int(round(cw / res)), int(round(ch / res))
        c = rlm.cam_grid(rlm.load_map(path), cnx, cny)                     # rows bottom-up (local z), columns local x
        cv = ndimage.map_coordinates(c, [np.clip(w[m] / res, 0, cny - 1), np.clip(u[m] / res, 0, cnx - 1)], order=1, mode="nearest")
        z[m] = top_mm + rl["depth"] * MM * (1.0 - cv)
        with open(path, "rb") as f:
            tag = hashlib.sha256(f.read()).hexdigest()[:8]
    else:
        z[m] = top_mm
        tag = "nomap"
    out = f"{os.path.splitext(dm['file'])[0]}_carved_{tag}.f32"
    z.astype("<f4").tofile(os.path.join(art, out))
    a = copy.deepcopy(a)
    next(x for x in a["depths"] if x.get("view") == face and x.get("file") == dm["file"])["file"] = out
    v = a[face]
    for f in v["floors"]:
        if f["depth_mm"] > top_mm + 1e-3:                                   # nothing below the field is a pocket inside the seat
            g = _region(f["rings"]).difference(seat).buffer(0)
            f["rings"], f["area_mm2"] = (_rings(g), g.area * MM * MM) if g.area > 1e-6 else ([], 0.0)
    v["floors"] = [f for f in v["floors"] if f["rings"]]
    cur = unary_union([_region(v["curved"]), seat]).buffer(0) if v["curved"] else seat
    v["curved"], v["curved_area_mm2"] = _rings(cur), cur.area * MM * MM
    v["curved_deepest_mm"] = max(v.get("curved_deepest_mm") or 0.0, float(z[m].max()))
    v["detail"] = _rings(seat)                                              # the detail balls work only on the carving
    return a, dict(face=face, map=path, seat=[round(q, 4) for q in mb[:4]])


def prepare(cozy, doc, export, data, part, a, art):
    """a body-route door part's analysis made ready for its body jobs -> (analysis, extra for body_jobs.part_specs)"""
    defn = _defn(data, part)
    b = defn["body"]
    extra = dict(cut_elsewhere=[], notes=[])
    if part in RAILS:
        ten = body_tenons(export, defn)
        if ten:
            from ..vector import bits as B
            reach = 2 * (B.bit(1)["dia"] / 2) + 0.55                         # the leaf's outer loop (joinery.leaf_tenon): r + 0.55 + r
            rects = []
            for t in ten:
                lo, sz = t["slab"]["corner"], t["slab"]["size"]
                x0, y0, x1, y1, _, _ = machine_box(b, lo, sz)
                rects.append((x0, y0, x1, y1))
                # what the leaf takes: the slab's length (tl from the end) x the tenon's width + the outer loop's reach either side
                tc = [lo[0], lo[1] + (sz[1] - t["tt"]) / 2, lo[2] + (sz[2] - t["tw"]) / 2]
                q = machine_box(b, tc, [sz[0], t["tt"], t["tw"]])
                extra["cut_elsewhere"].append((x0, q[1] - reach, x1, q[3] + reach))
            a = _fill_ends(a, rects)
            extra["notes"].append(f"{part}: its tenon ends are left full here ({len(ten)} ends) - the leaf program cuts the tenons")
    a, carv = _carving(cozy, doc, export, defn, a, art)
    if carv:
        extra["notes"].append(f"{part}: the carving ({'map ' + os.path.basename(carv['map']) if carv['map'] else 'no map yet - the seat is left full'}) "
                              f"goes in its seat on the {carv['face']}")
    return a, extra


# ------------------------------------------------------------------------------------------------ the door's own joinery
def door_setups(cozy, doc, door, date, piece, job_title):
    """the joinery setups of a mixed door (workspace.helper's shape): one leaf program for both rails' tenons, the named parts on edge"""
    from . import door_cam
    from ..core.api import FC_LOCK
    export, data = _door_data(cozy, doc)
    body = {}
    for p in body_parts(data):
        if p in RAILS:
            ten = body_tenons(export, _defn(data, p))
            if not ten:
                raise RuntimeError(f"{p} is an exact body with no tenon shoulders in its timeline - the leaf has no tenon to cut on it")
            body[p] = ten
        else:
            body[p] = []
    nm = lambda w: f"{date} {piece} {w}.nc"
    with FC_LOCK:
        des = cozy.engine.design(doc)
        progs, j = door_cam.joinery(cozy, des, door, nm, body=body)
    for p in progs:
        if p["kind"] == "leaf_tenon":
            first = [r for r in RAILS if r in body]
            p["runs"] += f" - {', '.join(first)} AFTER its flat blank (the leaf needs its end cut to the rail's {j['S']:g} width)"
            p["why"]["order"] = ("tenons before the named rails go on edge; " + ", ".join(first) +
                                 " is an exact body: its flat blank (shape + outline, tenon ends left full) comes first")
    meta = dict(tenon=j["tenon"], S=j["S"], DT=j["DT"], stile_len=j["stile_len"], rail_len=j["rail_len"], rabbet=[j["R_w"], j["R_d"]],
                mortise_depth=j["md"], body=sorted(body))
    return progs, meta


# ------------------------------------------------------------------------------------------------ one tree: door setups + body jobs
SEP = " :: "


def tree(cozy, doc):
    """the door's joinery setups (lights from the CAM state) and its body jobs' setups (lights from their vector jobs), in cutting order"""
    from . import body_jobs, workspace as W
    with W.doc_lock(doc):
        setups, ctx = W.helper(cozy, doc)
        try:
            dt = W._tree(cozy, doc, setups, ctx)
        finally:
            W._done(ctx)
    try:
        bt = body_jobs.tree(cozy, doc)
    except RuntimeError as e:                       # no body jobs yet: the door is not cut-worthy until Send makes them
        raise RuntimeError(f"{doc}: the exact-body parts have no body jobs yet ({e})")
    _, data = _door_data(cozy, doc)
    first = [s for s in bt["setups"] if s["parts"][0] in RAILS]
    rest = [s for s in bt["setups"] if s["parts"][0] not in RAILS]
    out = first + dt["setups"] + rest
    done = {p for s in out for p in s.get("parts", [])}
    return dict(doc=doc, date=dt["date"], setups=out, all_green=bool(out) and all(s["light"] == "green" for s in out), mixed=True,
                hand_work=bt["hand_work"], blocked=bt["blocked"], tool_bodies=bt.get("tool_bodies", []), parts=bt["parts"],
                body=sorted(body_parts(data)), notes=(body_jobs.index(cozy, doc) or {}).get("notes", []),
                # a part no setup holds (the leaf cuts only the rails' tenons: each rail needs its own flat program or body job too)
                uncovered=[o["name"] for o in data["occurrences"] if not any(p == o["name"] or p.endswith("/" + o["name"]) for p in done)])


@_RD.run                                                     # DATE-1: one job date for the whole run
def generate(cozy, doc, setup_id, log=print):
    """one setup, one piece at a time across the whole door"""
    from . import body_jobs, workspace as W
    t = tree(cozy, doc)
    ids = [s["id"] for s in t["setups"]]
    if setup_id not in ids:
        raise KeyError(f"no setup {setup_id}; have {ids}")
    blocked = [s["id"] for s in t["setups"][:ids.index(setup_id)] if s["light"] != "green"]
    if blocked:
        raise RuntimeError(f"one piece at a time: {', '.join(blocked[:4])} must PASS before {setup_id}")
    if SEP in setup_id:
        return body_jobs.generate(cozy, doc, setup_id, log)
    return W.generate(cozy, doc, setup_id, log)


@_RD.run                                                     # DATE-1: one job date for the whole run
def generate_all(cozy, doc, log=print):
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


# ------------------------------------------------------------------------------------------------ publish (all green)
@_RD.run                                                     # DATE-1: one job date for the whole run
def publish(cozy, doc, dest_nc):
    """every setup green -> the door's joinery programs (hash-checked) + each body job through its own vector publish, in one folder:
    dest_nc holds the joinery programs; beside it: READ FIRST.md (the order across all of them, the cut list), HAND WORK.md, and one
    folder per body job (its NC and its own READ FIRST)"""
    from . import body_jobs, workspace as W
    from .. import publish as pub
    t = tree(cozy, doc)
    if not t["all_green"]:
        bad = [f"{s['id']} ({s['light']})" for s in t["setups"] if s["light"] != "green"]
        raise RuntimeError(f"not every setup is green: {bad[:8]} - nothing published")
    if t["uncovered"]:
        raise RuntimeError(f"no program cuts {t['uncovered']} - nothing published")
    pub.refuse_machine_paths(dest_nc)
    st = W.load_state(cozy, doc)
    out = cozy.store.p(doc, "cam", "workspace", "publish-" + time.strftime("%Y%m%d-%H%M%S"))
    nc = os.path.join(out, "NC")
    os.makedirs(nc)
    door_ops = [(s, op) for s in t["setups"] if SEP not in s["id"] for op in s["ops"]]
    for s, op in door_ops:
        rec = st[op["id"]]
        if W._file_hash(rec["file"]) != rec["sha"]:
            raise RuntimeError(f"{op['file']} changed on disk after it was checked - regenerate {s['id']}")
        shutil.copy2(rec["file"], os.path.join(nc, op["file"]))
    progs = [dict(program=op["file"], tool=st[op["id"]]["tool"], pass_=True, masso_est_min=st[op["id"]]["masso_min"], fails=[]) for _, op in door_ops]
    summary = dict(doc=doc, date=t["date"], nc_dir=nc, files=[op["file"] for _, op in door_ops], all_pass=True,
                   cozycheck=dict(jobs=[dict(programs=progs)], pass_all=True),
                   joinery=dict(programs=[dict(file=op["file"], audit={"pass": True}) for _, op in door_ops], all_pass=True),
                   relief=dict(audit={"pass": True}, files=[]))
    man = pub.publish(summary, dest_nc, [], cozy.caller)
    from ..vector import workspace as VW
    # each body job in its own folder BESIDE the door's NC (its READ FIRST, CUT LIST and pictures go one up from its NC: inside
    # dest_nc they overwrote each other), the hand work beside the door's READ FIRST
    parent = os.path.dirname(dest_nc.rstrip("\\/"))
    bodies = [VW.publish(cozy, j, os.path.join(parent, j, "NC")) for j in _jobs_in_order(cozy, doc, t)]
    hw = body_jobs.write_hand_work(parent, doc, body_jobs.index(cozy, doc))
    from ..core.api import FC_LOCK
    with FC_LOCK:
        cl = cozy.engine.design(doc).cut_list()
    with open(os.path.join(parent, "READ FIRST.md"), "w", encoding="utf-8") as f:
        f.write(read_first(doc, t, st, cl))
    man.update(body_jobs=bodies, read_first=os.path.join(parent, "READ FIRST.md"), hand_work=hw)
    with open(os.path.join(parent, "PUBLISHED.json"), "w") as f:
        json.dump(man, f, indent=1, default=str)
    return man


def _jobs_in_order(cozy, doc, t):
    seen = []
    for s in t["setups"]:
        if SEP in s["id"] and s["job"] not in seen:
            seen.append(s["job"])
    return seen


def read_first(doc, t, st, cut_list):
    """the door's order of work across its joinery programs and its body jobs (each body job's own READ FIRST is in its folder)"""
    L = [f"# {doc} - READ FIRST (Bois D'Arc Design door, mixed routes)", "",
         "**What this is:** one frame-and-panel door. The stiles and the bottom rail are cut by the door's joinery programs; "
         f"{', '.join(t['body'])} are cut from their EXACT bodies (each in its own folder beside NC, with its own READ FIRST).", "",
         "**First run of every program: AIR PASS, then pine.** Every program passed its own audit and CozyCheck.", "",
         "## Order of work", "", "| # | Setup | Programs | Where / how it sits |", "|---|---|---|---|"]
    for k, s in enumerate(t["setups"], 1):
        where = f"{s['job']} \\ NC (its own READ FIRST says how it sits)" if SEP in s["id"] else f"NC - {s.get('zero') or ''}"
        L.append(f"| {k} | {s['label']} | {', '.join(op['file'] for op in s['ops'])} | {where} |")
    L += ["", "**The leaf program cuts the tenons of BOTH rails (4 ends).** The arched top rail goes on the leaf only after its flat blank "
          "(shape + outline, with its tenon ends left full) - the leaf needs its end cut to the rail's width.", "",
          "## Hand work and blocked cuts", "", "See HAND WORK.md (beside this file): every cut no program makes, with its size.", ""]
    if cut_list:
        from ..model.design import frac
        L += ["## Cut list", "", "| Part | Qty | T x W x L | Uses |", "|---|---|---|---|"]
        for r in cut_list:
            L.append(f"| {r['part']} | {r['qty']} | {frac(r['T'])} x {frac(r['W'])} x {frac(r['L'])} | {', '.join(r.get('uses', []))} |")
    return "\n".join(L) + "\n"
