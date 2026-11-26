"""Relief machining inside a boundary (plan 7c, the Carveco side), as an op of the vector workspace:

  rough    a flat bit clears the relief in z-levels, leaving `allowance` above the surface everywhere (zig-zag, both directions)
  finish   a ball nose on raster lines at any ANGLE, clipped to the boundary; the tip height at every point comes from a DROP-CUTTER
           (the lowest the ball can sit without touching the target surface anywhere under it) so it never gouges
The relief is a heightmap file (.npy from relief_from_vectors / relief tools / tile_relief, with its .json: res + origin) placed at
x, y in the blank; its highest point sits at the blank top (z 0)."""
import json
import math
import os

import numpy as np
from scipy import ndimage
from shapely.geometry import LineString

from . import bits as B
from . import geom as G


def sidecar(path):
    """a heightmap .npy's .json (its cell size) - Rowan 10-28, machine safety: never guess a size.
    No .json beside it: refuse (a 0.01 default carved an 18 x 18 relief at about 10 x 10)."""
    mp = os.path.splitext(path)[0] + ".json"
    if not os.path.isfile(mp):
        raise ValueError(f"no .json beside {os.path.basename(path)}: size unknown, cannot import")
    return mp


def no_resolution(mp):
    return ValueError(f"{os.path.basename(mp)} has no resolution (res_in): size unknown, cannot import")


def load(path, x=0.0, y=0.0, depth=None):
    """the relief as a target surface in G54: (Z, x0, y0, res), Z <= 0 (0 = blank top)"""
    mp = sidecar(path)
    z = np.load(path).astype(float)
    with open(mp) as f:
        meta = json.load(f)
    if not (meta.get("res_in") or meta.get("res")):
        raise no_resolution(mp)
    res = float(meta.get("res_in") or meta.get("res"))
    if meta.get("absolute"):                                  # the file holds real Z (0 = the blank top, below = negative): keep it
        return z, float(x), float(y), res
    if depth is not None:
        rng = float(z.max() - z.min()) or 1.0
        z = (z - z.min()) / rng * float(depth)
    return z - z.max(), float(x), float(y), res


def drop(Z, res, tool, inflate=None):
    """tip height at every grid point = max over the bit's footprint of (surface - bit profile). The bit is taken `inflate` WIDER (default
    0.6 cell): the surface is only known at the grid nodes, and a ball's steep rim can slip between them (Chip 10-18: 0.008 in gouges)"""
    f, r = B.profile_fn(tool)
    inflate = 0.6 * res if inflate is None else inflate
    n = int(math.ceil((r + inflate) / res))
    yy, xx = np.mgrid[-n:n + 1, -n:n + 1] * res
    p = f(np.maximum(np.hypot(xx, yy) - inflate, 0.0))
    fp = np.isfinite(p)
    return ndimage.grey_dilation(Z, footprint=fp, structure=-np.where(fp, p, 0.0), mode="nearest")


def _sample(T, x0, y0, res, X, Y):
    j = (X - x0) / res
    i = (Y - y0) / res
    return ndimage.map_coordinates(T, [i, j], order=1, mode="nearest")


STEEP = 0.03            # a tip-height jump this big between path samples (rough loops, step-down layers) is treated as a wall
CLIFF = 0.1             # ... and this big across one grid cell is a cliff (a smooth 80 deg slope rises ~0.06 per cell)


def _safe_sample(T, x0, y0, res, X, Y, exact_nodes=False):
    """tip height at path points: linear between the grid nodes on slopes, but the HIGHEST of the 4 nodes where they jump (a wall):
    linear there puts the ball halfway down a cliff it cannot be on (Lady's Chair rail 10-18: 0.135 in gouge at the part's corner).
    exact_nodes: a point ON a grid line takes the linear value along that line only - not the highest of the 4 nodes round it, which
    for a point on the last line before a wall is the wall's (TASK_005's waterlines along a blank's far edge never got below their first
    level, and then saw-toothed up and down it every half cell). That is never under the tip: every grid this samples is a drop with
    the ball at least 0.6 cell wider, so a node's value holds anywhere within 0.6 cell of it, and a point on a grid line is within half
    a cell of both nodes it lies between - the tip there is at most the lower of them, the linear value at least that."""
    z = _sample(T, x0, y0, res, X, Y)
    ny, nx = T.shape
    fj, fi = (np.asarray(X, float) - x0) / res, (np.asarray(Y, float) - y0) / res
    j = np.clip(np.floor(fj).astype(int), 0, nx - 2)
    i = np.clip(np.floor(fi).astype(int), 0, ny - 2)
    q = np.stack([T[i, j], T[i, j + 1], T[i + 1, j], T[i + 1, j + 1]])
    hi = q.max(axis=0)
    out = np.where(hi - q.min(axis=0) > CLIFF, hi, z)
    if exact_nodes:
        ri, rj = np.round(fi), np.round(fj)
        row = (np.abs(fi - ri) < 1e-6) & (ri >= 0) & (ri < ny)          # on a line of constant y: between (ri, j) and (ri, j + 1)
        col = (np.abs(fj - rj) < 1e-6) & (rj >= 0) & (rj < nx)          # on a line of constant x: between (i, rj) and (i + 1, rj)
        ric, rjc = np.clip(ri, 0, ny - 1).astype(int), np.clip(rj, 0, nx - 1).astype(int)
        tj, ti = np.clip(fj - j, 0.0, 1.0), np.clip(fi - i, 0.0, 1.0)
        along_x = T[ric, j] * (1 - tj) + T[ric, j + 1] * tj
        along_y = T[i, rjc] * (1 - ti) + T[i + 1, rjc] * ti
        out = np.where(row & col, T[ric, rjc], np.where(row, along_x, np.where(col, along_y, out)))
    return out


