"""TURNED PROFILE on the rotary, our own code (plan "Cozy CAD Gadgets + Add-ins Plan 10-19-2026"; modelled on what the VCarve Turned
Profile gadget DOES - a cross-section profile spun round the axis, cut by wrapping, rough + finish; and on our own ccam_turn cylinder /
flutes and the T1B leg rotary CAM. No gadget code taken.)

The profile is the finished part's RADIUS along the axis: [[x, r], ...] (X0 = the blank end at the chuck, x along the axis). Outside
the profile's x range the blank stays round (the chuck end and the tailstock end are not cut). A leg, a spindle, a finial, a bun foot.

Shop rule (T1B legs, 10-17): every cutting pass runs ALONG X at a fixed A; A turns only between passes, in G93 (then G94) - so the
programs have no mixed X+A feed moves and CozyCheck M4's rotary simulation sees exactly what the Masso does.

  rough    z-levels: radius steps of `step` (1/8 by Joe's rule) from the blank down; at each level, passes along X all round
           (A steps so the bit overlaps itself by 40 %), only where there is wood above the level, never closer to the profile than
           `allowance` (the bit's whole width is dropped onto the profile, so its corners never dig in); both directions
  finish   a ball along X at every A step (stepover on the largest radius), its tip dropped onto the profile (a surface of revolution
           curves AWAY from the bit round the axis, so the drop along X is exact); every straight move of the pass is proved
           to stay off the part, exactly (dip) - Sawyer's L13 #159 (10-23). Where the profile is already the blank (the uncut
           block of a square, within 1/128 of the round diameter it was given) the finish does not run: that pass is air
Segments are in the rotary writer's development coordinates: x, y = A x radius (around), z below the blank surface."""
import math

import numpy as np

from . import bits as B
from . import toolpaths as TP

CHUCK_CLEAR = 0.5       # the profile keeps this far from the chuck end and the tailstock end


def profile(points, radius, length):
    from ..units import parse as _size
    P = np.asarray([[_size(a), _size(b)] for a, b in points], float)
    if P.ndim != 2 or P.shape[1] != 2 or len(P) < 2:
        raise ValueError("profile: [[x, r], ...] - at least two points")
    P = P[np.argsort(P[:, 0], kind="stable")]
    if P[0, 0] < CHUCK_CLEAR - 1e-9 or P[-1, 0] > length - CHUCK_CLEAR + 1e-9:
        raise ValueError(f"the profile runs {P[0, 0]:g} .. {P[-1, 0]:g}: keep it {CHUCK_CLEAR} in clear of the chuck end and the tailstock "
                         f"(0 .. {length:g})")
    if P[:, 1].max() > radius + 1e-9:
        raise ValueError(f"the profile reaches radius {P[:, 1].max():g} - bigger than the blank ({radius:g})")
    if P[:, 1].min() < 0.25:
        raise ValueError(f"the profile goes down to radius {P[:, 1].min():g} - the core must stay at least 1/4 (it would break)")
    return P


def radius_at(P, xs, radius):
    """the finished radius at each x (the blank's radius outside the profile)"""
    xs = np.asarray(xs, float)
    r = np.interp(xs, P[:, 0], P[:, 1])
    return np.where((xs < P[0, 0]) | (xs > P[-1, 0]), radius, r)


FIT = 2e-4          # the finish's points ride this far off the part, and
SAG = 1e-4          # a move between them may sag this much below them: always >= 0.0001 off the part, more than the G-code's 4 decimals
                    # round (0.00005)
# a "sq" blank is posted as a round diameter rounded up to the next 1/64 (a 2-1/2 square -> 3-35/64). The square's own corner
# sits within half of that (1/128) of the round radius, so a profile there is the uncut blank: finishing it skims air over the flats
BLANK_AT = 1.0 / 128.0
_GOLD = (math.sqrt(5.0) - 1.0) / 2.0


def _shape(tool):
    f, rb = B.profile_fn(tool)
    return B.bit(tool)["shape"], f, float(rb)


