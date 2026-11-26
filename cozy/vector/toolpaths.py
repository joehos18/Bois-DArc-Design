"""Vector toolpaths (VCarve-side M3): profile, pocket, drill/peck, V-carve (with flat bottom), engrave.

Each generator returns SEGMENTS: [{"pts": (N, 3) array in G54 inches, "feed": ipm, "plunge": ipm}, ...]. A segment starts with a plunge
at its first point and is cut at its feed; between segments the program retracts (program.py). All moves are straight lines (G1) -
CozyCheck checks arcs as straight lines only, so we never write G2/G3.

Conventions (written into the Why lines):
  * spindle M3 (clockwise). CLIMB = the kept material on the RIGHT of the bit's travel; CONVENTIONAL the other way.
  * pockets and rasters cut BOTH directions (zig-zag) - Joe's rule 10-11, "cut both directions".
  * depth levels go down by the depth per pass and the last one lands exactly on the depth asked."""
import math

import numpy as np
from scipy import ndimage
from shapely import distance as sh_distance
from shapely import points as sh_points
from shapely.geometry import LineString, MultiLineString, Point, Polygon

from . import bits as B
from . import geom as G


def levels(depth, step):
    """z levels from the top (0) down to -depth, the last exactly -depth"""
    depth, step = float(depth), float(step)
    if depth <= 0 or step <= 0:
        raise ValueError(f"depth {depth} / depth per pass {step} must be > 0")
    n = max(1, int(math.ceil(depth / step - 1e-9)))
    return [-min(depth, step * (k + 1)) for k in range(n)]


def _resample(ring, closed, max_seg=None):
    """points + cumulative distance; a closed ring repeats its first point at the end"""
    p = np.asarray(ring, float)
    if closed:
        p = np.vstack([p, p[:1]])
    s = np.r_[0.0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]
    return p, s


def _cut_at(p, s, marks):
    """insert points at the distances `marks` along polyline (p, s); returns (pts, s)"""
    marks = np.unique(np.clip(np.asarray(marks, float), 0, s[-1]))
    s2 = np.unique(np.r_[s, marks])
    x = np.interp(s2, s, p[:, 0])
    y = np.interp(s2, s, p[:, 1])
    return np.c_[x, y], s2


# ------------------------------------------------------------------------------------------------ profile
def tab_lift(eff):
    """the length of PATH the bit is lifted over at each tab. As always, that is the tab width typed (the wood left is then the width
    less the bit's diameter). With tab_width_is_wood ON (T2 11-17-2026; off unless it is turned on) the width typed is the WOOD LEFT
    across the cut on a straight run, so the lift is the width plus the bit's diameter."""
    w = eff["tab_width"]
    return w + B.bit(eff["tool"])["dia"] if eff.get("tab_width_is_wood") else w


def profile(region, lines_, side, tool, depth, step, feed, plunge, direction="climb", tabs=None, ramp_in=None, lead_in=0.0):
    """side: outside | inside | on. tabs = dict(count, width, height) on the outside rings of the LAST passes (cut-outs).
    ramp_in = ramp length (in) - each pass goes down along the path instead of plunging (then re-cuts the ramp at full depth)."""
    b = B.bit(tool)
    r = b["dia"] / 2.0
    zs = levels(depth, step)
    rings = []                                               # (points, keep_side_is_region, is_outer_ring)
    if side == "outside":
        g = G.offset(region, r)
        keep_region = True
    elif side == "inside":
        g = G.offset(region, -r)
        keep_region = False
    elif side == "on":
        g = region
        keep_region = True
    else:
        raise ValueError("side: outside, inside or on")
    for poly in G.polys(g):
        ext, *holes = G.rings_of(poly)
        rings.append((ext, True))
        rings += [(h, False) for h in holes]
    if side == "inside" and region is not None and not region.is_empty and not rings:
        raise ValueError(f"the {b['dia']} in bit does not fit inside these vectors")
    segs = []
    for ring, outer in rings:
        # climb: kept material on the right. The region is LEFT of a CCW exterior ring and LEFT of a CW hole ring (shapely standard).
        region_left_ccw = outer                              # CCW on an outer ring keeps the region on the left
        want_region_right = (direction == "climb") == keep_region
        ccw = (not region_left_ccw) if want_region_right else region_left_ccw
        pts = G.oriented(ring, ccw)
        segs += _ring_passes(pts, True, zs, feed, plunge, tabs if (outer and side == "outside" and tabs) else None, ramp_in, depth)
    for ln in lines_ or []:
        if side != "on":
            continue
        segs += _ring_passes(np.asarray(ln.coords), False, zs, feed, plunge, None, ramp_in, depth)
    return segs


