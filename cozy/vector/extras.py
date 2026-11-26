"""More VCarve-side toolpaths (plan R2 7b), built on the same segments / program / audit as toolpaths.py:

  chamfer    a V-bit along a closed outline: a 45 deg (90 deg bit) bevel `width` wide on the top edge
  fluting    open lines cut with a ball or V-bit, ramping in and out at both ends (no plunge marks; fluted columns / legs)
  prism      a full peaked V: offset rings stepping down, a flat middle where the shape is wider than the cone, then the centre line
  texture    short strokes of varying depth across a region (a hand-tooled look), fixed seed so it repeats exactly
  rest       a smaller bit cuts only where the big bit of the pocket could not reach (inside corners, narrow places)
  moulding   a cross-section profile swept along a rail with a ball-nose (drop-cutter on the profile, then offset passes)
  inlay      female = V-carve of the design; male = the MIRRORED design's background V-carved so the plug drops in with a glue gap
  dogbone    a vector edit: round reliefs at the inside corners so a square part fits a cut a round bit made"""
import math

import numpy as np
from shapely.geometry import LineString, MultiLineString, Point
from shapely.ops import unary_union

from . import bits as B
from . import geom as G
from . import toolpaths as TP


def _lines_of(geom):
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, LineString):
        return [geom]
    out = []
    for g in getattr(geom, "geoms", []):
        out += _lines_of(g)
    return out


# ------------------------------------------------------------------------------------------------ chamfer
def chamfer(region, tool, width, step, feed, plunge):
    """tip ON the edge, depth = width / tan(half angle): the bevel is `width` wide on the part's top edge (and the same into the waste)"""
    b = B.bit(tool)
    if b["shape"] != "v":
        raise ValueError(f"T{tool} is not a V-bit - a chamfer needs one")
    depth = float(width) / math.tan(math.radians(b["angle"] / 2.0))
    if depth > b["flute"] + 1e-9:
        raise ValueError(f"a {width} in chamfer needs {depth:.3f} deep - past the {b['flute']} in of T{tool}'s cone we know")
    lines = []
    for poly in G.polys(region):
        for k, rg in enumerate(G.rings_of(poly)):
            rg = G.oriented(rg, k != 0)                       # climb on the kept part edge
            lines.append(np.vstack([rg, rg[:1]]))
    segs = []
    for ln in lines:
        segs += TP._ring_passes(ln, False, TP.levels(depth, step), feed, plunge, None, None, depth)
    return segs, depth


# ------------------------------------------------------------------------------------------------ fluting
def fluting(lines, tool, depth, ramp, step, feed, plunge):
    """each line cut at `depth`, ramping from the surface over `ramp` in at BOTH ends; passes alternate direction"""
    segs = []
    zs = TP.levels(depth, step)
    for ln in lines:
        P = np.asarray(ln.coords if hasattr(ln, "coords") else ln, float)
        s = np.r_[0.0, np.cumsum(np.hypot(*np.diff(P, axis=0).T))]
        L = s[-1]
        if L < 1e-6:
            continue
        r = min(float(ramp), L / 2.0)
        marks = np.unique(np.r_[s, np.linspace(0, r, 12), np.linspace(L - r, L, 12)])
        x = np.interp(marks, s, P[:, 0])
        y = np.interp(marks, s, P[:, 1])
        f = np.minimum(np.minimum(marks, L - marks) / max(r, 1e-9), 1.0)       # 0 at the ends, 1 in the middle
        for k, z in enumerate(zs):
            zz = z * f
            pts = np.c_[x, y, zz]
            if k % 2:
                pts = pts[::-1]
            segs.append(dict(pts=pts, feed=feed, plunge=plunge))
    return segs


