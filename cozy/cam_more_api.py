"""Bois D'Arc Design checklist D (10-20): the rest of a CAM workspace for a woodworking CNC shop - the commands behind the window's MANUFACTURE
SETUP / MODIFY / ACTIONS / MANAGE / INSPECT buttons. The toolpaths themselves are the vector workspace's (cozy/vector/workspace.py +
cam_ops / cam3d / dressups); these commands make, edit, check and document them.

  MODEL      mfg_model            the design's part (its triangles from the window), an STL or a relief -> the job's MANUFACTURING MODEL:
                                  a heightmap every 3D op works on (made once; Update sends it again after the design changes)
  EDIT       cam_rename / cam_duplicate / cam_reorder (dependency-checked) / cam_folder / cam_dress (pattern, transform, dogbones,
             boundary trim, z offset, delete passes, entry point, leads) / cam_merge / cam_unmerge / cam_clear (the computed
             programs only) / cam_compare + cam_set_many (one setting across many ops) / cam_select_vectors (rule-based) / cam_passes
  FIND       cam_holes (hole recognition -> drill / bore ops) / cam_features (a part's floors and openings -> pocket / clear ops)
  SETUP      cam_heights (rapid heights + park position) / cam_nc_program + cam_nc_publish (a named group published on its own)
  CHECK      cam_machine_sim (travel, collet nut and spindle against the simulated wood, clamps) / cam_sim_compare (the wood after
             a program against the model: what is left, any gouge) / cam_save_sim (the simulated wood as an STL) / cam_setup_sheet
  MANAGE     tool_add / tool_remove (bits measured by Joe; the shop's proven bits are fixed) / tool_controller_* (named bit + feeds)
             / machine_profile + machine_set (the machine's travel, speeds and tool-change spot, range-checked)
  INSPECT    inspect_plan (every feature with its nominal size and tolerance) / inspect_record (Joe's measurement -> in / out)
Reads change nothing; writes need the document locked by the caller and are logged. Never the REMOVABLE_USB_DRIVE, never the Masso."""
from . import safefile as SF  # T3d: the one safe save for every shared file
from . import rundate as _RD  # DATE-1b: the one date source (COZY_JOB_DATE, else the run's date, else today)
import copy
import datetime
import hashlib
import json
import math
import os
import shutil
from functools import lru_cache
import time

import numpy as np

from .core.api import COMMANDS, UI, Cozy, read, write

PANEL = ("Manufacture", None)


def _attach(fn):
    setattr(Cozy, fn.__name__, fn)
    UI[fn.__name__] = PANEL
    return fn


def _no_stick(path):
    p = os.path.abspath(str(path))
    if p[:2].upper() == "D:":
        raise PermissionError("D: is the REMOVABLE_USB_DRIVE (the Masso's stick) - never written from here")
    return p


def _op(rec, op_id):
    op = next((o for o in rec["ops"] if o["id"] == op_id), None)
    if op is None:
        raise KeyError(f"no op {op_id!r} (ops: {[o['id'] for o in rec['ops']]})")
    return op


def _save_checked(self, doc, rec):
    """save after the planner accepts the whole job (a bad edit is refused before it is stored)"""
    from .vector import workspace as W
    with W.doc_lock(doc):
        prev = self.store.recipe(doc)
        v, _, _ = self.store.save_recipe(doc, rec)
        try:
            W.plan(self, doc)
        except Exception:
            self.store.save_recipe(doc, prev)
            raise
    return v


# ================================================================================================ MODEL
@lru_cache(maxsize=1)
def _zbuffer_kernel():
    """Reuse the rasterizer across all auto-Lay poses."""
    import numba

    @numba.njit
    def run(T, x0, y0, res, nx, ny):
        Z = np.full((ny, nx), -np.inf)
        for t in range(T.shape[0]):
            ax, ay, az = T[t, 0, 0], T[t, 0, 1], T[t, 0, 2]
            bx, by, bz = T[t, 1, 0], T[t, 1, 1], T[t, 1, 2]
            cx, cy, cz = T[t, 2, 0], T[t, 2, 1], T[t, 2, 2]
            det = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
            if abs(det) < 1e-14:
                continue
            j0 = max(int(math.floor((min(ax, bx, cx) - x0) / res)), 0)
            j1 = min(int(math.ceil((max(ax, bx, cx) - x0) / res)), nx - 1)
            i0 = max(int(math.floor((min(ay, by, cy) - y0) / res)), 0)
            i1 = min(int(math.ceil((max(ay, by, cy) - y0) / res)), ny - 1)
            for i in range(i0, i1 + 1):
                y = y0 + i * res
                for j in range(j0, j1 + 1):
                    x = x0 + j * res
                    l1 = ((by - cy) * (x - cx) + (cx - bx) * (y - cy)) / det
                    l2 = ((cy - ay) * (x - cx) + (ax - cx) * (y - cy)) / det
                    l3 = 1.0 - l1 - l2
                    if l1 >= -1e-7 and l2 >= -1e-7 and l3 >= -1e-7:
                        z = l1 * az + l2 * bz + l3 * cz
                        if z > Z[i, j]:
                            Z[i, j] = z
        return Z
    return run


def zbuffer(T, x0, y0, res, nx, ny):
    """The highest triangle over every grid node (top-down), -inf where none."""
    return _zbuffer_kernel()(np.ascontiguousarray(T, dtype=np.float64), float(x0), float(y0), float(res), int(nx), int(ny))


def model_from_tris(tris, w, h, t, res=None, outside="floor"):
    """triangles (inches, blank frame: x, y from the blank's front-left corner, z from its top) -> (Z on the blank grid, info)"""
    T = np.asarray(tris, float).reshape(-1, 3, 3)
    if not len(T):
        raise ValueError("no triangles - pick the part (a body) for the model")
    if not np.isfinite(T).all():
        raise ValueError("a triangle has a point that is not a number")
    if T[:, :, 2].max() > 0.005:
        raise ValueError(f"the part stands {T[:, :, 2].max():.3f} in above the blank top - the blank (Setup) must hold the whole part"
                         + (" (it sits where the design poses it: SETUP > Lay Part on Blank lays it flat in the blank)"
                            if T[:, :, 2].max() > 0.5 * t else ""))
    if T[:, :, 2].min() < -t - 0.005:
        raise ValueError(f"the part goes {-T[:, :, 2].min():.3f} below the blank top - deeper than the {t:g} blank")
    from .units import parse
    res = parse(res) if res not in (None, "") else max(0.01, round(math.sqrt(w * h / 2.5e6), 3))
    nx, ny = int(math.ceil(w / res)) + 1, int(math.ceil(h / res)) + 1
    Z = zbuffer(T, 0.0, 0.0, res, nx, ny)
    have = np.isfinite(Z)
    if have.sum() < 9:
        raise ValueError("the part covers less than 9 grid cells of the blank - is it inside the blank?")
    low = float(Z[have].min())
    if outside == "keep":
        Zf = np.where(have, Z, 0.0)
    else:                                                         # around the part: down to its lowest point (the cut-out frees it)
        Zf = np.where(have, Z, low)
    Zf = np.minimum(Zf, 0.0)
    xs, ys = np.nonzero(have.any(axis=0))[0], np.nonzero(have.any(axis=1))[0]
    return Zf, dict(cover=have, res=res, triangles=int(len(T)), covered_pct=round(float(have.mean() * 100), 1), deepest=round(-float(Zf.min()), 4),
                    footprint=[round(float(xs[0] * res), 3), round(float(ys[0] * res), 3), round(float(xs[-1] * res), 3), round(float(ys[-1] * res), 3)],
                    outside=outside)


@write
def mfg_model(self, doc, tris=None, stl=None, file=None, res=None, outside="floor", mm=False, label=None):
    """the job's MANUFACTURING MODEL (Fusion's Create Manufacturing Model): tris = the part's triangles from the window (flat x y z,
    inches, blank frame, z from the blank top), or stl = an STL / OBJ file (its top placed at the blank top, front-left at the blank
    corner; mm=True when it is in millimetres), or file = a relief heightmap. Saved in the job's assets with its sha256; every 3D op
    without its own file works on it, and their programs go yellow when it changes. outside: floor (around the part = its lowest
    point, the default) | keep (the blank top stays)."""
    from .vector import job as J
    rec = self.store.recipe(doc)
    if not J.is_vector_job(rec):
        raise ValueError(f"{doc} is not a vector job - make the Setup first")
    st = rec["stock"]
    if outside not in ("floor", "keep"):
        raise ValueError("outside: floor or keep")
    src = None
    if file:
        from .vector import relief_cam as RC
        Z, _, _, r0 = RC.load(file, 0, 0, None)
        Zf, info = Z, dict(res=r0, deepest=round(-float(Z.min()), 4), source="relief", footprint=[0, 0, Z.shape[1] * r0, Z.shape[0] * r0])
        src = file
    else:
        if stl:
            import trimesh
            m = trimesh.load(stl, force="mesh")
            V = np.asarray(m.vertices, float) / (25.4 if mm else 1.0)
            V = V - [V[:, 0].min(), V[:, 1].min(), V[:, 2].max()]
            tris = V[np.asarray(m.faces)].reshape(-1)
            src = stl
        if tris is None:
            raise ValueError("give tris (the part from the window), stl or file")
        Zf, info = model_from_tris(tris, st["w"], st["h"], st["t"], res, outside)
        info["source"] = "stl" if stl else "design"
    meta = dict(res_in=float(info["res"]), absolute=True, origin="blank front-left corner", made=time.strftime("%Y-%m-%d %H:%M:%S"))
    buf = Zf.astype(np.float32)
    cov = info.get("cover")
    cov_b = np.packbits(np.asarray(cov, bool)).tobytes() if cov is not None else b"no cover"    # (the same heights, another outline)
    h = hashlib.sha256(buf.tobytes() + json.dumps([buf.shape, meta["res_in"]]).encode() + cov_b).hexdigest()
    rel = f"assets/model_{h[:10]}.npy"
    os.makedirs(self.store.p(doc, "assets"), exist_ok=True)
    np.save(self.store.p(doc, *rel.split("/")), buf)
    cp = self.store.p(doc, *rel[:-4].split("/")) + "_cover.npy"
    if info.get("cover") is not None:                            # where the part is (3D Profile cuts round it)
        np.save(cp, np.asarray(info.pop("cover"), bool))
    elif os.path.exists(cp):                                     # a relief has none: never an old outline
        os.remove(cp)
    with open(self.store.p(doc, *rel[:-4].split("/")) + ".json", "w", encoding="utf-8") as f:
        json.dump(meta, f)
    rec["model"] = dict(file=rel, sha256=h, res=meta["res_in"], label=label or "part", source=src or info.get("source"),
                        **{k: info[k] for k in ("deepest", "footprint", "triangles", "covered_pct", "outside") if k in info})
    v, _, _ = self.store.save_recipe(doc, rec)
    pic = self.store.p(doc, "assets", f"model_{h[:10]}.png")
    _height_picture(Zf, info["res"], pic, f"{doc} - manufacturing model ({info.get('deepest')} in deep)")
    return dict(version=v, model=rec["model"], picture=pic)