def _ring_passes(pts, closed, zs, feed, plunge, tabs, ramp_in, depth):
    p, s = _resample(pts, closed)
    L = s[-1]
    if L < 1e-6:
        return []
    marks = []
    tab_spans = []
    if tabs and tabs.get("count", 0) > 0:
        n = int(tabs["count"])
        w = float(tabs.get("width", 0.375))
        for k in range(n):
            c = (k + 0.5) * L / n
            tab_spans.append((c - w / 2, c + w / 2))
            marks += [c - w / 2, c + w / 2]
            if k:                                              # a point at pass depth BETWEEN two tabs: on one long straight side
                marks.append(c - L / (2 * n))                  # the move from one tab to the next stayed up at tab height and left
                                                               # a skin the whole way (10-23 #142: 19.7 in on each long side of the
                                                               # arched L11 panel)
    ramp = float(ramp_in or 0.0)
    # an open line ramps the same way when it is long enough. It used to require a closed ring, so the
    # default 1 in profile ramp was ignored and the bit plunged on the start of the line.
    if ramp > 0 and L > 2.5 * ramp:
        marks.append(ramp)
    else:
        ramp = 0.0
    if marks:
        p, s = _cut_at(p, s, marks)
    tab_z = -depth + float(tabs.get("height", 0.125)) if tab_spans else None
    out = []
    zprev = 0.0
    for z in zs:
        zz = np.full(len(s), z)
        if tab_z is not None and z < tab_z:
            for a, b_ in tab_spans:
                zz[(s >= a - 1e-9) & (s <= b_ + 1e-9)] = tab_z
        seg, sp = np.c_[p, zz], s
        if tab_z is not None and z < tab_z:
            # a tab rises STRAIGHT up at its edges (each edge point twice: at the pass depth and on the tab) - a single edge point
            # would slope the move from the point before it, maybe a whole side away, and leave a wedge of wood along that side
            up = np.r_[False, (zz[1:] > zz[:-1])]
            down = np.r_[(zz[:-1] > zz[1:]), False]
            rep = 1 + up + down
            seg, sp = np.repeat(seg, rep, axis=0), np.repeat(s, rep)
            first = np.cumsum(rep) - rep
            seg[first[up], 2] = z
            seg[(first + rep - 1)[down], 2] = z
        if ramp > 0:
            k = int(np.searchsorted(sp, ramp - 1e-9))
            head = seg[:k + 1].copy()
            head[:, 2] = np.maximum(zprev + (z - zprev) * sp[:k + 1] / ramp, seg[:k + 1, 2])
            if closed:
                # ramp down along the first `ramp` inches, go round, then re-cut the ramp at full depth
                seg = np.vstack([head, seg[k + 1:], seg[1:k + 1]])
            else:
                # same ramp, then back over it at full depth, then the rest of the line. Ends at the far end.
                back = head[::-1].copy()
                back[:, 2] = z
                seg = np.vstack([head, back[1:], seg[1:]])
            seg[0, 2] = zprev                                  # the segment starts at the previous level (no plunge into wood)
        out.append(dict(pts=seg, feed=feed, plunge=plunge))
        zprev = z
        if not closed:                                         # an open line: come back the other way next pass (both directions)
            p, s = p[::-1], s[-1] - s[::-1]
    return out


# ------------------------------------------------------------------------------------------------ pocket
def pocket(region, tool, depth, step, feed, plunge, stepover, strategy="offset", angle=0.0, finish_wall=True):
    """clear the region down to -depth. strategy offset (rings, inside out, linked when the link stays in the pocket) or raster
    (zig-zag lines at `angle`, both directions, then one ring round the wall)."""
    b = B.bit(tool)
    r = b["dia"] / 2.0
    so = float(stepover) * b["dia"]
    A = G.offset(region, -r)
    if A.is_empty:
        raise ValueError(f"the {b['dia']} in bit does not fit inside the pocket")
    zs = levels(depth, step)
    segs = []
    for poly in G.polys(A):
        paths = _offset_rings(poly, so) if strategy == "offset" else _raster(poly, so, angle, finish_wall)
        for z in zs:
            for path in paths:
                segs.append(dict(pts=np.c_[path, np.full(len(path), z)], feed=feed, plunge=plunge))
    return segs