# ------------------------------------------------------------------------------------------------ prism
def prism(region, tool, max_depth, step, feed, plunge, ring_step=None):
    """a full V: rings at distance d inside the outline with the tip at d / tan (each ring shaves only a sliver next to the last).
    Where the shape is wider than the cone at max_depth, that middle sits flat at max_depth, cut by V-bit rings 0.02 apart (the same
    fill a V-carve uses when no flat bit is given). Then the centre line at its exact depth."""
    from shapely import distance as sh_distance, points as sh_points
    b = B.bit(tool)
    if b["shape"] != "v":
        raise ValueError(f"T{tool} is not a V-bit")
    tan = math.tan(math.radians(b["angle"] / 2.0))
    rs = ring_step or 0.03
    if rs * 1.5 > b["dia"] / 2.0:
        raise ValueError("ring step too big for this bit")
    segs3 = []
    for poly in G.polys(region):
        wmax = max_depth * tan
        d = rs
        cur = G.offset(poly, -d)
        while not cur.is_empty and d < wmax - 1e-9:
            for q in G.polys(cur):
                for k, rg in enumerate(G.rings_of(q)):
                    rg = G.oriented(rg, k == 0)
                    segs3.append(np.c_[np.vstack([rg, rg[:1]]), np.full(len(rg) + 1, -d / tan)])
            d += rs
            cur = G.offset(poly, -d)
        flat = G.offset(poly, -wmax)
        if not flat.is_empty and flat.area > 1e-6:
            _flat_step = max(0.004, min(0.02, round(0.018 * tan, 4)))  # keep flat-floor ridge <= 0.009 in for any V-bit angle (90/60/30 deg)
            cur = flat
            while not cur.is_empty:
                for q in G.polys(cur):
                    for k, rg in enumerate(G.rings_of(q)):
                        rg = G.oriented(rg, k == 0)
                        segs3.append(np.c_[np.vstack([rg, rg[:1]]), np.full(len(rg) + 1, -max_depth)])
                cur = G.offset(cur, -_flat_step)
        stroke = 2.0 * poly.area / max(poly.length, 1e-9)
        for pth in TP.medial_paths(poly, float(np.clip(stroke / 60.0, 0.0015, 0.004))):
            dd = sh_distance(sh_points(pth), poly.boundary)
            p3 = G.simplify(np.c_[pth, -np.minimum(dd / tan, max_depth)], 0.0005)
            p3[:, 2] = -np.minimum(sh_distance(sh_points(p3[:, :2]), poly.boundary) / tan, max_depth)
            segs3.append(p3)
    return [dict(pts=p, feed=feed, plunge=plunge) for p in segs3]           # rings outside-in, then the centre lines


def cut_half(tool, depth):
    """how far this tip reaches sideways at this depth. A stroke has to sit at least this far inside the shape.
    A flat is its radius the whole way down. A ball buried past its equator is too. A shallow ball, and a V, are only as wide as the wood they open."""
    b = B.bit(tool)
    r = b["dia"] / 2.0
    depth = max(0.0, float(depth))
    if b["shape"] in ("flat", "dovetail"):
        return r
    if b["shape"] == "v":
        return min(r, B.v_width_at_depth(tool, depth) / 2.0)
    if b["shape"] == "ball":
        d = min(depth, r)
        return math.sqrt(max(0.0, 2.0 * r * d - d * d))
    f, rmax = B.profile_fn(tool)
    rmax = float(rmax)
    if float(np.asarray(f(np.array([rmax]))).reshape(-1)[0]) <= depth:
        return rmax
    lo, hi = 0.0, rmax
    for _ in range(40):
        mid = (lo + hi) / 2.0
        if float(np.asarray(f(np.array([mid]))).reshape(-1)[0]) <= depth:
            lo = mid
        else:
            hi = mid
    return lo


