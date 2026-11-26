"""Bois D'Arc Design - the rotary extras of the CAM full coverage (batch 4, 10-20-2026): Aspire's ROTARY PROJECTION (a 3D part modelled along
its axis -> the round blank's development heightmap, cut by the Relief op as rows along X at fixed A) and the INDEXED op (holes and
slots along X at set A angles - VCarve's 4-axis indexed work, Fusion's rotary positional work).

The rotary frame (cozy/vector/rotary.py): X along the axis from the chuck end, development Y = A x radius (A in radians), Z = 0 on the
blank's surface; the writer turns A only between passes (shop rule 10-17, T1B legs). A part's stock angle s sits under the bit when the
cutting row y = -s x R is cut (rotary.design_radius), so the development row y holds the part's radius at angle -y / R."""
import math

import numpy as np

from . import bits as B

CORE_R = 0.25                       # CozyCheck M4's core: no cut may reach closer to the axis than this
CORE_MIN = 0.125                    # ... unless the part itself surrounds the axis all along (then the part is the core), never under this


# ------------------------------------------------------------------------------------------------ rotary projection
def part_frame(T):
    """triangles (n, 3, 3, inches) -> the part on the rotary axis, X from its own chuck end (min X) = 0. The axis: the design's X axis
    (Y = Z = 0) when the part surrounds it (a part modelled round X, as it turns - a flat or a carving on one side keeps its place),
    else the bounding box's centre in Y / Z. Returns (T, length, which axis)."""
    T = np.asarray(T, float).reshape(-1, 3, 3)
    lo, hi = T.reshape(-1, 3).min(axis=0), T.reshape(-1, 3).max(axis=0)
    around = lo[1] < -1e-6 < 1e-6 < hi[1] and lo[2] < -1e-6 < 1e-6 < hi[2]
    c = np.array([lo[0], 0.0, 0.0]) if around else np.array([lo[0], (lo[1] + hi[1]) / 2.0, (lo[2] + hi[2]) / 2.0])
    return T - c, float(hi[0] - lo[0]), ("the design's X axis" if around else "the part's bounding-box centre")


def radius_map(T, xs, angs):
    """the part's outer radius r[angle, x] along the ray from the axis at each stock angle (radians, from +Z toward +Y) and X; 0 where
    no surface is on the ray. Each angle: the part turned so that angle faces +Z, then sliced by the plane y = 0 (z > 0 side)."""
    r = np.zeros((len(angs), len(xs)))
    x0, dx = float(xs[0]), float(xs[1] - xs[0]) if len(xs) > 1 else 1.0
    Y, Zc = T[:, :, 1], T[:, :, 2]
    for k, s in enumerate(angs):
        c, sn = math.cos(s), math.sin(s)
        yr = Y * c - Zc * sn                                   # turned by -s about X: the point at angle s comes to +Z
        zr = Y * sn + Zc * c
        cross = (yr.min(axis=1) < 0) & (yr.max(axis=1) >= 0)       # (a vertex ON the plane counts with the + side, as m does)
        if not cross.any():
            continue
        X3, Y3, Z3 = T[cross, :, 0], yr[cross], zr[cross]
        EX, EZ, EM = [], [], []
        for a_, b_ in ((0, 1), (1, 2), (2, 0)):
            ya, yb = Y3[:, a_], Y3[:, b_]
            m = (ya < 0) != (yb < 0)
            t = np.where(m, ya / np.where(m, ya - yb, 1.0), 0.0)
            EX.append(X3[:, a_] + (X3[:, b_] - X3[:, a_]) * t)
            EZ.append(Z3[:, a_] + (Z3[:, b_] - Z3[:, a_]) * t)
            EM.append(m)
        EX, EZ, EM = np.stack(EX, 1), np.stack(EZ, 1), np.stack(EM, 1)
        two = EM.sum(axis=1) == 2                              # a crossing triangle: exactly two edges cross y = 0 -> its segment
        if not two.any():
            continue
        EX, EZ, EM = EX[two], EZ[two], EM[two]
        o = np.argsort(~EM, axis=1, kind="stable")[:, :2]
        rows = np.arange(len(o))
        xa, xb = EX[rows, o[:, 0]], EX[rows, o[:, 1]]
        za, zb = EZ[rows, o[:, 0]], EZ[rows, o[:, 1]]
        lo_, hi_ = np.minimum(xa, xb), np.maximum(xa, xb)
        i0 = np.ceil((lo_ - x0) / dx).astype(int)
        i1 = np.floor((hi_ - x0) / dx).astype(int)
        for j in range(len(xa)):
            if not np.isfinite(xa[j]) or i1[j] < i0[j]:
                continue
            ii = np.arange(max(i0[j], 0), min(i1[j], len(xs) - 1) + 1)
            if not len(ii):
                continue
            xx = x0 + ii * dx
            t = (xx - xa[j]) / (xb[j] - xa[j]) if abs(xb[j] - xa[j]) > 1e-12 else np.zeros(len(ii))
            zz = za[j] + (zb[j] - za[j]) * t
            np.maximum.at(r[k], ii, np.where(zz > 0, zz, 0.0))
        # a facet lying edge-on along X (both ends at one x) still counts at its own x
        for j in np.nonzero(np.isfinite(xa) & (np.abs(xb - xa) <= dx * 0.5))[0]:
            i = int(round((xa[j] - x0) / dx))
            if 0 <= i < len(xs):
                r[k, i] = max(r[k, i], za[j], zb[j])
    return r