def _follow(tip, x0, y0, res, back, levels=3, tol=0.001, exact_nodes=False):
    """the tip path along the row points: where the straight line between two samples would dip under the tip surface (a ball rolling
    off an edge), add the midpoint (up to `levels` times); where it still dips, go level then straight down. Smooth steep slopes keep
    their straight lines (10-18: treating every 0.03 jump as a wall left a staircase - 0.025 in - on the rail's 80 deg sides)"""
    back = np.asarray(back, float)
    zt = _safe_sample(tip, x0, y0, res, back[:, 0], back[:, 1], exact_nodes)
    bad = np.zeros(max(0, len(zt) - 1), bool)
    for lev in range(levels + 1):
        if len(zt) < 2:
            break
        mid = (back[:-1] + back[1:]) / 2.0
        zm = _safe_sample(tip, x0, y0, res, mid[:, 0], mid[:, 1], exact_nodes)
        bad = zm > (zt[:-1] + zt[1:]) / 2.0 + tol
        if not bad.any() or lev == levels:
            break
        k = np.nonzero(bad)[0]
        back = np.insert(back, k + 1, mid[k], axis=0)
        zt = np.insert(zt, k + 1, zm[k])
    out = [np.r_[back[0], zt[0]]]
    for i in range(len(zt) - 1):
        if bad[i] and zt[i + 1] < zt[i] and (zt[i] - zt[i + 1]) <= 0.14:
            out.append(np.r_[back[i + 1], zt[i]])
        elif bad[i] and zt[i + 1] > zt[i]:
            out.append(np.r_[back[i], zt[i + 1]])
        out.append(np.r_[back[i + 1], zt[i + 1]])
    return np.asarray(out)


def _stairs(P):
    """where the tip jumps between two samples, go level first and then straight down (or up first, then level): a straight diagonal
    between them would cut the corner the ball is rolling over"""
    out = [P[0]]
    for p, q in zip(P[:-1], P[1:]):
        if q[2] < p[2] - STEEP:
            out.append(np.r_[q[:2], p[2]])
        elif q[2] > p[2] + STEEP:
            out.append(np.r_[p[:2], q[2]])
        out.append(q)
    return np.asarray(out)


def after(Z, x0, y0, res, boundary, tool, allowance=0.0, inflate=None):
    """the wood a bit LEAVES over the target: its reach over Z + allowance, the blank top (0) where its centre may not go.
    The next bit meets this (the ball finish meets what the flat rough left; the detail ball meets what the finish ball left)"""
    from shapely import contains_xy
    b = B.bit(tool)
    tip = drop(Z + allowance, res, tool, inflate)
    ny, nx = Z.shape
    X, Y = np.meshgrid(x0 + np.arange(nx) * res, y0 + np.arange(ny) * res)
    tip = np.where(contains_xy(G.offset(boundary, -(b["dia"] / 2.0 + res)), X, Y), tip, 0.0)
    f, r = B.profile_fn(tool)
    n = int(math.ceil(r / res))
    yy, xx = np.mgrid[-n:n + 1, -n:n + 1] * res
    p = f(np.hypot(xx, yy))
    fp = np.isfinite(p)
    return np.minimum(ndimage.grey_erosion(tip, footprint=fp, structure=-np.where(fp, p, 0.0), mode="nearest"), 0.0)


def scallop(Z, res, tool, stepover, angle, cross=False):
    """the ridges a ball raster leaves between its rows (vertical height, per cell): the bit's profile at half the row spacing measured
    along the slope ACROSS the rows; with a cross pass the lower of the two. The next ball's rest pass must see these too, not just
    what this ball can reach (10-18: the rail's 1/8 tapered pass skipped the 1/4 ball's ridges on the steep sides - 4.6 % uncut)"""
    f, r = B.profile_fn(tool)
    gy, gx = np.gradient(Z, res)
    out = None
    for i, a in enumerate((angle, angle + 90.0) if cross else (angle,)):
        t = math.radians(a)
        g = np.abs(-math.sin(t) * gx + math.cos(t) * gy)               # the slope across the rows
        k = np.sqrt(1.0 + g * g)
        h = np.where(g > 6.0, 0.0, np.minimum(f(np.minimum(stepover * k / 2.0, r * 0.999)) * k, r))   # walls (> 80 deg): no ridge
        if i == 1:                                                    # the cross rows run only where _cross_need says
            h = np.where(_cross_need(Z, res, tool, stepover, angle) > 0.5, h, np.inf)
        out = h if out is None else np.minimum(out, h)
    return np.nan_to_num(out, nan=0.0)