def outline(P, radius):
    """the finished part's outline in (x, r) as segments [x1, r1, x2, r2] (x1 <= x2): the profile, and the blank standing outside its
    ends (the chuck end and the tailstock end are not cut); a vertical step is its top point"""
    S = [(float(P[0, 0]) - 1e3, radius, float(P[0, 0]), radius)]
    for (xa, ra), (xb, rb_) in zip(P[:-1], P[1:]):
        if xb - xa < 1e-12:
            m = max(ra, rb_)
            S.append((xa, m, xa, m))
        else:
            S.append((xa, ra, xb, rb_))
    S.append((float(P[-1, 0]), radius, float(P[-1, 0]) + 1e3, radius))
    return np.asarray(S, float)


def _ball_model(P, radius, rb):
    """vertices and the straight offsets of a ball of radius rb against the outline (the same construction as an independent floor:
    arcs round every corner, the segment offset by the ball, the blank standing outside the ends). Reused for every query of one
    profile - finish asks thousands of times."""
    # id plus a fingerprint: a later profile must not reuse a freed array's model (the drop is what keeps the bit off the wood)
    key = (id(P), float(radius), float(rb), int(P.shape[0]), float(P[0, 0]), float(P[-1, 0]),
           round(float(P[:, 0].sum()), 6), round(float(P[:, 1].sum()), 6))
    hit = _ball_model.cache
    if hit is not None and hit[0] == key:
        return hit[1]
    vx = np.concatenate(([float(P[0, 0]) - 50.0, float(P[0, 0])], P[:, 0], [float(P[-1, 0]), float(P[-1, 0]) + 50.0]))
    vr = np.concatenate(([radius, radius], P[:, 1], [radius, radius]))
    dx = np.diff(vx)
    keep = dx >= 1e-12                                    # a vertical step is its two corners; the arc round the higher one binds
    x1, r1 = vx[:-1][keep], vr[:-1][keep]
    x2, r2 = vx[1:][keep], vr[1:][keep]
    L = np.hypot(x2 - x1, r2 - r1)
    nx, nr = -(r2 - r1) / L, (x2 - x1) / L
    a = x1 + rb * nx
    model = dict(rb=float(rb), vx=vx, vr=vr, a=a, b=x2 + rb * nx, y0=r1 + rb * nr - rb, slope=(r2 - r1) / (x2 - x1))
    _ball_model.cache = (key, model)
    return model


_ball_model.cache = None


def _ball_window(model, lo, hi):
    """vertices and offset-segments whose x can reach [lo, hi] (the bit only sees within its radius; both arrays are sorted in x)"""
    rb = model["rb"]
    vx = model["vx"]
    i0 = int(np.searchsorted(vx, lo - rb, "left"))
    i1 = int(np.searchsorted(vx, hi + rb, "right"))
    a, b = model["a"], model["b"]
    sm = np.nonzero((b >= lo) & (a <= hi))[0]
    return vx[i0:i1], model["vr"][i0:i1], a[sm], b[sm], model["y0"][sm], model["slope"][sm]


def _ball_drop(P, xs, radius, rb):
    """exact lowest ball tip over the outline. xs may be any shape; only the corners and segments within one radius of each x are read"""
    flat = np.asarray(xs, float)
    rav = flat.ravel()
    res = np.full(rav.shape, -np.inf)
    if not len(rav):
        return res.reshape(flat.shape)
    model = _ball_model(P, radius, rb)
    order = np.argsort(rav, kind="stable")
    xsrt = rav[order]
    got = np.empty(len(xsrt), float)
    # one sorted sweep: a chunk shares one bisect window, so a dense profile is not checked segment by segment
    CHUNK = 2048
    for i in range(0, len(xsrt), CHUNK):
        x = xsrt[i:i + CHUNK]
        vx, vr, a, b, y0, slope = _ball_window(model, float(x[0]), float(x[-1]))
        acc = np.full(x.shape, -np.inf)
        if len(vx):
            d = x[:, None] - vx
            m = np.abs(d) <= rb
            arc = np.where(m, vr + np.sqrt(np.maximum(rb * rb - np.minimum(d * d, rb * rb), 0.0)) - rb, -np.inf)
            acc = arc.max(axis=1)
        if len(a):
            xx = x[:, None]
            m = (xx >= a) & (xx <= b)
            acc = np.maximum(acc, np.where(m, y0 + slope * (xx - a), -np.inf).max(axis=1))
        got[i:i + CHUNK] = acc
    res[order] = got
    return res.reshape(flat.shape)