def _height_picture(Z, res, path, title):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import LightSource
    fig, ax = plt.subplots(figsize=(7, 7 * Z.shape[0] / max(Z.shape[1], 1) + 0.6), dpi=110)
    ls = LightSource(azdeg=315, altdeg=40)
    lo, hi = float(Z.min()), float(Z.max())
    ax.imshow(ls.shade(Z, plt.cm.copper, vert_exag=1.0 / max(res, 1e-3) * 0.02, blend_mode="soft", vmin=lo - 0.8 * (hi - lo + 1e-6), vmax=hi),
              origin="lower",
              extent=[0, Z.shape[1] * res, 0, Z.shape[0] * res])
    ax.set_title(title, fontsize=10)
    ax.set_xlabel("in")
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)




# ================================================================================================ EDIT
@write
def cam_rename(self, doc, op_id, label):
    """rename an op (its programs are named after it: they go yellow, the files are written again under the new name)"""
    label = str(label or "").strip()
    if not label:
        raise ValueError("a name")
    if any(ch in label for ch in '\\/:*?"<>|()'):
        raise ValueError("a name without \\ / : * ? \" < > | ( ) (it becomes a file name and a G-code comment)")
    rec = self.store.recipe(doc)
    _op(rec, op_id)["label"] = label
    v = _save_checked(self, doc, rec)
    return dict(version=v, op=op_id, label=label)


@write
def cam_duplicate(self, doc, op_id, label=None):
    """a copy of an op (its geometry, inputs, dressups and Joe's values) under a new id and name, right after it"""
    rec = self.store.recipe(doc)
    src = _op(rec, op_id)
    ids = {o["id"] for o in rec["ops"]}
    nid = next(f"op{k}" for k in range(1, 10000) if f"op{k}" not in ids)
    new = copy.deepcopy(src)
    new["id"] = nid
    labels = {o.get("label") for o in rec["ops"]}
    base = label or f"{src.get('label', src['type'])} Copy"
    lab, k = base, 2
    while lab in labels:
        lab, k = f"{base} {k}", k + 1
    new["label"] = lab
    new.pop("merge", None)
    i = rec["ops"].index(src)
    rec["ops"].insert(i + 1, new)
    ov = rec.setdefault("cam", {}).setdefault("overrides", {})
    if op_id in ov:
        ov[nid] = copy.deepcopy(ov[op_id])
    v = _save_checked(self, doc, rec)
    return dict(version=v, op=nid, label=lab, after=op_id)


def _profile_frees(op, thickness):
    """a profile that cuts the part free: no depth, or a depth at least the board thick (that cut goes 0.035 into the spoilboard)"""
    if op.get("type") != "profile":
        return False
    d = op.get("depth")
    if d in (None, ""):
        return True
    if thickness in (None, ""):
        return False
    from .units import parse
    try:
        return parse(d) + 1e-9 >= parse(thickness)
    except (TypeError, ValueError):
        return False


def order_problems(ops, thickness=None):
    """why an op order would cut wrong: a through cut-out before work inside it, flats after their V, a rest / corner / finish before
    the roughing it meets, a custom pause first"""
    from shapely.geometry import box
    probs = []
    pos = {o["id"]: i for i, o in enumerate(ops)}
    rough3d = ("zlevel", "pocket3d", "adaptive3d")
    finish3d = ("parallel", "contour", "horizontal", "scallop", "pencil", "spiral", "radial", "morphed_spiral", "steep_shallow", "corner",
                "flat", "project")
    for o in ops:
        i = pos[o["id"]]
        if o["type"] in finish3d:
            for q in ops[i + 1:]:
                if q["type"] in rough3d and q.get("face", "top") == o.get("face", "top") and q.get("file") == o.get("file"):
                    probs.append(f"{o['id']} ({o['type']}) runs before the roughing {q['id']} ({q['type']}) on the same model - rough first")
        if o["type"] in ("pencil", "corner"):
            if not any(q["type"] in finish3d + ("relief",) and q["type"] not in ("pencil", "corner") for q in ops[:i]):
                probs.append(f"{o['id']} ({o['type']}) is a clean-up pass: a finish has to come before it")
        if _profile_frees(o, thickness):                            # a through cut-out frees the part: nothing inside it may follow
            for q in ops[i + 1:]:
                if q.get("objects") and set(q["objects"]) & set(o.get("objects", [])) and q["type"] != "profile":
                    probs.append(f"{q['id']} ({q['type']}) cuts on {o['id']}'s geometry after the cut-out freed the part - move the "
                                 "cut-out last")
    return probs


@write
def cam_reorder(self, doc, order=None, op_id=None, move=None, force=False):
    """change the op order: order = every op id in the new order, or op_id + move (up | down | first | last | an index). The order is
    checked (a cut-out before work inside the part it frees, a finish before its roughing, a clean-up pass with no finish before it):
    refused with the reasons unless force=True (then the reasons are returned as warnings)"""
    order = _ids(order) if order not in (None, "") else None
    force = _yes(force)
    rec = self.store.recipe(doc)
    ids = [o["id"] for o in rec["ops"]]
    if order is not None:
        order = [str(x) for x in order]
        if sorted(order) != sorted(ids):
            raise ValueError(f"order must list every op once: {ids}")
    else:
        if op_id not in ids:
            raise KeyError(f"no op {op_id!r}")
        order = [i for i in ids if i != op_id]
        k = ids.index(op_id)
        if move == "up":
            k = max(0, k - 1)
        elif move == "down":
            k = min(len(order), k + 1)
        elif move == "first":
            k = 0
        elif move == "last":
            k = len(order)
        else:
            k = max(0, min(len(order), int(move)))
        order.insert(k, op_id)
    byid = {o["id"]: o for o in rec["ops"]}
    new = [byid[i] for i in order]
    probs = order_problems(new, rec["stock"].get("t"))
    if probs and not force:
        raise ValueError("that order would cut wrong: " + "; ".join(probs))
    rec["ops"] = new
    v = _save_checked(self, doc, rec)
    return dict(version=v, order=order, warnings=probs)


@write
def cam_folder(self, doc, folder, ops):
    """put ops in a folder (Fusion's CAM folders: the browser groups them; "" takes them out). It changes no toolpath."""
    ops = _ids(ops)
    rec = self.store.recipe(doc)
    folder = str(folder or "").strip()
    for oid in ops:
        o = _op(rec, oid)
        if folder:
            o["folder"] = folder
        else:
            o.pop("folder", None)
    v, _, _ = self.store.save_recipe(doc, rec)
    return dict(version=v, folder=folder or None, ops=list(ops))


DRESS = ("pattern", "transform", "dogbones", "boundary", "z_offset", "delete_passes", "entry", "lead_in", "lead_out")


@write
def cam_dress(self, doc, op_id, clear=None, **dress):
    """set an op's dressups (cozy/vector/dressups.py): pattern {kind linear|grid|circular, nx, ny, dx, dy | n, angle, cx, cy},
    transform {dx, dy, rotate, mirror, cx, cy}, dogbones true, boundary {objects, keep inside|outside}, z_offset, delete_passes [n],
    entry [x, y], lead_in, lead_out (arc radius); clear = [names] takes them off. The op goes yellow; checked before it is stored."""
    bad = [k for k in dress if k not in DRESS]
    if bad:
        raise ValueError(f"{bad}: not a dressup ({DRESS})")
    rec = self.store.recipe(doc)
    o = _op(rec, op_id)
    for k in clear or []:
        if k not in DRESS:
            raise ValueError(f"{k}: not a dressup")
        o.pop(k, None)
    for k, val in dress.items():
        if val is None or val == "" or val is False:
            o.pop(k, None)
            continue
        if k in ("z_offset", "lead_in", "lead_out"):
            from .units import parse
            val = float(parse(val)) if isinstance(val, str) else float(val)
        if k == "boundary":
            known = {x["id"] for x in rec["objects"]}
            miss = [x for x in val.get("objects", []) if x not in known]
            if miss:
                raise KeyError(f"no objects {miss}")
        o[k] = val
    from .vector import dressups as DR
    DR.check(o)
    v = _save_checked(self, doc, rec)
    return dict(version=v, op=op_id, dress={k: o[k] for k in DRESS if k in o})


