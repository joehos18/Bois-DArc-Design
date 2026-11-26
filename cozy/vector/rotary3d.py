"""ROTARY 3D (true 4-axis carving round the axis) - a part far off the round (a cabriole leg, a carved finial) cut on the Revolution.
Built 10-22 for ladder L13b (the Hi3D Baroque cabriole leg). Our own code.

The part comes in as its development radius map (cam_rotary_more.development: row y = the part's radius at the stock angle under the
bit when the cutting row y is cut, X along the axis). A Relief op treats that map as a flat heightmap, which only holds near the surface:
deep in, the bit covers far more of the part's angle than the map's own spacing (a 1/4 ball 1 in from the axis spans 14 deg = 1.4 in of
development). Here the bit is lowered RADIALLY at each A onto the part's real surface round it - the drop of turned.py for any shape:

  at the cutting row i, a neighbour row i + k lies phi = k dy / R round the axis; its surface point at radius r sits r sin(phi) to the
  side of the bit's axis and r cos(phi) up it. The tip may come down until the bit's own shape touches the highest such point.

Shop rules: every pass runs ALONG X at a fixed A, A turns between passes (T1B legs 10-17); 1/2 end mill bulk -> 1/4 end mill rest ->
ball finish (Joe 10-22). Checked by CozyCheck M4's rotary simulation against the development."""
import math

import numpy as np

from ..units import parse as _size
from . import bits as B
from . import holder_profile as HP


def ring(Z, R):
    """the development (rows y, cols x; Z <= 0 below the blank) -> the part's radius per (row, x) round the full turn (the last row
    of the development repeats the first)"""
    r = R + np.asarray(Z, float)
    return r[:-1] if len(r) > 1 and np.allclose(r[0], r[-1]) else r


HOLDER_R = HP.STANDIN_NUT_R   # the collet nut's radius: the STAND-IN default until apply_machine_holder(mach) sets the measured one
# what holds the bit: its radius over the wood, and how much clearance it adds above the flute (Joe 10-22: "I have the Amana bit extender
# that gives us an extra 1.25 in"; specs from amanatool.com in our notes: 1 in body, 1/2 in bore, ~1-3/8 more nut-to-cutter clearance)
HOLDERS = {
    "nut": dict(r=HOLDER_R, extra=0.0, bore=None, label="the ER20 collet nut",
                standin="the ER20 collet nut radius (0.69 in) - assumed: measure"),
    "extender": dict(r=0.5, extra=1.375, bore=0.5, label="the Amana 47641 extension (1 in body, +1-3/8 above the nut)"),
}


def holder_standins(holder="nut"):
    """T26: the named stand-in warnings for a holder whose radius/clearance is not measured."""
    from . import standins as _SI
    return _SI.note("rotary_collet_nut") if holder == "nut" else []


def apply_machine_holder(mach):
    """Point the nut holder at a machine's own collet-nut radius (cozy/vector/holder_profile): the measured
    value for a machine that records one (Cash, 0.668 in), else the flagged 0.69 in stand-in. Returns the
    profile dict. The rotary op calls this once it knows the machine, before pick_holder / holder_shadow /
    part_above; nothing here changes how a part is cut."""
    p = HP.machine_holder(mach)
    HOLDERS["nut"]["r"] = p["nut_r"]
    HOLDERS["nut"]["standin"] = p["standin"]
    HOLDERS["nut"]["source"] = p["source"]
    return p


SHANK = {1: 0.5, 29: 0.5, 2: 0.25, 5: 0.25, 7: 0.25, 4: 0.125, 6: 0.125, 8: 0.25, 9: 0.25}      # shank dia (in) of the proven bits


GRIP = 0.75         # the least of a shank the collet must hold (in)
SHANK[47] = 0.5


def fits(tool, holder):
    h = HOLDERS[holder]
    return h["bore"] is None or SHANK.get(int(tool)) == h["bore"]


