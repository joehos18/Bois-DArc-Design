"""Understand a plan sheet: walls, doors, windows, openings and rooms (Plans -> Trim, Joe 10-20). Our own code.

How a floor plan is drawn, and what we read from it (all sizes REAL inches after the scale):
  * a WALL is two parallel lines its thickness apart (2-1/2 .. 14 in). Every such pair is a band; bands that overlap across are one wall
    (a window's glass line inside the wall makes three lines - still one wall); thickness classes that carry little wall length
    (a closet shelf line beside its wall) are not walls.
  * a DOOR is a gap between two lined-up wall bands with a swing arc (radius = the gap) hinged at a jamb; two arcs of half the gap = a pair.
  * a WINDOW is a line INSIDE a wall band (the glass / sash), or lines across a gap; a gap with nothing = a cased opening (inside) or an
    exterior opening to check.
  * ROOMS are the spaces closed by the walls with every opening closed; the biggest words inside name them.
Title blocks, borders and furniture make bands too; only wall groups that hold doors / windows are kept."""
import math
import re

import numpy as np
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

from . import scale as SC

TH_MIN, TH_MAX = 2.5, 14.0              # wall thickness range (in)
MIN_OVERLAP = 6.0
ANG_TOL = math.radians(0.75)
GAP_MIN, GAP_MAX = 18.0, 150.0          # an opening's width range (in)