def _ball_dip_chunk(model, xa, za, xb, zb):
    """how far each straight move goes below the ball's exact floor (> 0 gouges). Concave, so the max on a move is at an end of the
    overlap or at the one point where the floor's slope matches the move - no sampling"""
    lo = np.minimum(xa, xb)
    hi = np.maximum(xa, xb)
    out = np.full(xa.shape, -np.inf)
    vx, vr, a, b, y0, slope = _ball_window(model, float(lo.min()), float(hi.max()))
    dx = xb - xa
    vert = np.abs(dx) < 1e-12
    dxs = np.where(vert, 1.0, dx)
    dz = zb - za
    D = np.where(vert, 0.0, dz / dxs)
    rb = model["rb"]

    def path(x):
        lin = za[:, None] + (x - xa[:, None]) / dxs[:, None] * dz[:, None]
        return np.where(vert[:, None], np.minimum(za, zb)[:, None], lin)

    if len(vx):
        span0 = np.maximum(lo[:, None], vx - rb)
        span1 = np.minimum(hi[:, None], vx + rb)
        ok = span0 <= span1
        den = np.sqrt(1.0 + D * D)
        xc = vx[None, :] - (D * rb / den)[:, None]

        def arc(x):
            d = np.clip(x - vx, -rb, rb)
            return vr + np.sqrt(np.maximum(rb * rb - d * d, 0.0)) - rb
        gap = np.maximum(arc(span0) - path(span0), arc(span1) - path(span1))
        xin = ok & (xc >= span0) & (xc <= span1)
        if np.any(xin):
            gap = np.maximum(gap, np.where(xin, arc(xc) - path(xc), -np.inf))
        out = np.maximum(out, np.where(ok, gap, -np.inf).max(axis=1))
    if len(a):
        span0 = np.maximum(lo[:, None], a)
        span1 = np.minimum(hi[:, None], b)
        ok = span0 <= span1

        def line(x):
            return y0 + slope * (x - a)
        gap = np.maximum(line(span0) - path(span0), line(span1) - path(span1))
        out = np.maximum(out, np.where(ok, gap, -np.inf).max(axis=1))
    return out


def _ball_dip(P, radius, rb, xa, za, xb, zb):
    shape = np.shape(xa)
    xa, za, xb, zb = (np.asarray(v, float).ravel() for v in (xa, za, xb, zb))
    out = np.empty(xa.shape, float)
    if not len(xa):
        return out.reshape(shape)
    model = _ball_model(P, radius, rb)
    # short moves share a window; a gallop across the whole leg is one move and sees only the segments under that chord
    CHUNK = 256
    for i in range(0, len(xa), CHUNK):
        sl = slice(i, i + CHUNK)
        out[sl] = _ball_dip_chunk(model, xa[sl], za[sl], xb[sl], zb[sl])
    return out.reshape(shape)


