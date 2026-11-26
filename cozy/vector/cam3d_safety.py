"""Continuous swept-cutter clearance against a manufacturing heightmap.

Unlike stamping a path at intervals, this bounds penetration over the WHOLE
straight move and the surface between grid nodes. Flat and ball cutters have
closed-form extrema against the heightmap's conservative triangular roof.
"""
import math

import numpy as np

from . import bits as B

FIT = 0.0002  # larger than the post's four-decimal coordinate rounding


def node_dip(Z, x0, y0, res, tool, a, b):
    """Exact maximum model-node penetration of one flat/ball cutter move (inches).

    The model here is the manufacturing heightmap, not the original CAD mesh.
    No heightfield simulation resolution or gouge tolerance enters this check.
    """
    bit = B.bit(tool)
    if bit['shape'] not in ('flat', 'ball'):
        raise ValueError('exact 3D move clearance requires a flat or ball cutter')
    r = bit['dia'] / 2
    a, b = np.asarray(a, float), np.asarray(b, float)
    lo = np.minimum(a[:2], b[:2]) - r
    hi = np.maximum(a[:2], b[:2]) + r
    j0 = max(0, int(math.ceil((lo[0] - x0) / res - 1e-10)))
    i0 = max(0, int(math.ceil((lo[1] - y0) / res - 1e-10)))
    j1 = min(Z.shape[1], int(math.floor((hi[0] - x0) / res + 1e-10)) + 1)
    i1 = min(Z.shape[0], int(math.floor((hi[1] - y0) / res + 1e-10)) + 1)
    if i1 <= i0 or j1 <= j0:
        return -math.inf
    surface = Z[i0:i1, j0:j1]
    yy, xx = np.meshgrid(y0 + np.arange(i0, i1) * res,
                         x0 + np.arange(j0, j1) * res, indexing='ij')
    dx, dy, dz = b - a
    length2 = dx * dx + dy * dy
    vx, vy = xx - a[0], yy - a[1]
    if length2 < 1e-24:
        rho2 = vx * vx + vy * vy
        m = rho2 <= r * r + 1e-14
        prof = r - np.sqrt(np.maximum(0, r * r - rho2)) if bit['shape'] == 'ball' else 0.0
        return float(np.max(np.where(m, surface - min(a[2], b[2]) - prof, -np.inf)))
    t0 = (vx * dx + vy * dy) / length2
    perp2 = np.maximum(0, vx * vx + vy * vy - t0 * t0 * length2)
    half = np.sqrt(np.maximum(0, r * r - perp2) / length2)
    left, right = np.maximum(0, t0 - half), np.minimum(1, t0 + half)
    m = (perp2 <= r * r + 1e-14) & (left <= right)
    if bit['shape'] == 'ball':
        t = t0 - dz * np.sqrt(np.maximum(0, r * r - perp2)) / math.sqrt(length2 * (length2 + dz * dz))
        t = np.clip(t, left, right)
        rho2 = perp2 + length2 * (t - t0) ** 2
        prof = r - np.sqrt(np.maximum(0, r * r - rho2))
    else:
        t = left if dz >= 0 else right
        prof = 0.0
    return float(np.max(np.where(m, surface - (a[2] + dz * t + prof), -np.inf)))


