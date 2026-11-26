"""BODIES -> FLAT PANELS with their joinery and hardware holes - our own version of what JoinerCAD / MapBoards Pro do (lay a design's
flat parts out in 2D on boards, every joint and hole drawn where the CNC cuts it). No code from either.

A design's parts are stock boxes minus named cuts (boxes and round holes, cozy/parts/*). Each part is laid FLAT: its thinnest stock
dimension becomes Z, its GRAIN axis becomes X on the blank (the board's grain), the third axis Y. Every cut is sorted by where it opens:

  outline   through the whole thickness AND out past an edge (a notch, a finger)        -> part of the cut-out outline
  window    through the whole thickness, inside the part                               -> a through cut (profile inside, or a drill)
  top       opens on the face that lies UP, part depth                                  -> a pocket / drill from the top
  bottom    opens on the face that lies DOWN                                           -> the same from the BOTTOM face (flip setup)
  edge      opens on neither face (an end mortise, a hole into an edge)                -> NOT flat: the folding leaf (listed, not CAM'd)
The face with the most cutting lies UP. Parts are laid out per thickness + species on solid-wood blanks (grain along X) and become
ordinary vector jobs (own audit + CozyCheck); each outline can also go to a nested job as a true shape."""
import math

import numpy as np
from shapely.geometry import Point, Polygon, box as sbox
from shapely.ops import unary_union

AX = {"x": 0, "y": 1, "z": 2}
RUN_OUT = 0.35                 # past an open edge: the 1/4 bit's whole width + 0.1
DOGBONE_BIT = 0.25
JOINT_KINDS = ("dado", "mortise", "groove", "housing", "notch", "finger", "socket", "slot", "rabbet")


def _frame(d):
    """(grain axis, cross axis, thickness axis) of a part definition"""
    st = list(d["stock"])
    t_ax = int(np.argmin(st))
    g = AX.get(d.get("grain") or "", None)
    if g is None or g == t_ax:
        g = max((i for i in range(3) if i != t_ax), key=lambda i: st[i])
    c = next(i for i in range(3) if i not in (g, t_ax))
    return g, c, t_ax


def flatten(d, name="part"):
    """one part definition -> {L, W, T, outline (Polygon, X = grain), features [...], edge [...], top_face}"""
    g, c, t = _frame(d)
    st = d["stock"]
    L, W, T = st[g], st[c], st[t]
    feats = []
    for k in d.get("cuts", []):
        x, y, z, dx, dy, dz = k["box"]
        lo, hi = [x, y, z], [x + dx, y + dy, z + dz]
        t0, t1 = max(lo[t], 0.0), min(hi[t], T)
        if t1 - t0 <= 1e-9:
            continue
        rect = sbox(lo[g], lo[c], hi[g], hi[c])
        shape = rect
        if k.get("cyl"):
            cx, cy, cz, r, h, ax, ay, az = k["cyl"]
            axis = [ax, ay, az]
            if abs(abs(axis[t]) - 1) > 1e-6:                     # a hole not along the thickness: into an edge
                feats.append(dict(name=k["name"], kind=k["kind"], where="edge", why=k.get("why", ""), shape=rect, depth=None, t=(t0, t1)))
                continue
            cen = [cx, cy, cz]
            shape = Point(cen[g], cen[c]).buffer(r, quad_segs=32)
        through = t0 <= 1e-9 and t1 >= T - 1e-9
        inside = sbox(0, 0, L, W).buffer(-1e-6).contains(shape)
        if through:
            where = "window" if inside else "outline"
        elif t1 >= T - 1e-9:
            where = "high"                                       # opens on the thickness axis' HIGH face
        elif t0 <= 1e-9:
            where = "low"
        else:
            where = "edge"
        feats.append(dict(name=k["name"], kind=k["kind"], where=where, why=k.get("why", ""), shape=shape,
                          depth=round(T - t0 if where == "high" else t1 if where == "low" else T, 5), t=(t0, t1),
                          round=bool(k.get("cyl"))))
    vol = {s: sum(f["shape"].area * (f["depth"] or 0) for f in feats if f["where"] == s) for s in ("high", "low")}
    up = "high" if vol["high"] >= vol["low"] else "low"
    if up == "low":                                              # the low face lies up: seen from above, the cross axis runs the other way
        from shapely import affinity
        for f in feats:
            f["shape"] = affinity.scale(f["shape"], 1.0, -1.0, origin=(0, W / 2.0))
    for f in feats:                                              # a cut that reaches an edge runs OUT past it: square at the mouth
        if not f.get("round"):
            x0, y0, x1, y1 = f["shape"].bounds
            e = RUN_OUT
            f["shape"] = sbox(x0 - e if x0 <= 1e-6 else x0, y0 - e if y0 <= 1e-6 else y0, x1 + e if x1 >= L - 1e-6 else x1,
                              y1 + e if y1 >= W - 1e-6 else y1)
            if f["kind"] in JOINT_KINDS and f["where"] in ("high", "low", "window", "outline"):
                from ..vector import extras as X                 # square boards meet these corners: dogbone them (Nifty Dogbone's job)
                f["shape"] = X.dogbones(f["shape"], DOGBONE_BIT, "inside")
                f["dogboned"] = True
    out = sbox(0, 0, L, W)
    for f in feats:
        if f["where"] == "outline":
            out = out.difference(f["shape"])
        f["face"] = "top" if f["where"] == up else "bottom" if f["where"] in ("high", "low") else None
    if out.geom_type != "Polygon":
        out = max(getattr(out, "geoms", [out]), key=lambda p: p.area)
    return dict(name=name, L=round(L, 5), W=round(W, 5), T=round(T, 5), grain_axis="xyz"[g], up=("+" if up == "high" else "-") + "xyz"[t],
                outline=out, features=feats, edge=[f for f in feats if f["where"] == "edge"])


def design_parts(design):
    """every wood part definition of a built Design (cozy.model.design) flattened, with its qty and species"""
    q = design.qty()
    out = []
    for key, d in design.defs.items():
        if d["kind"] != "part" or not q.get(key):
            continue
        f = flatten(d["data"], d["shop"]["cutname"])
        f.update(key=key, qty=int(q[key]), species=d["shop"]["species"], setup=d["shop"].get("setup", "flat"))
        out.append(f)
    return out


def pack(items, max_w=43.5, max_h=43.5, gap=0.75, margin=0.75):
    """items [{L, W, ...}] -> blanks [[(item, x, y)], ...] (shelf rows, biggest first; a new blank when one is full)"""
    blanks, cur, x, y, row_h = [], [], margin, margin, 0.0
    for it in sorted(items, key=lambda i: (-i["W"], -i["L"])):
        if it["L"] + 2 * margin > max_w or it["W"] + 2 * margin > max_h:
            raise ValueError(f"{it['name']} {it['L']:g} x {it['W']:g} does not fit the bed - tile it or cut it on the saw")
        if x + it["L"] + margin > max_w and x > margin:
            x, y, row_h = margin, y + row_h + gap, 0.0
        if y + it["W"] + margin > max_h:
            blanks.append(cur)
            cur, x, y, row_h = [], margin, margin, 0.0
        cur.append((it, x, y))
        x += it["L"] + gap
        row_h = max(row_h, it["W"])
    if cur:
        blanks.append(cur)
    return blanks


def blank_size(blank, margin=0.75):
    w = max(px + it["L"] for it, px, py in blank) + margin
    h = max(py + it["W"] for it, px, py in blank) + margin
    return round(w, 4), round(h, 4)
