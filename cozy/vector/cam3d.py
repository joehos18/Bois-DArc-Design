"""3D toolpath STRATEGIES on a heightmap target (checklist D, 10-20): the Fusion MANUFACTURE 3D menu, FreeCAD's 3D ops and Carveco's
machine-relief choices, as our own code on the same drop-cutter the Relief op uses (relief_cam.drop: the lowest the bit can sit without
touching the target anywhere under it - every pass rides that, so no strategy can gouge the model).

The target is a heightmap in G54 inches (Z <= 0, 0 = the blank top): a relief .npy, or the job's MANUFACTURING MODEL (the design's part
rasterised by mfg_model). Every strategy works inside a boundary (the op's vectors, else the whole model) and is STOCK AWARE: `top` is the
wood the earlier 3D ops of the setup leave (their reach + ridges, relief_cam.after / scallop), so a finish steps down in layers where a
rough could not reach, and a corner / pencil pass cuts only where the bit before it left wood.

  ROUGH   zlevel        flat bit, z-levels, zig-zag rows (both directions) + a loop round each level's edge  (relief_cam.rough)
          pocket3d      z-levels, offset rings from each level's edge inwards, linked inside the level
          adaptive3d    z-levels deeper than a pocket's, the level cleared from a helix outwards in rings no more than `stepover` apart
                        (constant engagement: the bit never slots, so it takes 2-3 x the depth per level at the same load)
  FINISH  parallel      raster rows at an angle, both directions or one way (climb / conventional)
          contour       constant-Z waterlines `stepdown` apart, only where the surface is steeper than `min_slope` (walls)
          horizontal    the flat areas only (found from the model), offset rings at their own height, any bit
          flat          the flat areas cleared with a FLAT bit, stepping down from the wood above in `depth_per_pass` layers
          scallop       rings that follow the boundary over the surface, a constant 3D stepover (the same scallop on slopes)
          pencil        the valleys a ball touches on two sides (where a ball `bitangency` x bigger leaves wood): their centre lines
          spiral        an Archimedean spiral from the centre out, clipped to the boundary
          radial        spokes from the centre, as many as keep the outer ends `stepover` apart
          morphed_spiral one spiral that morphs from the boundary's shape to its centre (distance rings, each blended into the next)
          steep_shallow contour on the steep part, parallel on the shallow part, `overlap` deg shared
          corner        rest machining: parallel rows only where the bit before it (rest_tool / the earlier ops) left more than 0.004
          project       the op's curves carried on the model surface, `depth` below it, stepped down from the wood (engrave / V on a curved part)
Each finish returns its ZONE (where it is meant to leave the finish - the audit judges uncut wood only there) and the RIDGES its pass
spacing leaves (for the audit's uncut check, like relief_cam.scallop does for the raster)."""
import math

import numpy as np
from scipy import ndimage
from shapely.geometry import LineString, Polygon

from . import bits as B
from . import geom as G
from . import relief_cam as RC

ROUGH = ("zlevel", "pocket3d", "adaptive3d")
FINISH = ("parallel", "contour", "horizontal", "flat", "scallop", "pencil", "spiral", "radial", "morphed_spiral", "steep_shallow",
          "corner", "project", "ramp", "morph", "blend")
KINDS = ROUGH + FINISH
REST = 0.004            # a rest pass cuts only where it improves the wood by more than this


# ------------------------------------------------------------------------------------------------ grid helpers
def grid_xy(Z, x0, y0, res):
    ny, nx = Z.shape
    return np.meshgrid(x0 + np.arange(nx) * res, y0 + np.arange(ny) * res)


def slope_deg(Z, res):
    """the surface's steepness per cell, degrees from flat"""
    gy, gx = np.gradient(Z, res)
    return np.degrees(np.arctan(np.hypot(gx, gy)))


def sample(grid, x0, y0, res, P, order=1):
    P = np.asarray(P, float)
    return ndimage.map_coordinates(grid, [(P[:, 1] - y0) / res, (P[:, 0] - x0) / res], order=order, mode="nearest")