def move_dip(Z, x0, y0, res, tool, a, b):
    """Continuous clearance bound, including BETWEEN the model's grid nodes.

    Split each cell on its higher diagonal: this triangular roof bounds the
    bilinear model from above. The sweep maximum over each triangle occurs on
    an edge, or at a face contact at a move endpoint. All those extrema are
    solved analytically. Thus a nonpositive result proves zero gouge over the
    entire interpolated heightmap, without a spatial/time sampling tolerance.
    It says nothing about CAD detail absent from that manufacturing model.
    """
    bit = B.bit(tool)
    if bit['shape'] not in ('flat', 'ball'):
        raise ValueError('exact 3D move clearance requires a flat or ball cutter')
    r, ball = bit['dia'] / 2, bit['shape'] == 'ball'
    a, b = np.asarray(a, float), np.asarray(b, float)
    lo, hi = np.minimum(a[:2], b[:2]) - r, np.maximum(a[:2], b[:2]) + r
    j0 = max(0, int(math.floor((lo[0] - x0) / res)))
    i0 = max(0, int(math.floor((lo[1] - y0) / res)))
    j1 = min(Z.shape[1] - 1, int(math.floor((hi[0] - x0) / res)) + 1)
    i1 = min(Z.shape[0] - 1, int(math.floor((hi[1] - y0) / res)) + 1)
    if i1 <= i0 or j1 <= j0:
        return -math.inf
    yy, xx = np.meshgrid(y0 + np.arange(i0, i1) * res,
                         x0 + np.arange(j0, j1) * res, indexing='ij')
    v00 = np.stack([xx, yy, Z[i0:i1, j0:j1]], axis=-1).reshape(-1, 3)
    v10 = np.stack([xx + res, yy, Z[i0:i1, j0 + 1:j1 + 1]], axis=-1).reshape(-1, 3)
    v01 = np.stack([xx, yy + res, Z[i0 + 1:i1 + 1, j0:j1]], axis=-1).reshape(-1, 3)
    v11 = np.stack([xx + res, yy + res, Z[i0 + 1:i1 + 1, j0 + 1:j1 + 1]], axis=-1).reshape(-1, 3)
    high = v00[:, 2] + v11[:, 2] >= v01[:, 2] + v10[:, 2]
    V = np.concatenate([np.stack([v00, v10, np.where(high[:, None], v11, v01)], axis=1),
                        np.stack([v01, v11, np.where(high[:, None], v00, v10)], axis=1)])
    # The cutter cannot touch a triangle entirely below its lowest tip.
    keep = V[:, :, 2].max(axis=1) > min(a[2], b[2]) - FIT
    V = V[keep]
    if not len(V):
        return -FIT
    best = -math.inf
    d = b - a
    # Face interior: a plane's ball/flat offset is affine along a straight move,
    # so its maximum is at an endpoint or where contact reaches a triangle edge.
    e1, e2 = V[:, 1] - V[:, 0], V[:, 2] - V[:, 0]
    det = e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]
    gx = (e1[:, 2] * e2[:, 1] - e1[:, 1] * e2[:, 2]) / det
    gy = (e1[:, 0] * e2[:, 2] - e1[:, 2] * e2[:, 0]) / det
    gn = np.hypot(gx, gy)
    scale = r / (np.sqrt(1 + gn * gn) if ball else np.maximum(gn, 1e-30))
    for q in (a, b):
        cx, cy = q[0] + scale * gx, q[1] + scale * gy
        vx, vy = cx - V[:, 0, 0], cy - V[:, 0, 1]
        s = (vx * e2[:, 1] - vy * e2[:, 0]) / det
        t = (e1[:, 0] * vy - e1[:, 1] * vx) / det
        inside = (s >= -1e-12) & (t >= -1e-12) & (s + t <= 1 + 1e-12)
        height = V[:, 0, 2] + gx * (q[0] - V[:, 0, 0]) + gy * (q[1] - V[:, 0, 1])
        offset = r * (np.sqrt(1 + gn * gn) - 1) if ball else r * gn
        best = max(best, float(np.max(np.where(inside, height + offset - q[2], -np.inf))))
    U = V.reshape(-1, 3)
    W = np.roll(V, -1, axis=1).reshape(-1, 3)
    E = W - U
    el2 = E[:, 0] ** 2 + E[:, 1] ** 2
    # Edge contacts at each end of the move (vertices included by clipping).
    for q in (a, b):
        vx, vy = U[:, 0] - q[0], U[:, 1] - q[1]
        s0 = -(vx * E[:, 0] + vy * E[:, 1]) / el2
        perp2 = np.maximum(0, vx * vx + vy * vy - s0 * s0 * el2)
        half = np.sqrt(np.maximum(0, r * r - perp2) / el2)
        left, right = np.maximum(0, s0 - half), np.minimum(1, s0 + half)
        valid = (perp2 <= r * r + 1e-14) & (left <= right)
        if ball:
            s = s0 + E[:, 2] * np.sqrt(np.maximum(0, r * r - perp2)) / np.sqrt(el2 * (el2 + E[:, 2] ** 2))
            s = np.clip(s, left, right)
            prof = r - np.sqrt(np.maximum(0, r * r - perp2 - el2 * (s - s0) ** 2))
        else:
            s, prof = np.where(E[:, 2] >= 0, right, left), 0.0
        value = U[:, 2] + s * E[:, 2] - q[2] - prof
        best = max(best, float(np.max(np.where(valid, value, -np.inf))))
    # Edge/move interior extrema: optimise over the two affine parameters.
    det = -E[:, 0] * d[1] + E[:, 1] * d[0]
    good = np.abs(det) > 1e-18
    den = np.where(good, det, 1.0)
    gx = (-E[:, 2] * d[1] + E[:, 1] * d[2]) / den
    gy = (-E[:, 0] * d[2] + E[:, 2] * d[0]) / den
    gn = np.hypot(gx, gy)
    scale = r / (np.sqrt(1 + gn * gn) if ball else np.maximum(gn, 1e-30))
    wx, wy = scale * gx, scale * gy
    vx, vy = wx - (U[:, 0] - a[0]), wy - (U[:, 1] - a[1])
    s = (-vx * d[1] + vy * d[0]) / den
    t = (E[:, 0] * vy - E[:, 1] * vx) / den
    valid = good & (s >= 0) & (s <= 1) & (t >= 0) & (t <= 1)
    prof = r - np.sqrt(np.maximum(0, r * r - wx * wx - wy * wy)) if ball else 0.0
    value = U[:, 2] + s * E[:, 2] - (a[2] + t * d[2]) - prof
    best = max(best, float(np.max(np.where(valid, value, -np.inf))))
    # The remaining boundary of parameter space is the model's vertices over
    # the move interior (also handles parallel/degenerate edge projections).
    return max(best, node_dip(Z, x0, y0, res, tool, a, b))