def reach(tool, holder="nut"):
    """how far below the highest wood under the holder this bit may cut. A long bit (its overall length known: the Amana 46493 / 46596)
    reaches its STICK-OUT - its shank no wider than its cutter, it only ever travels in the channel it cut itself - so overall length
    less the collet's grip; any other bit its flute (or known reach). Plus what the holder adds (Joe 10-22: the 7 in + 6 in Amanas and
    the extender, ~14 in with the bed and Z - the machine never limits; the bit's stick-out does)."""
    h = HOLDERS[holder]
    if not fits(tool, holder):
        raise ValueError(f"T{tool} has a {SHANK.get(int(tool), '?')} in shank - {h['label']} takes {h['bore']} in shanks only")
    b = B.bit(tool)
    return (b.get("stickout") or b["oal"] - GRIP if b.get("oal") else B.reach(tool)) + h["extra"]   # stickout: measured as Joe chucks it


def pick_holder(rg, rows, dy, R, res, tool, tip):
    """the collet nut if the bit reaches everywhere from it, else the extender when the bit fits it and reaches further"""
    sh = holder_shadow(rg, rows, dy, R, res, holder="nut")
    margin = 0.25 if B.bit(tool).get("oal") else 0.0          # a long bit straight in the collet only with 1/4 to spare (10-22: 6.25 of 6.25)
    if not (tip < sh - reach(tool, "nut") + margin - 1e-6).any() or not fits(tool, "extender"):
        return "nut", sh
    return "extender", holder_shadow(rg, rows, dy, R, res, holder="extender")


def stickout_note(tool, holder, need):
    b = B.bit(tool)
    if not b.get("oal"):
        return None
    where = "in the Amana extender" if holder == "extender" else "straight in the collet"
    return f"T{tool} {where}: set it to stick out at least {math.ceil(need * 8) / 8:g} in (it can give {reach(tool, holder):g})"


def drop(rg, rows, dy, R, res, tool, chunk=128, shape=None):
    """the lowest tip RADIUS at each (row, x) where the bit, its axis radial at that row's angle, touches no part surface
    (shape = (f, rb) instead of a catalog bit: a flat disc of the holder's radius gives the highest wood under the holder)"""
    f, rb = shape or B.profile_fn(tool)
    n, nx = rg.shape
    rmin = max(float(rg.min()), 1e-3)
    K = int(math.ceil(math.asin(min(1.0, rb / rmin)) * R / dy)) + 1
    m = int(math.floor(rb / res + 1e-9))
    rows = np.asarray(rows, int)
    out = np.full((len(rows), nx), -np.inf)
    for c0 in range(0, len(rows), chunk):
        rw = rows[c0:c0 + chunk]
        acc = np.full((len(rw), nx), -np.inf)
        for k in range(-K, K + 1):
            phi = k * dy / R
            c, s = math.cos(phi), abs(math.sin(phi))
            if c <= 1e-6:
                continue
            rr = rg[(rw + k) % n]
            lat = rr * s
            if float(lat.min()) > rb:
                continue
            h = rr * c
            lat_eff = np.maximum(0.0, lat - 0.5 * dy)
            for o in range(-m - 1, m + 2):
                ox = max(0.0, abs(o) * res - 0.5 * res)
                rho = np.sqrt(ox * ox + lat_eff * lat_eff)
                cand = h - np.where(rho <= rb, f(np.minimum(rho, rb)), np.inf)
                # the wood at x + o limits the tip at x
                if o > 0:
                    acc[:, :-o] = np.maximum(acc[:, :-o], cand[:, o:])
                elif o < 0:
                    acc[:, -o:] = np.maximum(acc[:, -o:], cand[:, :o])
                else:
                    acc = np.maximum(acc, cand)
        out[c0:c0 + chunk] = acc
    return out


def holder_shadow(rg, rows, dy, R, res, chunk=128, holder="nut"):
    """the highest part wood within the holder's footprint over each (row, x): the bit reaches a tip radius t only if this stays
    below t + its reach (the z-level levels clear everything else above it all round first)"""
    hr = HOLDERS[holder]["r"]
    flat = (lambda rho, hr=hr: np.where(rho <= hr, 0.0, np.inf)), hr
    return drop(rg, rows, dy, R, res, None, chunk, shape=flat)