# ------------------------------------------------------------------------------------------- geometry out of the sheet
def raw_segments(paths):
    """every straight piece of every path, in the sheet's own units (for the scale search)"""
    out = []
    for p in paths:
        P = p["pts"]
        Q = list(P) + ([P[0]] if p.get("closed") else [])
        out += [(a[0], a[1], b[0], b[1]) for a, b in zip(Q, Q[1:]) if (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 > 1e-12]
    return out


def pieces(paths, k):
    """sheet paths -> straight segments [(x0, y0, x1, y1)] and arcs [(cx, cy, r, a0, a1, mid_x, mid_y)] in real inches"""
    segs, arcs = [], []
    for p in paths:
        P = np.asarray(p["pts"], float) * k
        if len(P) < 2:
            continue
        if p.get("closed") and np.hypot(*(P[0] - P[-1])) > 1e-9:
            P = np.vstack([P, P[:1]])
        d = np.diff(P, axis=0)
        L = np.hypot(d[:, 0], d[:, 1])
        keep = L > 1e-6
        P = np.vstack([P[:1], P[1:][keep]])
        if len(P) < 2:
            continue
        d = np.diff(P, axis=0)
        L = np.hypot(d[:, 0], d[:, 1])
        ang = np.arctan2(d[:, 1], d[:, 0])
        # straight runs: consecutive pieces within 0.5 deg
        i, n = 0, len(d)
        curved = []
        while i < n:
            j = i
            while j + 1 < n and abs(_wrap(ang[j + 1] - ang[i])) < math.radians(0.5):
                j += 1
            run_len = L[i:j + 1].sum()
            if j == i and run_len < 8.0:
                curved.append(i)
            else:
                _flush_curve(P, curved, arcs)
                curved = []
                segs.append((P[i][0], P[i][1], P[j + 1][0], P[j + 1][1]))
            i = j + 1
        _flush_curve(P, curved, arcs)
    return segs, arcs


def _wrap(a):
    return (a + math.pi) % (2 * math.pi) - math.pi


def _flush_curve(P, idx, arcs):
    """consecutive short pieces turning one way -> a circle fit (a door swing is 60-120 deg of arc)"""
    if len(idx) < 3:
        return
    groups, cur = [], [idx[0]]
    for a, b in zip(idx, idx[1:]):
        if b == a + 1:
            cur.append(b)
        else:
            groups.append(cur)
            cur = [b]
    groups.append(cur)
    for g in groups:
        if len(g) < 3:
            continue
        Q = P[g[0]:g[-1] + 2]
        fit = circle_fit(Q)
        if fit is None:
            continue
        cx, cy, r, err = fit
        if err > 0.03 * r or not (8.0 <= r <= 80.0):
            continue
        a = np.unwrap(np.arctan2(Q[:, 1] - cy, Q[:, 0] - cx))
        sweep = abs(a[-1] - a[0])
        if not math.radians(40) <= sweep <= math.radians(200):
            continue
        m = Q[len(Q) // 2]
        arcs.append((cx, cy, r, float(a[0]), float(a[-1]), float(m[0]), float(m[1])))


def circle_fit(Q):
    """Kasa least-squares circle -> (cx, cy, r, rms error) or None"""
    x, y = Q[:, 0], Q[:, 1]
    A = np.c_[2 * x, 2 * y, np.ones(len(x))]
    b = x * x + y * y
    try:
        s, *_ = np.linalg.lstsq(A, b, rcond=None)
    except np.linalg.LinAlgError:
        return None
    cx, cy = s[0], s[1]
    r2 = s[2] + cx * cx + cy * cy
    if r2 <= 0:
        return None
    r = math.sqrt(r2)
    err = float(np.sqrt(np.mean((np.hypot(x - cx, y - cy) - r) ** 2)))
    return float(cx), float(cy), r, err


# ------------------------------------------------------------------------------------------- wall bands
def _clusters(segs):
    """segments grouped by direction (mod 180) -> [(u, n, [(o, t0, t1, idx)])]"""
    S = np.asarray(segs, float)
    if not len(S):
        return []
    d = S[:, 2:4] - S[:, 0:2]
    L = np.hypot(d[:, 0], d[:, 1])
    th = np.mod(np.arctan2(d[:, 1], d[:, 0]), math.pi)
    order = np.argsort(th)
    out, cur = [], [order[0]]
    for a, b in zip(order, order[1:]):
        if th[b] - th[cur[0]] < 2 * ANG_TOL:
            cur.append(b)
        else:
            out.append(cur)
            cur = [b]
    out.append(cur)
    if len(out) > 1 and (th[out[-1][-1]] - math.pi) > th[out[0][0]] - 2 * ANG_TOL:     # near 180 joins near 0
        out[0] = out[0] + out.pop()
    res = []
    for c in out:
        w = L[c]
        vec = np.c_[np.cos(2 * th[c]), np.sin(2 * th[c])].T @ w
        a = 0.5 * math.atan2(vec[1], vec[0])
        u = np.array([math.cos(a), math.sin(a)])
        n = np.array([-u[1], u[0]])
        items = []
        for i in c:
            p0, p1 = S[i, :2], S[i, 2:]
            t0, t1 = sorted((float(p0 @ u), float(p1 @ u)))
            items.append((float((p0 + p1) / 2 @ n), t0, t1, int(i)))
        res.append((u, n, items))
    return res


def bands(segs):
    """wall bands: [{u, n, lo, hi, t0, t1, members}] (lo / hi = the two faces' offsets along n)"""
    out = []
    for u, n, items in _clusters(segs):
        items.sort()
        cand = []
        for a in range(len(items)):
            oa, ta0, ta1, ia = items[a]
            for b in range(a + 1, len(items)):
                ob, tb0, tb1, ib = items[b]
                d = ob - oa
                if d > TH_MAX:
                    break
                if d < TH_MIN:
                    continue
                ov = min(ta1, tb1) - max(ta0, tb0)
                if ov < MIN_OVERLAP:
                    continue
                lo_t, hi_t = max(ta0, tb0), min(ta1, tb1)
                # the corner: a face may run past the other by up to a wall thickness (an L corner's outer face)
                lo_t = max(min(ta0, tb0), lo_t - TH_MAX)
                hi_t = min(max(ta1, tb1), hi_t + TH_MAX)
                cand.append([oa, ob, lo_t, hi_t, {ia, ib}, ov])
        # merge: overlapping across (more than 1/2 in) and touching along (<= 1 in)
        parent = list(range(len(cand)))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        for i in range(len(cand)):
            for j in range(i + 1, len(cand)):
                A, B = cand[i], cand[j]
                across = min(A[1], B[1]) - max(A[0], B[0])
                along = min(A[3], B[3]) - max(A[2], B[2])
                same_faces = abs(A[0] - B[0]) <= 0.5 and abs(A[1] - B[1]) <= 0.5
                # side by side (a window's glass line makes three lines): merge; end to end: only the same wall (same faces) -
                # an inside wall carrying on an outside wall's line at another thickness stays its own wall
                if across > 0.5 and (along >= 6.0 or (along > -1.0 and same_faces)):
                    parent[find(i)] = find(j)
        groups = {}
        for i, c in enumerate(cand):
            groups.setdefault(find(i), []).append(c)
        for g in groups.values():
            lo, hi = _face(g, 0, min), _face(g, 1, max)
            core = [c for c in g if c[0] >= lo - 0.25 and c[1] <= hi + 0.25] or g
            t0, t1 = min(c[2] for c in core), max(c[3] for c in core)
            mem = set().union(*(c[4] for c in g))
            if hi - lo <= TH_MAX + 0.01 and t1 - t0 >= 12.0:
                out.append(dict(u=u, n=n, lo=lo, hi=hi, t0=t0, t1=t1, members=sorted(mem)))
    return out


def _face(g, k, pick):
    """the wall's face on one side: of the candidates' faces, the ones carrying at least half the most-covered face's length; the
    outermost of those (a tub or counter line beside the wall carries little length and is not a face)"""
    w = {}
    for c in g:
        o = round(c[k] * 8) / 8
        w[o] = w.get(o, 0.0) + c[5]
    top = max(w.values())
    return pick(o for o, v in w.items() if v >= 0.6 * top)


def keep_wall_classes(B):
    """drop bands whose thickness class carries < 5 % of all band length (furniture / shelves beside a wall). Classes: thicknesses
    clustered where they sit within 1 in of each other (a scan's pixels spread one wall size over a few tenths)"""
    if not B:
        return B
    th = sorted(((b["hi"] - b["lo"]), b["t1"] - b["t0"], i) for i, b in enumerate(B))
    clusters, cur = [], [th[0]]
    for x in th[1:]:
        if x[0] - cur[-1][0] <= 1.0:
            cur.append(x)
        else:
            clusters.append(cur)
            cur = [x]
    clusters.append(cur)
    tot = sum(x[1] for x in th)
    keep = {i for c in clusters if sum(x[1] for x in c) >= 0.05 * tot for _, _, i in c}
    return [b for i, b in enumerate(B) if i in keep]


def band_poly(b, t0=None, t1=None, lo=None, hi=None):
    u, n = b["u"], b["n"]
    t0 = b["t0"] if t0 is None else t0
    t1 = b["t1"] if t1 is None else t1
    lo = b["lo"] if lo is None else lo
    hi = b["hi"] if hi is None else hi
    P = [u * t0 + n * lo, u * t1 + n * lo, u * t1 + n * hi, u * t0 + n * hi]
    return Polygon([tuple(p) for p in P])


# ------------------------------------------------------------------------------------------- openings
def _same_line(a, b):
    """two bands on one wall line: parallel and their faces overlapping across by 70 %"""
    return (abs(float(a["u"] @ b["u"])) > math.cos(ANG_TOL * 2) and
            min(a["hi"], b["hi"]) - max(a["lo"], b["lo"]) >= 0.7 * min(a["hi"] - a["lo"], b["hi"] - b["lo"]))


def openings(B, arcs, segs, raster=None, k=1.0):
    """gaps between lined-up bands + glass lines inside bands -> openings [{kind, band_a, band_b, t0, t1, lo, hi, u, n, swing, ...}]"""
    S = np.asarray(segs, float) if segs else np.zeros((0, 4))
    used_arcs = set()
    out = []
    # windows inside a band: a member line strictly between its faces
    for bi, b in enumerate(B):
        ivs = []
        for i in b["members"]:
            p0, p1 = S[i, :2], S[i, 2:]
            o = float((p0 + p1) / 2 @ b["n"])
            if o - b["lo"] >= 0.75 and b["hi"] - o >= 0.75:
                t0, t1 = sorted((float(p0 @ b["u"]), float(p1 @ b["u"])))
                if 12.0 <= t1 - t0 <= GAP_MAX:
                    ivs.append([t0, t1])
        ivs.sort()
        merged = []
        for iv in ivs:
            if merged and iv[0] <= merged[-1][1] + 0.5:
                merged[-1][1] = max(merged[-1][1], iv[1])
            else:
                merged.append(iv)
        for t0, t1 in merged:
            out.append(dict(kind="window", band_a=bi, band_b=bi, t0=t0, t1=t1, lo=b["lo"], hi=b["hi"], u=b["u"], n=b["n"],
                            how="glass line inside the wall"))
    # gaps
    for ai, a in enumerate(B):
        best = None
        for bi, b in enumerate(B):
            if bi == ai or not _same_line(a, b) or float(a["u"] @ b["u"]) < 0:
                continue
            g = b["t0"] - a["t1"]
            if GAP_MIN <= g <= GAP_MAX and (best is None or g < best[0]):
                best = (g, bi)
        if not best:
            continue
        g, bi = best
        b = B[bi]
        lo, hi = max(a["lo"], b["lo"]), min(a["hi"], b["hi"])
        if any(_same_line(a, c) and c["t0"] < b["t0"] - 1 and c["t1"] > a["t1"] + 1 for ci, c in enumerate(B) if ci not in (ai, bi)):
            continue                                       # another band sits in the gap
        u, n = a["u"], a["n"]
        mid = (lo + hi) / 2
        J1, J2 = u * a["t1"] + n * mid, u * b["t0"] + n * mid
        th = hi - lo
        hits = []
        for k_, (cx, cy, r, a0, a1, mx, my) in enumerate(arcs):
            c = np.array([cx, cy])
            for side, J in ((0, J1), (1, J2)):
                if np.hypot(*(c - J)) <= th / 2 + 4.0:
                    hits.append((k_, side, r, float((np.array([mx, my]) @ n) - mid)))
        single = [h for h in hits if abs(h[2] - g) <= 0.2 * g]
        double = [h for h in hits if abs(h[2] - g / 2) <= 0.2 * g / 2]
        o = dict(band_a=ai, band_b=bi, t0=a["t1"], t1=b["t0"], lo=lo, hi=hi, u=u, n=n)
        if single:
            h = single[0]
            used_arcs.add(h[0])
            o.update(kind="door", leaves=1, hinge="a" if h[1] == 0 else "b", swing_side=1 if h[3] > 0 else -1, how="swing arc")
        elif len({h[1] for h in double}) == 2:
            for h in double:
                used_arcs.add(h[0])
            o.update(kind="door", leaves=2, hinge="both", swing_side=1 if double[0][3] > 0 else -1, how="two swing arcs (a pair)")
        else:
            gap_lines = 0
            for i in range(len(S)):
                p0, p1 = S[i, :2], S[i, 2:]
                if abs(abs(float((p1 - p0) @ u)) - np.hypot(*(p1 - p0))) > 1e-3 * max(1, np.hypot(*(p1 - p0))):
                    continue
                oo = float((p0 + p1) / 2 @ n)
                t0, t1 = sorted((float(p0 @ u), float(p1 @ u)))
                if lo - 0.5 <= oo <= hi + 0.5 and min(t1, o["t1"]) - max(t0, o["t0"]) >= 0.7 * g:
                    gap_lines += 1
            if gap_lines >= 2:
                o.update(kind="window", how=f"{gap_lines} lines across the gap")
            elif raster is not None and _probe_swing(raster, k, J1, J2, g, u, n, th):
                o.update(kind="door", leaves=1, how="swing found in the scan")
            else:
                o.update(kind="opening", how="a gap with no swing or glass")
        out.append(o)
    return out


def _probe_swing(raster, k, J1, J2, g, u, n, th=4.5):
    """a scan has no arcs as vectors: look for ink on a quarter circle of radius g hinged at either jamb's corner on either face"""
    img, dpi, H = raster.get("ink", raster["binary"]), raster["dpi"], raster["height"]     # thin swing arcs print light grey
    for J, along in ((J1, 1.0), (J2, -1.0)):
        for sn in (1, -1):
            C = J + n * sn * th / 2
            hit = tot = 0
            for t in np.linspace(0.12, 1.45, 28):
                v = C + g * (math.cos(t) * u * along + math.sin(t) * n * sn)
                x, y = int(round(v[0] / k * dpi)), int(round(H - v[1] / k * dpi))
                if 2 <= x < img.shape[1] - 2 and 2 <= y < img.shape[0] - 2:
                    tot += 1
                    hit += bool(img[y - 2:y + 3, x - 2:x + 3].any())
            if tot >= 16 and hit >= 0.75 * tot:
                return True
    return False


# ------------------------------------------------------------------------------------------- labels
_NOT_NAME = re.compile(r"^(\d+\s*(sf|sq\.?\s*ft|s\.f\.)|scale|\d+(\.\d+)?|[a-z]?\d+[a-z]?|n|north|up|dn|down)$", re.I)


def merge_words(texts):
    """words on one baseline with small gaps -> one text (OCR gives words)"""
    T = sorted(texts, key=lambda t: (-round(t["y"] / max(t["h"], 1e-6) / 0.6), t["x"]))
    out = []
    for t in T:
        if out:
            p = out[-1]
            if (abs(p["y"] - t["y"]) < 0.4 * max(p["h"], t["h"]) and abs(p["h"] - t["h"]) < 0.35 * max(p["h"], t["h"])
                    and abs(t.get("angle", 0)) < 5 and abs(p.get("angle", 0)) < 5):
                w_p = 0.55 * p["h"] * len(p["text"])
                if 0 <= (t["x"] - 0.275 * t["h"] * len(t["text"])) - (p["x"] + w_p / 2) <= 1.2 * p["h"]:
                    txt = p["text"] + " " + t["text"]
                    x0 = p["x"] - w_p / 2
                    x1 = t["x"] + 0.275 * t["h"] * len(t["text"])
                    out[-1] = dict(p, text=txt, x=(x0 + x1) / 2)
                    continue
        out.append(dict(t))
    return out


def room_name(poly, texts):
    """the biggest words inside the room (not dimensions, areas or tags), top to bottom -> (name, ceiling or None, label point)"""
    inside = [t for t in texts if poly.contains(Point(t["x"], t["y"]))]
    ceiling = None
    for t in inside:
        m = re.search(r"(\d+\s*'(?:\s*-?\s*\d+\s*\"?)?)\s*(?:clg|ceil|ceiling|c\.h\.|ch)\b", t["text"], re.I) or \
            re.search(r"(?:clg|ceil|ceiling)\.?\s*(?:ht\.?)?\s*:?\s*(\d+\s*'(?:\s*-?\s*\d+\s*\"?)?)", t["text"], re.I)
        if m:
            ceiling = SC.feet_inches(m.group(1).replace(" ", ""))
    cands = [t for t in inside if not _NOT_NAME.match(t["text"].strip()) and SC.feet_inches(t["text"]) is None
             and not re.search(r"\d+\s*'.*x.*\d", t["text"], re.I) and re.search(r"[A-Za-z]{2,}", t["text"])
             and not re.search(r"clg|ceil", t["text"], re.I)]
    if not cands:
        return None, ceiling, None
    hmax = max(t["h"] for t in cands)
    top = sorted([t for t in cands if t["h"] >= 0.8 * hmax], key=lambda t: (-t["y"], t["x"]))
    name = " ".join(t["text"].strip() for t in top)
    name = re.sub(r"(?<=[A-Za-z]{3})(?=\d)", " ", name)       # OCR runs "BEDROOM2" together
    return re.sub(r"\s+", " ", name).strip(), ceiling, [top[0]["x"], top[0]["y"]]


# ------------------------------------------------------------------------------------------- the whole read
def read_building(sheet, factor, name=None, defaults=None):
    """sheet + scale factor (real in per sheet unit) -> building dict (cozy/plans/model.py) + a report"""
    from . import model as M
    dflt = dict(ceiling=96.0, door_h=80.0, window_head=80.0, window_h=48.0)
    dflt.update(defaults or {})
    k = float(factor)
    segs, arcs = pieces(sheet["paths"], k)
    segs = [s for s in segs if math.hypot(s[2] - s[0], s[3] - s[1]) >= 3.0]
    B = keep_wall_classes(bands(segs))
    O = openings(B, arcs, segs, sheet.get("raster"), k)
    texts = merge_words([dict(t, x=t["x"] * k, y=t["y"] * k, h=t["h"] * k) for t in sheet["texts"]])
    # connected wall groups; keep those holding doors / windows
    polys = [band_poly(b) for b in B]
    gaps = [band_poly(dict(u=o["u"], n=o["n"]), o["t0"], o["t1"], o["lo"], o["hi"]) for o in O if o["band_a"] != o["band_b"]]
    U = unary_union(polys + gaps).buffer(0.75, join_style="mitre").buffer(-0.75, join_style="mitre")
    comps = list(U.geoms) if hasattr(U, "geoms") else ([U] if not U.is_empty else [])
    score = []
    for c in comps:
        s = sum(1 for o in O if c.buffer(0.5).contains(Point(*((o["u"] * (o["t0"] + o["t1"]) / 2 + o["n"] * (o["lo"] + o["hi"]) / 2)))))
        score.append(s)
    if comps:
        if max(score) > 0:
            best_area = max(c.area for c, s in zip(comps, score) if s > 0)
            keep = [c for c, s in zip(comps, score) if s > 0 and c.area >= 0.05 * best_area]
        else:
            keep = [max(comps, key=lambda c: c.area)]
    else:
        keep = []
    KU = unary_union(keep) if keep else Polygon()
    B_keep = [i for i, p in enumerate(polys) if KU.buffer(0.5).contains(p.representative_point())]
    O_keep = [o for o in O if o["band_a"] in B_keep]
    # walls: lined-up bands joined through their openings
    parent = {i: i for i in B_keep}

    def find(i):
        while parent[i] != i:
            i = parent[i]
        return i
    for o in O_keep:
        if o["band_a"] != o["band_b"] and o["band_b"] in parent:
            parent[find(o["band_a"])] = find(o["band_b"])
    groups = {}
    for i in B_keep:
        groups.setdefault(find(i), []).append(i)
    shell = unary_union([Polygon(c.exterior) for c in keep]) if keep else Polygon()
    if shell.geom_type == "MultiPolygon":
        shell = max(shell.geoms, key=lambda g: g.area)
    if not shell.is_empty:
        shell = shell.simplify(0.05)                       # no collinear points: one vertex per outside corner
    walls, wall_of = [], {}
    for g in groups.values():
        b0 = B[g[0]]
        u, n = b0["u"], b0["n"]
        t0, t1 = min(B[i]["t0"] for i in g), max(B[i]["t1"] for i in g)
        lo, hi = min(B[i]["lo"] for i in g), max(B[i]["hi"] for i in g)
        mid = (lo + hi) / 2
        wid = f"W{len(walls) + 1}"
        a, b = u * t0 + n * mid, u * t1 + n * mid
        # exterior: one face looks out of the building's shell
        tm = (t0 + t1) / 2
        out_pts = [u * tm + n * (hi + 2.0), u * tm + n * (lo - 2.0)]
        ext = any(not shell.contains(Point(*p)) for p in out_pts)
        walls.append(dict(id=wid, a=[round(float(a[0]), 4), round(float(a[1]), 4)], b=[round(float(b[0]), 4), round(float(b[1]), 4)],
                          thickness=round(hi - lo, 4), height=None, exterior=bool(ext)))
        for i in g:
            wall_of[i] = (wid, t0, u, n, mid)
    opens = []
    counts = {"door": 0, "window": 0, "cased_opening": 0}
    for o in O_keep:
        wid, wt0, u, n, mid = wall_of[o["band_a"]]
        wall = next(w for w in walls if w["id"] == wid)
        kind = o["kind"]
        note = o.get("how", "")
        if kind == "opening":
            if wall["exterior"]:
                kind, note = "door", "exterior gap with no swing drawn - a slider or an open porch? check"
            else:
                kind = "cased_opening"
        counts[kind] += 1
        pre = {"door": "D", "window": "WN", "cased_opening": "CO"}[kind]
        width = o["t1"] - o["t0"]
        e = dict(id=f"{pre}{counts[kind]}", kind=kind, wall=wid, offset=round(o["t0"] - wt0, 4), width=round(width, 4),
                 height=dflt["door_h"] if kind != "window" else dflt["window_h"],
                 sill=0.0 if kind != "window" else dflt["window_head"] - dflt["window_h"], exterior=wall["exterior"], how=note)
        if kind == "door":
            e.update(leaves=o.get("leaves", 1), hinge=o.get("hinge"), swing_side=o.get("swing_side"))
        if kind == "cased_opening":
            e["height"] = dflt["door_h"]
        opens.append(e)
    # rooms: the holes of the kept wall groups
    rooms = []
    for c in keep:
        for ring in c.interiors:
            P = Polygon(ring).simplify(0.25)
            if P.area < 12 * 144:
                continue
            if any(P.contains(o.representative_point()) for o in keep if o is not c):
                continue                                    # a border / title-block ring around the plan, not a room
            nm, clg, at = room_name(P, texts)
            ring_pts = list(P.exterior.coords)[:-1]
            if Polygon(ring_pts).exterior.is_ccw is False:
                ring_pts = ring_pts[::-1]
            rooms.append(dict(id=f"R{len(rooms) + 1}", name=nm or f"Room {len(rooms) + 1}",
                              boundary=[[round(float(x), 4), round(float(y), 4)] for x, y in ring_pts],
                              ceiling=clg or dflt["ceiling"], label=at, area_sqft=round(P.area / 144.0, 1),
                              named=bool(nm)))
    rooms.sort(key=lambda r: (-np.mean([p[1] for p in r["boundary"]]), np.mean([p[0] for p in r["boundary"]])))
    for i, r in enumerate(rooms):
        r["id"] = f"R{i + 1}"
    # move the plan so its walls start at 0, 0 (the map back to the sheet is kept for marking the original plan)
    dx, dy = (shell.bounds[0], shell.bounds[1]) if not shell.is_empty else (0.0, 0.0)

    def mv(p):
        return [round(p[0] - dx, 4), round(p[1] - dy, 4)]
    for w in walls:
        w["a"], w["b"] = mv(w["a"]), mv(w["b"])
    for r in rooms:
        r["boundary"] = [mv(p) for p in r["boundary"]]
        if r.get("label"):
            r["label"] = mv(r["label"])
    from shapely import affinity
    shell = affinity.translate(shell, -dx, -dy)
    bld = M.building(name or "Plan", sheet["source"], walls, opens, rooms)
    bld["map"] = dict(k=k, dx=dx, dy=dy, units=sheet.get("units"), page=sheet.get("page", 0))
    bld["shell"] = [list(map(float, c)) for c in shell.exterior.coords] if not shell.is_empty and shell.geom_type == "Polygon" else []
    report = dict(bands=len(B), walls=len(walls), openings=len(opens), doors=counts["door"], windows=counts["window"],
                  cased=counts["cased_opening"], rooms=len(rooms), unnamed=[r["id"] for r in rooms if not r["named"]],
                  arcs=len(arcs), segments=len(segs), dropped_groups=len(comps) - len(keep))
    return bld, report