def _offset_rings(poly, so):
    """rings from the centre out, joined into as few paths as possible (a link is a feed move that stays inside the pocket)"""
    rings = []
    cur = poly
    while not cur.is_empty:
        for p in G.polys(cur):
            for k, rg in enumerate(G.rings_of(p)):
                rings.append(G.oriented(rg, k == 0))           # CCW outer = climb for the kept wall outside the pocket
        cur = G.offset(cur, -so)
    rings = rings[::-1]                                        # inside out
    zone = G.offset(poly, 1e-4)
    paths = []
    for rg in rings:
        closed = np.vstack([rg, rg[:1]])
        if paths:
            last = paths[-1][-1]
            d = np.hypot(*(closed[:, :2] - last).T)
            k = int(np.argmin(d))
            closed = np.vstack([closed[k:-1], closed[:k + 1]])
            if zone.contains(LineString([last, closed[0]])) and d[k] < 3 * so + 1e-9:
                paths[-1] = np.vstack([paths[-1], closed])
                continue
        paths.append(closed)
    return paths


def _raster(poly, so, angle, finish_wall):
    rot = G.affinity.rotate(poly, -angle, origin=(0, 0), use_radians=False)
    x0, y0, x1, y1 = rot.bounds
    ys = np.arange(y0 + so * 0.5, y1, so)
    if not len(ys):
        ys = np.array([(y0 + y1) / 2])
    lines_ = []
    for k, y in enumerate(ys):
        g = rot.intersection(LineString([(x0 - 1, y), (x1 + 1, y)]))
        parts = [g] if isinstance(g, LineString) else [x for x in getattr(g, "geoms", []) if isinstance(x, LineString)]
        parts = [np.asarray(q.coords) for q in parts if q.length > 1e-6]
        parts = [q if q[-1, 0] >= q[0, 0] else q[::-1] for q in parts]       # every piece left -> right
        parts.sort(key=lambda a: a[0, 0])
        if k % 2:                                              # zig-zag: every other line right -> left (both directions)
            parts = [q[::-1] for q in parts[::-1]]
        lines_.append(parts)
    zone = G.offset(rot, 1e-4)
    paths = []
    for row in lines_:
        for q in row:
            if paths and zone.contains(LineString([paths[-1][-1], q[0]])) and np.hypot(*(paths[-1][-1] - q[0])) < 2.5 * so:
                paths[-1] = np.vstack([paths[-1], q])
            else:
                paths.append(q)
    if finish_wall:
        for k, rg in enumerate(G.rings_of(rot)):
            paths.append(np.vstack([G.oriented(rg, k == 0), G.oriented(rg, k == 0)[:1]]))
    back = []
    for pth in paths:
        ls = G.affinity.rotate(LineString(pth), angle, origin=(0, 0), use_radians=False)
        back.append(np.asarray(ls.coords))
    return back


# ------------------------------------------------------------------------------------------------ drill
def drill(points_xy, tool, depth, peck, plunge, clear=0.1):
    """peck drill each point: down by `peck` into fresh wood, out to `clear` above the top, back down fast to 0.02 above the last depth"""
    segs = []
    for x, y in points_xy:
        pts = [(x, y, 0.0)]
        zs = levels(depth, peck)
        for k, z in enumerate(zs):
            pts.append((x, y, z))
            if k < len(zs) - 1:
                pts += [(x, y, clear), (x, y, z + 0.02)]
        segs.append(dict(pts=np.array(pts, float), feed=plunge, plunge=plunge, drill=True))
    return segs


def drill_points(vectors, tool, tol=0.02):
    """centres of the closed vectors that are circles about the bit's size (within tol) -> drill points; others are not drills"""
    b = B.bit(tool)
    out = []
    for v in vectors:
        if not v.get("closed"):
            continue
        p = np.asarray(v["pts"], float)
        c = p.mean(axis=0)
        rr = np.hypot(*(p - c).T)
        if rr.max() - rr.min() < 0.01 and abs(2 * rr.mean() - b["dia"]) <= tol:
            out.append((float(c[0]), float(c[1])))
    return out