@write
def cam_merge(self, doc, ops, name):
    """merge ops into ONE program (same bit, same face): after each part is green, the merged program (their checked passes in op order)
    is generated, audited and CozyChecked, and published instead of them"""
    name = str(name or "").strip()
    ops = _ids(ops) or []
    if not name or len(ops) < 2:
        raise ValueError("a name and two or more ops")
    rec = self.store.recipe(doc)
    for oid in ops:
        _op(rec, oid)["merge"] = name
    v = _save_checked(self, doc, rec)
    return dict(version=v, merge=name, ops=list(ops))


@write
def cam_unmerge(self, doc, name):
    rec = self.store.recipe(doc)
    hit = [o["id"] for o in rec["ops"] if o.get("merge") == name]
    for o in rec["ops"]:
        if o.get("merge") == name:
            o.pop("merge")
    v, _, _ = self.store.save_recipe(doc, rec)
    return dict(version=v, unmerged=hit)


@write
def cam_clear(self, doc, programs=None, ops=None):
    """Clear Toolpath: forget the computed programs (all, these program ids, or every program of these ops) - their lights go yellow;
    the ops, their geometry and Joe's values stay; the written files stay on disk (nothing is deleted)"""
    from .vector import workspace as W
    programs, ops = _ids(programs), _ids(ops)
    with W.doc_lock(doc):
        st = W.load_state(self, doc)
        gone = []
        for pid in list(st):
            op = pid.split("/")[0]
            if (programs is None and ops is None) or (programs and pid in programs) or (ops and op in ops):
                st.pop(pid)
                gone.append(pid)
        W._save_state(self, doc, st)
    return dict(cleared=gone)


@read
def cam_compare(self, doc, ops=None):
    """Compare and Edit: every setting of the chosen ops side by side - the value, whose it is (Joe's / the helper's) and the Why"""
    ops = _ids(ops)
    t = self.vector_tree(doc)
    rec = self.store.recipe(doc)
    ov = rec.get("cam", {}).get("overrides", {})
    rows, fields = [], []
    for s in t["setups"]:
        for q in s["programs"]:
            if ops and q["op"] not in ops:
                continue
            rows.append(dict(op=q["op"], program=q["id"], label=q["label"], tool=q["tool"], light=q["light"],
                             settings={k: v for k, v in q["settings"].items() if not isinstance(v, (list, dict))},
                             mine=sorted(ov.get(q["op"], {})), editable=q["editable"]))
            fields += [k for k in q["settings"] if k not in fields and not isinstance(q["settings"][k], (list, dict))]
    return dict(doc=doc, fields=fields, rows=rows)


@write
def cam_set_many(self, doc, ops, field, value):
    """one of Joe's values on many ops at once (each op must have that setting); None gives it back to the helper on all of them"""
    out = []
    ops = _ids(ops)
    for oid in ops:
        out.append(self.mfg_set(doc, oid, field, value))
    return dict(field=field, value=value, ops=list(ops), done=len(out))


@write
def cam_select_vectors(self, doc, rules=None, id=None, label=None, objects=None, **flat):
    """Vector Selector: a new vectors object of the job's vectors that pass the rules - closed / open, circles (dia, tol), min_area /
    max_area, min_size / max_size (the larger box side), layer, inside (an object id whose shape holds them); objects = where to look
    (default every object)"""
    from shapely.geometry import Polygon
    from .vector import cam_ops as CO
    from .vector import geom as G
    from .vector import job as J
    rules = dict(rules or {})
    for k, v in flat.items():                                       # the window's form: one field per rule
        if k not in ("closed", "open", "circles", "dia", "tol", "min_area", "max_area", "min_size", "max_size", "layer", "inside"):
            raise ValueError(f"{k}: not a rule")
        if v in (None, ""):
            continue
        rules[k] = _yes(v) if k in ("closed", "open", "circles") else (v if k in ("layer", "inside") else _num(v))
    rules = {k: v for k, v in rules.items() if v is not False}
    objects = _ids(objects)
    rec = self.store.recipe(doc)
    look = objects or [o["id"] for o in rec["objects"]]
    vs, _ = J.vectors_of(rec, look, self.store, doc, shift=False)
    holder = None
    if rules.get("inside"):
        hv, _ = J.vectors_of(rec, [rules["inside"]], self.store, doc, shift=False)
        holder = G.regions(hv).buffer(1e-4)
    keep = []
    for v in vs:
        closed = bool(v.get("closed"))
        if rules.get("closed") is True and not closed or rules.get("open") is True and closed:
            continue
        if rules.get("layer") and v.get("layer") != rules["layer"]:
            continue
        P = np.asarray(v["pts"], float)
        size = float(max(np.ptp(P[:, 0]), np.ptp(P[:, 1])))
        if rules.get("min_size") is not None and size < float(rules["min_size"]) - 1e-9:
            continue
        if rules.get("max_size") is not None and size > float(rules["max_size"]) + 1e-9:
            continue
        if closed and len(P) >= 3:
            area = abs(Polygon(P).area)
        else:
            area = 0.0
        if rules.get("min_area") is not None and area < float(rules["min_area"]) - 1e-9:
            continue
        if rules.get("max_area") is not None and area > float(rules["max_area"]) + 1e-9:
            continue
        if rules.get("circles"):
            c = CO.circles_of([v])
            if not c:
                continue
            if rules.get("dia") is not None and abs(2 * c[0][2] - float(rules["dia"])) > float(rules.get("tol", 0.01)):
                continue
        if holder is not None and not holder.contains(Polygon(P) if closed and len(P) >= 3 else G.LineString(P)):
            continue
        keep.append(dict(closed=closed, pts=P.tolist(), **({"layer": v["layer"]} if v.get("layer") else {})))
    if not keep:
        raise ValueError(f"no vector passes {rules}")
    oid = id or next(f"sel{k}" for k in range(1, 10000) if f"sel{k}" not in {o['id'] for o in rec['objects']})
    obj = dict(type="vectors", id=oid, vectors=keep, label=label or "selected", rules=rules)
    rec = J.add_object(rec, obj, self.store, doc)
    v, _, _ = self.store.save_recipe(doc, rec)
    return dict(version=v, object=oid, vectors=len(keep), of=len(vs))


@read
def cam_passes(self, doc, program):
    """the passes of a program as the builder makes them (numbered for Delete Passes): z range, length, where it starts"""
    from .vector import workspace as W
    pl = W.plan(self, doc)
    for s in pl["setups"]:
        for p in s["programs"]:
            if p["id"] == program:
                q = dict(p, dress={k: v for k, v in (p.get("dress") or {}).items() if k != "delete_passes"})
                segs, _ = W.build(q, s)
                out = []
                for i, sg in enumerate(segs, 1):
                    P = np.asarray(sg["pts"], float)
                    L = float(np.sum(np.hypot(*np.diff(P[:, :2], axis=0).T))) if len(P) > 1 else 0.0
                    out.append(dict(n=i, top=round(float(P[:, 2].max()), 4), bottom=round(float(P[:, 2].min()), 4), length=round(L, 3),
                                    start=[round(float(P[0, 0]), 3), round(float(P[0, 1]), 3)], points=len(P)))
                return dict(program=program, passes=out, deleted=(p.get("dress") or {}).get("delete_passes", []))
    raise KeyError(f"no program {program}")


# ================================================================================================ FIND
def _unique_label(rec, base):
    """a label no op of the job has yet (program files are named after it: two alike would clash)"""
    have = {o.get("label") for o in rec["ops"]}
    lab, k = base, 2
    while lab in have:
        lab, k = f"{base} {k}", k + 1
    return lab


@write
def cam_holes(self, doc, circles=None, objects=None, depth=None, label="Holes", create=True):
    """Hole Recognition: circles (from the window: [{x, y, r, depth}], blank coordinates) or the circles in these job objects (default
    all) -> grouped by size: a size a proven flat bit drills (within 0.005) becomes a Drill op, a bigger one a Bore op (helical). depth:
    each circle's own, else this, else through. create=False only lists them."""
    from .vector import bits as B
    from .vector import cam_ops as CO
    from .vector import job as J
    rec = self.store.recipe(doc)
    T = float(rec["stock"]["t"])
    found = []
    if circles:
        for c in circles:
            from .units import parse
            found.append((parse(c["x"]), parse(c["y"]), parse(c["r"]), parse(c["depth"]) if c.get("depth") is not None else None))
    else:
        look = objects or [o["id"] for o in rec["objects"]]
        vs, _ = J.vectors_of(rec, look, self.store, doc, shift=False)
        found = [(x, y, r, None) for x, y, r in CO.circles_of(vs)]
    if not found:
        raise ValueError("no holes found (circles in the geometry)")
    groups = {}
    for x, y, r, d in found:
        from .units import parse
        dd = d if d is not None else (parse(depth) if depth is not None else T)
        groups.setdefault((round(2 * r, 3), round(min(dd, T), 4)), []).append((x, y, r))
    made, plan_ = [], []
    flats = [n for n, b in B.BITS.items() if b["shape"] == "flat" and n <= 100]
    for (dia, dd), cs in sorted(groups.items()):
        bit = next((n for n in flats if abs(B.BITS[n]["dia"] - dia) <= 0.005), None)
        kind = "drill" if bit else ("bore" if dia / 2 > min(B.BITS[n]["dia"] for n in flats) / 2 + 0.005 else None)
        entry = dict(dia=dia, depth=dd, count=len(cs), op=kind, tool=bit)
        if kind is None:
            entry["why"] = f"{dia} across is smaller than every proven flat bit - not machined"
        plan_.append(entry)
        if not create or kind is None:
            continue
        oid = next(f"holes{k}" for k in range(1, 10000) if f"holes{k}" not in {o['id'] for o in rec['objects']})
        vecs = [dict(closed=True, pts=[[x + r * math.cos(a), y + r * math.sin(a)] for a in np.linspace(0, 2 * math.pi, 48, endpoint=False)])
                for x, y, r in cs]
        rec = J.add_object(rec, dict(type="vectors", id=oid, vectors=vecs, label=f"{label} {dia:g}"), self.store, doc)
        self.store.save_recipe(doc, rec)
        params = dict(depth=dd) if kind == "bore" else dict(depth=dd)
        if bit:
            params["tool"] = bit
        r_ = self.vector_add_op(doc, kind, [oid], label=_unique_label(rec, f"{label} {dia:g} {'Drill' if kind == 'drill' else 'Bore'}"), **params)
        rec = self.store.recipe(doc)
        made.append(r_["op"])
    return dict(found=len(found), groups=plan_, ops=made)


