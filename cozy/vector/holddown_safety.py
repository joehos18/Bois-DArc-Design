"""Hold-down safety (Sawyer's L14 #168, 10-23): a screw (or a toe clamp) is never put in, or too near, the part.

"Setup from a body" used the body's tight box as the blank, and the 4 screws went 1/2 in in from its corners - inside the carved
arm_scroll_R of the Lady's Chair R4. Now:

  - the window sends the part's top view (`part`: its box and, per cell, how far below its top the part's surface is). A body that is
    its own blank - a flat board, full height under every screw spot - keeps the old setup exactly (blank = its box, screws in its
    corners). Anything else is a carved / freeform PART: the blank is the part + a FRAME all round (R4's shop rule: 2 in frame,
    1/16 skin above and below - lady_chair cam_prep SIDE / SKIN; R4's arm_scroll_R blank 6.78 x 7.67 x 2.813), or the blank typed.
  - every screw / clamp is checked against the part's footprint + a clearance: the bit's path round the part (the 3D ops of a part
    job stay inside the footprint + BAND, see `zone_rings`; the bit's far edge another half diameter out) + the screw head + SAFETY.
    One too near is MOVED to the nearest safe spot in the waste; with no safe spot the setup is REFUSED, naming the screw and how near.
  - Generate and Publish check the same again (the blank or the hold-down can change after the setup), and also any Manufacturing
    Model's carved cells (a job set up before this fix: blank = the part's box, screws in the part).

VacuDogs and mag locks sit UNDER the blank (CozyCheck refuses a cut through into them) - not checked here."""
import math

import numpy as np

FRAME = 2.0             # in of stock all round a carved part (R4 shop rule, lady_chair\cam\cam_prep.py SIDE)
SKIN = 0.0625           # in of stock above and below it (cam_prep.py SKIN)
SAFETY = 0.125          # in between the bit's reach and a screw head
MIN_CLEAR = 1.1875      # in: Joe's minimum centre-to-part clearance, also for an older Manufacturing Model
EDGE = 0.5              # a screw sits at least 1/2 in in from the blank's edge (the shop's places)
FLAT_TOP = 1.0 / 64.0   # the part's surface within this of its top = full-height wood (a board)
ON_TOP = {"screws": 0.25, "clamps": 0.75}     # hold-downs that sit ON the blank: their head radius (in)
STEP = 0.125            # in: the grid a moved screw is looked for on
APART = 1.0             # in between two screws


def frac(v):
    from ..units import frac as f
    return f(float(v))


def biggest_bit():
    """the widest bit a 3D op of the job may run round the part (flat / ball end mills in the catalog: 1/2 in today)"""
    from . import bits as B
    return max(float(b["dia"]) for b in B.BITS.values() if b["shape"] in ("flat", "ball"))


def band_for(dia):
    """how far out from the part its 3D ops cut: the widest bit fits beside the part all the way down, + 1/16"""
    return round(float(dia) + 0.0625, 4)


def need(dia, head, band=None):
    """how far a hold-down's CENTRE must stay from the part: the bit's reach round it + the head + SAFETY"""
    base = float(dia) + float(head) + SAFETY                          # the bit's far edge is one diameter out from the part
    if band is not None:                                              # a part job: its 3D ops run out to the band, the bit's edge r more
        base = max(base, float(band) + float(dia) / 2.0 + float(head) + SAFETY)
    return round(max(MIN_CLEAR, base), 4)


# ------------------------------------------------------------------------------------------------ the part from the window
def read_part(part):
    """the window's part -> dict(label, size [w, h, t], res, depth (ny, nx) inches below the part's top, NaN = no part there)"""
    if not isinstance(part, dict):
        raise ValueError("part: {label, size: [w, h, t], res, tops: [[thousandths below the top, -1 = none]]}")
    size = [float(v) for v in part.get("size") or []]
    res = float(part.get("res") or 0)
    rows = part.get("tops")
    if len(size) != 3 or min(size) <= 0 or res <= 0 or not rows:
        raise ValueError("part: its size (3 positive numbers), res and tops are needed")
    a = np.asarray(rows, float)
    if a.ndim != 2 or a.shape[0] < 1 or a.shape[1] < 1:
        raise ValueError("part: tops must be rows of equal length")
    depth = np.where(a < 0, np.nan, a / 1000.0)
    if not np.isfinite(depth).any():
        raise ValueError(f"part {part.get('label', '')}: its top view is empty")
    return dict(label=str(part.get("label") or "the part"), size=size, res=res, depth=depth)


def _cells(mask, x0, y0, res):
    """the centres (N, 2) of a grid's True cells; cell (i, j) spans x0 + j res .. + res, y0 + i res .. + res"""
    i, j = np.nonzero(mask)
    return np.c_[x0 + (j + 0.5) * res, y0 + (i + 0.5) * res]


def _dilate(mask):
    """one cell more all round (a triangle thinner than a cell is never missed)"""
    from scipy import ndimage
    return ndimage.binary_dilation(mask, structure=np.ones((3, 3), bool))