def _seg_reach(seg, x, shape, f, rb):
    """the lowest tip (as a radius) at each x that clears this one segment of the outline (-inf where the bit cannot reach it).
    Exact: g(u) = r(u) - h(|x - u|) is concave in u (a linear segment less a convex bit), so its largest value over the part of the
    segment under the bit is at an end of that part or at the one point where the bit's slope matches the segment's"""
    x1, r1, x2, r2 = seg
    s = (r2 - r1) / (x2 - x1) if x2 - x1 > 1e-12 else 0.0
    lo = np.maximum(x1, x - rb)
    hi = np.minimum(x2, x + rb)
    ok = lo <= hi + 1e-15
    hi = np.maximum(hi, lo)

    def g(u):
        return r1 + s * (u - x1) - f(np.minimum(np.abs(x - u), rb))
    best = np.maximum(g(lo), g(hi))
    if shape == "ball":                                      # where the ball's slope is the segment's (|u - x| < rb always)
        best = np.maximum(best, g(np.clip(x + s * rb / math.sqrt(1.0 + s * s), lo, hi)))
    elif shape != "flat":                                    # any other convex bit (V, tapered ball): golden-section on the concave g
        best = np.maximum(best, _peak(g, lo, hi))
    return np.where(ok, best, -np.inf)


def _peak(fn, a, b, steps=64):
    """the largest value of fn (concave, vectorized) on [a, b] - golden section, one new value per step (0.618^64 x the width)"""
    a, b = np.array(a, float), np.array(b, float)
    c, d = b - _GOLD * (b - a), a + _GOLD * (b - a)
    fc, fd = fn(c), fn(d)
    for _ in range(steps):
        up = fc < fd                                         # the peak is right of c
        a, b = np.where(up, c, a), np.where(up, b, d)
        n = np.where(up, a + _GOLD * (b - a), b - _GOLD * (b - a))
        fn_ = fn(n)
        c, d = np.where(up, d, n), np.where(up, n, c)
        fc, fd = np.where(up, fd, fn_), np.where(up, fn_, fc)
    return np.maximum(np.maximum(fc, fd), np.maximum(fn(a), fn(b)))


def drop(P, xs, tool, radius, du=None):
    """the lowest tip height (as a radius) along X where the bit touches no wood of the finished part - EXACT for the profile's
    straight segments and corners (Sawyer's L13 #159 (10-23): the bit was sampled every 0.005 across its width, so a corner between
    two samples was missed - up to 0.0025 low at a bead's edge, far more at a near-vertical shoulder). A ball is closed form, and
    only the outline within one radius of each x (sorted, one window per chunk)"""
    xs = np.asarray(xs, float)
    shape, f, rb = _shape(tool)
    if shape == "ball":
        return _ball_drop(P, xs, radius, rb)
    out = np.full(xs.shape, -np.inf)
    # segments are sorted by x: skip those the bit cannot reach before paying for a mask over every sample
    segs = outline(P, radius)
    if xs.size and segs.size:
        lo, hi = float(np.min(xs)), float(np.max(xs))
        segs = segs[(segs[:, 2] >= lo - rb) & (segs[:, 0] <= hi + rb)]
    for seg in segs:
        m = (xs >= seg[0] - rb) & (xs <= seg[2] + rb)
        if m.any():
            out[m] = np.maximum(out[m], _seg_reach(seg, xs[m], shape, f, rb))
    return out


def dip(P, radius, tool, xa, za, xb, zb):
    """how far each straight tip move (xa, za) -> (xb, zb) (tip heights as radii) goes below where the bit touches the finished part
    (> 0 = a gouge that deep, radially) - exact: on a surface of revolution the bit at the top touches it first in the plane through
    the axis, and there the most a segment of the outline rises into the bit, g(x), is concave along X, so (g - the move) has one
    peak, found by golden section"""
    xa, za, xb, zb = (np.atleast_1d(np.asarray(v, float)) for v in (xa, za, xb, zb))
    shape, f, rb = _shape(tool)
    if shape == "ball":
        return _ball_dip(P, radius, rb, xa, za, xb, zb)
    lo_, hi_ = np.minimum(xa, xb), np.maximum(xa, xb)
    out = np.full(xa.shape, -np.inf)
    segs = outline(P, radius)
    if xa.size and segs.size:
        segs = segs[(segs[:, 2] >= float(lo_.min()) - rb) & (segs[:, 0] <= float(hi_.max()) + rb)]
    for seg in segs:
        m = (hi_ >= seg[0] - rb) & (lo_ <= seg[2] + rb)
        if not m.any():
            continue
        XA, ZA, XB, ZB = xa[m], za[m], xb[m], zb[m]
        dx = XB - XA
        vert = np.abs(dx) < 1e-12
        dxs = np.where(vert, 1.0, dx)

        def gap(x):
            path = np.where(vert, np.minimum(ZA, ZB), ZA + (x - XA) / dxs * (ZB - ZA))
            return _seg_reach(seg, x, shape, f, rb) - path
        out[m] = np.maximum(out[m], _peak(gap, np.maximum(lo_[m], seg[0] - rb), np.minimum(hi_[m], seg[2] + rb)))
    return out