# ------------------------------------------------------------------------------------------------ V-carve
def vcarve(region, tool, max_depth, step, feed, plunge, flat_tool=None, flat_feeds=None, res=None, start_depth=0.0):
    """V-carve the region with a V-bit: the tip follows the region's centre line (medial axis) at depth = distance to the edge / tan(half
    angle), so the cone touches both edges and the corners come out sharp. Where that would go deeper than max_depth the carving is
    FLAT-BOTTOMED at max_depth: the V-bit traces the flat area's edge (the walls) and the flat floor is cleared by flat_tool (or by the
    V-bit itself in rings when no flat tool is given). Returns (v_segments, flat_segments, info)."""
    b = B.bit(tool)
    if b["shape"] != "v":
        raise ValueError(f"T{tool} is not a V-bit")
    max_depth = float(max_depth)
    if max_depth > b["flute"] + 1e-9:
        raise ValueError(f"T{tool}: {max_depth} deep is past the {b['flute']} in of the cone we know ({b['source']})")
    tan = math.tan(math.radians(b["angle"] / 2.0))
    wmax = max_depth * tan                                       # half-width at max depth
    v_segs, flat_segs, info = [], [], dict(polygons=0, flat_area_in2=0.0, skeleton_in=0.0, flat_polys=[])
    for poly in G.polys(region):
        info["polygons"] += 1
        stroke = 2.0 * poly.area / max(poly.length, 1e-9)        # about the stroke width; off-centre by rr/2 leaves uncut, never a gouge
        rr = res or float(np.clip(stroke / 60.0, 0.0015, 0.004))
        paths = medial_paths(poly, rr)
        bnd = poly.boundary
        for pth in paths:
            d = sh_distance(sh_points(pth), bnd)
            p3 = G.simplify(np.c_[pth, -np.minimum(d / tan, max_depth) - start_depth], 0.0005)   # 3D: keeps the points where the depth bends
            d = sh_distance(sh_points(p3[:, :2]), bnd)         # then every kept point's depth from its EXACT distance to the edge
            p3[:, 2] = -np.minimum(d / tan, max_depth) - start_depth
            info["skeleton_in"] += G.length(p3[:, :2])
            v_segs.append(p3)
        F = G.offset(poly, -wmax)
        if not F.is_empty and F.area > 1e-6:
            info["flat_area_in2"] += F.area
            for fp in G.polys(F):                                 # the walls: trace the flat area's edge at max depth
                for k, rg in enumerate(G.rings_of(fp)):
                    rg = G.oriented(rg, k == 0)
                    v_segs.append(np.c_[np.vstack([rg, rg[:1]]), np.full(len(rg) + 1, -max_depth - start_depth)])
            for fp in G.polys(F):
                done = False
                if flat_tool:
                    fz = flat_feeds or {}
                    try:
                        flat_segs += pocket(fp, flat_tool, max_depth + start_depth, fz.get("depth_per_pass", 0.125), fz.get("feed", 100),
                                            fz.get("plunge", 15), fz.get("stepover", 0.4), strategy="offset")
                        info["flat_polys"].append(fp)
                        done = True
                    except ValueError:                            # a sliver narrower than the flat bit: the V-bit takes it
                        pass
                if not done:                                      # V-bit rings 0.02 apart: the ridge left is 0.01 / tan(half angle)
                    step_in = 0.02
                    cur = G.offset(fp, -step_in)
                    while not cur.is_empty:
                        for q in G.polys(cur):
                            for k, rg in enumerate(G.rings_of(q)):
                                rg = G.oriented(rg, k == 0)
                                v_segs.append(np.c_[np.vstack([rg, rg[:1]]), np.full(len(rg) + 1, -max_depth - start_depth)])
                        cur = G.offset(cur, -step_in)
    v_segs = order(v_segs)
    out = []
    zs = levels(max_depth + start_depth, step) if step and step < max_depth + start_depth else [-(max_depth + start_depth)]
    for zl in zs:                                                  # multi-pass: each pass clamps the depth at its level
        for p3 in v_segs:
            q = p3.copy()
            q[:, 2] = np.maximum(q[:, 2], zl)
            if q[:, 2].max() > -1e-4 and q[:, 2].min() > -1e-4:
                continue
            out.append(dict(pts=q, feed=feed, plunge=plunge))
    return out, flat_segs, info