def is_board(P, head=0.25):
    """a body that is its own blank: full-height wood under every one of the shop's 4 screw spots (1/2 in in from its corners)"""
    w, h, _ = P["size"]
    if w < 2 * EDGE + 0.25 or h < 2 * EDGE + 0.25:
        return False
    d, res = P["depth"], P["res"]
    ny, nx = d.shape
    yc, xc = (np.arange(ny) + 0.5) * res, (np.arange(nx) + 0.5) * res
    X, Y = np.meshgrid(xc, yc)
    for a, b in ((EDGE, EDGE), (w - EDGE, EDGE), (EDGE, h - EDGE), (w - EDGE, h - EDGE)):
        under = (X - a) ** 2 + (Y - b) ** 2 <= (head + SAFETY) ** 2
        if not under.any():
            under = (np.abs(X - a) <= res) & (np.abs(Y - b) <= res)
        z = d[under]
        if not (np.isfinite(z).all() and (z <= FLAT_TOP).all()):
            return False
    return True


def frame_blank(P):
    """the blank for a carved part: its box + FRAME all round, + SKIN above and below (to 1/1000)"""
    w, h, t = P["size"]
    r = lambda v: math.ceil(v * 1000 - 1e-6) / 1000.0
    return r(w + 2 * FRAME), r(h + 2 * FRAME), r(t + 2 * SKIN)


def stored(P, at, band):
    """what the job keeps of the part: its footprint (dilated, '1' = part) row by row, front row first, and where it sits"""
    m = _dilate(np.isfinite(P["depth"]))
    return dict(label=P["label"], size=[round(v, 4) for v in P["size"]], at=[round(v, 4) for v in at], res=P["res"], band=band,
                rows=["".join("1" if c else "0" for c in row) for row in m])


def part_cells(rec):
    """(centres in blank inches, half a cell's diagonal, label, band) of the job's part, or None"""
    p = rec.get("part")
    if not p or not p.get("rows"):
        return None
    m = np.array([[c == "1" for c in row] for row in p["rows"]], bool)
    res = float(p["res"])
    return _cells(m, float(p["at"][0]), float(p["at"][1]), res), res * math.sqrt(0.5), p.get("label", "the part"), p.get("band")


def model_cells(cozy, doc, rec):
    """(centres, half diagonal, label) of the cells a Manufacturing Model from the design cuts below the blank top (its part), or None"""
    import os
    mo = rec.get("model") or {}
    f = mo.get("file")
    if not f:
        return None
    path = cozy.store.p(doc, *f.split("/"))
    cp = os.path.splitext(path)[0] + "_cover.npy"
    if not (os.path.exists(path) and os.path.exists(cp)):
        return None                                                    # a relief heightmap has no part outline: CozyCheck's job alone
    Z, cov = np.load(path), np.load(cp)
    if Z.shape != cov.shape:
        return None
    if not mo.get("res"):                                              # review R7 (10-29): never guess a model's cell size
        raise ValueError(f"the Manufacturing Model ({mo.get('label', 'part')}) has no resolution (res) in this job - attach it again before the hold-down check")
    res = float(mo["res"])
    i, j = np.nonzero(cov & (Z < -FLAT_TOP))                            # samples at (j res, i res)
    if not len(i):
        return None
    return (np.c_[j * res, i * res], res * math.sqrt(0.5), f"the Manufacturing Model ({mo.get('label', 'part')})",
            (mo.get("lay") or {}).get("moat"))


def dists(pts, xy, half):
    """how far each point is from the part (in; 0 = on / inside it) - a k-d tree over the part's cells (a big blank has 100 000s)"""
    pts = np.asarray(pts, float).reshape(-1, 2)
    if xy is None or not len(xy):
        return np.full(len(pts), math.inf)
    from scipy.spatial import cKDTree
    d, _ = cKDTree(xy).query(pts)
    return np.maximum(d - half, 0.0)


def distance(pt, xy, half):
    return float(dists([pt], xy, half)[0])


# ------------------------------------------------------------------------------------------------ placing and checking
def _candidates(kind, w, h, head):
    if kind == "clamps":                                              # toe clamps on the back edge and the right end (the fences take the rest)
        xs = np.arange(head, w - head + 1e-9, STEP)
        ys = np.arange(head, h - head + 1e-9, STEP)
        return [(float(x), h) for x in xs] + [(w, float(y)) for y in ys]
    xs = np.arange(EDGE, w - EDGE + 1e-9, STEP)
    ys = np.arange(EDGE, h - EDGE + 1e-9, STEP)
    return [(float(x), float(y)) for y in ys for x in xs]


def what(kind):
    return "screw" if kind == "screws" else "clamp"