# ------------------------------------------------------------------------------------------------ texture
def texture(region, tool, depth, spacing, feed, plunge, angle=0.0, seed=7, dash=(0.6, 1.6)):
    """strokes along `angle`, `spacing` apart; each line broken into dashes of random length and depth (60 - 100 % of depth), each
    dash ramping in and out - the same seed gives the same texture every time"""
    rng = np.random.default_rng(int(seed))
    A = G.offset(region, -cut_half(tool, depth))
    if A.is_empty:
        return []
    rot = G.affinity.rotate(A, -angle, origin=(0, 0), use_radians=False)
    x0, y0, x1, y1 = rot.bounds
    segs = []
    for k, y in enumerate(np.arange(y0 + spacing / 2, y1, spacing)):
        g = rot.intersection(LineString([(x0 - 1, y), (x1 + 1, y)]))
        for piece in _lines_of(g):
            a, c = piece.coords[0][0], piece.coords[-1][0]
            a, c = min(a, c), max(a, c)
            x = a + rng.uniform(0, 0.3)
            while x < c - 0.05:
                L = rng.uniform(*dash)
                e = min(c, x + L)
                dz = depth * rng.uniform(0.6, 1.0)
                n = max(4, int((e - x) / 0.05))
                t = np.linspace(0, 1, n)
                z = -dz * np.sin(np.pi * t)                      # in and out of the wood like a gouge stroke
                pts = np.c_[x + (e - x) * t, np.full(n, y), z]
                if k % 2:
                    pts = pts[::-1]
                ls = G.affinity.rotate(LineString(pts[:, :2]), angle, origin=(0, 0), use_radians=False)
                segs.append(dict(pts=np.c_[np.asarray(ls.coords), pts[:, 2]], feed=feed, plunge=plunge))
                x = e + rng.uniform(0.15, 0.45)
    return segs


# ------------------------------------------------------------------------------------------------ rest machining
def rest(region, big_tool, small_tool, depth, step, feed, plunge, stepover=0.4):
    """what the big bit's pocket left: the inside corners + places narrower than the big bit. The small bit runs its wall ring only where
    the big bit could not reach, and pockets any rest area it fits"""
    rb, rs = B.bit(big_tool)["dia"] / 2.0, B.bit(small_tool)["dia"] / 2.0
    if rs >= rb:
        raise ValueError("rest machining needs a SMALLER bit than the pocket's")
    reach = G.offset(G.offset(region, -rb), rb)
    left = region.difference(G.offset(reach, -0.002))
    if left.is_empty or left.area < 1e-5:
        return []
    zs = TP.levels(depth, step)
    segs = []
    wall = G.offset(region, -rs)
    near = G.offset(left, rs + 0.01)
    for poly in G.polys(wall):
        for k, rg in enumerate(G.rings_of(poly)):
            ring = LineString(np.vstack([G.oriented(rg, k == 0), G.oriented(rg, k == 0)[:1]]))
            for piece in _lines_of(ring.intersection(near)):
                P = np.asarray(piece.coords)
                for z in zs:
                    segs.append(dict(pts=np.c_[P, np.full(len(P), z)], feed=feed, plunge=plunge))
    for q in G.polys(left):                                   # wide rest places (narrow channels the big bit skipped)
        try:
            segs += TP.pocket(q.buffer(rs * 0.5).intersection(region), small_tool, depth, step, feed, plunge, stepover)
        except ValueError:
            pass
    return segs


# ------------------------------------------------------------------------------------------------ moulding
def moulding_tips(profile, tool, step_across):
    """tip height at each pass across the profile. A ball or flat cannot sit in a corner sharper than itself."""
    b = B.bit(tool)
    r = b["dia"] / 2.0
    f, _ = B.profile_fn(tool)
    pr = np.asarray(profile, float)
    width = pr[-1, 0]
    du = 0.005
    us = np.arange(-r, width + r + du, du)
    surf = np.interp(us, pr[:, 0], pr[:, 1], left=0.0, right=0.0)
    off = np.arange(-int(r / du), int(r / du) + 1) * du
    prof = f(np.abs(off))
    prof = np.where(np.isfinite(prof), prof, np.inf)
    passes = np.arange(0.0, width + 1e-9, step_across)
    tips = []
    for u in passes:
        idx = np.clip(np.round((u + off + r) / du).astype(int), 0, len(us) - 1)
        tips.append(float(np.max(surf[idx] - prof)))            # lowest tip that touches no wood of the profile
    return passes, tips


def moulding_depth(profile, tool, step_across):
    """how far below the top the tip actually goes"""
    _, tips = moulding_tips(profile, tool, step_across)
    return float(-min(tips)) if len(tips) else 0.0