def mask_polys(M, x0, y0, res, min_area=None):
    """a boolean grid -> shapely polygons (outer rings + holes) in G54, cell centres on the outline"""
    import cv2
    M = np.ascontiguousarray(M.astype(np.uint8))
    if not M.any():
        return Polygon()
    cs, hier = cv2.findContours(M, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if hier is None:
        return Polygon()
    hier = hier[0]
    to = lambda c: [(x0 + float(p[0][0]) * res, y0 + float(p[0][1]) * res) for p in c]
    polys = []
    for i, c in enumerate(cs):
        if hier[i][3] != -1 or len(c) < 3:
            continue
        holes = []
        k = hier[i][2]
        while k != -1:
            if len(cs[k]) >= 3:
                holes.append(to(cs[k]))
            k = hier[k][0]
        p = Polygon(to(c), holes).buffer(0)
        if not p.is_empty and (min_area is None or p.area >= min_area):
            polys.append(p)
    from shapely.ops import unary_union
    return unary_union(polys) if polys else Polygon()


def dense(P, step):
    """a polyline resampled every `step` (its corners kept)"""
    P = np.asarray(P, float)
    out = [P[:1]]
    for a, b in zip(P[:-1], P[1:]):
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        n = max(1, int(math.ceil(L / step)))
        t = np.linspace(0, 1, n + 1)[1:, None]
        out.append(a + (b - a) * t)
    return np.vstack(out)


def order_paths(paths, start=(0.0, 0.0), closed=False, keep_dir=False):
    """nearest-next ordering: open paths may run backwards (never with keep_dir: a climb direction already set), closed ones start at
    their nearest point"""
    left = [np.asarray(p, float) for p in paths if len(p) >= 2]
    out, cur = [], np.asarray(start, float)
    while left:
        best = None
        for i, p in enumerate(left):
            if closed and np.allclose(p[0], p[-1]):
                d = np.hypot(*(p[:, :2] - cur[:2]).T)
                k = int(np.argmin(d))
                cand = (d[k], i, k, False)
            else:
                d0, d1 = math.hypot(*(p[0, :2] - cur[:2])), math.hypot(*(p[-1, :2] - cur[:2]))
                cand = (d0, i, None, False) if keep_dir else (min(d0, d1), i, None, d1 < d0)
            if best is None or cand[0] < best[0]:
                best = cand
        _, i, k, rev = best
        p = left.pop(i)
        if k is not None and k:
            p = np.vstack([p[k:-1], p[:k + 1]])
        elif rev:
            p = p[::-1]
        out.append(p)
        cur = p[-1]
    return out


def _ball(R):
    return (lambda rho: np.where(rho <= R, R - np.sqrt(np.clip(R * R - rho * rho, 0, None)), np.inf)), R


def drop_profile(Z, res, prof, inflate=None):
    """relief_cam.drop for any (profile, radius) - a virtual bit (the pencil's bigger ball)"""
    f, r = prof
    inflate = 0.6 * res if inflate is None else inflate
    n = int(math.ceil((r + inflate) / res))
    yy, xx = np.mgrid[-n:n + 1, -n:n + 1] * res
    p = f(np.maximum(np.hypot(xx, yy) - inflate, 0.0))
    fp = np.isfinite(p)
    return ndimage.grey_dilation(Z, footprint=fp, structure=-np.where(fp, p, 0.0), mode="nearest")


def reach_of(tip, res, prof):
    """the surface a bit leaves when its tip rides `tip` everywhere (grey erosion by its profile)"""
    f, r = prof
    n = int(math.ceil(r / res))
    yy, xx = np.mgrid[-n:n + 1, -n:n + 1] * res
    p = f(np.hypot(xx, yy))
    fp = np.isfinite(p)
    return ndimage.grey_erosion(tip, footprint=fp, structure=-np.where(fp, p, 0.0), mode="nearest")


def ridges(Z, res, tool, spacing, across=None):
    """the ridge height (vertical) a ball / any bit leaves between passes `spacing` apart (horizontal, a number or a grid) on a surface
    rising `across` (tan of the slope ACROSS the passes; default the full slope - the worst case). Walls (> 80 deg): no ridge."""
    f, r = B.profile_fn(tool)
    if across is None:
        gy, gx = np.gradient(Z, res)
        across = np.hypot(gx, gy)
    k = np.sqrt(1.0 + across * across)
    s = np.broadcast_to(np.asarray(spacing, float), Z.shape)
    h = np.where(across > 6.0, 0.0, np.minimum(f(np.minimum(s * k / 2.0, r * 0.999)) * k, r))
    return np.nan_to_num(h, nan=0.0, posinf=r)


# ------------------------------------------------------------------------------------------------ path -> cutting segments
def ride(paths, tip, x0, y0, res, feed, plunge, keep=None, top=None, step=None, tool=None, closed=False):
    """2D paths -> segments riding the tip surface (relief_cam._follow refines where the bit rolls off an edge). keep: a 0/1 grid - cut
    only where it is set (stretches shorter than 1/4 in between kept parts are bridged). top + step: where the wood left above the
    finish is deeper than `step`, the stretch first steps down in layers (the bit never takes more than `step` at once)."""
    segs = []
    under = RC.drop(top, res, tool, inflate=0.0) if (top is not None and step and tool) else None
    nb = int(round(0.25 / (res * 0.75)))
    for path in paths:
        back = dense(path, res * 0.75)
        if len(back) < 2:
            continue
        Fp = RC._follow(tip, x0, y0, res, back)
        if keep is not None:
            k = RC._bridge(RC._sample(keep, x0, y0, res, Fp[:, 0], Fp[:, 1]) > 0.5, nb)
        else:
            k = np.ones(len(Fp), bool)
        zt = Fp[:, 2]
        if under is not None:
            wt = np.maximum(RC._safe_sample(under, x0, y0, res, Fp[:, 0], Fp[:, 1]), zt)
            for m in range(1, 200):
                zl = np.maximum(zt, wt - m * step)
                # The final pass bridges/expands its keep mask. Prepare those
                # SAME stretches, including newly refined cliff points.
                need = (zl > zt + 1e-9) & k
                if not need.any():
                    break
                d = np.diff(np.r_[0, need.astype(np.int8), 0])
                for s_, e in zip(np.nonzero(d == 1)[0], np.nonzero(d == -1)[0] - 1):
                    P = np.c_[Fp[s_:e + 1, :2], zl[s_:e + 1]]
                    if len(P) == 1:
                        P = np.vstack([P, P])
                    segs.append(dict(pts=G.simplify(RC._stairs(P), 0.0005), feed=feed, plunge=plunge))
        d = np.diff(np.r_[0, k.astype(np.int8), 0])
        for s_, e in zip(np.nonzero(d == 1)[0], np.nonzero(d == -1)[0] - 1):
            P = Fp[s_:e + 1]
            if len(P) == 1:
                P = np.vstack([P, P])
            segs.append(dict(pts=G.simplify(P, 0.0005), feed=feed, plunge=plunge))
    if segs:
        RC._links(segs, RC.drop(top if top is not None else np.zeros_like(tip), res, tool), x0, y0, res)
    return segs


def _clip(boundary, tool, res):
    b = B.bit(tool)
    return G.offset(boundary, -(b["dia"] / 2.0 + res))        # one cell more: the inflated bit never rides up on the wood outside


def _inside(clip, Z, x0, y0, res):
    from shapely import contains_xy
    X, Y = grid_xy(Z, x0, y0, res)
    return contains_xy(clip, X, Y) if not clip.is_empty else np.zeros(Z.shape, bool)


def _lines_in(geom):
    if geom.is_empty:
        return []
    if isinstance(geom, LineString):
        return [np.asarray(geom.coords)]
    return [np.asarray(g.coords) for g in getattr(geom, "geoms", []) if isinstance(g, LineString) and len(g.coords) >= 2]


def _clip_lines(paths, clip):
    out = []
    for p in paths:
        if len(p) < 2:
            continue
        out += [q for q in _lines_in(LineString(p).intersection(clip)) if len(q) >= 2]
    return out


# ------------------------------------------------------------------------------------------------ finishing strategies
def parallel(Z, x0, y0, res, boundary, tool, angle, stepover, feed, plunge, top=None, step=None, direction="both", cross=False):
    """raster rows at `angle`; direction both = zig-zag (Joe 10-11: cut both directions), climb / conventional = every row the same way"""
    if direction == "both":
        segs, tip = RC.finish(Z, x0, y0, res, boundary, tool, angle, stepover, feed, plunge, top=top if top is not None else np.zeros_like(Z),
                              step=step or 0.4 * B.bit(tool)["dia"], cross=cross)
    else:
        tip = RC.drop(Z, res, tool)
        rows = list(RC._rows(_clip(boundary, tool, res), angle, stepover, res))
        t = math.radians(angle)
        u = np.array([math.cos(t), math.sin(t)])
        rows = [r if (np.dot(r[-1] - r[0], u) >= 0) == (direction == "climb") else r[::-1] for r in rows]
        segs = ride(rows, tip, x0, y0, res, feed, plunge, top=top, step=step or 0.4 * B.bit(tool)["dia"], tool=tool)
    zone = boundary
    rid = RC.scallop(Z, res, tool, stepover, angle, cross)
    return segs, dict(zone=zone, ridges=rid)


def _contours(grid, level, x0, y0, res, mask=None):
    from ._sk import sk
    measure = sk("measure")
    out = []
    for c in measure.find_contours(grid, level, mask=mask):
        if len(c) < 3:
            continue
        out.append(np.c_[x0 + c[:, 1] * res, y0 + c[:, 0] * res])
    return out


def contour(Z, x0, y0, res, boundary, tool, stepdown, feed, plunge, top=None, min_slope=30.0, direction="climb", step=None):
    """waterlines: the tip surface cut at heights `stepdown` apart, kept only where the model is steeper than min_slope (walls - on the
    flats the levels would lie far apart). Climb: the higher wood on the bit's right (M3)."""
    tip = RC.drop(Z, res, tool)
    clip = _clip(boundary, tool, res)
    inside = _inside(clip, Z, x0, y0, res)
    if not inside.any():
        return [], dict(zone=Polygon(), ridges=np.zeros_like(Z))
    sl = slope_deg(Z, res)
    steep = ndimage.binary_dilation(sl >= min_slope, iterations=2) & inside
    zmax, zmin = float(tip[inside].max()), float(tip[inside].min())
    paths = []
    for zl in np.arange(zmax - stepdown * 0.5, zmin - 1e-9, -stepdown):
        for c in _contours(tip, zl, x0, y0, res, mask=inside):        # (no contour runs along the clip's own edge)
            # climb: the higher side (the wood that stays) on the bit's right
            mid = len(c) // 2
            d = c[min(mid + 1, len(c) - 1)] - c[mid - 1]
            nrm = np.array([d[1], -d[0]]) / (np.hypot(*d) or 1.0)       # right-hand normal
            pr = c[mid] + nrm * res * 2
            hi_right = sample(tip, x0, y0, res, pr[None, :])[0] > zl
            if hi_right != (direction == "climb"):
                c = c[::-1]
            paths.append(c)
    paths = order_paths(paths, closed=True, keep_dir=True)
    segs = ride(paths, tip, x0, y0, res, feed, plunge, keep=steep.astype(np.float32), top=top, step=step, tool=tool)
    gy, gx = np.gradient(Z, res)
    gm = np.hypot(gx, gy)
    rid = ridges(Z, res, tool, stepdown / np.maximum(gm, 1e-3), gm)
    zone = mask_polys(ndimage.binary_erosion(sl >= min_slope, iterations=1) & inside, x0, y0, res, min_area=res * res * 25)
    return segs, dict(zone=zone.buffer(B.bit(tool)["dia"] / 2.0) if not zone.is_empty else zone, ridges=rid)


def flats(Z, res, tool, inside, max_slope=1.0, tol=0.002):
    """cells of the FLAT areas a bit can sit on: the model within max_slope deg of level AND the drop-cutter tip on the model there
    (the bit really touches the flat, not a wall beside it)"""
    tip = RC.drop(Z, res, tool)
    fl = (slope_deg(Z, res) <= max_slope) & (tip <= Z + tol) & inside
    fl = ndimage.binary_opening(fl, iterations=1)
    return fl, tip


def horizontal(Z, x0, y0, res, boundary, tool, stepover, feed, plunge, top=None, step=None, max_slope=1.0, clear=False):
    """the flats only: each flat area's tip outline -> offset rings at its own height. clear=True (the Flat strategy, a flat bit): from
    the wood above, step down in `step` layers first (a flat floor a rough left high)."""
    from . import toolpaths as TP
    b = B.bit(tool)
    clip = _clip(boundary, tool, res)
    inside = _inside(clip, Z, x0, y0, res)
    fl, tip = flats(Z, res, tool, inside, max_slope)
    lab, n = ndimage.label(fl)
    so = stepover * b["dia"]
    segs, zones = [], []
    wood = top if top is not None else np.zeros_like(Z)
    for k in range(1, n + 1):
        m = lab == k
        if m.sum() < 9:
            continue
        zf = float(np.median(tip[m]))
        P = mask_polys(m, x0, y0, res)
        if P.is_empty:
            continue
        zones.append(P.buffer(b["dia"] / 2.0))
        rings = []
        for poly in G.polys(P):
            rings += TP._offset_rings(poly, so)
        levels = [zf]
        if step:                                               # wood left high over the flat: down in `step` layers first (Flat or Horizontal)
            w = float(np.max(wood[ndimage.binary_dilation(m, iterations=int(math.ceil(b["dia"] / 2 / res)))]))
            if w > zf + 0.005 and step:
                levels = list(np.arange(zf + step * math.floor((w - zf) / step - 1e-9), zf, -step)) + [zf] if w - zf > step else [zf]
                levels = [z for z in levels if z < w - 1e-4] or [zf]
        for zl in levels:
            for rg in order_paths(rings, closed=True):
                back = dense(rg, res * 0.75)
                if len(back) < 2:
                    continue
                Fp = RC._follow(tip, x0, y0, res, back)
                P3 = np.c_[Fp[:, :2], np.maximum(Fp[:, 2], zl)]
                segs.append(dict(pts=G.simplify(P3, 0.0005), feed=feed, plunge=plunge))
    if segs:
        from .cam3d_safety import clear_surface, clear_links
        if b["shape"] in ("flat", "ball"):
            clear_surface(segs, Z, x0, y0, res, tool)
        RC._links(segs, RC.drop(wood, res, tool), x0, y0, res)
        if b["shape"] in ("flat", "ball"):
            clear_links(segs, Z, x0, y0, res, tool)
    from shapely.ops import unary_union
    zone = unary_union(zones) if zones else Polygon()
    return segs, dict(zone=zone, ridges=ridges(Z, res, tool, so, np.zeros_like(Z)))


def _geodesic(inside, Z, res, seeds):
    """surface distance from the seed cells over the model (cost = the 3D length of a step), inside only"""
    from ._sk import sk
    MCP_Geometric = sk("graph").MCP_Geometric
    gy, gx = np.gradient(Z, res)
    cost = np.where(inside, np.sqrt(1.0 + gx * gx + gy * gy), np.inf).astype(np.float64)
    m = MCP_Geometric(cost, fully_connected=True)
    d, _ = m.find_costs([tuple(s) for s in np.argwhere(seeds)])
    return np.where(inside, d * res, np.inf)


def scallop(Z, x0, y0, res, boundary, tool, stepover, feed, plunge, top=None, step=None, inward=True):
    """rings following the boundary over the surface, `stepover` apart measured ON the surface (constant scallop on slopes too)"""
    clip = _clip(boundary, tool, res)
    inside = _inside(clip, Z, x0, y0, res)
    if not inside.any():
        return [], dict(zone=Polygon(), ridges=np.zeros_like(Z))
    tip = RC.drop(Z, res, tool)
    edge = inside & ~ndimage.binary_erosion(inside)
    d = _geodesic(inside, tip, res, edge)
    dm = float(np.nanmax(np.where(np.isfinite(d), d, np.nan)))
    g = np.where(np.isfinite(d), d, -1.0)
    paths = []
    for lv in np.arange(min(stepover * 0.5, dm * 0.5), dm, stepover):
        paths += _contours(g, lv, x0, y0, res)
    if not inward:
        paths = paths[::-1]
    paths = order_paths(paths, closed=True) if paths else []
    segs = ride(paths, tip, x0, y0, res, feed, plunge, top=top, step=step, tool=tool)
    gy, gx = np.gradient(Z, res)
    gm = np.hypot(gx, gy)
    return segs, dict(zone=boundary, ridges=ridges(Z, res, tool, stepover / np.sqrt(1 + gm * gm), gm))


def pencil(Z, x0, y0, res, boundary, tool, stepover, feed, plunge, top=None, step=None, bitangency=1.5, passes=1, thresh=0.002):
    """the valleys: where a ball `bitangency` x this bit's radius would leave more than `thresh` that this bit takes - their centre lines
    (skeleton), and `passes` - 1 offsets each side `stepover` apart"""
    from ._sk import sk
    skeletonize = sk("morphology").skeletonize
    b = B.bit(tool)
    r = b["dia"] / 2.0
    clip = _clip(boundary, tool, res)
    inside = _inside(clip, Z, x0, y0, res)
    tip = RC.drop(Z, res, tool)
    prof = B.profile_fn(tool)
    mine = reach_of(tip, res, prof)
    big = _ball(r * bitangency)
    theirs = reach_of(drop_profile(Z, res, big), res, big)
    zone_m = ((theirs - mine) > thresh) & inside
    zone_m = ndimage.binary_opening(zone_m, iterations=1)
    if not zone_m.any():
        return [], dict(zone=Polygon(), ridges=np.zeros_like(Z))
    sk = skeletonize(zone_m)
    dist = ndimage.distance_transform_edt(~sk) * res
    g = np.where(ndimage.binary_dilation(zone_m, iterations=max(1, int(math.ceil((passes * stepover) / res)))), dist, 1e3)
    paths = _skeleton_paths(sk, x0, y0, res)
    for k in range(1, int(passes)):
        paths += _contours(g, k * stepover, x0, y0, res)
    paths = order_paths(paths)
    segs = ride(paths, tip, x0, y0, res, feed, plunge, top=top, step=step, tool=tool)
    zone = mask_polys(zone_m, x0, y0, res)
    return segs, dict(zone=zone, ridges=np.zeros_like(Z))


def _skeleton_paths(sk, x0, y0, res):
    """a 1-cell skeleton -> polylines (walk from the ends / junctions; loops once)"""
    pts = {tuple(p) for p in np.argwhere(sk)}
    nb = lambda p: [(p[0] + a, p[1] + c) for a in (-1, 0, 1) for c in (-1, 0, 1) if (a or c) and (p[0] + a, p[1] + c) in pts]
    deg = {p: len(nb(p)) for p in pts}
    used = set()
    out = []

    def walk(a, b):
        path = [a, b]
        used.add(frozenset((a, b)))
        while deg[path[-1]] == 2:
            nxt = [q for q in nb(path[-1]) if frozenset((path[-1], q)) not in used]
            if not nxt:
                break
            used.add(frozenset((path[-1], nxt[0])))
            path.append(nxt[0])
        return path
    for p in sorted(pts):
        if deg[p] != 2:
            for q in nb(p):
                if frozenset((p, q)) not in used:
                    out.append(walk(p, q))
    for p in sorted(pts):                                    # loops (every cell degree 2)
        for q in nb(p):
            if frozenset((p, q)) not in used:
                out.append(walk(p, q))
    res_paths = []
    for path in out:
        if len(path) < 3:
            continue
        a = np.asarray(path, float)
        P = np.c_[x0 + a[:, 1] * res, y0 + a[:, 0] * res]
        res_paths.append(G.simplify(P, res * 0.5))
    return res_paths


def _centre(boundary, cx=None, cy=None):
    if cx is not None and cy is not None:
        return float(cx), float(cy)
    c = boundary.centroid
    if not boundary.contains(c):
        c = boundary.representative_point()
    return float(c.x), float(c.y)


def spiral(Z, x0, y0, res, boundary, tool, stepover, feed, plunge, top=None, step=None, cx=None, cy=None, outward=True):
    clip = _clip(boundary, tool, res)
    if clip.is_empty:
        return [], dict(zone=Polygon(), ridges=np.zeros_like(Z))
    c = _centre(boundary, cx, cy)
    R = max(math.hypot(px - c[0], py - c[1]) for px, py in np.asarray(clip.envelope.exterior.coords))
    turns = R / stepover
    n = max(16, int(turns * 2 * math.pi * R / (res * 3)))
    th = np.linspace(0, turns * 2 * math.pi, n)
    rr = stepover * th / (2 * math.pi)
    P = np.c_[c[0] + rr * np.cos(th), c[1] + rr * np.sin(th)]
    paths = _clip_lines([P], clip)
    if not outward:
        paths = [p[::-1] for p in paths[::-1]]
    tip = RC.drop(Z, res, tool)
    segs = ride(paths, tip, x0, y0, res, feed, plunge, top=top, step=step, tool=tool)
    X, Y = grid_xy(Z, x0, y0, res)
    ur = np.stack([X - c[0], Y - c[1]]) / np.maximum(np.hypot(X - c[0], Y - c[1]), 1e-6)
    gy, gx = np.gradient(Z, res)
    across = np.abs(ur[0] * gx + ur[1] * gy)
    return segs, dict(zone=boundary, ridges=ridges(Z, res, tool, stepover, across))


def radial(Z, x0, y0, res, boundary, tool, stepover, feed, plunge, top=None, step=None, cx=None, cy=None, inner=None):
    """spokes from the centre: enough of them that the outer ends are `stepover` apart; they start `inner` out (default 2 x stepover x
    spokes / 2 pi - where they would crowd closer than a quarter stepover)"""
    clip = _clip(boundary, tool, res)
    if clip.is_empty:
        return [], dict(zone=Polygon(), ridges=np.zeros_like(Z))
    c = _centre(boundary, cx, cy)
    R = max(math.hypot(px - c[0], py - c[1]) for px, py in np.asarray(clip.envelope.exterior.coords))
    n = max(8, int(math.ceil(2 * math.pi * R / stepover)))
    r0 = float(inner) if inner is not None else stepover * 0.25 * n / (2 * math.pi)
    paths = []
    for k in range(n):
        a = 2 * math.pi * k / n
        P = np.array([[c[0] + r0 * math.cos(a), c[1] + r0 * math.sin(a)], [c[0] + R * math.cos(a), c[1] + R * math.sin(a)]])
        paths.append(P if k % 2 == 0 else P[::-1])           # in and out: both directions
    paths = _clip_lines(paths, clip)
    if r0 > 0:                                                 # the hub the spokes leave: a small spiral, closed by a ring AT r0
        th = np.linspace(0, (r0 / stepover) * 2 * math.pi, max(16, int(r0 / res * 4)))
        rr = stepover * th / (2 * math.pi)
        hub = np.c_[c[0] + rr * np.cos(th), c[1] + rr * np.sin(th)]
        ta = th[-1] + np.linspace(0, 2 * math.pi, max(16, int(2 * math.pi * r0 / (res * 3))))
        ring = np.c_[c[0] + r0 * np.cos(ta), c[1] + r0 * np.sin(ta)]  # (the spiral alone ends a turn short of r0 on one side)
        paths = _clip_lines([np.vstack([hub, ring[1:]])], clip) + paths
    # TASK_010: the boundary's own edge, last. Spokes meet a straight / cornered boundary at a slant and stop short of it between their
    # ends - the triangles there were left; one pass round the clip (the bit's edge on the boundary) takes them
    for ring_ in [clip] if clip.geom_type == "Polygon" else list(getattr(clip, "geoms", [])):
        for lr in [ring_.exterior] + list(ring_.interiors):
            q = np.asarray(lr.coords)
            if len(q) >= 3:
                paths.append(q)
    tip = RC.drop(Z, res, tool)
    segs = ride(paths, tip, x0, y0, res, feed, plunge, top=top, step=step, tool=tool)
    X, Y = grid_xy(Z, x0, y0, res)
    rho = np.hypot(X - c[0], Y - c[1])
    ur = np.stack([X - c[0], Y - c[1]]) / np.maximum(rho, 1e-6)
    gy, gx = np.gradient(Z, res)
    # the ridges: between spokes they run along the spokes (the slope ACROSS them is the tangential one, spacing the spokes' gap there);
    # inside the hub the passes are the spiral's rings `stepover` apart, so the slope across them is the radial one (TASK_010: the hub
    # was modelled as spokes ~0 apart, so the spiral's real ridges there were counted as wood left - 3.36 % uncut on a 6 x 6 dome)
    in_hub = rho < r0
    across = np.where(in_hub, np.abs(ur[0] * gx + ur[1] * gy), np.abs(-ur[1] * gx + ur[0] * gy))
    sp = np.where(in_hub, stepover, np.minimum(rho * 2 * math.pi / n, stepover))
    return segs, dict(zone=boundary, ridges=ridges(Z, res, tool, sp, across))


def morphed_spiral(Z, x0, y0, res, boundary, tool, stepover, feed, plunge, top=None, step=None):
    """the boundary's own shape shrinking to its centre as ONE spiral: distance rings `stepover` apart, each walked once while it eases
    in to the next ring (no step-over move, no mark where a ring would start)"""
    clip = _clip(boundary, tool, res)
    inside = _inside(clip, Z, x0, y0, res)
    if not inside.any():
        return [], dict(zone=Polygon(), ridges=np.zeros_like(Z))
    d = ndimage.distance_transform_edt(inside) * res
    dm = float(d.max())
    gy, gx = np.gradient(d, res)
    paths = []
    for lv in np.arange(stepover * 0.5, dm, stepover):
        for c in _contours(d, lv, x0, y0, res):
            if not np.allclose(c[0], c[-1]) or len(c) < 8:
                paths.append(c)
                continue
            L = np.r_[0, np.cumsum(np.hypot(*np.diff(c, axis=0).T))]
            t = L / (L[-1] or 1.0)
            gxs, gys = sample(gx, x0, y0, res, c), sample(gy, x0, y0, res, c)
            nn = np.maximum(np.hypot(gxs, gys), 1e-6)
            shift = np.minimum(t * stepover, max(0.0, dm - lv - res))
            q = c + np.c_[gxs / nn, gys / nn] * shift[:, None]          # up the distance field = inwards, blended over the lap
            paths.append(q)
    paths = order_paths(paths)
    tip = RC.drop(Z, res, tool)
    segs = ride(paths, tip, x0, y0, res, feed, plunge, top=top, step=step, tool=tool)
    gz_y, gz_x = np.gradient(Z, res)
    nd = np.maximum(np.hypot(gx, gy), 1e-6)
    across = np.abs((gx / nd) * gz_x + (gy / nd) * gz_y)
    return segs, dict(zone=boundary, ridges=ridges(Z, res, tool, stepover, across))


def steep_shallow(Z, x0, y0, res, boundary, tool, stepover, stepdown, angle, feed, plunge, top=None, step=None, threshold=40.0, overlap=5.0):
    """contour where steeper than threshold - overlap, parallel where shallower than threshold + overlap"""
    sl = slope_deg(Z, res)
    # A standalone finish still meets a solid blank. Bound the preliminary
    # layers by the cutter's plunge limit, including entries beside sprues.
    top = np.zeros_like(Z) if top is None else np.maximum(top, Z)
    peck = B.PECK_MAX.get(tool, {1: 0.30, 2: 0.25, 5: 0.20, 7: 0.20, 4: 0.15}.get(tool, 0.2))
    step = min(step or 0.4 * B.bit(tool)['dia'], peck)
    s1, z1 = contour(Z, x0, y0, res, boundary, tool, stepdown, feed, plunge, top=top, min_slope=max(1.0, threshold - overlap), step=step)
    shallow = ndimage.binary_dilation(sl <= threshold + overlap, iterations=2)
    tip = RC.drop(Z, res, tool)
    rows = list(RC._rows(_clip(boundary, tool, res), angle, stepover, res))
    s2 = ride(rows, tip, x0, y0, res, feed, plunge, keep=shallow.astype(np.float32), top=top, step=step, tool=tool)
    r2 = RC.scallop(Z, res, tool, stepover, angle)
    rid = np.where(sl >= threshold, z1["ridges"], r2)
    segs = s1 + s2
    from .cam3d_safety import clear_surface, clear_links
    clear_surface(segs, Z, x0, y0, res, tool)
    # Rebuild links in the order actually posted (the shallow passes follow
    # the steep passes), and never link below the design's cutter floor.
    RC._links(segs, RC.drop(top, res, tool), x0, y0, res)
    clear_links(segs, Z, x0, y0, res, tool)
    return segs, dict(zone=boundary, ridges=rid)


def corner(Z, x0, y0, res, boundary, tool, angle, stepover, feed, plunge, top, step=None, cross=True):
    """rest machining: parallel rows (and the cross rows where walls run with them) only where this bit improves the wood the earlier
    bits left by more than REST - the corners and coves they could not reach"""
    segs, tip = RC.finish(Z, x0, y0, res, boundary, tool, angle, stepover, feed, plunge, top=top, step=step or 0.4 * B.bit(tool)["dia"],
                          cross=cross, rest=REST)
    mine = RC.after(Z, x0, y0, res, boundary, tool) + RC.scallop(Z, res, tool, stepover, angle, cross)
    zm = (top - mine) > REST
    zone = mask_polys(zm & _inside(_clip(boundary, tool, res), Z, x0, y0, res), x0, y0, res)
    return segs, dict(zone=zone.buffer(B.bit(tool)["dia"] / 2) if not zone.is_empty else zone,
                      ridges=RC.scallop(Z, res, tool, stepover, angle, cross))


def project(Z, x0, y0, res, lines_, tool, depth, step, feed, plunge, top=None):
    """the curves carried on the model: the tip rides the drop-cutter surface and goes `depth` below it.
    The wood above that line (the blank, unless `top` is what an earlier op left) is taken in layers `step` deep.
    A curve in the bottom of a bowl used to plunge the whole depth in one move."""
    tip = RC.drop(Z, res, tool)
    wood = np.zeros_like(Z) if top is None else top
    under = RC.drop(wood, res, tool, inflate=0.0)
    segs = []
    for L in lines_:
        back = dense(np.asarray(L, float)[:, :2], res * 0.75)
        if len(back) < 2:
            continue
        zt = RC._safe_sample(tip, x0, y0, res, back[:, 0], back[:, 1])
        final = zt - depth
        wt = np.maximum(RC._safe_sample(under, x0, y0, res, back[:, 0], back[:, 1]), final)
        nlay = max(1, int(math.ceil(float((wt - final).max()) / step - 1e-9)))
        for m in range(1, nlay + 1):
            P = np.c_[back, np.maximum(final, wt - m * step)]
            segs.append(dict(pts=G.simplify(P, 0.0005), feed=feed, plunge=plunge))
    if segs:
        RC._links(segs, under, x0, y0, res)
    return segs, dict(zone=None, ridges=None)


# ------------------------------------------------------------------------------------------------ roughing strategies
def _levels(top_z, bottom_z, step):
    n = max(1, int(math.ceil((top_z - bottom_z) / step - 1e-9)))
    return [top_z - (top_z - bottom_z) * k / n for k in range(1, n + 1)]


def rough(Z, x0, y0, res, boundary, tool, step, allowance, feed, plunge, stepover=0.4, pattern="zlevel", top=None, ramp_angle=3.0):
    """z-level roughing: at each level, wherever the wood (top) is above the level and the bit's tip (on the model + allowance) is below
    it, clear to the level (riding the model + allowance where it is higher). pattern: zlevel (rows), pocket3d (offset rings from each
    level's edge), adaptive3d (rings outwards from a helix, `stepover` x the bit apart - the radial engagement)"""
    from . import toolpaths as TP
    if pattern == "zlevel" and top is None:
        return RC.rough(Z, x0, y0, res, boundary, tool, step, allowance, feed, plunge, stepover=stepover)
    b = B.bit(tool)
    tip = RC.drop(Z + allowance, res, tool)
    clip = G.offset(boundary, -(b["dia"] / 2.0 + res))
    ok = _inside(clip, Z, x0, y0, res)
    wood = top if top is not None else np.zeros_like(Z)
    wtip = RC.drop(wood, res, tool, inflate=0.0)            # the lowest the bit's tip touches the wood
    if not ok.any():
        return []
    zmin = float(tip[ok].min())
    zt = float(wtip[ok].max())
    if zmin > zt - 1e-4:
        return []
    segs = []
    so = stepover * b["dia"]
    for zl in _levels(zt, zmin, step):
        M = ok & (tip < zl + 1e-6) & (wtip > zl + 1e-4)          # wood above the level, the model below it
        M = ndimage.binary_opening(M, iterations=1)
        if not M.any():
            continue
        P = mask_polys(M, x0, y0, res, min_area=(b["dia"] * 0.5) ** 2)
        for poly in G.polys(P):
            if pattern == "adaptive3d":
                wl = float(np.max(np.where(M, wtip, -9.0)))
                entry_angle = min(ramp_angle, math.degrees(math.atan2(plunge, feed)))
                paths = adaptive_paths(boundary, b["dia"], stepover, depth=max(step, wl - zl) + 0.02, centers=poly, ramp_deg=entry_angle)
            elif pattern == "pocket3d":
                paths = TP._offset_rings(poly, so)
            else:
                paths = TP._raster(poly, so, 0.0, True)
            for path in paths:
                if isinstance(path, dict):                   # an adaptive helix entry: its own z
                    hz = np.asarray(path["pts"], float)
                    zz = zl + hz[:, 2]
                    segs.append(dict(pts=np.c_[hz[:, :2], np.maximum(sample(tip, x0, y0, res, hz[:, :2]), zz)], feed=feed, plunge=plunge,
                                     helix=True))
                    continue
                pth = dense(path, res * 2)
                bz = sample(tip, x0, y0, res, pth)
                segs.append(dict(pts=G.simplify(np.c_[pth, np.maximum(bz, zl)], 0.001), feed=feed, plunge=plunge))
    if segs:
        from .cam3d_safety import clear_surface, clear_links, entry_guard
        if pattern == 'adaptive3d':
            clear_surface(segs, Z + allowance, x0, y0, res, tool)
        # every entry proven against the wood its own earlier passes REALLY leave (clear_surface's lifts included): one deeper than the
        # bit's peck limit steps down to it (10-24: side_rail_L's adaptive pin plunged 0.539 beside a sprue)
        entry_guard(segs, wood, x0, y0, res, tool, step)
        RC._links(segs, np.maximum(wtip, tip), x0, y0, res)
        if pattern == 'adaptive3d':
            clear_links(segs, Z + allowance, x0, y0, res, tool)
    return segs


# ------------------------------------------------------------------------------------------------ adaptive clearing (2D, per level)
def adaptive_paths(poly, dia, stepover, entry_r=None, ramp_deg=None, depth=None, centers=None):
    """a region cleared at one level WITHOUT SLOTTING (Fusion's adaptive clearing, our own way): a helix opens a hole at the region's
    deepest-inside point, then the cleared area GROWS by `stepover` x the bit each pass (the area the bit centre has swept, buffered by
    the stepover and clipped to where the centre may go) - the bit only ever cuts the band between the old front and the new one, so
    its radial engagement is never more than the stepover, anywhere. Fronts that end near each other are joined at the level (the
    move runs along the wall, inside the next band); a front that starts away from the last one is entered from the area already
    cleared (the drop there is through air). Last, one ring round every wall. ramp_deg (3) and entry_r (0.4 x the bit radius) shape
    the helix from `depth` above the level.
    Returns paths: np arrays (x, y) at the level, and helix dicts {pts: (x, y, dz)} (dz = height above the level).
    centers: an already cutter-compensated region (3D level masks); never buffer
    it out and back in, which can change its holes and narrow sprue clearances.
    Refuses a region without room for a helix at the post's coordinate precision."""
    from shapely.geometry import Point, MultiLineString
    from shapely.ops import polylabel, nearest_points, linemerge
    r = dia / 2.0
    so = max(0.005, stepover * dia)
    C0 = G.offset(poly, -r) if centers is None else centers
    out = []
    ramp = math.radians(ramp_deg if ramp_deg is not None else 3.0)
    if not 0 < ramp <= math.radians(15.0):
        raise ValueError('adaptive: ramp angle must be positive and at most 15 degrees')
    h = float(depth) if depth is not None else 0.25
    for C in G.polys(C0):
        if C.area < 1e-8:
            continue
        try:
            c = polylabel(C, tolerance=0.002)
        except Exception:                                    # noqa: BLE001 - a sliver: its representative point
            c = C.representative_point()
        room = C.exterior.distance(c)
        for ip in C.interiors:
            room = min(room, LineString(ip.coords).distance(c))
        hr = max(0.0, min(entry_r if entry_r is not None else 0.4 * r, room - 0.002))
        if hr > 1e-3:
            # Budget descent in the post's 0.0001-inch increments against
            # ROUNDED G1 chord lengths, rather than ideal circular arcs.
            th = np.linspace(0, 2 * math.pi, 37)
            lap = np.round(np.c_[c.x + hr * np.cos(th), c.y + hr * np.sin(th)], 4)
            capacity = np.floor(np.hypot(*np.diff(lap, axis=0).T) * math.tan(ramp) * 10000 - 1e-9).astype(int)
            if capacity.sum() <= 0:
                raise ValueError('adaptive: no room for a safe helix at the post resolution; use a smaller bit or pre-clear')
            units = int(math.ceil(h * 10000))
            turns = max(1, int(math.ceil(units / capacity.sum())))
            xy = np.vstack([lap[:1], np.tile(lap[1:], (turns, 1))])
            budget = np.r_[0, np.cumsum(np.tile(capacity, turns))]
            zunits = units - (budget * units // budget[-1])
            H = np.vstack([np.c_[xy, zunits / 10000], np.c_[lap, np.zeros(len(lap))]])
            K = Point(c.x, c.y).buffer(hr, 32).intersection(C)
        else:
            raise ValueError("adaptive: no room for a safe helix entry; use a smaller bit or pre-clear the region")
        out.append(dict(pts=H))
        # K describes the advancing FRONT, not proven cutter-centre positions. In
        # particular its boundary can still have wood under the edge of the bit.
        # Only an actual earlier centre path proves a full-depth entry is air.
        cut_lines = [H[-37:, :2]]
        last = H[-1, :2]
        wall = C.boundary.buffer(0.0015)
        cur = None
        for _ in range(20000):
            K2 = K.buffer(so, 16).intersection(C).simplify(0.0005)
            if K2.area - K.area < so * 0.002:
                break
            front = K2.boundary.difference(wall)
            if front.geom_type == "MultiLineString":
                front = linemerge(front)
            lines = [np.asarray(g.coords) for g in (front.geoms if hasattr(front, "geoms") else [front])
                     if g.geom_type == "LineString" and g.length > 1e-4]
            while lines:
                dd = [min(math.hypot(*(L[0] - last)), math.hypot(*(L[-1] - last))) for L in lines]
                j = int(np.argmin(dd))
                L = lines.pop(j)
                if math.hypot(*(L[-1] - last)) < math.hypot(*(L[0] - last)):
                    L = L[::-1]
                if cur is not None and dd[j] <= 3 * so and K2.buffer(1e-4).contains(LineString([last, L[0]])):
                    cur = np.vstack([cur, L])
                else:
                    if cur is not None:
                        out.append(cur)
                        cut_lines.append(cur)
                    pin = np.asarray(nearest_points(MultiLineString(cut_lines), Point(*L[0]))[0].coords[0])
                    cur = np.vstack([pin, L])
                last = cur[-1]
            K = K2
        if cur is not None:
            out.append(cur)
            cut_lines.append(cur)
        for k, rg in enumerate(G.rings_of(C)):                  # the walls, once, climb
            ring = np.vstack([G.oriented(rg, k == 0), G.oriented(rg, k == 0)[:1]])
            dist = np.hypot(*(ring[:-1] - last).T)
            m = int(np.argmin(dist))
            ring = np.vstack([ring[m:-1], ring[:m + 1]])
            pin = np.asarray(nearest_points(MultiLineString(cut_lines), Point(*ring[0]))[0].coords[0])
            out.append(np.vstack([pin, ring]))
            cut_lines.append(out[-1])
            last = ring[-1]
    return out


# ------------------------------------------------------------------------------------------------ batch 2 (10-20): ramp, morph, blend
def ramp(Z, x0, y0, res, boundary, tool, stepdown, feed, plunge, top=None, min_slope=30.0, direction="climb", step=None):
    """Fusion's Ramp: the waterlines of Contour, but each closed loop goes DOWN as it goes round (one stepdown per lap), so there is no
    step mark where a level starts. A point a fraction t round the lap at level zl is moved downhill on the tip surface until the tip
    there is zl - t * stepdown (so the bit keeps touching the wall as it sinks); the tip never goes under the drop-cutter surface"""
    tip = RC.drop(Z, res, tool)
    clip = _clip(boundary, tool, res)
    inside = _inside(clip, Z, x0, y0, res)
    if not inside.any():
        return [], dict(zone=Polygon(), ridges=np.zeros_like(Z))
    sl = slope_deg(Z, res)
    steep = ndimage.binary_dilation(sl >= min_slope, iterations=2) & inside
    zmax, zmin = float(tip[inside].max()), float(tip[inside].min())
    loops = []
    for zl in np.arange(zmax - stepdown * 0.5, zmin - 1e-9, -stepdown):
        for c in _contours(tip, zl, x0, y0, res, mask=inside):
            mid = len(c) // 2
            d = c[min(mid + 1, len(c) - 1)] - c[mid - 1]
            nrm = np.array([d[1], -d[0]]) / (np.hypot(*d) or 1.0)
            hi_right = sample(tip, x0, y0, res, (c[mid] + nrm * res * 2)[None, :])[0] > zl
            if hi_right != (direction == "climb"):
                c = c[::-1]
            loops.append((c, zl))
    # A lap used to step downhill by the tip gradient. On a bowl that walked the centre off the
    # wall, so the ball left the slope about 0.04 high of the contour of the same wall. Blend each
    # closed waterline into the next one down, then sit on the tip the whole way.
    def _closed(c):
        P = np.asarray(c, float)
        if len(P) < 4 or float(np.hypot(*(P[0] - P[-1]))) > res * 2:
            return None
        return P if np.allclose(P[0], P[-1]) else np.vstack([P, P[:1]])

    def _resample(P, n):
        L = np.r_[0.0, np.cumsum(np.hypot(*np.diff(P, axis=0).T))]
        if L[-1] < 1e-6:
            return None
        t = np.linspace(0.0, L[-1], max(8, n), endpoint=False)
        return np.c_[np.interp(t, L, P[:, 0]), np.interp(t, L, P[:, 1])]

    def _same_way(a, b):
        k = int(np.argmin(np.hypot(*(b - a[0]).T)))
        b = np.vstack([b[k:], b[:k]])
        if np.linalg.norm(b[min(1, len(b) - 1)] - a[min(1, len(a) - 1)]) > np.linalg.norm(b[-1] - a[min(1, len(a) - 1)]):
            b = np.vstack([b[:1], b[:0:-1]])
        return b

    gate = B.bit(tool)["dia"]
    by = {}
    opens = []
    for c, zl in loops:
        ring = _closed(c)
        if ring is None:
            opens.append(c)
        else:
            by.setdefault(zl, []).append(ring)
    rings = list(opens)
    levels = sorted(by, reverse=True)
    for i, zl in enumerate(levels):
        lower = []
        if i + 1 < len(levels):
            for raw in by[levels[i + 1]]:
                got = _resample(raw, max(8, len(raw)))
                if got is not None:
                    lower.append(got)
        for raw in by[zl]:
            A = _resample(raw, max(8, len(raw)))
            if A is None:
                continue
            best, best_d = None, gate
            for B0 in lower:
                Br = _resample(np.vstack([B0, B0[:1]]), len(A))
                if Br is None:
                    continue
                Bb = _same_way(A, Br)
                dist = float(np.median(np.hypot(*(A - Bb).T)))
                if dist < best_d:
                    best, best_d = Bb, dist
            if best is None:
                rings.append(np.vstack([A, A[:1]]))
            else:
                t = np.linspace(0.0, 1.0, len(A), endpoint=False)[:, None]
                rings.append(np.vstack([(1.0 - t) * A + t * best, A[:1]]))
    order = order_paths(rings, closed=True, keep_dir=True)
    segs = []
    nb = int(round(0.25 / (res * 0.75)))
    under = RC.drop(top, res, tool, inflate=0.0) if (top is not None and step) else None
    for c in order:
        Pp = dense(c, res * 0.75)
        z = RC._safe_sample(tip, x0, y0, res, Pp[:, 0], Pp[:, 1])
        Q3 = dense(np.c_[Pp, z], res * 0.5)                    # a blended point can jump where the wall turns: fill the gap
        Q3[:, 2] = np.maximum(Q3[:, 2], RC._safe_sample(tip, x0, y0, res, Q3[:, 0], Q3[:, 1]))   # never under the tip surface
        # bridge first, then layer THAT mask. Layering only the raw steep samples left the bridged
        # entry of the lap at full depth, so the ball plunged the blank beside the wall (T7, 0.489).
        keep = RC._bridge(RC._sample(steep.astype(np.float32), x0, y0, res, Q3[:, 0], Q3[:, 1]) > 0.5, nb)
        if under is not None:                                   # wood deeper than `step` over the lap: layers first, from the top down
            wt = np.maximum(RC._sample(under, x0, y0, res, Q3[:, 0], Q3[:, 1]), Q3[:, 2])
            for m in range(1, 200):
                zlay = np.maximum(Q3[:, 2], wt - m * step)
                need = (zlay > Q3[:, 2] + 0.005) & keep
                if not need.any():
                    break
                dd = np.diff(np.r_[0, need.astype(np.int8), 0])
                for s_, e in zip(np.nonzero(dd == 1)[0], np.nonzero(dd == -1)[0] - 1):
                    Pl = np.c_[Q3[s_:e + 1, :2], zlay[s_:e + 1]]
                    if len(Pl) == 1:
                        Pl = np.vstack([Pl, Pl])
                    segs.append(dict(pts=G.simplify(RC._stairs(Pl), 0.0005), feed=feed, plunge=plunge))
        dd = np.diff(np.r_[0, keep.astype(np.int8), 0])
        for s_, e in zip(np.nonzero(dd == 1)[0], np.nonzero(dd == -1)[0] - 1):
            Q = Q3[s_:e + 1]
            if len(Q) >= 2:
                segs.append(dict(pts=G.simplify(Q, 0.0005), feed=feed, plunge=plunge))
    if segs:
        RC._links(segs, RC.drop(top if top is not None else np.zeros_like(tip), res, tool), x0, y0, res)
    gy2, gx2 = np.gradient(Z, res)
    gm2 = np.hypot(gx2, gy2)
    zone = mask_polys(ndimage.binary_erosion(sl >= min_slope, iterations=1) & inside, x0, y0, res, min_area=res * res * 25)
    return segs, dict(zone=zone.buffer(B.bit(tool)["dia"] / 2.0) if not zone.is_empty else zone,
                      ridges=ridges(Z, res, tool, stepdown / np.maximum(gm2, 1e-3), gm2))


def _level_of(c, tip, x0, y0, res):
    return float(np.median(RC._safe_sample(tip, x0, y0, res, c[:, 0], c[:, 1])))


def guide_curves(boundary, curves=None):
    """the two guide curves of Morph / Blend: the op's two open curves (longest first), else the boundary box's front and back edges"""
    cs = [np.asarray(c, float) for c in (curves or []) if len(c) >= 2]
    if len(cs) >= 2:
        cs.sort(key=lambda c: -float(np.sum(np.hypot(*np.diff(c, axis=0).T))))
        return cs[0], cs[1]
    x0, y0, x1, y1 = boundary.bounds
    return np.array([[x0, y0], [x1, y0]]), np.array([[x0, y1], [x1, y1]])


def _resample_n(c, n):
    L = np.r_[0, np.cumsum(np.hypot(*np.diff(c, axis=0).T))]
    t = np.linspace(0, L[-1], n)
    return np.c_[np.interp(t, L, c[:, 0]), np.interp(t, L, c[:, 1])]


def _orient(a, b):
    """b running the same way as a (their starts nearest)"""
    if math.hypot(*(a[0] - b[-1])) + math.hypot(*(a[-1] - b[0])) < math.hypot(*(a[0] - b[0])) + math.hypot(*(a[-1] - b[-1])):
        return b[::-1]
    return b


def _no_passes(Z):
    return [], dict(zone=Polygon(), ridges=np.zeros_like(Z))


def _guide_zone(boundary, A, Bc, curves):
    """When two open guide curves are given, morph/blend only sweeps the ribbon between them (clipped to boundary)."""
    if not curves or len([c for c in curves if len(c) >= 2]) < 2:
        return boundary
    rib = Polygon(np.vstack([A, Bc[::-1]])).buffer(0)
    if rib.is_empty:
        return boundary
    z = rib.intersection(boundary)
    return z if (not z.is_empty and z.area > 1e-6) else boundary


def morph(Z, x0, y0, res, boundary, tool, stepover, feed, plunge, top=None, step=None, curves=None):
    """Fusion's Morph: passes that morph from one guide curve to the other (each pass a blend of the two), no farther apart than the
    stepover anywhere; zig-zag; clipped to the boundary"""
    if boundary is None or boundary.is_empty or _clip(boundary, tool, res).is_empty:
        return _no_passes(Z)
    a, b = guide_curves(boundary, curves)
    n = max(64, int(max(np.sum(np.hypot(*np.diff(a, axis=0).T)), np.sum(np.hypot(*np.diff(b, axis=0).T))) / (res * 0.75)))
    A, Bc = _resample_n(a, n), _resample_n(_orient(a, b), n)
    gap = float(np.max(np.hypot(*(A - Bc).T)))
    k = max(1, int(math.ceil(gap / stepover)))
    clip = _clip(boundary, tool, res)
    paths = []
    for i in range(k + 1):
        t = i / k
        P = A * (1 - t) + Bc * t
        paths += [p if i % 2 == 0 else p[::-1] for p in _clip_lines([P], clip)]
    tip = RC.drop(Z, res, tool)
    segs = ride(paths, tip, x0, y0, res, feed, plunge, top=top, step=step, tool=tool)
    return segs, dict(zone=_guide_zone(boundary, A, Bc, curves), ridges=ridges(Z, res, tool, stepover))


def blend(Z, x0, y0, res, boundary, tool, stepover, feed, plunge, top=None, step=None, curves=None):
    """Fusion's Blend: passes running ACROSS from one guide curve to the other (the curves' matching points joined), their far ends no
    more than the stepover apart; zig-zag; clipped to the boundary"""
    if boundary is None or boundary.is_empty or _clip(boundary, tool, res).is_empty:
        return _no_passes(Z)
    a, b = guide_curves(boundary, curves)
    la, lb = (float(np.sum(np.hypot(*np.diff(c, axis=0).T))) for c in (a, b))
    k = max(2, int(math.ceil(max(la, lb) / stepover)) + 1)
    A, Bc = _resample_n(a, k), _resample_n(_orient(a, b), k)
    clip = _clip(boundary, tool, res)
    paths = []
    for i in range(k):
        P = dense(np.array([A[i], Bc[i]]), res * 0.75)
        paths += [p if i % 2 == 0 else p[::-1] for p in _clip_lines([P], clip)]
    tip = RC.drop(Z, res, tool)
    segs = ride(paths, tip, x0, y0, res, feed, plunge, top=top, step=step, tool=tool)
    return segs, dict(zone=_guide_zone(boundary, A, Bc, curves), ridges=ridges(Z, res, tool, stepover))


def rest_region(Z, x0, y0, res, boundary, tool, top, stepover, angle=45.0):
    """where this bit improves the wood the earlier ops left by more than REST (Fusion's 'rest machining' on any strategy) - a region"""
    mine = RC.after(Z, x0, y0, res, boundary, tool) + RC.scallop(Z, res, tool, stepover, angle)
    f_, r_ = B.profile_fn(tool)
    n_ = int(math.ceil(r_ / res))
    yy, xx = np.mgrid[-n_:n_ + 1, -n_:n_ + 1] * res
    gain = ndimage.maximum_filter(np.maximum(top - mine, 0.0), footprint=np.hypot(xx, yy) <= r_, mode="nearest")
    m = (gain > REST) & _inside(_clip(boundary, tool, res), Z, x0, y0, res)
    return mask_polys(m, x0, y0, res)


def rest_filter(segs, Z, x0, y0, res, boundary, tool, top, stepover, angle=45.0):
    """rest machining on any strategy's passes: keep only the stretches where this bit improves the wood the earlier ops left by more
    than REST (sampled along each pass), started a few samples early and with short gaps bridged - as the corner pass does - so a
    stretch never begins with a plunge into that wood; the hops between stretches ride just over the wood left (relief_cam._links)"""
    mine = RC.after(Z, x0, y0, res, boundary, tool) + RC.scallop(Z, res, tool, stepover, angle)
    f_, r_ = B.profile_fn(tool)
    n_ = int(math.ceil(r_ / res))
    yy, xx = np.mgrid[-n_:n_ + 1, -n_:n_ + 1] * res
    gain = ndimage.maximum_filter(np.maximum(top - mine, 0.0), footprint=np.hypot(xx, yy) <= r_, mode="nearest")
    nb = int(round(0.25 / (res * 0.75)))
    out = []
    for sg in segs:
        P = np.asarray(sg["pts"], float)
        if len(P) < 2:
            continue
        D = dense(P, res * 0.75)
        k = RC._bridge(RC._sample(gain, x0, y0, res, D[:, 0], D[:, 1]) > REST, nb)
        d = np.diff(np.r_[0, k.astype(np.int8), 0])
        for s_, e in zip(np.nonzero(d == 1)[0], np.nonzero(d == -1)[0] - 1):
            Q = D[s_:e + 1]
            if len(Q) >= 2:
                out.append(dict(pts=G.simplify(Q, 0.0005), feed=sg["feed"], plunge=sg["plunge"]))
    if out:
        RC._links(out, RC.drop(top, res, tool), x0, y0, res)
    zone = mask_polys((gain > REST) & _inside(_clip(boundary, tool, res), Z, x0, y0, res), x0, y0, res)
    return out, zone