@write
def cam_features(self, doc, faces, label="Feature"):
    """Feature Machining: a part's flat floors below the blank top and its openings through it (from the window: [{z, loops: [[[x, y],
    ...], ...]}], z from the blank top, blank coordinates) -> a Pocket op per floor depth (each floor's outline), a Clear op for the
    openings through the blank; circles go to Hole Recognition first"""
    from .vector import cam_ops as CO
    from .vector import job as J
    rec = self.store.recipe(doc)
    T = float(rec["stock"]["t"])
    made, skipped = [], []
    holes = []
    bydepth = {}
    for fc in faces:
        from .units import parse
        d = round(-parse(fc["z"]), 4)
        if d <= 0.003:
            continue
        loops = [lp for lp in fc["loops"] if len(lp) >= 3]
        circ = CO.circles_of([dict(closed=True, pts=lp) for lp in loops])
        if len(loops) == 1 and circ:
            holes.append(dict(x=circ[0][0], y=circ[0][1], r=circ[0][2], depth=min(d, T)))
            continue
        bydepth.setdefault(min(d, T), []).extend(loops)
    if holes:
        r = self.cam_holes(doc, circles=holes, label=f"{label} Holes")
        made += r["ops"]
    from .vector import bits as B
    from .vector import geom as G
    for d, loops in sorted(bydepth.items()):
        rec = self.store.recipe(doc)
        through = d >= T - 1e-6
        reg = G.regions([dict(closed=True, pts=lp) for lp in loops])
        r_bit = B.bit(2)["dia"] / 2.0                                  # the pocket / clear bit (T2 1/4)
        if reg.is_empty or G.offset(reg, -r_bit).is_empty:
            skipped.append(dict(depth=d, why=f"no floor here is wider than the 1/4 bit - not machined (a smaller bit by hand)"))
            continue
        oid = next(f"feat{k}" for k in range(1, 10000) if f"feat{k}" not in {o['id'] for o in rec['objects']})
        rec = J.add_object(rec, dict(type="vectors", id=oid, vectors=[dict(closed=True, pts=lp) for lp in loops],
                                     label=f"{label} {d:g}"), self.store, doc)
        self.store.save_recipe(doc, rec)
        try:
            r_ = self.vector_add_op(doc, "clear" if through else "pocket", [oid], label=_unique_label(rec, f"{label} {'Opening' if through else 'Floor'} {d:g}"),
                                    **({} if through else dict(depth=d)))
            made.append(r_["op"])
        except Exception as e:                                       # noqa: BLE001 - a floor the bit cannot reach: say why
            skipped.append(dict(depth=d, why=str(e)))
    return dict(ops=made, skipped=skipped)


# ================================================================================================ SETUP
@write
def cam_heights(self, doc, safe=None, clear=None, park=None, reset=False, park_x=None, park_y=None):
    """Material Setup's heights: safe (rapid height above the blank top, 0.5 .. 3), clear (short hops, 0.1 .. safe), park [x, y] (G54,
    where the spindle goes at the end of every program; inside the bed). reset=True back to the shop's (0.75 / 0.15, no park)"""
    from .units import parse
    if park is None and park_x not in (None, "") and park_y not in (None, ""):
        park = [park_x, park_y]
    reset = _yes(reset)
    safe = None if safe == "" else safe
    clear = None if clear == "" else clear
    rec = self.store.recipe(doc)
    h = rec.setdefault("cam", {}).setdefault("heights", {})
    if reset:
        rec["cam"].pop("heights", None)
    else:
        if safe is not None:
            s = float(parse(safe)) if isinstance(safe, str) else float(safe)
            if not 0.5 <= s <= 3.0:
                raise ValueError("safe: 0.5 .. 3 in above the blank top")
            h["safe"] = s
        if clear is not None:
            c = float(parse(clear)) if isinstance(clear, str) else float(clear)
            if not 0.1 <= c <= h.get("safe", 0.75):
                raise ValueError("clear: 0.1 in .. the safe height")
            h["clear"] = c
        if park is not None:
            if park in ("", []):
                h.pop("park", None)
            else:
                x, y = (float(parse(v)) if isinstance(v, str) else float(v) for v in park)
                if not (0 <= x <= 47.5 and 0 <= y <= 47.5):
                    raise ValueError("park: inside the 47.5 x 47.5 bed")
                h["park"] = [x, y]
        if h.get("clear", 0.15) > h.get("safe", 0.75):
            raise ValueError("clear above safe")
    v, _, _ = self.store.save_recipe(doc, rec)
    return dict(version=v, heights=rec.get("cam", {}).get("heights"))


@write
def cam_nc_program(self, doc, name, ops=None, remove=False):
    """an NC PROGRAM: a named group of ops published on its own (Fusion's NC Program) - e.g. 'Side A' and 'Side B', or the V-carve
    for a second blank; remove=True drops the group (no op changes)"""
    rec = self.store.recipe(doc)
    g = rec.setdefault("cam", {}).setdefault("nc_programs", {})
    ops = _ids(ops)
    if _yes(remove):
        g.pop(name, None)
    else:
        if not ops:
            raise ValueError("the ops of the NC program")
        for oid in ops:
            _op(rec, oid)
        g[str(name)] = list(ops)
    v, _, _ = self.store.save_recipe(doc, rec)
    return dict(version=v, nc_programs=g)


@write
def cam_nc_publish(self, doc, name, folder):
    """publish ONE NC program (its ops' programs, every one green; the rest of the job need not be) with its READ FIRST - to a River /
    TEST folder, never the stick"""
    from .vector import workspace as W
    rec = self.store.recipe(doc)
    ops = rec.get("cam", {}).get("nc_programs", {}).get(name)
    if not ops:
        raise KeyError(f"no NC program {name!r}")
    dest = _no_stick(folder)

    def planner(cozy, d):
        pl = W.plan(cozy, d)
        keep = []
        for s in pl["setups"]:
            ps = []
            for p in s["programs"]:
                if p.get("parts"):                            # a merged program only when ALL its parts are in the group
                    if all(x.split("/")[0] in ops for x in p["parts"]):
                        ps.append(p)
                elif p["op"] in ops:
                    whole = p.get("merged_into") and any(q["id"] == p["merged_into"] and all(x.split("/")[0] in ops for x in q["parts"])
                                                         for q in s["programs"])
                    ps.append(p if whole else {k: v for k, v in p.items() if k != "merged_into"})   # a part alone: published itself
            if ps:
                keep.append(dict(s, programs=ps))
        if not keep:
            raise ValueError(f"NC program {name}: none of its ops has a program")
        return dict(pl, setups=keep)
    return W.publish(self, doc, os.path.join(dest, "NC") if not dest.rstrip("\\/").endswith("NC") else dest, planner=planner)


# ================================================================================================ CHECK
HOLDER = dict(nut_dia=1.378, spindle_dia=3.15, nut_len=0.75, stick_extra=0.25, clamp_height=1.0, screw_height=0.15,
              standin_fields=("nut_dia", "stick_extra", "clamp_height", "screw_height"),   # T19: unmeasured stand-ins
              note="ER20 collet nut 35 mm, 80 mm spindle (the tilted-leaf defaults); stick-out = the flute + 1/4 shank showing; toe clamps "
                   "1 in tall, screw heads 0.15 - Joe to confirm")

# T26: the sim holder fields are stand-ins (T19). Name the ones still in force (not replaced by a measured
# override) so a program judged with a stand-in holder cannot read all_pass silently.
_SIM_STANDIN_KEYS = dict(nut_dia="sim_holder_nut_dia", stick_extra="sim_holder_stick_extra",
                         clamp_height="sim_holder_clamp_height", screw_height="sim_holder_screw_height")


def _holder_standins(holder_override=None):
    from .vector import standins as _SI
    over = set(holder_override or {})
    used = [f for f in HOLDER.get("standin_fields", ()) if f not in over and f in _SIM_STANDIN_KEYS]
    return _SI.note(*[_SIM_STANDIN_KEYS[f] for f in used]) if used else []


def _wood_for(self, doc, program):
    from . import mfg_api as M
    from .vector import workspace as W
    st = W.load_state(self, doc)
    rec = st.get(program)
    f = M._wood_file(rec)
    if f is None:
        raise FileNotFoundError(f"{program} has no simulated wood yet - generate it")
    d = np.load(f)
    return d, f, rec


def resolved_holder(mach, holder=None):
    """The holder the machine simulation judges against: the machine record's own collet-nut size
    (cozy/vector/holder_profile: the measured Cash nut, else the flagged 1.378 in stand-in), with a
    caller 'holder' override applied last. The returned dict carries nut_source and nut_standin so a
    reader can tell a measured nut from an assumed one."""
    from .vector import holder_profile as HP
    hd = dict(HOLDER)
    if holder is None:
        hp = HP.machine_holder(mach)
        hd.update(nut_dia=hp["nut_dia"], nut_source=hp["source"], nut_standin=hp["standin"])
    else:
        hd.update(holder)
    return hd