def pass_dip(Z, x0, y0, res, tool, pts):
    """Worst penetration over every complete move, with no sampled-time gaps."""
    return max((move_dip(Z, x0, y0, res, tool, a, b) for a, b in zip(pts[:-1], pts[1:])), default=-math.inf)


def clear_surface(segs, Z, x0, y0, res, tool):
    """Lift both ends of an unsafe move. Raising either endpoint cannot gouge.

    Keep path topology and point order: the adaptive planner's proven entry
    anchors must remain the same cutter-centre positions after this correction.
    """
    for s in segs:
        P = np.asarray(s['pts'], float).copy()
        # Prove the coordinates the four-decimal post will actually emit.
        # A vertical fit allowance cannot cover XY rounding at a vertical wall.
        P[:, :2] = np.round(P[:, :2], 4)
        P[:, 2] = np.ceil(P[:, 2] * 10000 - 1e-9) / 10000
        lift = np.zeros(len(P))
        if len(P):
            lift[0] = max(0.0, move_dip(Z, x0, y0, res, tool, P[0], P[0]) + FIT)
        for i, (a, b) in enumerate(zip(P[:-1], P[1:])):
            d = max(0.0, move_dip(Z, x0, y0, res, tool, a, b) + FIT)
            lift[i:i + 2] = np.maximum(lift[i:i + 2], d)
        if s.get('helix'):
            lift[:] = lift.max()  # preserve its bounded descent angle
        P[:, 2] = np.ceil((P[:, 2] + lift) * 10000 - 1e-9) / 10000
        s['pts'] = P
    return segs


def peck_limit(tool):
    """the deepest single straight plunge into wood this bit may take: the lower of our audit's (sim) and CozyCheck's limits"""
    ours = B.PECK_MAX.get(tool, {1: 0.30, 2: 0.25, 5: 0.20, 7: 0.20, 4: 0.15}.get(tool, 0.2))
    cozycheck = {1: 0.30, 2: 0.25, 5: 0.20, 7: 0.20, 8: 0.15, 9: 0.10}.get(tool, 0.3)
    return min(ours, cozycheck)