def pass_dip(P, radius, tool, pts):
    """the deepest a pass (pts: x, y, z below the blank surface, in order) goes into the finished part (<= 0: it never touches it)"""
    p = np.asarray(pts, float)
    if len(p) < 2:
        return float("-inf")
    return float(dip(P, radius, tool, p[:-1, 0], p[:-1, 2] + radius, p[1:, 0], p[1:, 2] + radius).max())


def left_by(P, radius, length, tool, allowance, dx=0.02):
    """the radius a flat rough leaves along X (its whole width dropped onto the profile, plus the allowance)"""
    xs = np.arange(0.0, length + dx / 2, dx)
    return np.minimum(drop(P, xs, tool, radius) + allowance, radius)


def rest_floor(P, radius, length, tool, finish_tool, allowance, dx=0.02):
    """where a rest rough stops: its own reach onto the profile, but never below what the finish ball will leave (+ the allowance) -
    a 1/4 end mill gets closer to a shoulder than a 1/2 ball, and the ball could not clean its steps up"""
    xs = np.arange(0.0, length + dx / 2, dx)
    own = drop(P, xs, tool, radius) + allowance
    if finish_tool:
        own = np.maximum(own, drop(P, xs, finish_tool, radius) + allowance)
    own = np.maximum(own, radius - B.reach(tool))               # never past its reach below the blank (the collet nut and the corners)
    return np.minimum(own, radius)


def rest_left(P, radius, length, tool, prev_tool, allowance, finish_tool=None, dx=0.02):
    """how much more a smaller flat takes than prev_tool left (0 = nothing for a rest rough to do), and the deepest it goes"""
    a = left_by(P, radius, length, prev_tool, allowance, dx)
    b = rest_floor(P, radius, length, tool, finish_tool, allowance, dx)
    more = a - b
    return float(more.max()), float(radius - b[more > 1e-3].min()) if (more > 1e-3).any() else 0.0


def rough(P, radius, length, tool, step, allowance, feed, plunge, overlap=0.4, dx=0.02, after=None, finish_tool=None):
    """z-level rough; after = the tool that roughed before this one (a REST rough: it cuts only the wood that tool left, down to
    what the finish ball will leave - Joe 10-22: 1/2 end mill for the bulk, 1/4 end mill for the rest, then the ball)"""
    b = B.bit(tool)
    if b["shape"] != "flat":
        raise ValueError(f"T{tool}: the rough needs a flat end mill")
    d = b["dia"]
    xs = np.arange(0.0, length + dx / 2, dx)
    tip = rest_floor(P, radius, length, tool, finish_tool, allowance, dx) if after else drop(P, xs, tool, radius) + allowance
    left = left_by(P, radius, length, after, allowance, dx) if after else np.full(len(xs), radius)
    # the uncut square (profile at the blank's own corner): nothing to rough. Samples outside the profile read as the blank too
    wood = radius_at(P, xs, radius) < radius - BLANK_AT
    rmin = float(tip[wood].min()) if wood.any() else radius
    if radius - rmin <= 1e-9:                                # already at size (or inside the allowance): nothing to cut
        return []
    segs = []
    prev = radius
    k = 0
    for lv in TP.levels(radius - rmin, step):
        rk = radius + lv                                        # (levels are NEGATIVE z below the blank surface - 10-22 L13: "radius - lv"
                                                                #  put every level above the blank, so the rough cut only air)
        need = (tip < prev - 1e-4) & (left > rk + 1e-4) & wood   # wood above this level to take (that the last bit left)
        z = np.maximum(rk, tip)
        n = max(8, int(math.ceil(2 * math.pi * rk / ((1 - overlap) * d))))
        for i in range(n):
            y = 2 * math.pi * radius * i / n                    # development coordinate of A = 360 i / n
            for a, c in _runs(need):
                X_ = xs[a:c]
                Z_ = z[a:c] - radius
                pts = np.c_[X_, np.full(len(X_), y), Z_]
                pts = _simplify(pts)
                if k % 2:
                    pts = pts[::-1]
                segs.append(dict(pts=pts, feed=feed, plunge=plunge))
                k += 1
        prev = rk
    return segs