def place(kind, w, h, points, head, cells, dia=None):
    """every hold-down point at a safe distance from the part: kept, or MOVED to the nearest safe spot in the waste.
    -> (points, notes on what moved, problems where no safe spot exists)"""
    xy, half, label, band = cells
    dia = biggest_bit() if dia is None else dia
    want = need(dia, head, band)
    out, notes, problems = [], [], []
    cand = None
    for k, (a, b) in enumerate(points):
        d = distance((a, b), xy, half)
        name = f"{what(kind)} {k + 1}"
        crowded = not all(math.hypot(a - x, b - y) >= APART for x, y in out)
        if d >= want and not crowded:
            out.append([float(a), float(b)])
            continue
        if cand is None:
            c = _candidates(kind, w, h, head)
            cand = [(x, y) for (x, y), dd in zip(c, dists(c, xy, half)) if dd >= want]
        ok = [(math.hypot(x - a, y - b), x, y) for x, y in cand if all(math.hypot(x - p, y - q) >= APART for p, q in out)]
        where = "inside" if d <= 0 else f"{d:.3f} in from" if d < want else f"within {APART:g} in of another {what(kind)}, clear of"
        if ok:
            _, x, y = min(ok)
            out.append([round(x, 4), round(y, 4)])
            notes.append(f"{name} was {where} {label} at ({a:g}, {b:g}) - moved to ({x:g}, {y:g}) in the waste, {distance((x, y), xy, half):.3f} in "
                         f"clear (it needs {want:g})")
        else:
            out.append([float(a), float(b)])
            problems.append(f"{name} at ({a:g}, {b:g}) is {where} {label} - it needs {want:g} in clear ({why(dia, head, band)}) "
                            "and the blank has no such spot in its waste")
    return out, notes, problems


def why(dia, head, band=None):
    s = f"the {frac(dia)} in bit's path round the part"
    if band is not None:
        s = f"the part's {frac(band)} in cutting band + half the {frac(dia)} in bit"
    return f"Joe's minimum {MIN_CLEAR:g} in clearance from the part; {s} + the {frac(head)} in head + {frac(SAFETY)} in safety (whichever is greater)"


def say(problems):
    """the first problem in full, the others by name (one line the window can show)"""
    if len(problems) <= 1:
        return "".join(problems)
    return problems[0] + " (and " + ", ".join(p.split(" at (")[0] for p in problems[1:]) + " the same)"


def check(rec, cells, dia=None):
    """problems (plain words) for the job's hold-down against the part, [] when every one is clear"""
    hd = rec.get("holddown") or {}
    kind = hd.get("kind")
    if kind not in ON_TOP or cells is None:
        return []
    head = float(hd.get("r") or ON_TOP[kind])
    xy, half, label, band = cells if len(cells) == 4 else (*cells, None)
    dia = biggest_bit() if dia is None else dia
    want = need(dia, head, band)
    out = []
    for k, (a, b) in enumerate(hd.get("points") or []):
        d = distance((a, b), xy, half)
        if d < want - 1e-9:
            where = "inside" if d <= 0 else f"only {d:.3f} in from"
            out.append(f"{what(kind)} {k + 1} at ({a:g}, {b:g}) is {where} {label} - it needs {want:g} in clear ({why(dia, head, band)})")
    return out


def job_dia(pl):
    """the widest bit the job's programs use (the catalog's widest when it has none yet)"""
    from . import bits as B
    ds = []
    for s in pl.get("setups", []):
        for q in s.get("programs", []):
            try:
                ds.append(float(B.bit(q["tool"])["dia"]))
            except (ValueError, KeyError, TypeError):
                continue
    return max(ds) if ds else biggest_bit()


def refuse_if_unsafe(cozy, doc, pl, doing):
    """Generate / Publish: the hold-down checked again against the part (and a Manufacturing Model's carved cells)"""
    rec = cozy.store.recipe(doc)
    if any(rec.get(k) for k in ("rotary", "vertical", "on_edge", "tilted")) or rec.get("kind") == "nest_job":
        return
    dia = job_dia(pl)
    probs = check(rec, part_cells(rec), dia)
    mc = model_cells(cozy, doc, rec)
    if not probs and mc is not None:
        probs = check(rec, mc, dia)
    if probs:
        raise ValueError(f"{doing} refused - the hold-down is in the way of the part: " + say(probs) +
                         ". Move it (Setup: hold-down points) or grow the blank (Setup)")


def zone_rings(rec):
    """where a part job's 3D ops may cut: the part's footprint + its band, as polygon rings in G54 (None: no part)"""
    pc = rec.get("part")
    if not pc or not pc.get("rows"):
        return None
    from . import cam3d as C3
    m = np.array([[c == "1" for c in row] for row in pc["rows"]], bool)
    res = float(pc["res"])
    st = rec["stock"]
    x0, y0 = st["x"] + float(pc["at"][0]) + res / 2.0, st["y"] + float(pc["at"][1]) + res / 2.0
    poly = C3.mask_polys(m, x0, y0, res).buffer(res * 0.75 + float(pc.get("band") or band_for(biggest_bit())), join_style=2)
    poly = poly.simplify(0.002)
    geoms = getattr(poly, "geoms", [poly])
    return [[[round(x, 4), round(y, 4)] for x, y in g.exterior.coords] for g in geoms if not g.is_empty]


def zone_polygon(rings, mirror_about=None):
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    ps = []
    for r in rings:
        pts = [(2 * mirror_about - x, y) if mirror_about is not None else (x, y) for x, y in r]
        ps.append(Polygon(pts).buffer(0))
    return unary_union(ps)