def entry_guard(segs, wood, x0, y0, res, tool, step):
    """Prove every segment's entry (the straight drop to its first point) goes into at most the bit's peck limit of REAL wood, cutting
    the segments into a heightfield of `wood` in their posted order - and step down where it does not.

    Ladder 10-24 (L14 side_rail_L, Side A Rough): adaptive3d enters a new front at a `pin` on a path cut earlier at the same level,
    taken to be air down to the level. clear_surface lifts a move that would dip into the model between grid nodes (beside a sprue),
    so that earlier path rode up to 0.55 above the level there and the pin's drop went 0.539 into wood (T1 limit 0.3). Any such entry
    is now preceded by copies of its own segment at evenly spaced heights above it (each copy no lower than the segment itself, so it
    cuts only wood the segment cuts and cannot gouge), each copy's drop no deeper than min(step, peck limit). Every entry, copies too,
    is proven on the field; one that still is not raises - it never passes silently."""
    from .sim import Field
    peck = peck_limit(tool)
    stride = max(0.02, min(float(step), peck - 0.02))       # each step-down drop, with room for the checkers' own grids
    f, r = B.profile_fn(tool)
    ny, nx = wood.shape
    fld = Field((x0, y0, x0 + res, y0 + res), res)
    fld.S = np.asarray(wood, np.float32).copy()
    fld.ny, fld.nx = ny, nx
    fld.xs, fld.ys = x0 + np.arange(nx) * res, y0 + np.arange(ny) * res
    n = int(math.ceil(r / res))
    yy, xx = np.mgrid[-n:n + 1, -n:n + 1] * res
    foot = np.hypot(xx, yy) <= r - res                      # the cells a drop meets (the checkers: r - 1.5 cells)
    pf = np.where(foot, f(np.hypot(xx, yy)), 0.0)

    def wood_under(x, y):
        i, j = int(round((y - y0) / res)), int(round((x - x0) / res))
        a0, a1, b0, b1 = max(i - n, 0), min(i + n + 1, ny), max(j - n, 0), min(j + n + 1, nx)
        if a1 <= a0 or b1 <= b0:
            return -math.inf
        m = foot[a0 - i + n:a1 - i + n, b0 - j + n:b1 - j + n]
        if not m.any():
            return -math.inf
        return float(np.max((fld.S[a0:a1, b0:b1] - pf[a0 - i + n:a1 - i + n, b0 - j + n:b1 - j + n])[m]))

    out, added = [], []
    for s in segs:
        P = np.asarray(s['pts'], float)
        if not len(P):
            out.append(s)
            continue
        top = wood_under(P[0, 0], P[0, 1])
        dep = top - P[0, 2]
        todo = [s]
        if dep > peck - 0.01:
            k = int(math.ceil(dep / stride - 1e-9))
            copies = []
            for m in range(1, k):
                zc = math.ceil((top - dep * m / k) * 10000 - 1e-9) / 10000
                c = {q: v for q, v in s.items() if q not in ('pts', 'helix', 'link', 'zair')}
                c['pts'] = np.c_[P[:, :2], np.maximum(P[:, 2], zc)]
                copies.append(c)
            added.append(dict(at=(round(P[0, 0], 4), round(P[0, 1], 4), round(P[0, 2], 4)), depth=round(dep, 3), copies=len(copies)))
            todo = copies + [s]
        for c in todo:
            Q = np.asarray(c['pts'], float)
            d = wood_under(Q[0, 0], Q[0, 1]) - Q[0, 2]
            if d > peck + 1e-6:
                raise ValueError(f"T{tool}: an entry at X{Q[0, 0]:.4f} Y{Q[0, 1]:.4f} Z{Q[0, 2]:.4f} would plunge {d:.3f} into wood "
                                 f"(limit {peck}) and stepping down did not open it - refusing the program")
            fld.stamp_path(Q, (f, r))
            out.append(c)
    segs[:] = out
    return added


def clear_links(segs, Z, x0, y0, res, tool):
    """Prove the posted horizontal links too, using the actual segment order."""
    prev = None
    for s in segs:
        P = s['pts']
        if not len(P):
            continue
        if prev is not None and s.get('link') is not None:
            z = max(s['link'], prev[2], P[0, 2])
            a, b = np.r_[prev[:2], z], np.r_[P[0, :2], z]
            z += max(0.0, move_dip(Z, x0, y0, res, tool, a, b) + FIT)
            s['link'] = math.ceil(z * 10000) / 10000
        prev = P[-1]