@read
def cam_machine_sim(self, doc, program=None, holder=None):
    """Simulate with Machine (the parts that matter on a 3-axis gantry): every program's moves inside the machine's travel; the COLLET
    NUT and the spindle never below the simulated wood under them (the bit's stick-out = its flute + the shank showing); never through
    a clamp or screw head at its height. holder overrides the defaults (HOLDER). A picture marks any hit."""
    from . import mfg_api as M
    from .vector import bits as B
    from .vector import workspace as W
    mach = self.shop.machine() or {}
    hd = resolved_holder(mach, holder)
    holder_standins = _holder_standins(holder)          # T26: the stand-in fields still in force
    t = self.vector_tree(doc)
    rec = self.store.recipe(doc)
    trav = mach.get("travel", {})
    st = W.load_state(self, doc)
    progs = [(s, q) for s in t["setups"] for q in s["programs"] if program in (None, q["id"])]
    out, hits_all = [], []
    keep = (rec.get("holddown") or {}).get("keepouts") or []
    kind = (rec.get("holddown") or {}).get("kind")
    for s, q in progs:
        r = st.get(q["id"]) or {}
        f = r.get("file")
        if not f or not os.path.exists(f) or q["light"] == "yellow":
            out.append(dict(program=q["id"], checked=False, why="not generated"))
            continue
        b = B.bit(q["tool"])
        stick = float(b.get("reach") or b["flute"]) + hd["stick_extra"]
        nr, sr = hd["nut_dia"] / 2.0, hd["spindle_dia"] / 2.0
        try:
            d, wf, _ = _wood_for(self, doc, q["id"])
            Zw = np.where(np.isfinite(d["z"]), d["z"], 0.0).astype(np.float32)
            wx0, wy0, wres = float(d["x0"]), float(d["y0"]), float(d["res"])
        except FileNotFoundError:
            Zw = None
        pts = M.parse_nc(f, 10 ** 7)                          # every move (not the view's thinned copy) ...
        xs, ys, zs = [], [], []
        from .vector import cam3d as C3
        for run in pts["runs"]:
            P = C3.dense(np.asarray(run["pts"]).reshape(-1, 3), 0.05)    # ... and points along each move, 0.05 apart
            xs.append(P[:, 0]); ys.append(P[:, 1]); zs.append(P[:, 2])
        X, Y, Zp = np.concatenate(xs), np.concatenate(ys), np.concatenate(zs)
        probs = []
        if X.min() < -0.001 or Y.min() < -0.001 or X.max() > trav.get("x", 48) or Y.max() > trav.get("y", 48):
            probs.append(f"moves reach X {X.min():.3f} .. {X.max():.3f}, Y {Y.min():.3f} .. {Y.max():.3f} - past the travel "
                         f"{trav.get('x')} x {trav.get('y')}")
        hits = []
        if Zw is not None:
            from scipy import ndimage
            k_ = max(1, int(math.ceil(0.04 / wres)))            # the nut and the spindle are big: judge them on a 0.04 in grid
            ny_, nx_ = int(math.ceil(Zw.shape[0] / k_)), int(math.ceil(Zw.shape[1] / k_))
            Zp_ = np.full((ny_ * k_, nx_ * k_), -9.0, np.float32)
            Zp_[:Zw.shape[0], :Zw.shape[1]] = Zw
            Zc = Zp_.reshape(ny_, k_, nx_, k_).max(axis=(1, 3))      # the highest wood in each coarse cell (never lower than it is)
            cres = wres * k_
            n_ = int(math.ceil(sr / cres)) + 1
            yy, xx = np.mgrid[-n_:n_ + 1, -n_:n_ + 1] * cres
            rr = np.hypot(xx, yy)
            top_nut = ndimage.maximum_filter(Zc, footprint=rr <= nr + cres)
            top_sp = ndimage.maximum_filter(Zc, footprint=rr <= sr + cres)
            ii = np.clip(np.floor((Y - wy0) / cres).astype(int), 0, Zc.shape[0] - 1)
            jj = np.clip(np.floor((X - wx0) / cres).astype(int), 0, Zc.shape[1] - 1)
            nut_bottom = Zp + stick
            sp_bottom = Zp + stick + hd["nut_len"]
            bad_nut = nut_bottom < top_nut[ii, jj] - 0.002
            bad_sp = sp_bottom < top_sp[ii, jj] - 0.002
            if bad_nut.any():
                k = int(np.argmax(top_nut[ii, jj] - nut_bottom))
                probs.append(f"the collet nut reaches {float(top_nut[ii, jj][k] - nut_bottom[k]):.3f} into the wood at X {X[k]:.3f} Y {Y[k]:.3f} "
                             f"(T{q['tool']} sticks out {stick:.3f}) - a longer bit, or less depth")
                hits += [(float(X[i]), float(Y[i])) for i in np.nonzero(bad_nut)[0][::max(1, int(bad_nut.sum() // 200))]]
            if bad_sp.any():
                k = int(np.argmax(top_sp[ii, jj] - sp_bottom))
                probs.append(f"the spindle reaches into the wood at X {X[k]:.3f} Y {Y[k]:.3f}")
        for kk in keep:
            hgt = hd["clamp_height"] if kind == "clamps" else hd["screw_height"] if kind == "screws" else 0.0
            if hgt <= 0:
                continue
            if kk["type"] == "circle":
                dd = np.hypot(X - kk["x"], Y - kk["y"]) - kk["r"]
            else:
                x0_, y0_, x1_, y1_ = kk["rect"]
                dd = np.hypot(np.maximum(np.maximum(x0_ - X, X - x1_), 0), np.maximum(np.maximum(y0_ - Y, Y - y1_), 0))
            low = (dd < nr) & (Zp + stick < hgt)
            if low.any():
                k = int(np.nonzero(low)[0][0])
                probs.append(f"the collet nut passes over {kk.get('name', 'a hold-down')} at Z {Zp[k]:.3f} (it stands {hgt} tall)")
                hits.append((float(X[k]), float(Y[k])))
        hits_all += hits
        out.append(dict(program=q["id"], checked=True, pass_=not probs, problems=probs, stick_out=round(stick, 3),
                        extents=[round(float(X.min()), 3), round(float(Y.min()), 3), round(float(X.max()), 3), round(float(Y.max()), 3)],
                        lowest=round(float(Zp.min()), 4)))
    pic = None
    if progs:
        pic = self.store.p(doc, "cam", "vector", "machine_sim.png")
        _machine_picture(self, doc, rec, progs, st, hits_all, pic)
    checked = [o for o in out if o.get("checked")]
    return dict(doc=doc, holder=hd, programs=out, standins=holder_standins,
                all_pass=bool(checked) and all(o["pass_"] for o in checked) and not holder_standins, picture=pic,
                travel=trav)


def _machine_picture(self, doc, rec, progs, st, hits, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    stk = rec["stock"]
    fig, ax = plt.subplots(figsize=(7, 7), dpi=110)
    ax.add_patch(Rectangle((0, 0), 47.5, 47.5, fill=False, ec="#888", lw=1))
    ax.add_patch(Rectangle((stk["x"], stk["y"]), stk["w"], stk["h"], fc="#d9b38c", ec="#7a5230"))
    for kk in (rec.get("holddown") or {}).get("keepouts") or []:
        if kk["type"] == "circle":
            ax.add_patch(plt.Circle((kk["x"], kk["y"]), kk["r"], fc="#555", alpha=0.7))
        else:
            x0, y0, x1, y1 = kk["rect"]
            ax.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, fc="#555", alpha=0.5))
    from . import mfg_api as M
    for s, q in progs:
        f = (st.get(q["id"]) or {}).get("file")
        if f and os.path.exists(f):
            for run in M.parse_nc(f, 40000)["runs"]:
                P = np.asarray(run["pts"]).reshape(-1, 3)
                ax.plot(P[:, 0], P[:, 1], lw=0.3, color="#1f77b4" if not run["rapid"] else "#bbb")
    if hits:
        H = np.asarray(hits)
        ax.plot(H[:, 0], H[:, 1], "x", color="red", ms=6)
    ax.set_xlim(-1, 48.5)
    ax.set_ylim(-1, 48.5)
    ax.set_aspect("equal")
    ax.set_title(f"{doc} - machine check ({'HITS' if hits else 'clear'})", fontsize=10)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def _job_target(self, doc, rec):
    """the job's 3D target in G54 (the model), or None"""
    from .vector import relief_cam as RC
    m = rec.get("model")
    if not m:
        return None
    st = rec["stock"]
    return RC.load(self.store.p(doc, *m["file"].split("/")), st["x"], st["y"], None)


def _machined_zone(self, doc, rec):
    """the union of the 3D ops' boundaries (G54), shrunk by their bit radius (what they can reach), or None"""
    from shapely.ops import unary_union
    from .vector import bits as B
    from .vector import cam_ops as CO
    from .vector import geom as G
    from .vector import workspace as W
    zs = []
    for s in W.plan(self, doc)["setups"]:
        for p in s["programs"]:
            if p["kind"] in CO.KINDS3D or p["kind"] == "relief":
                reg = G.regions(p["vectors"]) if p.get("vectors") else None
                if reg is None or reg.is_empty:
                    st = rec["stock"]
                    reg = G.Polygon([(st["x"], st["y"]), (st["x"] + st["w"], st["y"]), (st["x"] + st["w"], st["y"] + st["h"]), (st["x"], st["y"] + st["h"])])
                zs.append(reg.buffer(-B.bit(p["tool"])["dia"] / 2.0))
    return unary_union(zs) if zs else None


@read
def cam_sim_compare(self, doc, program=None):
    """the simulated wood after a program (default the last green one) against the job's MODEL: wood left over it (mean / max / % over
    1/64), any gouge into it, and a colour picture (blue = left, red = gouged)"""
    from scipy import ndimage
    from .vector import workspace as W
    rec = self.store.recipe(doc)
    tgt = _job_target(self, doc, rec)
    if tgt is None:
        raise ValueError("the job has no Manufacturing Model to compare with (SETUP > Manufacturing Model)")
    t = self.vector_tree(doc)
    progs = [q for s in t["setups"] for q in s["programs"]]
    if program is None:
        green = [q for q in progs if q["light"] == "green"]
        if not green:
            raise FileNotFoundError("no green program yet - generate first")
        program = green[-1]["id"]
    d, wf, _ = _wood_for(self, doc, program)
    Zw = np.where(np.isfinite(d["z"]), d["z"], 0.0).astype(float)
    x0, y0, res = float(d["x0"]), float(d["y0"]), float(d["res"])
    Zt, tx0, ty0, tres = tgt
    ny, nx = Zw.shape
    Xg, Yg = np.meshgrid(x0 + np.arange(nx) * res, y0 + np.arange(ny) * res)
    T_ = ndimage.map_coordinates(Zt, [(Yg - ty0) / tres, (Xg - tx0) / tres], order=1, mode="constant", cval=np.nan)
    st = rec["stock"]
    on = np.isfinite(T_) & (Xg >= st["x"]) & (Xg <= st["x"] + st["w"]) & (Yg >= st["y"]) & (Yg <= st["y"] + st["h"])
    zone = _machined_zone(self, doc, rec)                          # only where the 3D ops work (inside their boundaries)
    if zone is not None and not zone.is_empty:
        from shapely import contains_xy
        on &= contains_xy(zone, Xg, Yg)
    dz = np.where(on, Zw - T_, np.nan)
    tol = max(0.003, 1.5 * max(res, tres))
    left = np.nan_to_num(np.maximum(dz, 0), nan=0)
    gouge = np.nan_to_num(np.maximum(-dz, 0), nan=0)
    stats = dict(program=program, mean_left_in=round(float(np.nanmean(np.maximum(dz, 0))), 4), max_left_in=round(float(left.max()), 4),
                 pct_over_1_64=round(float(np.mean(left[on] > 1 / 64) * 100), 2), max_gouge_in=round(float(gouge.max()), 4),
                 gouge_tolerance_in=round(tol, 4), pass_=bool(gouge.max() <= tol))
    pic = self.store.p(doc, "cam", "vector", f"compare_{program.replace('/', '_')}.png")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(7, 7 * ny / max(nx, 1) + 0.8), dpi=110)
    v = max(0.03, float(np.nanpercentile(np.abs(dz[on]), 99)) if on.any() else 0.03)
    im = ax.imshow(np.where(on, -dz, np.nan), origin="lower", cmap="coolwarm", vmin=-v, vmax=v, extent=[x0, x0 + nx * res, y0, y0 + ny * res])
    fig.colorbar(im, ax=ax, label="in (blue = wood left, red = below the model)")
    ax.set_title(f"{doc} after {program}: {stats['mean_left_in']} mean left, gouge {stats['max_gouge_in']}", fontsize=9)
    fig.tight_layout()
    fig.savefig(pic)
    plt.close(fig)
    stats["picture"] = pic
    return stats


@read
def cam_save_sim(self, doc, program, path=None):
    """the simulated wood after a program as a closed STL (top surface + sides + bottom, inches) - to look at, compare or keep"""
    d, wf, _ = _wood_for(self, doc, program)
    Z = np.where(np.isfinite(d["z"]), d["z"], 0.0).astype(np.float64)
    x0, y0, res = float(d["x0"]), float(d["y0"]), float(d["res"])
    rec = self.store.recipe(doc)
    T = float(rec["stock"]["t"])
    step = max(1, int(math.ceil(math.sqrt(Z.size / 1.0e6))))
    Z = Z[::step, ::step]
    res *= step
    ny, nx = Z.shape
    xs, ys = x0 + np.arange(nx) * res, y0 + np.arange(ny) * res
    X, Y = np.meshgrid(xs, ys)
    top = np.c_[X.ravel(), Y.ravel(), Z.ravel()]
    bot = np.c_[X.ravel(), Y.ravel(), np.full(Z.size, -T)]
    V = np.vstack([top, bot])
    idx = np.arange(Z.size).reshape(ny, nx)
    a, b, c, e = idx[:-1, :-1].ravel(), idx[:-1, 1:].ravel(), idx[1:, :-1].ravel(), idx[1:, 1:].ravel()
    F = [np.c_[a, b, e], np.c_[a, e, c]]                                  # top (up)
    o = Z.size
    F += [np.c_[a + o, e + o, b + o], np.c_[a + o, c + o, e + o]]         # bottom (down)
    for line in (idx[0, :], idx[:, -1], idx[-1, ::-1], idx[::-1, 0]):     # the four sides
        p, q = line[:-1], line[1:]
        F += [np.c_[p, p + o, q], np.c_[q, p + o, q + o]]
    F = np.vstack(F)
    out = _no_stick(path) if path else self.store.p(doc, "cam", "vector", f"simulated_{program.replace('/', '_')}.stl")
    import trimesh
    m = trimesh.Trimesh(vertices=V, faces=F, process=False)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    m.export(out)
    return dict(program=program, stl=out, triangles=int(len(F)), cell_in=round(res, 4), watertight=bool(m.is_watertight))


@read
def cam_setup_sheet(self, doc, folder=None):
    """the SETUP SHEET (Fusion's setup sheet, the shop's way): one printable page (10 pt+) - the blank, where it sits, the zero, the
    hold-down, the heights, every setup's programs in order with the bit, feeds, depths, time and light, the helper's Why lines, the
    pictures and the inspection plan. HTML (+ the pictures beside it) in the job's folder, or in `folder` (never the stick)"""
    import html
    t = self.vector_tree(doc)
    rec = self.store.recipe(doc)
    out = _no_stick(folder) if folder else self.store.p(doc, "cam", "setup_sheet")
    os.makedirs(out, exist_ok=True)
    st = rec["stock"]
    from .units import frac
    hd = rec.get("holddown") or {}
    hts = rec.get("cam", {}).get("heights") or {}
    E = html.escape
    rows = []
    total = 0.0
    pics = []
    for si, s in enumerate(t["setups"], 1):
        rows.append(f"<h2>Setup {si}: {E(s.get('label', ''))}</h2><p><b>Zero:</b> {E(s.get('zero', ''))}<br><b>Setup:</b> {E(s.get('setup', ''))}</p>")
        rows.append("<table><tr><th>#</th><th>Program</th><th>Bit</th><th>Feed / plunge</th><th>Depth / pass</th><th>Stepover</th>"
                    "<th>Min</th><th>Light</th></tr>")
        for k, q in enumerate(s["programs"], 1):
            se = q["settings"]
            mins = q.get("masso_min") or 0
            total += mins or 0
            dep = se.get("depth", se.get("max_depth", se.get("cut_depth", "")))
            fp = f"{se.get('feed', '')} / {se.get('plunge', '')}"
            ra = se.get("ramp_angle")                       # T43: a SLOT program ramps down its own line and never plunges
            if q.get("kind") == "slot" and ra:
                fp = f"{se.get('feed', '')} (ramps {float(ra):g} deg) / no plunge"
            rows.append(f"<tr><td>{k}</td><td>{E(q['file'])}</td><td>T{q['tool']} {E(q['bit'])}</td><td>{fp}</td>"
                        f"<td>{dep} / {se.get('depth_per_pass', '')}</td><td>{se.get('stepover', '')}</td><td>{mins:.1f}</td>"
                        f"<td class='{q['light']}'>{q['light']}</td></tr>")
            if q.get("picture") and os.path.exists(q["picture"]):
                dst = os.path.join(out, f"s{si}_{k}.png")
                shutil.copy2(q["picture"], dst)
                pics.append((q["file"], os.path.basename(dst)))
        rows.append("</table>")
        for q in s["programs"]:
            why = "; ".join(f"<b>{E(kk)}</b> {E(str(vv))}" for kk, vv in (q.get("why") or {}).items())
            rows.append(f"<p class='why'><b>{E(q['label'])}:</b> {why}</p>")
    try:
        insp = self.inspect_plan(doc)["features"]
    except Exception:                                                # noqa: BLE001 - a job without measurable features
        insp = []
    ins = "".join(f"<tr><td>{E(f['feature'])}</td><td>{E(f['what'])}</td><td>{f['nominal']}</td><td>-{f['tol_minus']} / +{f['tol_plus']}</td>"
                  f"<td>{f.get('measured', '')}</td><td>{f.get('result', '')}</td></tr>" for f in insp)
    if rec.get("rotary"):                                            # R1 11-17: a rotary job is not a flat board on the bed (vector/rotary.blank)
        from .vector import rotary as _RW
        blank_p = ("<p>" + "<br>".join(E(x).replace("**", "") for x in _RW.blank(rec["rotary"], rec.get("material", "pine"))["sheet"])
                   + f"<br><b>Machine time:</b> {total:.1f} min (Masso estimate).</p>")
    else:
        blank_p = f"""<p><b>Blank:</b> {frac(st['w'])} x {frac(st['h'])} x {frac(st['t'])} {E(rec.get('material', 'pine'))}, front-left corner {st['x']:g} , {st['y']:g} off the fences
(2x3x4 block). <b>Hold-down:</b> {E(str(hd.get('kind', 'screws')))} ({len(hd.get('points') or [])} points). <b>Heights:</b> safe {hts.get('safe', 0.75)},
clear {hts.get('clear', 0.15)}{', park ' + str(hts['park']) if hts.get('park') else ''}. <b>Machine time:</b> {total:.1f} min (Masso estimate).</p>"""
    body = f"""<!doctype html><html><head><meta charset="utf-8"><title>{E(doc)} setup sheet</title>
<style>body{{font-family:Segoe UI,Arial,sans-serif;font-size:11pt;color:#111;margin:24px}} h1{{font-size:18pt}} h2{{font-size:13pt;margin-top:18px}}
table{{border-collapse:collapse;width:100%;font-size:10pt}} td,th{{border:1px solid #999;padding:3px 5px;text-align:left}} th{{background:#eee}}
.green{{background:#c9f0c9}} .yellow{{background:#fff1b3}} .red{{background:#f6c0c0}} .why{{font-size:10pt;color:#333}} img{{max-width:48%;margin:4px}}</style></head><body>
<h1>{E(doc)} - SETUP SHEET</h1><p>{_RD.job_date()} - Bois D'Arc Design. FIRST RUN: AIR PASS, THEN PINE.</p>
{blank_p}
{''.join(rows)}
<h2>Inspection</h2><table><tr><th>Feature</th><th>What</th><th>Nominal</th><th>Tolerance</th><th>Measured</th><th>Result</th></tr>{ins}</table>
<h2>Pictures</h2>{''.join(f'<figure style="display:inline-block;width:48%"><img src="{p}" style="max-width:100%"><figcaption>{E(n)}</figcaption></figure>' for n, p in pics)}
</body></html>"""
    path = os.path.join(out, f"{doc} Setup Sheet.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(body)
    return dict(sheet=path, programs=sum(len(s["programs"]) for s in t["setups"]), minutes=round(total, 1), pictures=len(pics))


# ================================================================================================ MANAGE
def _joe_only(self, what):
    if self.caller != "Joe":
        raise PermissionError(f"{what} is Joe's (measured / set by him at the machine); others propose it")


def tool_add(self, number, shape, dia, flute, label, angle=None, ball_r=None, taper=None, rpm=18000, reach=None, source="Joe measured"):
    """add a bit Joe MEASURED to the CAM's bits (shopdata/tools_custom.json): T number 11 .. 100 not already a proven shop bit; shape
    flat | ball | v | tapered_ball; dia, flute (and reach, angle for a V, ball_r + taper for a tapered ball) in inches. The helper never
    picks it on its own - Joe chooses it on an op."""
    from .vector import bits as B
    _joe_only(self, "a bit's geometry")
    n = int(number)
    if not 11 <= n <= 100:
        raise ValueError("T11 .. T100 (T1 - T10 are the shop's packet numbers; the Masso takes T1 - T100)")
    if n in B.BUILTIN:
        raise ValueError(f"T{n} is a proven shop bit ({B.BUILTIN[n]['label']}) - it stays as it is")
    if shape not in ("flat", "ball", "v", "tapered_ball"):
        raise ValueError("shape: flat, ball, v or tapered_ball")
    d, fl = _num(dia), _num(flute)
    if d is None or fl is None:
        raise ValueError("dia and flute (inches)")
    if not 0.03 <= d <= 2.5 or not 0.05 <= fl <= 4.0:
        raise ValueError("dia 0.03 .. 2.5 in, flute 0.05 .. 4 in")
    e = dict(shape=shape, dia=d, flute=fl, rpm=int(rpm), label=str(label), source=f"{source} {_RD.job_day().isoformat()}")
    if _num(reach) is not None:
        e["reach"] = _num(reach)
    if shape == "v":
        if _num(angle) is None or not 10 <= _num(angle) <= 150:
            raise ValueError("a V-bit needs its included angle (10 .. 150 deg)")
        e["angle"] = _num(angle)
    if shape == "tapered_ball":
        if _num(ball_r) is None or _num(taper) is None:
            raise ValueError("a tapered ball needs ball_r and taper (deg)")
        e.update(ball_r=_num(ball_r), taper=_num(taper))
    return B.save_custom(n, e)


def tool_remove(self, number):
    """take a bit Joe added out of the CAM's bits (a proven shop bit cannot be removed)"""
    from .vector import bits as B
    _joe_only(self, "removing a bit")
    return B.remove_custom(int(number))


def _ctl_path(self):
    return os.path.join(self.shop.root, "tool_controllers.json")


def tool_controllers(self):
    """the named tool controllers: a bit + its feeds, ready to put on an op"""
    return SF.load_json(_ctl_path(self), {})


def tool_controller_save(self, name, tool, feed, plunge, depth_per_pass=None, stepover=None, note=None):
    from .vector import bits as B
    B.bit(int(tool))
    name = str(name).strip()
    if not name:
        raise ValueError("a name")
    f, pl = float(feed), float(plunge)
    if not (1 <= f <= 600 and 1 <= pl <= 300):
        raise ValueError("feed 1 .. 600, plunge 1 .. 300 ipm")
    from .units import parse
    with SF.held(_ctl_path(self)):                                # T3d: another engine's controller is not lost
        c = tool_controllers(self)
        c[name] = dict(tool=int(tool), feed=f, plunge=pl, **({"depth_per_pass": parse(depth_per_pass)} if depth_per_pass else {}),
                       **({"stepover": float(stepover)} if stepover else {}), **({"note": str(note)} if note else {}))
        SF.save_json(_ctl_path(self), c)
    return dict(saved=name, controller=c[name])


def tool_controller_remove(self, name):
    with SF.held(_ctl_path(self)):                                # T3d
        c = tool_controllers(self)
        if name not in c:
            raise KeyError(f"no tool controller {name!r}")
        c.pop(name)
        SF.save_json(_ctl_path(self), c)
    return dict(removed=name)


@write
def tool_controller_apply(self, doc, op_id, name):
    """put a tool controller on an op: its bit and feeds become Joe's values on that op (each with a Why that names the controller)"""
    c = tool_controllers(self).get(name)
    if c is None:
        raise KeyError(f"no tool controller {name!r}")
    done = []
    for k in ("tool", "feed", "plunge", "depth_per_pass", "stepover"):
        if c.get(k) is not None:
            self.vector_set(doc, op_id, k, c[k])
            done.append(k)
    return dict(op=op_id, controller=name, set=done)


MACHINE_EDIT = {"travel.x": (10, 60), "travel.y": (10, 60), "travel.z": (2, 12), "cutting_area.x": (10, 60), "cutting_area.y": (10, 60),
                "spindle.max_rpm": (6000, 30000), "rapids_ipm.x": (50, 1500), "rapids_ipm.y": (50, 1500), "rapids_ipm.z": (20, 800),
                "max_feed_ipm.x": (20, 1500), "max_feed_ipm.y": (20, 1500), "max_feed_ipm.z": (10, 800), "accel_in_s2": (1, 200),
                "tool_change.position_machine_in.x": (0, 60), "tool_change.position_machine_in.y": (0, 60)}


def machine_profile(self, mid="onefinity_elite_foreman_masso_g3"):
    """the machine profile the posts, CozyCheck and the time estimates use, and which values may be edited here"""
    return dict(machine=self.shop.machine(mid), editable={k: list(v) for k, v in MACHINE_EDIT.items()})


# A travel, a cutting area, and the tool-change spot are inches. A speed, an rpm, and an accel stay numbers.
_MACHINE_INCHES = {"travel.x", "travel.y", "travel.z", "cutting_area.x", "cutting_area.y",
                   "tool_change.position_machine_in.x", "tool_change.position_machine_in.y"}


def machine_set(self, key, value, mid="onefinity_elite_foreman_masso_g3"):
    """change one machine value (range-checked; the old one kept in the profile's history).
    A travel, a cutting area, and a tool-change spot are inches (47-1/2). A speed and an rpm stay numbers."""
    _joe_only(self, "the machine profile")
    if key not in MACHINE_EDIT:
        raise ValueError(f"{key}: editable are {sorted(MACHINE_EDIT)}")
    lo, hi = MACHINE_EDIT[key]
    from .units import parse
    v = parse(value) if key in _MACHINE_INCHES else float(value)
    if not lo <= v <= hi:
        raise ValueError(f"{key} = {v}: {lo} .. {hi}")
    path = os.path.join(self.shop.root, "machines", f"{mid}.json")
    return _machine_set(self, path, key, v)


def _machine_set(self, path, key, v):
    with SF.held(path):                                           # T3d: the machine's read - change - write for this writer alone
        return _machine_set_held(self, path, key, v)


def _machine_set_held(self, path, key, v):
    m = SF.load_json(path)
    cur = m
    parts = key.split(".")
    for p in parts[:-1]:
        cur = cur.setdefault(p, {})
    old = cur.get(parts[-1])
    cur[parts[-1]] = v
    m.setdefault("history", []).append(dict(key=key, old=old, new=v, who=self.caller, time=time.strftime("%Y-%m-%d %H:%M:%S")))
    m["version"] = int(m.get("version", 1)) + 1
    SF.save_json(path, m)
    return dict(key=key, old=old, new=v, version=m["version"])


# ================================================================================================ INSPECT
TOL = 1 / 64


@read
def inspect_plan(self, doc):
    """every feature worth measuring, from the ops: pocket / dado / adaptive depths, the cut-out's outline size, hole diameters, V depths
    - nominal and tolerance (1/64 unless the op says), with Joe's recorded measurement and in / out"""
    from .vector import cam_ops as CO
    from .vector import job as J
    from .vector import workspace as W
    rec = self.store.recipe(doc)
    meas = rec.get("cam", {}).get("inspection", {})
    feats = []
    pl = W.plan(self, doc)
    seen = set()
    for s in pl["setups"]:
        for p in s["programs"]:
            if p["op"] in seen or p.get("kind") == "merged":
                continue
            seen.add(p["op"])
            e, k = p["eff"], p["kind"]
            if k in ("pocket", "dado", "adaptive", "bore") and e.get("depth") is not None and e["depth"] < float(rec["stock"]["t"]):
                feats.append(dict(feature=f"{p['op']} depth", what=f"{p['label']}: depth from the top", nominal=round(e["depth"], 4),
                                  tol_minus=TOL, tol_plus=TOL))
            if k == "profile":
                vs = p["vectors"]
                if vs:
                    from .vector import geom as G
                    x0, y0, x1, y1 = G.bbox(vs)
                    feats.append(dict(feature=f"{p['op']} size", what=f"{p['label']}: outline {e.get('side', 'outside')} (w x h)",
                                      nominal=f"{round(x1 - x0, 4)} x {round(y1 - y0, 4)}", tol_minus=TOL, tol_plus=TOL))
            if k in ("bore", "drill"):
                for x, y, r in CO.circles_of(p["vectors"])[:6]:
                    feats.append(dict(feature=f"{p['op']} hole {x - rec['stock']['x']:.2f},{y - rec['stock']['y']:.2f}",
                                      what=f"{p['label']}: hole diameter", nominal=round(2 * r, 4), tol_minus=0.0, tol_plus=0.005))
            if k in ("vcarve", "inlay") and e.get("max_depth") is not None:
                feats.append(dict(feature=f"{p['op']} V depth", what=f"{p['label']}: deepest V", nominal=round(e["max_depth"], 4), tol_minus=TOL,
                                  tol_plus=TOL))
    for f in feats:
        m = meas.get(f["feature"])
        if m:
            f.update(measured=m["measured"], result=m["result"], when=m.get("time"))
    return dict(doc=doc, features=feats, recorded=len(meas))


@write
def inspect_record(self, doc, feature, measured, note=None):
    """Manual Inspection: Joe's measurement of a feature (a number, a fraction, or 'w x h') -> in / out of tolerance, kept in the job"""
    from .units import parse
    plan_ = {f["feature"]: f for f in self.inspect_plan(doc)["features"]}
    if feature not in plan_:
        raise KeyError(f"no feature {feature!r} (the plan lists {sorted(plan_)})")
    f = plan_[feature]
    if isinstance(f["nominal"], str):
        got = [float(parse(x.strip())) for x in str(measured).lower().split("x")]
        nom = [float(x) for x in f["nominal"].split(" x ")]
        if len(got) != len(nom):
            raise ValueError(f"measure both: w x h (nominal {f['nominal']})")
        ok = all(-f["tol_minus"] - 1e-9 <= g - n <= f["tol_plus"] + 1e-9 for g, n in zip(got, nom))
        val = " x ".join(f"{g:.4f}" for g in got)
    else:
        g = float(parse(measured)) if isinstance(measured, str) else float(measured)
        ok = -f["tol_minus"] - 1e-9 <= g - f["nominal"] <= f["tol_plus"] + 1e-9
        val = round(g, 4)
    rec = self.store.recipe(doc)
    rec.setdefault("cam", {}).setdefault("inspection", {})[feature] = dict(measured=val, result="in" if ok else "OUT", note=note,
                                                                           time=time.strftime("%Y-%m-%d %H:%M:%S"), who=self.caller)
    v, _, _ = self.store.save_recipe(doc, rec)
    return dict(version=v, feature=feature, measured=val, nominal=f["nominal"], result="in" if ok else "OUT")


# ------------------------------------------------------------------------------------------------ the window's flat forms
def _ids(v):
    """op / object ids from a list or the window's "op1, op2" text"""
    if v is None:
        return None
    if isinstance(v, str):
        return [x.strip() for x in v.replace(";", ",").split(",") if x.strip()]
    return [str(x) for x in v]


def _num(v):
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    from .units import parse
    return float(parse(v)) if isinstance(v, str) else float(v)


def _yes(v):
    return v in (True, "true", "yes", "1", "on")


@write
def cam_pattern(self, doc, op_id, kind="linear", nx=None, ny=None, dx=None, dy=None, n=None, angle=None, cx=None, cy=None, off=False):
    """Toolpath Pattern / Path Array: the op's geometry repeated - linear / grid (nx x ny, dx / dy apart) or circular (n copies, angle
    deg apart, about cx, cy on the blank); off=True takes the pattern away"""
    if _yes(off):
        return self.cam_dress(doc, op_id, clear=["pattern"])
    pt = dict(kind=kind)
    for k, v in dict(nx=nx, ny=ny, n=n).items():
        if _num(v) is not None:
            pt[k] = int(_num(v))
    for k, v in dict(dx=dx, dy=dy, angle=angle, cx=cx, cy=cy).items():
        if _num(v) is not None:
            pt[k] = _num(v)
    if kind == "circular" and "n" not in pt:
        raise ValueError("a circular pattern needs n (copies)")
    return self.cam_dress(doc, op_id, pattern=pt)


@write
def cam_transform(self, doc, op_id, dx=None, dy=None, rotate=None, mirror=False, cx=None, cy=None, off=False):
    """Transform Toolpaths: the op's geometry moved (dx, dy), turned (rotate deg about cx, cy) or mirrored left-right; off=True back"""
    if _yes(off):
        return self.cam_dress(doc, op_id, clear=["transform"])
    tr = {k: _num(v) for k, v in dict(dx=dx, dy=dy, rotate=rotate, cx=cx, cy=cy).items() if _num(v) is not None}
    if _yes(mirror):
        tr["mirror"] = True
    if not ({"dx", "dy", "rotate", "mirror"} & set(tr)):
        raise ValueError("give dx / dy, rotate or mirror")
    return self.cam_dress(doc, op_id, transform=tr)


@write
def cam_boundary(self, doc, op_id, objects=None, keep="inside", off=False):
    """Trim / Boundary / Selected Vector Boundary: the op's passes clipped to the shape of these objects (keep inside or outside)"""
    if _yes(off):
        return self.cam_dress(doc, op_id, clear=["boundary"])
    ob = _ids(objects)
    if not ob:
        raise ValueError("the objects that bound it")
    return self.cam_dress(doc, op_id, boundary=dict(objects=ob, keep=keep))


@write
def cam_dogbones(self, doc, op_id, on=True):
    """Dogbone dressup: round reliefs in the corners a round bit cannot reach (on=False takes them away)"""
    return self.cam_dress(doc, op_id, dogbones=True) if _yes(on) else self.cam_dress(doc, op_id, clear=["dogbones"])


@write
def cam_z_offset(self, doc, op_id, z=None):
    """Z Depth Offset: every move of the op up (+) or down (-) by z (empty = none)"""
    v = _num(z)
    return self.cam_dress(doc, op_id, z_offset=v) if v else self.cam_dress(doc, op_id, clear=["z_offset"])


@write
def cam_delete_passes(self, doc, op_id, passes=None):
    """Delete Passes: these passes (numbers from cam_passes, "3, 5, 7"; empty = put them all back) left out - the audit says what that leaves"""
    ids = _ids(passes)
    if not ids:
        return self.cam_dress(doc, op_id, clear=["delete_passes"])
    return self.cam_dress(doc, op_id, delete_passes=[int(x) for x in ids])


@write
def cam_entry(self, doc, op_id, x=None, y=None):
    """Move Entry Positions: every closed pass of the op starts at its point nearest (x, y) on the blank (empty = the helper's)"""
    if _num(x) is None or _num(y) is None:
        return self.cam_dress(doc, op_id, clear=["entry"])
    return self.cam_dress(doc, op_id, entry=[_num(x), _num(y)])


@write
def cam_leads(self, doc, op_id, lead_in=None, lead_out=None):
    """Lead In / Out: a profile's passes start / end on a quarter arc of this radius in the waste (0 or empty = none)"""
    li, lo = _num(lead_in) or 0.0, _num(lead_out) or 0.0
    clear = [k for k, v in (("lead_in", li), ("lead_out", lo)) if not v]
    return self.cam_dress(doc, op_id, clear=clear, **{k: v for k, v in (("lead_in", li), ("lead_out", lo)) if v})


# ------------------------------------------------------------------------------------------------ registration
for _fn, _kind in ((tool_add, "shop"), (tool_remove, "shop"), (tool_controllers, "read"), (tool_controller_save, "shop"),
                   (tool_controller_remove, "shop"), (machine_profile, "read"), (machine_set, "shop")):
    _fn.cozy_kind = _kind
    COMMANDS[_fn.__name__] = _fn

for _fn in (cam_pattern, cam_transform, cam_boundary, cam_dogbones, cam_z_offset, cam_delete_passes, cam_entry, cam_leads, mfg_model, cam_rename, cam_duplicate, cam_reorder, cam_folder, cam_dress, cam_merge, cam_unmerge, cam_clear,
            cam_compare, cam_set_many, cam_select_vectors, cam_passes, cam_holes, cam_features, cam_heights, cam_nc_program, cam_nc_publish,
            cam_machine_sim, cam_sim_compare, cam_save_sim, cam_setup_sheet, tool_add, tool_remove, tool_controllers, tool_controller_save,
            tool_controller_remove, tool_controller_apply, machine_profile, machine_set, inspect_plan, inspect_record):
    _attach(_fn)

from . import cam_full_api  # noqa: E402,F401  (CAM full coverage: the later batches register themselves)
from . import two_sided_api  # noqa: E402,F401  (ladder #169 10-23: Lay Part on Blank + two-sided 3D carving, side A then side B)