def _rows(clip, angle, stepover, res):
    """zig-zag raster rows at `angle` deg, `stepover` apart, clipped; points every 3/4 cell (G54 x, y)"""
    rot = G.affinity.rotate(clip, -angle, origin=(0, 0), use_radians=False)
    bx0, by0, bx1, by1 = rot.bounds
    for k, yy in enumerate(np.arange(by0 + stepover / 2, by1, stepover)):
        g = rot.intersection(LineString([(bx0 - 1, yy), (bx1 + 1, yy)]))
        parts = [g] if isinstance(g, LineString) else [q for q in getattr(g, "geoms", []) if isinstance(q, LineString)]
        parts = sorted([np.asarray(q.coords) for q in parts if q.length > 1e-4], key=lambda a: min(a[0, 0], a[-1, 0]))
        if k % 2:
            parts = parts[::-1]
        for P in parts:
            if (P[-1, 0] - P[0, 0]) * (1 if k % 2 == 0 else -1) < 0:
                P = P[::-1]
            L = math.hypot(*(P[-1] - P[0]))
            n = max(2, int(L / (res * 0.75)) + 1)
            t = np.linspace(0, 1, n)[:, None]
            Q = P[0] + (P[-1] - P[0]) * t
            yield np.asarray(G.affinity.rotate(LineString(Q), angle, origin=(0, 0), use_radians=False).coords)


def finish(Z, x0, y0, res, boundary, tool, angle, stepover, feed, plunge, top=None, step=None, cross=False, rest=None, walls=True):
    """raster lines at `angle` deg (and at angle + 90 too when `cross`: walls and coves that run WITH the rows are only reached by rows
    running INTO them), `stepover` apart, clipped to the boundary shrunk by the bit radius; zig-zag.
    top + step: the wood the earlier bit left (after()); where more than `step` is left above the finish, the row first steps down in
    layers `step` apart over just those stretches (a 1/2 ball in a cove the flat rough could not enter - Lady's Chair rail 10-18).
    rest: cut only where this bit improves what the earlier one left (both as their programs really leave it: reach + ridges) by more
    than this, anywhere under the bit; gaps under 1/4 in are cut through, not hopped. The frame top and the floors the bigger bit already
    finished are skipped (with the links below, the rail's 1/4 ball pass went from 160 to about 60 min)"""
    b = B.bit(tool)
    tip = drop(Z, res, tool)
    # Dilate `under` by 1.5*res for 1/2 in balls so vertical cliffs left by roughing never underestimate wood height
    _u_inf = 1.5 * res if b["dia"] >= 0.49 else None
    wood_tip = _wood_tip(boundary, x0, y0, res, tool, _u_inf, Z.shape)
    under = wood_tip(top) if (top is not None and step) else None     # the lowest the ball sits on that wood
    # TASK_005: one cell, as the clip was before 11-21 ("the inflated bit must not ride up on the wood outside"). The rough's tips stay
    # its radius + a cell inside, so it leaves a strip one cell wide along the boundary: a ball whose centre stays a cell further in than
    # its radius never touches that strip. 9a6f8e1 / 175d9da / 50e81e9 widened it to 2, 3, then 4 cells (capped 0.08): the band between
    # was never cut, and the own audit (rightly) counts it - the Stool Seat's Shape 14-15 %, the Cone's floor 5.0 %, the curved inlay's
    # surface 3.9 % uncut. The 1/2 ball (T29) keeps 0 (6b26a88).
    _edge_pad = 0.0 if b["dia"] >= 0.49 else res
    clip = G.offset(boundary, -(b["dia"] / 2.0 + _edge_pad))  # keep bit rim cleanly inside rough-cleared border zone
    if not clip.is_empty and min(clip.bounds[2] - clip.bounds[0], clip.bounds[3] - clip.bounds[1]) > 0.6:
        clip = clip.buffer(-0.125).buffer(0.125)               # round sharp 90-deg corners to match roughing bit corner fillet
    gain = None
    if top is not None and rest:                              # how much THIS bit improves the surface the earlier one left (both as their
        mine = after(Z, x0, y0, res, boundary, tool) + scallop(Z, res, tool, stepover, angle, cross)    # programs really leave them)
        f_, r_ = B.profile_fn(tool)
        n_ = int(math.ceil(r_ / res))
        yy_, xx_ = np.mgrid[-n_:n_ + 1, -n_:n_ + 1] * res
        gain = ndimage.maximum_filter(np.maximum(top - mine, 0.0), footprint=np.hypot(xx_, yy_) <= r_, mode="nearest")   # anywhere under the bit
    segs = []
    und_rows = None
    if walls and under is not None and gain is None and not clip.is_empty:   # waterlines first (not on a rotary wrap: it cuts along X only)
        segs, under = _walls(tip, top, x0, y0, res, clip, tool, min(float(step), 0.20 if b["dia"] >= 0.49 else 0.08), wood_tip,
                             feed, plunge)
        und_rows = under if segs else None
    need2 = _cross_need(Z, res, tool, stepover, angle) if cross else None
    nb = int(round(0.25 / (res * 0.75)))
    for k_ang, ang in enumerate((angle, angle + 90.0) if cross else (angle,)):
        def _keep(Fp):
            if gain is not None:
                keep = _bridge(_sample(gain, x0, y0, res, Fp[:, 0], Fp[:, 1]) > rest, nb)
            else:
                keep = np.ones(len(Fp), bool)
            if k_ang == 1:                                            # cross rows only where the first rows can't do it
                keep = _bridge(keep & (_sample(need2, x0, y0, res, Fp[:, 0], Fp[:, 1]) > 0.5), nb)
                if gain is None and keep.any():
                    # TASK_005: every first row ran whole, so between two stretches of a cross row there is only finished surface
                    # (its scallop): the bit rides on over it, on the finish, instead of climbing to a link, hopping and plunging back
                    # in at F30 - on the 4-Turn leg ~3 s a stretch, 2000 stretches
                    i = np.nonzero(keep)[0]
                    keep = keep.copy()
                    keep[i[0]:i[-1] + 1] = True
            return keep

        def _emit(Fp, keep):
            for s_, e in _runs(keep):
                P = Fp[s_:e + 1]
                if len(P) == 1:
                    P = np.vstack([P, P])
                sg = dict(pts=G.simplify(P, 0.0005), feed=feed, plunge=plunge)
                if k_ang == 1 and top is not None:
                    sg["_cross"] = True                               # its links and drops are judged on the wood the first rows left
                segs.append(sg)
        for back in _rows(clip, ang, stepover, res):
            zt = _safe_sample(tip, x0, y0, res, back[:, 0], back[:, 1])
            bands = []
            if under is not None and k_ang == 0:                      # (the cross rows come after the first rows took the depth out)
                _st = min(float(step), 0.20 if b["dia"] >= 0.49 else (float(step) if b["shape"] == "tapered_ball" else 0.08))
                wt = np.maximum(_safe_sample(under, x0, y0, res, back[:, 0], back[:, 1]), zt)
                bands = _runs((wt - zt) > _st + 0.005)
            if not bands:
                Fp = _follow(tip, x0, y0, res, back)                  # the final pass, refined where it rolls off an edge
                _emit(Fp, _keep(Fp))
                continue
            # TASK_005: the row is walked ONCE. The final pass runs along it; at each deep band it stops, takes every step-down layer of
            # that band (serpentine, linked at heights the bit has already been), comes back to the band's start and carries on. Before,
            # every layer of every band was its own segment, linked over the whole row's wood: the 4-Turn leg's T29 finish spent 22 of
            # its 28 h climbing over the turned crown between the two sides of each row and plunging back through air at F30.
            # the final pass in pieces that stop one sample SHORT of each band (it must not drive into a band before its layers are
            # cut); each band's path starts there and ends on the finish at the band's first sample, where the next piece starts
            starts = [int(ca) for ca, _ in bands]
            spans = [(i0, i1 - 1) for i0, i1 in zip([0] + starts, starts)] + [(starts[-1], len(back) - 1)]
            pieces = [_follow(tip, x0, y0, res, back[i0:i1 + 1]) if i1 >= i0 else None for i0, i1 in spans]
            some = [p for p in pieces if p is not None]
            keep = _keep(np.vstack(some))
            at = 0
            for k, piece in enumerate(pieces):
                if piece is not None:
                    kp = keep[at:at + len(piece)]
                    at += len(piece)
                    if len(piece) > 1 or kp.all():
                        _emit(piece, kp)
                if k < len(bands):
                    ca = starts[k]
                    came = (ca > 0 and bool(segs) and np.allclose(np.asarray(segs[-1]["pts"][-1], float),
                                                                  [back[ca - 1, 0], back[ca - 1, 1], zt[ca - 1]], atol=1e-9, rtol=0))
                    pts, zc = _band(back, zt, wt, ca, int(bands[k][1]), _st, came)
                    P, kept = G.simplify(np.asarray(pts, float), 0.0005, keep_mask=True)
                    segs.append(dict(pts=P, feed=feed, plunge=plunge, _zclear=np.asarray(zc, float)[kept]))
    if top is not None:
        und = wood_tip(top)
        if und_rows is not None:                                      # the rows came after the waterlines: the wood those left
            und = np.minimum(und, und_rows)
        und2 = None
        if gain is None and any(sg.get("_cross") for sg in segs):    # every first row ran whole: the wood it left, cut in our simulator
            und2 = np.minimum(und, wood_tip(_wood_after(top, [sg for sg in segs if not sg.get("_cross")], tool, x0, y0, res)))
        _links(segs, und, x0, y0, res, und2)
    return segs, tip