def part_above(rg, res):
    """the highest part wood within the holder's reach of each X, any angle: after a rough (or what a bit could not reach - that stays
    under the wood round it) no wood stands higher, so a bit may turn and move along X just above it (+ the allowance)"""
    from scipy.ndimage import maximum_filter1d
    w = int(math.ceil(HOLDERS["nut"]["r"] / res))
    return maximum_filter1d(rg.max(axis=0), 2 * w + 1, mode="nearest")


def blank_radius(n, R, section=None):
    """the blank's radius at each development row's stock angle (n rows round the turn): the round blank R, or a block
    {"rect": [w, h], "axis": [au, av], "up_deg": 45 unless given} (u = -Y, v = Z of the part frame, as CozyCheck M4 reads it)"""
    if not section:
        return np.full(n, R)
    s = (-np.arange(n) * (2 * math.pi / n)) % (2 * math.pi)        # row y's stock angle (-y / R)
    sw, sh = (_size(section["square"]),) * 2 if "square" in section else (_size(v) for v in section["rect"])
    au, av = (_size(v) for v in section["axis"])
    up = float(section.get("up_deg", 45.0))                     # TASK_007: CozyCheck M4 RotaryWood's own default (was 90: a
                                                                # section typed without up_deg had its corners 45 deg off the check's)
    th = np.radians(up) + s
    du, dv = np.cos(th), np.sin(th)
    with np.errstate(divide="ignore", invalid="ignore"):
        tu = np.where(du > 1e-12, (sw - au) / du, np.where(du < -1e-12, -au / du, np.inf))
        tv = np.where(dv > 1e-12, (sh - av) / dv, np.where(dv < -1e-12, -av / dv, np.inf))
    return np.minimum(tu, tv)


def _rows(n, k):
    return np.unique(np.round(np.linspace(0, n, k, endpoint=False)).astype(int) % n)


def _runs(mask, gap=0):
    """(start, end) of each run of True; runs `gap` cells apart or less are joined (the bit stays down across: every point along a
    pass is a dropped position, so crossing a gap never digs in - one move instead of a retract, a turn and an approach)"""
    m = np.asarray(mask, bool)
    if not m.any():
        return []
    d = np.diff(np.r_[0, m.astype(int), 0])
    rr = [[a, b] for a, b in zip(np.nonzero(d == 1)[0], np.nonzero(d == -1)[0])]
    out = [rr[0]]
    for a, b in rr[1:]:
        if a - out[-1][1] <= gap:
            out[-1][1] = b
        else:
            out.append([a, b])
    return [(a, b) for a, b in out if b - a >= 2]


def _simplify(P, tol=1e-4):
    if len(P) <= 2:
        return P
    keep = [0]
    for i in range(1, len(P) - 1):
        a, b, c = P[keep[-1]], P[i], P[i + 1]
        t = (b[0] - a[0]) / max(c[0] - a[0], 1e-12)
        if abs(a[2] + t * (c[2] - a[2]) - b[2]) > tol:
            keep.append(i)
    keep.append(len(P) - 1)
    return P[keep]


REST_MIN = 0.06     # a rest rough cuts only where the bit before left more than this over its floor (a ball takes the rest)

# TASK_016 (11-23, the 4-Sided Turn 3 x 3 x 10 leg: 19 rough + 53 finish plunge warnings at the end blocks' shoulders)
RAMP_DEG = 20.0     # a rough pass comes into the wood down a ramp this steep along its own line, never straight down (CozyCheck M4
                    # reads a feed move steeper than its PLUNGE_STEEP_DEG, 60, as a plunge)
RAMP_MAX_DEG = 45.0 # ... steeper only when the pass is too short for the ramp; past this it plunges as before (and is reported)
RAMP_MIN = 0.03     # less wood than this over the pass's start: no ramp (the plunge is through air)
WALL_DEG = 45.0     # a finish step that drops steeper than this ...
WALL_MIN = 0.05     # ... and more than this (in) is a WALL (a shoulder): the ball only ever climbs one, never dives down it