def finish(P, radius, length, tool, stepover, feed, plunge, dx=0.01):
    b = B.bit(tool)
    if b["shape"] not in ("ball", "tapered_ball"):
        raise ValueError(f"T{tool}: the finish needs a ball nose")
    lo, hi = P[0, 0] - b["dia"], P[-1, 0] + b["dia"]
    xs = np.arange(max(0.0, lo), min(length, hi) + dx / 2, dx)
    tip = drop(P, xs, tool, radius) + FIT
    z = np.minimum(tip, radius) - radius
    rmax = float(P[:, 1].max())
    n = max(12, int(math.ceil(2 * math.pi * rmax / float(stepover))))
    # Sawyer's L13 #159 (10-23): the pass is the same at every A (a surface of revolution), so it is made once and PROVED once: every
    # straight move between its points stays FIT - SAG off the part (exact - see dip()); the finish failed its own audit "GOUGE 0.0063"
    # because the old point-dropping let the moves sag 0.0063 into the leg's long taper.
    # Skip x where the profile is already the blank (the square block at its own corner radius): a pass there only skims air
    cut = (z < -1e-4) & (radius_at(P, xs, radius) < radius - BLANK_AT)
    runs = [_safe_pass(P, radius, tool, xs[a:c], tip[a:c]) for a, c in _runs(cut)]
    for pts in runs:
        d = float(dip(P, radius, tool, pts[:-1, 0], pts[:-1, 1], pts[1:, 0], pts[1:, 1]).max()) if len(pts) > 1 else -FIT
        if d > SAG - FIT + 1e-9:
            raise RuntimeError(f"T{tool} finish: a pass comes {d:+.4f} from the part's surface (+ = into it) - refused")
    segs = []
    for i in range(n):
        y = 2 * math.pi * radius * i / n
        for pts in runs:
            pts = np.c_[pts[:, 0], np.full(len(pts), y), pts[:, 1] - radius]
            if i % 2:
                pts = pts[::-1]
            segs.append(dict(pts=pts, feed=feed, plunge=plunge))
    return segs, n