def _wood_tip(boundary, x0, y0, res, tool, inflate, shape):
    """the lowest tip that touches wood `top` (drop), the wood the rough left INSIDE the boundary seen by a ball `inflate` wider (its
    cliffs are known to a cell at best), the frame OUTSIDE it (workspace.build sets Z = 0 there: its height is exact, the finish never
    cuts it) seen as the finish's own tip sees it (drop's default). TASK_005: with one inflation for both, a 1/2 in ball within
    0.075 in of the one-cell frame along a blank's edge 'met' 3 in of wood the finish's own tip did not - and every row stepped down
    through that air in layers (the 4-Turn leg's long edges)."""
    from shapely import contains_xy
    ny, nx = shape
    X, Y = np.meshgrid(x0 + np.arange(nx) * res, y0 + np.arange(ny) * res)
    inside = contains_xy(boundary, X, Y)
    low = -1e3

    def f(top):
        top = np.asarray(top, float)
        if inside.all():
            return drop(top, res, tool, inflate=inflate)
        return np.maximum(drop(np.where(inside, top, low), res, tool, inflate=inflate),
                          drop(np.where(inside, low, top), res, tool))
    return f


def _runs(mask):
    """(first, last) index of each run of True"""
    d = np.diff(np.r_[0, np.asarray(mask).astype(np.int8), 0])
    return list(zip(np.nonzero(d == 1)[0], np.nonzero(d == -1)[0] - 1))