def _ramp_in(P, ztop, deg=RAMP_DEG, maxdeg=RAMP_MAX_DEG, res=0.02):
    """TASK_016: a pass (points in cutting order, z relative) that comes into the wood down a ramp along its own line instead of a straight
    plunge: from `ztop` (just over the wood standing at its start) at the far end of the ramp, back down to the pass's first point, then
    the pass. The ramp never goes below the pass itself (it only takes wood the pass takes next). Returned unchanged when there is no
    depth to ramp, or the pass is too short for a ramp at maxdeg."""
    P = np.asarray(P, float)
    depth = float(ztop) - float(P[0, 2])
    if depth <= RAMP_MIN or len(P) < 2:
        return P
    span = abs(float(P[-1, 0] - P[0, 0]))
    sgn = 1.0 if P[-1, 0] >= P[0, 0] else -1.0
    L = depth / math.tan(math.radians(deg))
    if L > span:
        if span < 1e-6 or depth / span > math.tan(math.radians(maxdeg)):
            return P
        L = span
    n = max(2, int(math.ceil(L / res)) + 1)
    t = np.linspace(1.0, 0.0, n)                                # the far end of the ramp first, its foot (the pass's start) last
    xr = float(P[0, 0]) + sgn * L * t
    o = np.argsort(P[:, 0], kind="stable")
    zp = np.interp(xr, P[o, 0], P[o, 2])                        # the pass's own floor under the ramp
    zr = np.maximum(float(P[0, 2]) + depth * t, zp)
    ramp = _simplify(np.c_[xr, np.full(n, P[0, 1]), zr])
    return np.vstack([ramp[:-1], P])


def _wall_pieces(P, rev):
    """TASK_016: a finish pass (points along +X, z relative) as pieces, each cut in the direction that only CLIMBS its walls (a step
    steeper than WALL_DEG that drops more than WALL_MIN): a ball that dives down a shoulder (an end block's face) goes straight down
    beside it - a plunge (10-22 leg, 11-23 4-Sided Turn: 53 of them). A pass with no wall keeps the alternating direction (`rev`); a
    pass with walls of one hand is cut so it climbs them; one with both (a valley between two shoulders) is split in the valley,
    between the walls, and each piece is cut from there outward. Returns [pts in cutting order]."""
    P = np.asarray(P, float)
    if len(P) < 2:
        return [P]
    dx, dz = np.diff(P[:, 0]), np.diff(P[:, 2])
    steep = (np.abs(dz) > WALL_MIN) & (np.abs(dz) > math.tan(math.radians(WALL_DEG)) * np.abs(dx))
    if not steep.any():
        return [P[::-1] if rev else P]
    walls = [(i, "D" if dz[i] < 0 else "U") for i in np.nonzero(steep)[0]]   # D: drops going +X (cut it going -X); U: rises going +X
    groups = [[walls[0]]]
    for w in walls[1:]:
        (groups[-1].append(w) if w[1] == groups[-1][-1][1] else groups.append([w]))
    cuts = []                                                    # split points: in the valley between two groups of walls
    for g0, g1 in zip(groups, groups[1:]):
        a, b = g0[-1][0] + 1, g1[0][0]                           # the points between the last wall of one and the first of the next
        xm = 0.5 * (P[a, 0] + P[b, 0])
        cuts.append(a + int(np.argmin(np.abs(P[a:b + 1, 0] - xm))))
    bounds = [0] + cuts + [len(P) - 1]
    out = []
    for (i0, i1), g in zip(zip(bounds, bounds[1:]), groups):
        pc = P[i0:i1 + 1]
        if len(pc) >= 2:
            out.append(pc[::-1] if g[0][1] == "D" else pc)
    return out


