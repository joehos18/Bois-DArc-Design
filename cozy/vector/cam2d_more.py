"""Bois D'Arc Design - the 2D extras of the CAM full coverage (batch 3, 10-20-2026): Fusion's Slot, a profile's stock to leave + a separate last
pass (VCarve / Fusion 2D Contour), a pocket's ramp entry, and the drilling cycles (spot / peck / chip-break / bore-out).

All in inches, G54 = the blank's front-left top corner, Z down negative. Segments are the usual dicts (pts N x 3, feed, plunge); the
workspace writer, our own audit and CozyCheck judge them like every other op's."""
import math

import numpy as np
from shapely.geometry import LineString, Point
from shapely.ops import unary_union

from ..units import parse as _size
from . import bits as B
from . import geom as G
from . import toolpaths as TP

CYCLES = ("peck", "chip_break", "spot", "bore")
EDITABLE_MORE = {"profile": {"allowance", "last_pass"}, "pocket": {"ramp"}, "drill": {"cycle"}, "vcarve": {"start_depth"}}
SPOT_DEPTH = 0.0625                 # a spot mark 1/16 deep (Fusion's spot drill; a wood shop marks a hole before a hand drill)
CHIP_BREAK = 0.03                   # chip-break: back up 0.03 between pecks instead of out of the hole


# ------------------------------------------------------------------------------------------------ helper extras
def helper_extras(t, op, eff, why, T):
    """the helper's defaults + Why lines for the batch-3 settings of the existing ops (Joe's overrides are applied after this)"""
    if t == "profile":
        eff["allowance"] = _size(op.get("allowance") or 0.0)
        eff["last_pass"] = _size(op.get("last_pass") or 0.0)
        why["allowance"] = (f"leaves {eff['allowance']} on the part's edge (stock to leave)" if eff["allowance"]
                            else "cuts to the line (no stock to leave)")
        why["last_pass"] = (f"a separate last pass takes the final {eff['last_pass']} at every depth - a light cut, a clean edge"
                            if eff["last_pass"] else "no separate last pass")
    elif t == "pocket":
        eff["ramp"] = _size(op.get("ramp") or 0.0)
        why["ramp"] = (f"each level ramps in along {eff['ramp']} in of its first pass (no plunge), then re-cuts the ramp flat" if eff["ramp"]
                       else "each level plunges at its start (depth per pass held to the bit's plunge limit)")
    elif t == "vcarve":
        eff["start_depth"] = _size(op.get("start_depth") or 0.0)
        why["start_depth"] = (f"the V starts {eff['start_depth']} below the top - for a carve on a floor already that deep (a recessed "
                              "panel); on a full board the groove comes out wider by that depth x the cone" if eff["start_depth"]
                              else "the V starts at the blank top")
    elif t == "drill":
        eff["cycle"] = op.get("cycle") or "peck"
        why["cycle"] = {"peck": "peck: down one peck, out of the hole to clear chips, back down",
                        "chip_break": f"chip-break: down one peck, back up {CHIP_BREAK} to snap the chip, on down (faster than full pecks)",
                        "spot": f"spot: one plunge {SPOT_DEPTH} deep - a mark where each hole goes",
                        "bore": "bore: pecks down, then FEEDS out (a clean hole wall, no rapid scraping out)"}.get(eff["cycle"], eff["cycle"])


def check_cycle(value):
    if value not in CYCLES:
        raise ValueError(f"cycle: {value} is not one of {', '.join(CYCLES)}")
    return value


# ------------------------------------------------------------------------------------------------ profile: stock to leave + last pass
def profile_region(region, side, amount):
    """the profile's region grown (outside) or shrunk (inside) by `amount`: the line the bit's edge follows"""
    if not amount or side == "on":
        return region
    return G.offset(region, amount if side == "outside" else -amount)