def _band(back, zt, wt, ca, cb, st, came=False):
    """every step-down layer of ONE deep band [ca, cb] of a row (TASK_005), as one path, plus, per point, the lowest tip height known to
    be free of wood when the bit gets there (`_zclear`: _links lets a drop go through that much air at the cutting feed).
    It starts on the sample before the band (back[ca - 1], on the finish: the final pass stopped there - `came` - else it is dropped
    onto at the plunge feed as any segment start) and ends on the finish at the band's first sample (back[ca], zt), from where the
    final pass carries on through the band: so the final pass enters each band sideways at the finish, after its layers.
    The layers cut exactly what they cut before (z_hi - m * st, only where the wood stands over the layer and the finish is below it).
    What changed is how the bit gets between them:
      - serpentine: each layer starts at the end of its span nearer the bit;
      - between layers, and inside a layer between the stretches that need it, the bit travels along the row at heights it has
        already been at, at the layer's own height where the wood is below it, or only touching the wood - it cuts nothing new there,
        so it needs no climb to a link plane and no plunge, and where the wood rises out of the air in front of it the layer is entered
        SIDEWAYS at its own height, not plunged into.
    At every point of the band, at most st + 0.005 is left over the finish for the final pass (as before)."""
    clear = np.asarray(wt, float).copy()       # the lowest tip height known free: touching the wood, or where the bit has been
    z_hi = float(wt[ca:cb + 1].max())
    pts, zc = [], []

    def put(j, z):
        pts.append([float(back[j, 0]), float(back[j, 1]), float(z)])
        zc.append(float(clear[j]))

    def go(j, z):
        """one sample on: level then down where it drops, up then level where it rises (never a diagonal over a step)"""
        zp = pts[-1][2]
        if z < zp - STEEP:
            put(j, zp)
        elif z > zp + STEEP:
            pts.append([pts[-1][0], pts[-1][1], float(z)])
            zc.append(zc[-1])
        put(j, z)

    def travel(i, j, hgt):
        for q in (range(i + 1, j + 1) if j > i else range(i - 1, j - 1, -1)):
            go(q, hgt[q])

    if ca > 0:
        if not came:
            clear[ca - 1] = max(float(zt[ca - 1]), float(wt[ca - 1]))
        put(ca - 1, zt[ca - 1])                # on the finish just before the band
        clear[ca - 1] = zt[ca - 1]
        cur = ca - 1
    else:
        put(ca, clear[ca])                     # the row starts in the band: on the wood
        cur = ca
    for m in range(1, 100):
        z_cut = z_hi - m * st
        if not (z_cut > zt[ca:cb + 1] + 0.005).any():
            break
        zl = np.maximum(zt, z_cut)
        need = (zl > zt + 0.005) & (z_cut < wt + 0.005)
        need[:ca] = False
        need[cb + 1:] = False
        if not need.any():
            continue
        idx = np.nonzero(need)[0]
        a, e = int(idx[0]), int(idx[-1])
        free = np.maximum(zl, clear)           # never below what is free: no cut. At the layer's height where the wood is below it.
        h = np.where(need, zl, free)           # the layer cuts where it is needed - nowhere else
        # the way in: SIDEWAYS from a sample just outside the layer's span where the layer's height is already free (the floor beside
        # a wall, the waste beside the blank's edge) - the bit goes down there through air, at the cutting feed, and moves into the
        # wood at the layer's own height. Only where neither side is free is it plunged into from above (a layer's depth at most).
        side = [(abs(cur - o), s_, o) for s_, o in ((a, a - 1), (e, e + 1)) if 0 <= o < len(zt) and free[o] <= z_cut + 1e-9]
        if side:
            _, s, o = min(side)
            e = e if s == a else a
            travel(cur, o, free)
        else:
            s, e = (a, e) if abs(cur - a) <= abs(cur - e) else (e, a)
            travel(cur, s, free)
        go(s, h[s])
        travel(s, e, h)
        lo, hi_ = min(s, e), max(s, e)
        clear[lo:hi_ + 1] = np.minimum(clear[lo:hi_ + 1], h[lo:hi_ + 1])
        cur = e
    if ca > 0:
        travel(cur, ca - 1, clear)             # back out of the band over what is now free, onto the finish before it
        go(ca, zt[ca])                         # and in again, on the finish: the final pass carries on from here
    else:
        travel(cur, ca, clear)
        put(ca, zt[ca])
    return pts, zc