def development(T_in, dia, length, res=0.02, x_at=None):
    """the part (triangles in inches, its axis along X) projected onto the round blank: (Z dev [y, x] <= 0, info). x_at = where the part's
    chuck end sits on the blank (default: centred). Outside the part along X the blank stays as it is (Z 0)."""
    T, plen, axis = part_frame(T_in)
    R = dia / 2.0
    if plen > length + 1e-6:
        raise ValueError(f"the part is {plen:.3f} long - longer than the {length:g} blank")
    x_at = (length - plen) / 2.0 if x_at is None else float(x_at)
    if x_at < 0 or x_at + plen > length + 1e-6:
        raise ValueError(f"the part ({plen:.3f} long) at X {x_at:g} does not fit the {length:g} blank")
    T = T + np.array([x_at, 0.0, 0.0])
    nx = int(round(length / res)) + 1
    xs = np.arange(nx) * res
    circ = math.pi * dia
    ny = int(round(circ / res)) + 1
    ys = np.arange(ny) * (circ / (ny - 1))
    angs = (-ys / R) % (2 * math.pi)                           # the part's angle under the row y
    r = radius_map(T, xs, angs)
    rmax = float(r.max())
    if rmax <= 0:
        raise ValueError("the part crosses no ray from its axis - is it modelled along X?")
    if rmax > R + 0.005:
        raise ValueError(f"the part reaches radius {rmax:.3f} - bigger than the {dia:g} blank (radius {R:g})")
    inside = r > 0
    Z = np.where(inside, np.minimum(r - R, 0.0), 0.0)
    deepest = float(-Z.min())
    core = CORE_R
    if R - deepest < CORE_R - 1e-6:
        # a part that surrounds the axis on every ray along its length IS the core (10-22 L13b: a cabriole's axis passes 0.2 from
        # the ankle's face while the ankle is 1-3/4 thick) - the cuts may come to 90 % of its closest approach, never under 1/8
        cols = inside.any(axis=0)
        surrounds = bool(inside[:, cols].all())
        if not surrounds or (R - deepest) * 0.9 < CORE_MIN - 1e-6:
            raise ValueError(f"the part goes down to radius {R - deepest:.3f} - closer to the axis than the {CORE_R} core the rotary keeps"
                             + ("" if surrounds else " (and the axis leaves the part somewhere along it: move the axis inside it)"))
        core = round((R - deepest) * 0.9, 4)
    return Z, dict(axis=axis, res=res, x_at=round(x_at, 4), part_length=round(plen, 4), deepest=round(deepest, 4), dia=dia,
                   y_step=round(circ / (ny - 1), 5), covered_pct=round(float(inside.mean() * 100), 1), core_r=core)


# ------------------------------------------------------------------------------------------------ indexed holes / slots
def parse_rows(text, n, what):
    """'a, b, c; d, e, f' -> [[a, b, c], ...] (each row n numbers; fractions welcome)"""
    from ..units import parse
    if not text:
        return []
    if isinstance(text, (list, tuple)):
        rows = [[float(parse(v)) for v in r] for r in text]
    else:
        rows = []
        for part in str(text).replace("\n", ";").split(";"):
            if part.strip():
                rows.append([float(parse(v.strip())) for v in part.split(",")])
    for r in rows:
        if len(r) != n:
            raise ValueError(f"{what}: each row is {n} numbers ({r})")
    return rows


def _wrap(dy, circ):
    return (dy + circ / 2.0) % circ - circ / 2.0


def _carve(Z, dx, dy, R, dep, half):
    """what a flat bit plunged straight down (radially, at its A) to depth dep leaves, in the development: its walls are PARALLEL (a
    lateral offset u = rp tan(angle) on the floor plane), its floor a plane at rp = R - dep - so off the bit's axis the floor lies at
    rp / cos(angle) (higher) and the hole spans a wider angle deep down than at the surface"""
    rp = R - dep
    ang = dy / R
    half = half + 0.03                                         # (1-1/2 grid cells: the design is read between its nodes - its edge never a gouge)
    ok = (np.abs(ang) < math.pi / 2) & (dx ** 2 + (rp * np.tan(np.clip(ang, -1.5, 1.5))) ** 2 <= half ** 2)
    Z[ok] = np.minimum(Z[ok], rp / np.cos(ang[ok]) - R)