def _safe_pass(P, radius, tool, X, T, tol=1e-4):
    """one finish pass along X: (x, tip radius) points, every straight move between them at least FIT - SAG off the part (exact) and
    never more than tol above the tip heights it replaces. X, T: the tip floor (drop + FIT) sampled densely along X."""
    X, T = np.asarray(X, float), np.asarray(T, float)

    def floor_at(x):
        return drop(P, x, tool, radius) + FIT

    def dips(xa, za, xb, zb):
        return dip(P, radius, tool, xa, za - (FIT - SAG), xb, zb - (FIT - SAG))
    # 1. between two samples the floor can bend up over a corner of the part (a bead's edge, a shoulder): split those moves
    def split(xa, ta, xb, tb):
        if dips(xa, ta, xb, tb)[0] <= 1e-9:
            return []
        if xb - xa > 1e-7:
            xm = (xa + xb) / 2.0
            tm = float(floor_at(np.array([xm]))[0])
            return split(xa, ta, xm, tm) + [(xm, tm)] + split(xm, tm, xb, tb)
        # a JUMP in the floor (the ball leaving the top of a step): across at the higher height, then straight down (or up, then across)
        q = (xb, ta) if ta >= tb else (xa, tb)
        d = max(dips(xa, ta, *q)[0], dips(*q, xb, tb)[0])
        if d > 1e-9:
            raise RuntimeError(f"T{tool} finish: no safe move found at X {xa:.4f} ({d:.4f} into the part) - refused")
        return [q]
    bad = set(np.nonzero(dips(X[:-1], T[:-1], X[1:], T[1:]) > 1e-9)[0].tolist())
    if bad:
        pts = [(X[0], T[0])]
        for k in range(len(X) - 1):
            if k in bad:
                pts += split(X[k], T[k], X[k + 1], T[k + 1])
            pts.append((X[k + 1], T[k + 1]))
        X, T = np.array([q[0] for q in pts]), np.array([q[1] for q in pts])

    # 2. as few points as keep it so: a move may replace the points between its ends when it stays within tol above them and SAG
    # below them, and (exact) never nearer the part than FIT - SAG
    def near(i, j):
        if j == i + 1:
            return True
        if X[j] - X[i] < 1e-12:
            return False
        t = (X[i + 1:j] - X[i]) / (X[j] - X[i])
        e = T[i] + t * (T[j] - T[i]) - T[i + 1:j]
        return bool(e.min() >= -SAG and e.max() <= tol)

    def ok(i, j):
        return near(i, j) and (j == i + 1 or dips(X[i], T[i], X[j], T[j])[0] <= 1e-9)
    n = len(X)
    keep, i = [0], 0
    while i < n - 1:
        j = _farthest(i, n, near)
        if not ok(i, j):
            j = next(k for k in range(j - 1, i, -1) if ok(i, k)) if j - i <= 64 else _farthest(i, j + 1, ok)
        keep.append(j)
        i = j
    return np.c_[X[keep], T[keep]]


def _farthest(i, n, ok):
    """the farthest j (i < j < n) with ok(i, j), galloping then halving (i + 1 is always ok)"""
    good, s = i + 1, 2
    bad = None
    while good < n - 1:
        j = min(n - 1, i + s)
        if ok(i, j):
            good = j
            s *= 2
        else:
            bad = j
            break
    if bad is not None:
        while bad - good > 1:
            mid = (good + bad) // 2
            if ok(i, mid):
                good = mid
            else:
                bad = mid
    return good


def target(P, radius, length, res=0.01):
    """the finished part as a flat development heightmap (z below the blank surface), for the rotary audit's wrapped design"""
    xs = np.arange(0.0, length + res / 2, res)
    z = radius_at(P, xs, radius) - radius
    ny = int(math.ceil(2 * math.pi * radius / res)) + 2           # all the way round (the same everywhere: a surface of revolution)
    Z = np.tile(z, (ny, 1))
    return Z, 0.0, 0.0, res


def _runs(mask):
    m = np.asarray(mask, bool)
    out, i, n = [], 0, len(m)
    while i < n:
        if m[i]:
            j = i
            while j < n and m[j]:
                j += 1
            if j - i >= 2:
                out.append((i, j))
            i = j
        else:
            i += 1
    return out


def _simplify(P, tol=1e-4):
    """drop the points on straight runs (the program stays the same shape): every dropped point stays within tol of the move that
    replaces it. (Sawyer's L13 #159 (10-23): each point was checked only against the line to the NEXT point, so along a long gentle
    curve the dropped points drifted - a move sagged 0.0063 below them)"""
    n = len(P)
    if n <= 2:
        return P
    x, z = P[:, 0], P[:, 2]

    def ok(i, j):
        if j == i + 1:
            return True
        if x[j] - x[i] < 1e-12:
            return False
        t = (x[i + 1:j] - x[i]) / (x[j] - x[i])
        return bool(np.abs(z[i] + t * (z[j] - z[i]) - z[i + 1:j]).max() <= tol)
    keep, i = [0], 0
    while i < n - 1:
        i = _farthest(i, n, ok)
        keep.append(i)
    return P[keep]