def profile_plus(region, lines_, eff, tabs):
    """a profile with stock to leave and / or a separate last pass: the main passes stop allowance + last_pass off the line; the last
    pass then runs at every depth (light, the same tabs) to the allowance; returns (segs, the region the audit judges against)"""
    side = eff["side"]
    a, lp = float(eff.get("allowance") or 0.0), float(eff.get("last_pass") or 0.0)
    if side == "on" and (a or lp):
        raise ValueError("stock to leave / a last pass needs an inside or outside profile (on the line has no side to leave)")
    final = profile_region(region, side, a)
    rough = profile_region(region, side, a + lp)
    args = (eff["tool"], eff["depth"], eff["depth_per_pass"], eff["feed"], eff["plunge"], eff["direction"], tabs, eff["ramp"] or None)
    segs = TP.profile(rough, lines_ if not (a or lp) else [], side, *args)
    if lp:
        segs += TP.profile(final, [], side, *args)
    return segs, final


# ------------------------------------------------------------------------------------------------ pocket ramp entry
def _walk(P, s):
    """the point s along polyline P (N x 2) and the index it lies after"""
    d = np.r_[0, np.cumsum(np.hypot(*np.diff(P, axis=0).T))]
    s = min(max(s, 0.0), d[-1])
    i = int(np.searchsorted(d, s, side="right") - 1)
    i = min(i, len(P) - 2)
    t = (s - d[i]) / max(d[i + 1] - d[i], 1e-12)
    return P[i] + (P[i + 1] - P[i]) * t, i


def _sub(P, length):
    """the first `length` of polyline P (N x 2)"""
    q, i = _walk(P, length)
    return np.vstack([P[:i + 1], q])


def ramp_in(P3, z_from, length, max_deg=15.0):
    """one pass P3 (N x 3, constant Z) entered by a ramp instead of a plunge: down from z_from along its first `length` (back and forth
    while the drop needs more run than that at max_deg), back to its start at full depth, then the pass itself"""
    z = float(P3[0, 2])
    P = P3[:, :2]
    total = float(np.sum(np.hypot(*np.diff(P, axis=0).T)))
    if z_from - z < 0.005 or total < 0.02:
        return P3
    S = _sub(P, min(length, total))
    ls = float(np.sum(np.hypot(*np.diff(S, axis=0).T)))
    need = (z_from - z) / math.tan(math.radians(max_deg))
    laps = max(1, int(math.ceil(max(need, ls) / ls - 1e-9)))
    run = laps * ls
    out, gone = [], 0.0
    for k in range(laps):
        Q = S if k % 2 == 0 else S[::-1]
        seg = np.r_[0, np.cumsum(np.hypot(*np.diff(Q, axis=0).T))]
        for q, sd in zip(Q if k == 0 else Q[1:], seg if k == 0 else seg[1:]):
            out.append([q[0], q[1], z_from - (z_from - z) * (gone + sd) / run])
        gone += ls
    if laps % 2 == 1:                                          # at the ramp's far end: back to the start at full depth
        out += [[q[0], q[1], z] for q in S[::-1][1:]]
    out += [[q[0], q[1], z] for q in P[1:]]
    return np.asarray(out, float)


def ramp_entries(segs, length, tool):
    """every pocket pass that starts in wood at its level (not inside what that level has already cut) ramps in from the level above"""
    r = B.bit(tool)["dia"] / 2.0
    levels = sorted({round(float(np.asarray(s["pts"])[0, 2]), 4) for s in segs if not s.get("drill")}, reverse=True)
    above = {z: (levels[i - 1] if i else 0.0) for i, z in enumerate(levels)}
    cut = {}
    out = []
    for s in segs:
        P3 = np.asarray(s["pts"], float)
        if len(P3) < 2 or np.ptp(P3[:, 2]) > 1e-6:
            out.append(s)
            continue
        z = round(float(P3[0, 2]), 4)
        done = cut.get(z)
        if done is None or not done.buffer(-0.002).contains(Point(P3[0, :2])):
            s = dict(s, pts=ramp_in(P3, above.get(z, 0.0), length))
            s.pop("zair", None)
            s.pop("link", None)
        out.append(s)
        here = LineString(P3[:, :2]).buffer(r)
        cut[z] = here if done is None else unary_union([done, here])
    return out