def medial_paths(poly, res):
    """the medial axis of a polygon as polylines (XY), from a fine raster: fill -> skeleton -> walk the pixel graph"""
    import cv2
    from ._sk import morphology
    medial_axis = morphology().medial_axis
    x0, y0, x1, y1 = poly.bounds
    pad = 3
    W = int(math.ceil((x1 - x0) / res)) + 2 * pad + 1
    H = int(math.ceil((y1 - y0) / res)) + 2 * pad + 1
    if W * H > 60_000_000:
        raise ValueError(f"V-carve raster {W} x {H} too big - split the vectors")
    img = np.zeros((H, W), np.uint8)
    S = 16                                                        # cv2 sub-pixel shift (4 bits)

    def ij(ring):
        a = np.asarray(ring)
        return np.round(np.c_[(a[:, 0] - x0) / res + pad, (a[:, 1] - y0) / res + pad] * S).astype(np.int32)
    cv2.fillPoly(img, [ij(poly.exterior.coords)], 1, lineType=cv2.LINE_8, shift=4)
    for h in poly.interiors:
        cv2.fillPoly(img, [ij(h.coords)], 0, lineType=cv2.LINE_8, shift=4)
    sk = medial_axis(img.astype(bool), rng=0)   # the ridge of the distance map (plain thinning drifts off-centre in tapering strokes: 5 % uncut).
                                                # rng is the tie-break. Left open, the same letter is a different stroke next plan, and a program that just passed goes stale.
    paths = _walk(sk)
    out = []
    for pth in paths:
        xy = np.c_[x0 + (pth[:, 1] - pad) * res, y0 + (pth[:, 0] - pad) * res]
        if len(xy) >= 2:
            out.append(xy)
        elif len(xy) == 1:
            out.append(np.vstack([xy, xy]))
    return out


def _walk(sk):
    """skeleton pixels -> polylines between junctions / ends (8-connected); loops become closed polylines"""
    ii, jj = np.nonzero(sk)
    if not len(ii):
        return []
    idx = -np.ones(sk.shape, np.int64)
    idx[ii, jj] = np.arange(len(ii))
    nb = []
    offs = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]
    H, W = sk.shape
    for k in range(len(ii)):
        i, j = ii[k], jj[k]
        n = []
        for di, dj in offs:
            a, b_ = i + di, j + dj
            if 0 <= a < H and 0 <= b_ < W and idx[a, b_] >= 0:
                n.append(int(idx[a, b_]))
        nb.append(n)
    deg = np.array([len(n) for n in nb])
    node = deg != 2
    seen = set()
    paths = []
    for s in np.nonzero(node)[0]:
        for t in nb[s]:
            e = (min(s, t), max(s, t))
            if e in seen:
                continue
            seen.add(e)
            path = [s, t]
            prev, cur = s, t
            while not node[cur]:
                nxt = [q for q in nb[cur] if q != prev and (min(cur, q), max(cur, q)) not in seen]
                if not nxt:
                    break
                q = nxt[0]
                seen.add((min(cur, q), max(cur, q)))
                path.append(q)
                prev, cur = cur, q
            paths.append(path)
    for k in range(len(ii)):                                      # pure loops (no node at all)
        if node[k]:
            continue
        for t in nb[k]:
            e = (min(k, t), max(k, t))
            if e in seen:
                continue
            seen.add(e)
            path = [k, t]
            prev, cur = k, t
            while cur != k:
                nxt = [q for q in nb[cur] if q != prev and (min(cur, q), max(cur, q)) not in seen]
                if not nxt:
                    break
                q = nxt[0]
                seen.add((min(cur, q), max(cur, q)))
                path.append(q)
                prev, cur = cur, q
            paths.append(path)
    if not paths:                                                  # an isolated dot
        paths = [[int(k)] for k in np.nonzero(deg == 0)[0]]
    return [np.c_[ii[p], jj[p]].astype(float) for p in paths]


def order(paths3):
    """greedy nearest-start ordering (a path may be cut backwards) - fewer, shorter rapids"""
    left = list(range(len(paths3)))
    if not left:
        return []
    out = []
    cur = np.array([0.0, 0.0])
    while left:
        best, bd, rev = None, 1e18, False
        for k in left:
            p = paths3[k]
            d0 = float(np.hypot(*(p[0, :2] - cur)))
            d1 = float(np.hypot(*(p[-1, :2] - cur)))
            if d0 < bd:
                best, bd, rev = k, d0, False
            if d1 < bd:
                best, bd, rev = k, d1, True
        p = paths3[best][::-1] if rev else paths3[best]
        out.append(p)
        cur = p[-1, :2]
        left.remove(best)
    return out


# ------------------------------------------------------------------------------------------------ engrave
def engrave(lines_, tool, depth, step, feed, plunge):
    """follow open (or closed) lines ON the line at a fixed depth, passes going both ways"""
    zs = levels(depth, step)
    segs = []
    for ln in lines_:
        pts = np.asarray(ln.coords if hasattr(ln, "coords") else ln, float)
        segs += _ring_passes(pts, False, zs, feed, plunge, None, None, depth)
    return segs


__all__ = ["levels", "profile", "pocket", "drill", "drill_points", "vcarve", "medial_paths", "order", "engrave", "Point", "Polygon",
           "MultiLineString", "ndimage"]