def rough(rg, dy, R, res, tool, step, allowance, feed, plunge, section=None, overlap=0.55, after=None, finish_tool=None, holder="nut"):
    """z-level rough round the axis: radius levels `step` apart from the blank's outside down; at each level, passes along X at A steps
    (the bit overlapping itself by `overlap` at that radius), only where wood stands above the level. after = the flat that roughed
    before (a REST rough: only the wood it left, never below what the finish ball will leave, never past this bit's reach)."""
    b = B.bit(tool)
    if b["shape"] != "flat":
        raise ValueError(f"T{tool}: the rough needs a flat end mill")
    n, nx = rg.shape
    blank = blank_radius(n, R, section)
    rmax = float(blank.max())
    # one A spacing for every level: the finest the outermost level needs (inner levels take every k-th)
    k_out = max(8, int(math.ceil(2 * math.pi * rmax / ((1 - overlap) * b["dia"]))))
    rows = _rows(n, k_out)
    tip = drop(rg, rows, dy, R, res, tool) + allowance
    if after:
        left = drop(rg, rows, dy, R, res, after) + allowance
        if finish_tool:
            tip = np.maximum(tip, drop(rg, rows, dy, R, res, finish_tool) + allowance)
    else:
        left = np.broadcast_to(blank[rows, None], tip.shape)
    left = np.minimum(left, blank[rows, None])
    tip = np.minimum(tip, blank[rows, None])
    # local reach: never deeper than the flute below the highest part wood under the collet nut (10-22 L13b)
    if holder == "auto":
        holder, shadow = pick_holder(rg, rows, dy, R, res, tool, tip)
    else:
        shadow = holder_shadow(rg, rows, dy, R, res, holder=holder)
    reach_floor = shadow - reach(tool, holder)
    short = tip < reach_floor - 1e-6
    short_in = float(np.where(short, reach_floor - tip, 0).max())
    tip = np.maximum(tip, reach_floor)
    if after:                                                   # what the bit before could not reach is still there too
        left = np.minimum(np.maximum(left, shadow - reach(after, holder)), blank[rows, None])
    above = part_above(rg, res) + allowance
    bmax = float(blank.max())
    segs, k = [], 0
    top = float(left.max())
    lv = top - step
    prev = top
    sc = 0.0                                                    # how far the level above's wood can stand over it between its passes
    lo = float(tip.min())
    while prev > lo + 1e-6:
        rk = max(lv, lo)
        need_k = max(8, int(math.ceil(2 * math.pi * max(rk, 0.05) / ((1 - overlap) * b["dia"]))))
        pick = np.unique(np.round(np.linspace(0, len(rows), need_k, endpoint=False)).astype(int) % len(rows))
        # Always retract safely above the blank's outer corner radius (bmax) before rapid A-axis turns
        # so square-stock corners and uncut blank ends are never hit during table rotation.
        clear = (np.full(nx, bmax + 0.15), res)
        # the wood standing now: what the earlier levels took down (to the level above + its scallop, or where the part stopped
        # them), never more than was there - where nothing was ever cut (past the part's ends) the blank itself
        est = np.minimum(left, np.maximum(prev + sc, tip))
        m = int(math.ceil(b["dia"] / 2.0 / res))
        for i in pick:
            z = np.maximum(rk, tip[i])
            need = (tip[i] < prev - 1e-4) & (left[i] > rk + 1e-4) & (z < left[i] - 1e-3)     # only where the pass takes wood
            if after:                                           # a rest: not the slivers the ball takes anyway (10-22: 4,442 passes)
                need &= left[i] - tip[i] > REST_MIN
            y = rows[i] * dy
            for a, c in _runs(need, gap=int(round(0.5 / res))):
                pts = _simplify(np.c_[np.arange(a, c) * res, np.full(c - a, y), z[a:c] - R])
                if k % 2:
                    pts = pts[::-1]
                # come down just above the wood under the bit's footprint at its first point (its row and the rows beside it)
                s0 = int(round(pts[0, 0] / res))
                # every row the bit's footprint spans round the axis at this height (10-22: only the rows beside it missed the wood a
                # neighbouring pass left standing - a flat stops at the part's highest point in ITS footprint, and leaves wood that high)
                wr = int(math.ceil(math.asin(min(1.0, b["dia"] / 2.0 / max(prev, 0.3))) / (2 * math.pi / len(rows)))) + 1
                ap = float(est[(i + np.arange(-wr, wr + 1)) % len(rows), max(0, s0 - m):s0 + m + 1].max())
                # ... and the blank itself anywhere under the footprint round the axis (a block's corner turns fast)
                w = int(math.ceil(math.asin(min(1.0, b["dia"] / 2.0 / max(prev, 0.3))) * n / (2 * math.pi))) + 1
                blk = float(blank[(rows[i] + np.arange(-w, w + 1)) % n].max())
                rws = (i + np.arange(-wr, wr + 1)) % len(rows)
                wood = lambda c0, c1: max(float(est[rws, max(0, c0):c1].max()),
                                          min(blk, max(prev + sc, float(tip[i, max(0, c0):c1].max()))))
                ap = max(ap, wood(s0 - m, s0 + m + 1))
                # TASK_016: come into the wood down a ramp along the pass, never straight down (the shoulder plunges): its top just over
                # the wood standing under the bit's footprint all along the ramp (widened until the ramp it gives lies inside it)
                pr = pts
                for _ in range(4):
                    pr = _ramp_in(pts, ap + 0.02 - R)
                    s1 = int(round(pr[0, 0] / res))
                    a2 = max(ap, wood(min(s0, s1) - m, max(s0, s1) + m + 1))
                    if a2 <= ap + 1e-6:
                        break
                    ap = a2
                pts = pr
                segs.append(dict(pts=pts, feed=feed, plunge=plunge, clear=clear, approach=max(ap, bmax, float(pts[0, 2]) + R) + 0.10 - R))
                k += 1
        half = min(1.2, 1.5 * math.pi / need_k)                 # half the angle between this level's passes, with a margin
        sc = rk * (1.0 / math.cos(half) - 1.0)
        prev = rk
        lv = rk - step
    cut = tip < left - 1e-4
    need = float((shadow - tip)[cut].max()) + 0.1 if cut.any() else 0.0
    return segs, dict(short_pct=round(float(short.mean() * 100), 2), short_in=round(short_in, 3), holder=holder,
                      stickout_in=round(need, 3), note=stickout_note(tool, holder, need),
                      standins=holder_standins(holder))