INDEXED_SHAPES = ("flat", "ball", "tapered_ball")          # TASK_010: the indexed op's bits - a flat end mill, or a ball nose for round flutes
_EDGE = 0.03                                                # the design's edge margin (_carve's 1-1/2 grid cells)


def _carve_bit(Z, dx, dy, R, dep, tool, shifts=(0.0,)):
    """what a ROUND-BOTTOM bit (ball / tapered ball: B.profile_fn) plunged radially at its A to tip depth dep leaves, in the development
    (TASK_010). On the cylinder, a point at radius rho and angle ang off the bit's axis sits rho cos(ang) - rp above the tip plane and
    q = hypot(dx, rho sin(ang)) off the axis (dx: past the pass's end along X); the bit has cut it where that height reaches the bit's own
    surface f(q). The floor is the lowest such rho along each ray. `shifts`: the pass's lateral offsets (a slot wider than the bit) in
    inches along the development - each its own radial plunge at A + shift / R. Like _carve, the edge is read _EDGE wide (between nodes)."""
    f, rmax = B.profile_fn(tool)
    rp = R - dep
    rho = np.arange(rp, R + 1e-9, 0.001)
    dxe = np.maximum(dx - _EDGE, 0.0)
    for s in shifts:
        for e in (-_EDGE, 0.0, _EDGE):
            ang = (dy - s - e) / R
            cand = (np.abs(ang) < math.pi / 2) & (dxe <= rmax) & (np.abs(np.sin(ang)) * rp <= rmax)
            if not cand.any():
                continue
            a_, x_ = ang[cand][:, None], dxe[cand][:, None]
            h = rho[None, :] * np.cos(a_) - rp
            q = np.hypot(x_, rho[None, :] * np.sin(a_))
            cut = h >= f(q) - 1e-9
            hit = cut.any(axis=1)
            if not hit.any():
                continue
            fl = rho[np.argmax(cut, axis=1)] - R
            idx = np.flatnonzero(cand)[hit]
            Z.flat[idx] = np.minimum(Z.flat[idx], fl[hit])


def _slot_offsets(width, d):
    """C2.slot's side passes for a slot wider than the bit (0.8 of the bit apart, out from the centre) - the lateral shifts _carve_bit
    takes so the design is what those passes really cut (a ball's ridges between them included)"""
    extra = max(0.0, width - d)
    n = int(math.ceil(extra / (0.8 * d) - 1e-9)) if extra > 0.002 else 0
    return [0.0] + (np.linspace(-extra / 2.0, extra / 2.0, n + 1).tolist() if n else [])


def indexed(holes, slots, tool, R, length, peck, feed, plunge, width=None):
    """holes [[x, a, depth]] and slots [[x0, x1, a, depth]] (A in degrees) on the development: a hole is a peck drill at y = A x R, a slot a
    ramped pass along X at its A (C2.slot - both directions); returns (segs, target Z grid + frame for the audit)"""
    from . import cam2d_more as C2
    b = B.bit(tool)
    d = b["dia"]
    if b["shape"] not in INDEXED_SHAPES:
        raise ValueError(f"T{tool}: indexed holes and slots need a flat end mill or a ball nose (a {b['shape']} bit is not one)")
    flat = b["shape"] == "flat"                                 # a flat end mill: the design exactly as before TASK_010
    segs = []
    circ = 2 * math.pi * R
    res = 0.02
    nx, ny = int(round(length / res)) + 1, int(round(circ / res)) + 1
    Z = np.zeros((ny, nx))
    X, Y = np.meshgrid(np.arange(nx) * res, np.arange(ny) * res)
    for x, a, dep in holes:
        y = math.radians(a % 360.0) * R
        segs += C2.drill([(x, y)], dep, peck, plunge, "peck")
        if flat:
            _carve(Z, X - x, _wrap(Y - y, circ), R, dep, d / 2.0)       # (round the seam: A 0 = A 360)
        else:
            _carve_bit(Z, np.abs(X - x), _wrap(Y - y, circ), R, dep, tool)
    for x0, x1, a, dep in slots:
        y = math.radians(a % 360.0) * R
        s, _ = C2.slot([np.array([[min(x0, x1), y], [max(x0, x1), y]])], width or d, tool, dep, peck, feed, plunge)
        segs += s
        w = (width or d) / 2.0
        xa, xb = min(x0, x1), max(x0, x1)
        past = np.maximum(np.maximum(xa - X, X - xb), 0.0)
        if flat:
            _carve(Z, past, _wrap(Y - y, circ), R, dep, w)
        else:
            _carve_bit(Z, past, _wrap(Y - y, circ), R, dep, tool, shifts=_slot_offsets(width or d, d))
    return segs, (Z, 0.0, 0.0, res)