# ------------------------------------------------------------------------------------------------ drilling cycles
def drill(points_xy, depth, peck, plunge, cycle="peck", clear=0.1):
    """the drilling cycles: peck (out of the hole between pecks - TP.drill), chip_break (back up CHIP_BREAK), spot (one shallow plunge),
    bore (pecks, then a FEED out)"""
    check_cycle(cycle)
    if cycle == "peck":
        return TP.drill(points_xy, None, depth, peck, plunge, clear)
    segs = []
    for x, y in points_xy:
        pts = [(x, y, 0.0)]
        if cycle == "spot":
            pts.append((x, y, -min(SPOT_DEPTH, depth)))
        else:
            zs = TP.levels(depth, peck)
            for k, z in enumerate(zs):
                pts.append((x, y, z))
                if k < len(zs) - 1:
                    pts += [(x, y, z + CHIP_BREAK)] if cycle == "chip_break" else [(x, y, clear), (x, y, z + 0.02)]
            if cycle == "bore":
                pts.append((x, y, clear))                       # fed out (the writer rapids only after the segment)
        segs.append(dict(pts=np.array(pts, float), feed=plunge, plunge=plunge, drill=True))
    return segs


# ------------------------------------------------------------------------------------------------ slot
def slot(lines_, width, tool, depth, step, feed, plunge, ramp_deg=10.0):
    """Fusion's Slot along each line (its centre line; round ends a bit radius past the line's ends): per level the centre ramps down
    (back and forth, never steeper than ramp_deg) and comes back flat at full depth (both directions cut); a slot wider than the bit then
    widens in side passes 0.8 of the bit apart, out from the centre, alternating direction. Returns (segs, the slot's outline)."""
    d = B.bit(tool)["dia"]
    if width < d - 0.002:
        raise ValueError(f"a slot {width} wide is narrower than the {d} bit")
    extra = max(0.0, width - d)
    n = int(math.ceil(extra / (0.8 * d) - 1e-9)) if extra > 0.002 else 0
    offs = sorted(np.linspace(-extra / 2.0, extra / 2.0, n + 1).tolist(), key=abs)[1:] if n else []
    segs, outline = [], []
    zs = TP.levels(depth, step)
    tan = math.tan(math.radians(ramp_deg))
    for line in lines_:
        P = np.asarray(getattr(line, "coords", line), float)[:, :2]
        if len(P) < 2:
            continue
        L = float(np.sum(np.hypot(*np.diff(P, axis=0).T)))
        if L < 1e-6:
            continue
        zone = LineString(P).buffer(width / 2.0)
        outline.append(zone)
        # a tight bend splits the inside offset into pieces; a LineString-only check drops that whole side
        keep = zone.buffer(0.004)
        sides = []
        for o in offs:
            g = LineString(P).offset_curve(o)
            if g.is_empty:
                parts = []
            elif g.geom_type == "LineString":
                parts = [g]
            elif g.geom_type in ("MultiLineString", "GeometryCollection"):
                parts = [p for p in g.geoms if p.geom_type == "LineString"]
            else:
                parts = []
            for part in parts:
                if part.length > 1e-4 and keep.covers(part):
                    sides.append(np.asarray(part.coords, float))
        zprev = 0.0
        for z in zs:
            laps = max(1, int(math.ceil((zprev - z) / tan / L - 1e-9)))
            run, pts, gone = laps * L, [], 0.0
            for k in range(laps):
                Q = P if k % 2 == 0 else P[::-1]
                sd = np.r_[0, np.cumsum(np.hypot(*np.diff(Q, axis=0).T))]
                for q, s_ in zip(Q if k == 0 else Q[1:], sd if k == 0 else sd[1:]):
                    pts.append([q[0], q[1], zprev - (zprev - z) * (gone + s_) / run])
                gone += L
            back = P[::-1] if laps % 2 == 1 else P                # the flat return at full depth, the other way
            pts += [[q[0], q[1], z] for q in back[1:]]
            segs.append(dict(pts=np.asarray(pts, float), feed=feed, plunge=plunge))
            for j, S in enumerate(sides):
                S2 = S if j % 2 == 0 else S[::-1]
                segs.append(dict(pts=np.c_[S2, np.full(len(S2), z)], feed=feed, plunge=plunge))
            zprev = z
    return segs, unary_union(outline) if outline else G.Polygon()