def _walls(T, top, x0, y0, res, clip, tool, st, wood_tip, feed, plunge):
    """TASK_005: the tall, thin wood the rough leaves on walls (the 1/2 in flat's allowance + stair on a turned leg's sides, the strip it
    leaves along the blank's edge, the clamping squares' cliffs) taken off in WATERLINES before the rows: at each step-down level, one
    loop round each place where the ball at that level would still cut wood above the finish - instead of every row stepping down
    through the same wall in its own layers (the 4-Turn leg: ~23 000 layer starts, most of its T29 finish).
    Along a loop the tip is at max(finish tip, the level, the wood's tip less a layer): never below the finish, never more than a layer
    into the wood. Each loop is cut into a copy of the wood by sim.Field.stamp_path (our own audit's simulator) before the next level
    looks, so a level is judged on the wood the levels before it REALLY left. What the loops do not take, the rows still step down
    through as before (the returned wood tip is what they meet). Returns (segs, the lowest tip touching the wood they leave)."""
    import cv2
    from shapely import contains_xy
    from . import sim
    ny, nx = T.shape
    X, Y = np.meshgrid(x0 + np.arange(nx) * res, y0 + np.arange(ny) * res)
    inclip = contains_xy(clip.buffer(1e-6), X, Y)                 # ON the clip line too: the rows end there (their ball reaches the
    W = wood_tip(top)                                             # strip the rough leaves along the blank's edge from there)
    deep = inclip & ((W - T) > st + 0.005)
    if deep.sum() < 3:
        return [], W
    fld = sim.Field((x0, y0, x0 + (nx - 1) * res, y0 + (ny - 1) * res), res)
    fld.S[:ny, :nx] = np.asarray(top, np.float32)
    z_hi = float(W[deep].max())
    segs, last, Wn = [], None, W
    been = np.full((ny, nx), np.inf)                              # per node, the lowest the tip has stood there
    for m in range(1, 400):
        z = z_hi - m * st
        if not (deep & (T < z - 0.005)).any():
            break
        for peel in range(PEELS):                                 # a loop takes the outer ring of what is left at this level: peel
            if m > 1 or peel > 0:                                 # again on the wood it REALLY left, until nothing is left or nothing
                Wn = np.minimum(wood_tip(np.minimum(fld.S[:ny, :nx].astype(float), top)), been)   # changes (rows take the rest)
            R = inclip & (Wn > z + 0.005) & (T < z - 0.005) & ((Wn - T) > st + 0.005)   # only where the rows would step down
            if not R.any() or (peel > 0 and R.sum() >= left):
                break
            left = int(R.sum())
            last = _waterlines(R, T, Wn, z, st, x0, y0, res, tool, fld, been, segs, last, feed, plunge)
    return segs, np.minimum(wood_tip(np.minimum(fld.S[:ny, :nx].astype(float), top)), been)


PEELS = 6
MIN_LOOP = 10          # a waterline round fewer border cells than this (half an inch at 0.05) is not worth its link: the rows take it


def _waterlines(R, T, Wn, z, st, x0, y0, res, tool, fld, been, segs, last, feed, plunge):
    """one waterline round each region of R (relief_cam._walls), nearest first, each cut into `fld` as it is made; returns the bit's
    last point"""
    import cv2
    H = np.maximum(np.maximum(T, z), Wn - st)                     # never below the finish, never more than a layer into the wood
    loops = []
    for c in cv2.findContours(R.astype(np.uint8), cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)[0]:
        v = c[:, 0, :].astype(float)                              # the border CELLS themselves: every corner of the path is a grid node
        if len(v) < MIN_LOOP:                                           # (so where the bit has been is known cell for cell - `been`)
            continue
        loops.append(np.c_[x0 + v[:, 0] * res, y0 + v[:, 1] * res])
    while loops:                                                  # nearest loop next, entered at its point nearest the bit
        if last is None:
            k, i = 0, 0
        else:
            k, i = min(((k_, int(np.argmin(np.hypot(L[:, 0] - last[0], L[:, 1] - last[1])))) for k_, L in enumerate(loops)),
                       key=lambda t: np.hypot(*(loops[t[0]][t[1]] - last[:2])))
        v = np.roll(loops.pop(k), -i, axis=0)
        v = np.vstack([v, v[:1]])
        back = [v[:1]]
        for p, q in zip(v[:-1], v[1:]):
            n = max(2, int(math.ceil(math.hypot(*(q - p)) / (0.75 * res))) + 1)
            back.append(p + (q - p) * np.linspace(0, 1, n)[1:, None])
        Fp = _follow(H, x0, y0, res, np.vstack(back), exact_nodes=True)
        segs.append(dict(pts=G.simplify(Fp, 0.0005), feed=feed, plunge=plunge, _under=Wn))
        fld.stamp_path(Fp, tool)
        fj, fi = (Fp[:, 0] - x0) / res, (Fp[:, 1] - y0) / res    # the lowest the tip has been at each node it stood on: no wood can be
        on = (np.abs(fj - np.round(fj)) < 1e-6) & (np.abs(fi - np.round(fi)) < 1e-6)     # under a ball that was there - however thin
        ii, jj = np.round(fi[on]).astype(int), np.round(fj[on]).astype(int)              # (the strip along a blank's edge is less
        np.minimum.at(been, (ii, jj), Fp[on, 2])                                           # than a cell: the field cannot hold it)
        last = Fp[-1]
    return last


def _wood_after(top, segs, tool, x0, y0, res):
    """the wood `top` less what `segs` cut, on the same grid - cut by sim.Field.stamp_path, the simulator our own audit uses (so steep
    walls, where the first rows leave tall ridges between them, are the wood they really are, not an estimate)"""
    from . import sim
    ny, nx = top.shape
    fld = sim.Field((x0, y0, x0 + (nx - 1) * res, y0 + (ny - 1) * res), res)
    fld.S[:ny, :nx] = np.asarray(top, np.float32)
    for sg in segs:
        P = np.asarray(sg["pts"], float)
        if len(P) > 1:
            fld.stamp_path(P, tool)
    return np.minimum(fld.S[:ny, :nx].astype(float), top)