def moulding(rail, profile, tool, step_across, feed, plunge, depth_step=None):
    """profile = [[u, h], ...] across the moulding (u 0..width from the rail to the left of travel, h <= 0 = depth below the top);
    a ball / flat bit follows the swept surface: the tip height at each offset u comes from a 1D drop of the bit onto the profile"""
    passes, tips = moulding_tips(profile, tool, step_across)
    railL = LineString(rail)
    segs = []
    levels = TP.levels(-min(tips), depth_step) if depth_step and min(tips) < 0 else None
    for k, (u, z) in enumerate(zip(passes, tips)):
        if z >= -1e-6:
            continue
        ln = railL.offset_curve(u, quad_segs=16, join_style="round") if u > 1e-9 else railL
        for piece in _lines_of(ln):
            P = np.asarray(piece.coords)
            zz = [max(z, lv) for lv in levels] if levels else [z]
            for j, zl in enumerate(sorted(set(zz), reverse=True)):
                Q = P if (k + j) % 2 == 0 else P[::-1]            # both directions
                segs.append(dict(pts=np.c_[Q, np.full(len(Q), zl)], feed=feed, plunge=plunge))
    return segs, float(-min(tips))


# ------------------------------------------------------------------------------------------------ inlay
def inlay_regions(region, tool, female_depth, start_depth, glue_gap=0.02, margin=0.5):
    """the two V-carve regions of a V-inlay: female = the design (flat depth F); male = the background around the MIRRORED design, grown
    by start * tan so a V-carve of it to depth start + F - gap leaves a plug whose walls match the pocket with `gap` for glue"""
    b = B.bit(tool)
    tan = math.tan(math.radians(b["angle"] / 2.0))
    x0, y0, x1, y1 = region.bounds
    cx = (x0 + x1) / 2.0
    mirrored = G.affinity.scale(region, xfact=-1, yfact=1, origin=(cx, 0))
    box = G.Polygon([(x0 - margin, y0 - margin), (x1 + margin, y0 - margin), (x1 + margin, y1 + margin), (x0 - margin, y1 + margin)])
    male = box.difference(mirrored).buffer(start_depth * tan, join_style="mitre").intersection(box)
    male_depth = start_depth + female_depth - glue_gap
    if male_depth > b["flute"] + 1e-9:
        raise ValueError(f"the male cut needs {male_depth:.3f} deep - past the {b['flute']} in of T{tool}'s cone we know; "
                         "lower the depths")
    return dict(female=region, female_depth=female_depth, male=male, male_depth=male_depth, mirrored=mirrored, margin_box=box)


# ------------------------------------------------------------------------------------------------ dogbones
def dogbones(region, dia, kind="inside"):
    """round reliefs at the corners a round bit cannot reach. kind inside = the corners of a HOLE / pocket (convex corners of the region)
    get a disc reaching the sharp corner; kind outside = the inside corners of a PART get a notch"""
    r = dia / 2.0
    out = []
    for poly in G.polys(region):
        for k, rg in enumerate(G.rings_of(poly)):
            P = G.oriented(rg, True if k == 0 else False)
            n = len(P)
            for i in range(n):
                a, p, c = P[i - 1], P[i], P[(i + 1) % n]
                v1, v2 = a - p, c - p
                l1, l2 = np.hypot(*v1), np.hypot(*v2)
                if l1 < 1e-9 or l2 < 1e-9:
                    continue
                cross = (p - a)[0] * (c - p)[1] - (p - a)[1] * (c - p)[0]
                ang = math.degrees(math.acos(max(-1, min(1, float(v1 @ v2) / (l1 * l2)))))
                if ang > 150:                                    # nearly straight: no corner
                    continue
                convex = cross > 0 if k == 0 else cross < 0
                if (kind == "inside") == convex:
                    bis = v1 / l1 + v2 / l2
                    bis = bis / max(np.hypot(*bis), 1e-12)
                    if kind == "inside":
                        cen = p + bis * r                        # the disc touches the corner from inside the cut
                    else:
                        cen = p - bis * r
                    out.append(Point(cen).buffer(r + 0.002, quad_segs=24))     # 0.002 past the corner so the bit truly clears it
    if not out:
        return region
    if kind == "inside":
        return unary_union([region] + out)
    return region.difference(unary_union(out))


__all__ = ["chamfer", "fluting", "prism", "texture", "rest", "moulding", "inlay_regions", "dogbones", "MultiLineString"]