def finish(rg, dy, R, res, tool, stepover, feed, plunge, holder="nut", after=None, min_left=0.015, band=2.0, gap=0.5, before=None,
           allowance=0.02):
    """a ball along X at every A step, its tip dropped radially onto the part. The leg is taken in X bands `band` long, each with as
    many A steps as its own biggest radius needs (stepover measured there) - 10-22: one spacing for the knee everywhere put the ankle's
    passes 5x closer than needed. The counts go up in powers of two, so a coarser band's A steps are among a finer one's and one pass
    at an A runs through every band that has it. after = the ball that finished before (a REST finish: only where its surface stands
    more than min_left off this ball's - the detail, the curls, the coves it was too big for)."""
    from scipy.ndimage import binary_dilation
    b = B.bit(tool)
    if b["shape"] not in ("ball", "tapered_ball"):
        raise ValueError(f"T{tool}: the finish needs a ball nose")
    n, nx = rg.shape
    part = rg < R - 1e-6
    if holder == "auto":                                        # one holder for the program (decided on a coarse look at all of it)
        rows0 = _rows(n, 180)
        holder, _ = pick_holder(rg, rows0, dy, R, res, tool, np.minimum(drop(rg, rows0, dy, R, res, tool), R))
    m = int(math.ceil(b["dia"] / 2.0 / res))
    pad = max(m, int(math.ceil(HOLDERS[holder]["r"] / res))) + 2
    bw = max(1, int(round(band / res)))
    bands = []
    for c0 in range(0, nx, bw):
        c1 = min(nx, c0 + bw)
        if part[:, c0:c1].any():
            bands.append((c0, c1, max(12, int(math.ceil(2 * math.pi * float(rg[:, c0:c1][part[:, c0:c1]].max()) / float(stepover))))))
    if not bands:
        return [], dict(passes=0, short_pct=0.0, short_in=0.0, holder=holder, stickout_in=0.0, note=None)
    k0 = min(k for _, _, k in bands)
    kb = [k0 * 2 ** int(math.ceil(math.log2(k / k0) - 1e-9)) for _, _, k in bands]
    K = max(kb)
    rows_all = _rows(n, K)
    L = len(rows_all)
    TIP = np.full((L, nx), np.inf)
    PRI = np.full((L, nx), -np.inf)
    PRE = np.full((L, nx), -np.inf)                             # the wood the flat roughs left (a flat stops at the part's highest point
                                                                # in its footprint and leaves wood that high: 10-22, rapids into it)
    OK = np.zeros((L, nx), bool)
    ST = np.ones(nx, int)                                       # each column's band row step (its PRE / PRI rows are every ST-th)
    short_n = cells = 0
    short_in = need = 0.0
    for (c0, c1, _), k in zip(bands, kb):
        st = K // k
        rows = rows_all[::st]
        s0, s1 = max(0, c0 - pad), min(nx, c1 + pad)
        sub = rg[:, s0:s1]
        tip = np.minimum(drop(sub, rows, dy, R, res, tool), R)
        shadow = holder_shadow(sub, rows, dy, R, res, holder=holder)
        reach_floor = shadow - reach(tool, holder)
        sl = slice(c0 - s0, c1 - s0)
        short = (tip < reach_floor - 1e-6)[:, sl]
        short_n += int(short.sum())
        cells += short.size
        if short.any():
            short_in = max(short_in, float(np.where(short, (reach_floor - tip)[:, sl], 0).max()))
        tip = np.maximum(tip, reach_floor)                      # local reach (10-22 L13b): left for a longer bit, never forced
        cutc = tip[:, sl] < R - 1e-4
        if cutc.any():
            need = max(need, float((shadow - tip)[:, sl][cutc].max()) + 0.1)
        ok = tip[:, sl] < R - 1e-4
        if after:
            prior = np.minimum(drop(sub, rows, dy, R, res, after), R)    # the surface the ball before left
            rest = binary_dilation(prior - tip > min_left, structure=np.ones((3, 2 * m + 1), bool))
            ok &= rest[:, sl]
            PRI[::st, c0:c1] = prior[:, sl]
        if before:
            PRE[::st, c0:c1] = np.minimum(drop(sub, rows, dy, R, res, before) + allowance + 0.03, R)[:, sl]
        TIP[::st, c0:c1] = tip[:, sl]
        OK[::st, c0:c1] = ok
        ST[c0:c1] = st
    clear = (part_above(rg, res) + 0.02 + 0.1, res)            # after the roughs: the part + their allowance, nothing higher
    gp = int(round(gap / res))
    segs, j = [], 0
    for t in range(L):
        if not OK[t].any():
            continue
        defined = np.isfinite(TIP[t])
        z = np.where(defined, TIP[t], R) - R
        for a, c in _runs(OK[t], gap=gp):
            seg = np.arange(a, c)
            seg = seg[defined[seg]]                             # (a gap between bands this A does not belong to is never crossed)
            if len(seg) < 2 or np.any(np.diff(seg) > 1):
                pieces = np.split(seg, np.nonzero(np.diff(seg) > 1)[0] + 1) if len(seg) else []
            else:
                pieces = [seg]
            for pc in pieces:
                if len(pc) < 2:
                    continue
                # TASK_016: a pass that would dive down a shoulder is cut from the valley outward - it only climbs walls
                for pts in _wall_pieces(_simplify(np.c_[pc * res, np.full(len(pc), rows_all[t] * dy), z[pc]]), bool(j % 2)):
                    ap = float(pts[0, 2]) + 0.1
                    s_ = int(round(pts[0, 0] / res))
                    c0_, c1_ = max(0, s_ - m), s_ + m + 1
                    # come down above the wood under the ball's whole footprint (every row it spans round the axis): what the flat
                    # roughs left, and for a rest finish the bigger ball's surface. TASK_016: a coarse band holds those surfaces only
                    # on its own rows (every st-th): the footprint reaches at least to its nearest rows on both sides
                    rr = float(R + pts[0, 2])
                    wr = int(math.ceil(math.asin(min(1.0, b["dia"] / 2.0 / max(rr, 0.3))) / (2 * math.pi / L))) + 1
                    wr = max(wr, int(ST[c0_:c1_].max()))
                    tr = (t + np.arange(-wr, wr + 1)) % L
                    for A_ in (PRE, PRI):
                        w = A_[tr, c0_:c1_]
                        w = w[np.isfinite(w)]
                        if len(w):
                            ap = max(ap, float(w.max()) - R + 0.05)
                    segs.append(dict(pts=pts, feed=feed, plunge=plunge, clear=clear, approach=ap))
        j += 1
    return segs, dict(passes=j, short_pct=round(100.0 * short_n / max(cells, 1), 2), short_in=round(short_in, 3), holder=holder,
                      stickout_in=round(need, 3), note=stickout_note(tool, holder, need),
                      standins=holder_standins(holder))