def _links(segs, under, x0, y0, res, under_cross=None):
    """from the wood estimate (under = the lowest tip that touches it): `link` = a feed-move height for the hop INTO each segment (just
    over that wood, + 0.05) instead of climbing to the clear plane; `zair` = per point, the height down to which a straight drop there is
    through air (cutting feed); only the rest of the drop goes at the plunge feed. The rail's detail pass made ~7000 hops, each plunging up to 1 in at 25 ipm. Both checkers still cut every
    move in the simulated wood (load, plunge depth), so a wrong estimate shows up red.
    TASK_005: a band of step-down layers carries `_zclear` (per point, the lowest tip height already free when the bit gets there:
    relief_cam._band); a cross row (`_cross`) is judged on `under_cross`, the wood the first rows left (relief_cam._wood_after) - it
    used to plunge at F30 through the 1 in and more of wood the first rows had already taken off a 4-Turn leg's sides."""
    prev = None
    for sg in segs:
        P = np.asarray(sg["pts"], float)
        und = under_cross if (sg.pop("_cross", False) and under_cross is not None) else under
        own = sg.pop("_under", None)                                 # a waterline (relief_cam._walls): the wood its level met
        if own is not None:
            und = own
        if prev is not None:
            L = math.hypot(P[0, 0] - prev[0], P[0, 1] - prev[1])
            n = max(2, int(L / (res * 0.5)) + 1)
            hop = _safe_sample(und, x0, y0, res, np.linspace(prev[0], P[0, 0], n), np.linspace(prev[1], P[0, 1], n))
            sg["link"] = round(float(max(hop.max() + 0.05, prev[2], P[0, 2])), 4)
        u = _safe_sample(und, x0, y0, res, P[:, 0], P[:, 1])         # safe_sample prevents air-dropping through steep wall wood
        zc = sg.pop("_zclear", None)
        if zc is not None:
            u = np.minimum(u, np.asarray(zc, float))                 # where this band's earlier layers already took the wood
        sg["zair"] = np.round(u + 0.03, 4).tolist()
        prev = P[-1]


def _cross_need(Z, res, tool, stepover, angle, steep=1.0):
    """where the second (cross) raster is needed: the surface rises steeper than 45 deg ACROSS the first rows - a wall or a slope running
    with them, where their stepover opens up (or they never reach the wall's foot) - grown by the bit's radius + a stepover. Elsewhere the
    first rows already leave a finish within their scallop, and the cross rows would only re-cut it (10-19: the chair rail's 1.6 x Fusion)"""
    gy, gx = np.gradient(Z, res)
    t = math.radians(angle)
    g1 = np.abs(-math.sin(t) * gx + math.cos(t) * gy)
    f, r = B.profile_fn(tool)
    n = int(math.ceil((r + stepover) / res))
    yy, xx = np.mgrid[-n:n + 1, -n:n + 1] * res
    return ndimage.maximum_filter((g1 > steep).astype(np.float32), footprint=np.hypot(xx, yy) <= r + stepover, mode="nearest")


def _bridge(keep, n):
    """close gaps shorter than n samples and start / stop a few samples early / late"""
    if not keep.any():
        return keep
    k = np.r_[np.zeros(n + 3, bool), keep, np.zeros(n + 3, bool)]
    k = ndimage.binary_dilation(k, iterations=3)
    k = ndimage.binary_closing(k, structure=np.ones(max(1, n), bool))
    return k[n + 3:-(n + 3)]


def rough(Z, x0, y0, res, boundary, tool, step, allowance, feed, plunge, stepover=0.4, loops=True):
    """z-levels: at each level the flat bit runs zig-zag rows (stepover x its diameter apart) over every place where its drop-cutter tip
    (on the surface + allowance) is at or below the level - straight from the tip grid, so narrow places are cleared too"""
    from shapely import contains_xy
    from . import toolpaths as TP
    b = B.bit(tool)
    tip = drop(Z + allowance, res, tool, inflate=1.1 * res)
    ny, nx = Z.shape
    X, Y = np.meshgrid(x0 + np.arange(nx) * res, y0 + np.arange(ny) * res)
    ok = contains_xy(G.offset(boundary, -(b["dia"] / 2.0 + res)), X, Y)    # the centre stays a radius + 1 cell inside: the inflated bit never rides up on the wood outside
    zmin = float(tip[ok].min()) if ok.any() else 0.0
    if zmin > -1e-4:
        return []
    okr = np.nonzero(ok.any(axis=1))[0]
    if not len(okr):
        return []
    step_r = max(1, int(stepover * b["dia"] / res))
    rows = np.unique(np.r_[np.arange(okr[0], okr[-1] + 1, step_r), okr[-1]]).astype(int)   # the first AND last allowed rows (10-18: a strip was left)
    segs = []
    zprev = 0.0
    max_link = max(2.0 * stepover * b["dia"] + 0.25, 0.75)
    for zl in TP.levels(-zmin, step):
        k = 0
        prev_pt = None
        for i in rows:
            m = ok[i] & (tip[i] < zprev - 1e-4)                   # wood left below the level above
            if not m.any():
                continue
            d = np.diff(np.r_[0, m.astype(np.int8), 0])
            starts, ends = np.nonzero(d == 1)[0], np.nonzero(d == -1)[0] - 1
            runs = list(zip(starts, ends))
            if k % 2:
                runs = runs[::-1]
            for s_, e in runs:
                jj = np.arange(s_, e + 1)
                zz = np.maximum(tip[i, jj], zl)                   # ride the surface (+ allowance), never below this level
                P = np.c_[x0 + jj * res, np.full(len(jj), y0 + i * res), zz]
                if k % 2:
                    P = P[::-1]
                P = G.simplify(_stairs(P), 0.001)
                if len(P) == 1:
                    P = np.vstack([P, P])
                sg = dict(pts=P, feed=feed, plunge=plunge)
                # Link adjacent zig-zag rows at the already-cleared level instead of retracting to Z+0.15 on every line
                if prev_pt is not None:
                    L = math.hypot(P[0, 0] - prev_pt[0], P[0, 1] - prev_pt[1])
                    if L <= max_link:
                        n_hop = max(2, int(L / (res * 0.5)) + 1)
                        hop = _safe_sample(tip, x0, y0, res, np.linspace(prev_pt[0], P[0, 0], n_hop), np.linspace(prev_pt[1], P[0, 1], n_hop))
                        lk = round(float(max(zprev + 0.03, hop.max() + 0.03, prev_pt[2], P[0, 2])), 4)
                        if lk < 0.14:
                            sg["link"] = lk
                            sg["zair"] = [round(zprev + 0.02, 4)] * len(P)
                segs.append(sg)
                prev_pt = P[-1]
            k += 1
        if loops:                                                 # (a rotary wrap cuts along X only: no loops)
            segs += _edge_loops(ok & (tip < zprev - 1e-4), tip, zl, x0, y0, res, feed, plunge)
        zprev = zl
    return segs


def rest_rough(Z, x0, y0, res, boundary, tool, prev_tool, step, allowance, feed, plunge, stepover=0.4, loops=True):
    """z-level rest roughing (e.g. T2 1/4 in after T1 1/2 in): cuts only where `tool` reaches >0.015 in deeper than `prev_tool` left."""
    from shapely import contains_xy
    from . import toolpaths as TP
    b = B.bit(tool)
    tip = drop(Z + allowance, res, tool, inflate=1.1 * res)
    prev_left = after(Z + allowance, x0, y0, res, boundary, prev_tool)
    ny, nx = Z.shape
    X, Y = np.meshgrid(x0 + np.arange(nx) * res, y0 + np.arange(ny) * res)
    ok = contains_xy(G.offset(boundary, -(b["dia"] / 2.0 + res)), X, Y)
    # Always include the outer 3-cell border ring of `ok` so T2 clears any perimeter wall sliver T1 bounced off
    border_ring = ok & ~ndimage.binary_erosion(ok, iterations=3)
    need = (ok & ((prev_left - tip) > 0.005)) | border_ring
    if not need.any():
        return []
    # Dilate by 2 cells so the smaller bit enters cleanly from cleared space and overlaps walls
    need = ok & ndimage.binary_dilation(need, iterations=2)
    zmin = float(tip[need].min())
    if zmin > -1e-4:
        return []
    okr = np.nonzero(need.any(axis=1))[0]
    step_r = max(1, int(stepover * b["dia"] / res))
    rows = np.unique(np.r_[np.arange(okr[0], okr[-1] + 1, step_r), okr[-1]]).astype(int)
    segs = []
    zprev = 0.0
    max_link = max(2.0 * stepover * b["dia"] + 0.25, 0.75)
    for zl in TP.levels(-zmin, step):
        k = 0
        prev_pt = None
        for i in rows:
            m = need[i] & (tip[i] < zprev - 1e-4)
            if not m.any():
                continue
            d = np.diff(np.r_[0, m.astype(np.int8), 0])
            starts, ends = np.nonzero(d == 1)[0], np.nonzero(d == -1)[0] - 1
            runs = list(zip(starts, ends))
            if k % 2:
                runs = runs[::-1]
            for s_, e in runs:
                jj = np.arange(s_, e + 1)
                zz = np.maximum(tip[i, jj], zl)
                P = np.c_[x0 + jj * res, np.full(len(jj), y0 + i * res), zz]
                if k % 2:
                    P = P[::-1]
                P = G.simplify(_stairs(P), 0.001)
                if len(P) == 1:
                    P = np.vstack([P, P])
                sg = dict(pts=P, feed=feed, plunge=plunge)
                if prev_pt is not None:
                    L = math.hypot(P[0, 0] - prev_pt[0], P[0, 1] - prev_pt[1])
                    if L <= max_link:
                        n_hop = max(2, int(L / (res * 0.5)) + 1)
                        hop = _safe_sample(tip, x0, y0, res, np.linspace(prev_pt[0], P[0, 0], n_hop), np.linspace(prev_pt[1], P[0, 1], n_hop))
                        lk = round(float(max(zprev + 0.03, hop.max() + 0.03, prev_pt[2], P[0, 2])), 4)
                        if lk < 0.14:
                            sg["link"] = lk
                            sg["zair"] = [round(zprev + 0.02, 4)] * len(P)
                segs.append(sg)
                prev_pt = P[-1]
            k += 1
        if loops:
            segs += _edge_loops(need & (tip < zprev - 1e-4), tip, zl, x0, y0, res, feed, plunge)
        zprev = zl
    return segs


def _edge_loops(M, tip, zl, x0, y0, res, feed, plunge):
    """a contour round the edge of this level's reachable area: rows alone leave a strip up to their spacing wide beside every wall
    that runs WITH them, at every level (Lady's Chair rail 10-18: a 1 in tall strip along the frame that the finish then dropped into)"""
    import cv2
    cs, _ = cv2.findContours(M.astype(np.uint8), cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
    out = []
    for c in cs:
        c = c[:, 0, :]                                            # border cells of the reachable area (x = j, y = i), in order
        if len(c) < 3:
            continue
        j, i = c[:, 0], c[:, 1]
        P = np.c_[x0 + j * res, y0 + i * res, np.maximum(tip[i, j], zl)]
        out.append(dict(pts=G.simplify(_stairs(np.vstack([P, P[:1]])), 0.001), feed=feed, plunge=plunge))
    return out
