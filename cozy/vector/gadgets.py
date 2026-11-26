"""Bois D'Arc Design's own versions of the VCarve gadget capabilities (plan "Cozy CAD Gadgets + Add-ins Plan 10-19-2026.md"). Clean-room: each
function was written from what the gadget DOES (its description and dialog), not from its code. Modelled on, in order:
  shapes   Gear Maker (involute spur gear), Spiral (Archimedes / logarithmic / involute / golden), Valance (arched valance),
           Fluter (flute layout on a board)
  edits    Circle Resize, Square Around (box round the selection + offsets), Radius All Corners (inside / outside radii apart)
  CAM      Chamfer gadget (a chamfer with a FLAT bit, stepped down the slope - no chamfer bit needed), Dado Toolpath Creator
           (a rectangle -> a dado: a centre-line pass when the bit IS the width, else a pocket)
Inch units; shapes are lists of {closed, pts} in the job's blank coordinates."""
import math

import numpy as np

from . import geom as G


# ------------------------------------------------------------------------------------------------ shapes
def gear(teeth, x=0.0, y=0.0, diametral_pitch=None, module_mm=None, pressure_deg=20.0, bore=0.0, res=24):
    """an involute spur gear: `teeth`, size by diametral pitch (teeth per inch of pitch diameter) or by module (mm); full-depth teeth
    (addendum 1/P, dedendum 1.25/P), tip and root as arcs; optional bore. Centre at x, y."""
    n = int(teeth)
    if n < 6:
        raise ValueError("a gear needs at least 6 teeth")
    if module_mm:
        m = float(module_mm) / 25.4
    elif diametral_pitch:
        m = 1.0 / float(diametral_pitch)
    else:
        raise ValueError("give diametral_pitch (teeth per inch) or module_mm")
    a = math.radians(float(pressure_deg))
    rp = n * m / 2.0
    rb = rp * math.cos(a)
    ra = rp + m
    rf = max(rp - 1.25 * m, 0.05)

    def inv(t):
        return math.tan(t) - t

    def involute_pts(r0, r1, k):
        rs = np.linspace(max(r0, rb), r1, k)
        out = []
        for r in rs:
            t = math.acos(min(1.0, rb / r))
            out.append((r, inv(t)))
        return out

    half_tooth = math.pi / (2 * n) + inv(a)                  # half the tooth's angular thickness at the base circle (in involute terms)
    flank = involute_pts(rf, ra, res)
    pts = []
    for i in range(n):
        c = 2 * math.pi * i / n
        left = [(r, c - half_tooth + th) for r, th in flank]                       # rising flank
        right = [(r, c + half_tooth - th) for r, th in reversed(flank)]           # falling flank
        if rf < rb:                                                                  # radial line from the root to the base circle
            left = [(rf, left[0][1])] + left
            right = right + [(rf, right[-1][1])]
        tip0, tip1 = left[-1][1], right[0][1]
        tip = [(ra, tip0 + (tip1 - tip0) * s) for s in np.linspace(0, 1, 4)[1:-1]]
        nxt = c + 2 * math.pi / n - half_tooth
        root = [(rf, right[-1][1] + (nxt - right[-1][1]) * s) for s in np.linspace(0, 1, 5)[1:-1]]
        pts += left + tip + right + root
    xy = [(x + r * math.cos(t), y + r * math.sin(t)) for r, t in pts]
    out = [dict(closed=True, pts=[list(map(float, p)) for p in xy])]
    if bore and float(bore) > 0:
        out.append(circle(x, y, float(bore) / 2.0))
    return out


def circle(x, y, r, k=96):
    t = np.linspace(0, 2 * math.pi, k, endpoint=False)
    return dict(closed=True, pts=[[float(x + r * math.cos(a)), float(y + r * math.sin(a))] for a in t])


def spiral(kind, width, turns=3.0, x=0.0, y=0.0, growth=0.2, res=72):
    """an open spiral `width` across (centre at x, y): archimedes (even spacing), logarithmic (growth per radian), involute (a
    string unwound from a circle), golden (logarithmic, x phi every quarter turn)"""
    kind = kind.lower()
    th = np.linspace(0.0, 2 * math.pi * float(turns), max(16, int(res * float(turns))))
    if kind == "archimedes":
        r = th
    elif kind == "logarithmic":
        r = np.exp(float(growth) * th)
    elif kind == "golden":
        r = np.exp(math.log((1 + 5 ** 0.5) / 2) / (math.pi / 2) * th)
    elif kind == "involute":
        xs, ys = np.cos(th) + th * np.sin(th), np.sin(th) - th * np.cos(th)
        s = float(width) / 2.0 / max(np.hypot(xs, ys).max(), 1e-9)
        return [dict(closed=False, pts=[[float(x + a * s), float(y + b * s)] for a, b in zip(xs, ys)])]
    else:
        raise ValueError("spiral: archimedes, logarithmic, involute or golden")
    s = float(width) / 2.0 / max(r.max(), 1e-9)
    return [dict(closed=False, pts=[[float(x + s * a * math.cos(t)), float(y + s * a * math.sin(t))] for a, t in zip(r, th)])]


def valance(length, height, start, arc_height, x=0.0, y=0.0, res=64):
    """an arched valance: a board `length` x `height`, its bottom edge flat for `start` at each end, then one arc rising
    `arc_height` at the middle (the opening). Front-left corner at x, y."""
    L, Hh, s, h = float(length), float(height), float(start), float(arc_height)
    if not (0 < h < Hh and 0 <= s < L / 2):
        raise ValueError("valance: 0 < arc height < height, start less than half the length")
    span = L - 2 * s
    R = (span ** 2 / 4 + h ** 2) / (2 * h)                       # the arc through both ends and the top point
    cx, cy = x + L / 2, y + h - R
    a0 = math.atan2(y - cy, x + s - cx)
    a1 = math.atan2(y - cy, x + L - s - cx)
    arc = [[cx + R * math.cos(t), cy + R * math.sin(t)] for t in np.linspace(a0, a1, res)]
    pts = [[x, y], [x + s, y]] + arc[1:-1] + [[x + L - s, y], [x + L, y], [x + L, y + Hh], [x, y + Hh]]
    return [dict(closed=True, pts=[list(map(float, p)) for p in pts])]


def flutes(x, y, length, width, count, start, stop, along="x"):
    """flute CENTRE LINES for the fluting op: `count` flutes spread evenly across a board `length` x `width` (front-left corner at x, y),
    running along its length from `start` in to `stop` short of the far end (the fluting op ramps them in and out)"""
    n = int(count)
    if n < 1:
        raise ValueError("at least one flute")
    out = []
    for i in range(n):
        c = float(width) * (i + 1) / (n + 1)
        if along == "x":
            out.append(dict(closed=False, pts=[[x + start, y + c], [x + length - stop, y + c]]))
        else:
            out.append(dict(closed=False, pts=[[x + c, y + start], [x + c, y + length - stop]]))
    return out


# ------------------------------------------------------------------------------------------------ vector edits
def circle_of(pts, tol=0.002):
    """(cx, cy, d) when the closed contour is a circle within tol, else None"""
    P = np.asarray(pts, float)
    if len(P) < 8:
        return None
    c = P.mean(axis=0)
    r = np.hypot(*(P - c).T)
    if r.mean() <= 0 or np.ptp(r) > 2 * tol:
        return None
    return float(c[0]), float(c[1]), float(2 * r.mean())


def resize_circles(vectors, dia, new_dia, tol=0.005):
    """every circle whose diameter is dia (+/- tol) becomes new_dia about the same centre; everything else is kept as it is"""
    out, n = [], 0
    for v in vectors:
        c = circle_of(v["pts"]) if v.get("closed") else None
        if c and abs(c[2] - float(dia)) <= float(tol):
            out.append(circle(c[0], c[1], float(new_dia) / 2.0))
            n += 1
        else:
            out.append(dict(closed=v.get("closed", False), pts=v["pts"]))
    return out, n


def box_around(vectors, off_x, off_y, r=0.0):
    x0, y0, x1, y1 = G.bbox(vectors)
    return [G.rect(x0 - off_x, y0 - off_y, x1 + off_x, y1 + off_y, r=r)]


def radius_corners(region, inside=0.0, outside=0.0):
    """round the region's OUTSIDE (convex) corners by `outside` and its INSIDE (concave) corners by `inside` - independently"""
    g = region
    if outside > 0:
        g = g.buffer(-outside, join_style="round", quad_segs=G.QUAD).buffer(outside, join_style="round", quad_segs=G.QUAD)
    if inside > 0:
        g = g.buffer(inside, join_style="round", quad_segs=G.QUAD).buffer(-inside, join_style="round", quad_segs=G.QUAD)
    return g


# ------------------------------------------------------------------------------------------------ CAM
def stepped_chamfer(region, tool_dia, width, angle_deg, step, stepover, feed, plunge, side="outside"):
    """a chamfer with a FLAT bit: z-levels `step` apart down the bevel; at each level the bit runs round the part at the bevel's
    inset for that depth, plus outward rings to clear what lies between it and the edge. The bevel (width wide on the top face,
    at angle_deg from the top face) is a staircase of `step` steps - small steps sand off. side=outside: the part's outer edges
    (the waste beyond them already cut away or waste); inside: a pocket's / hole's top edge."""
    from . import toolpaths as TP
    r = float(tool_dia) / 2.0
    w = float(width)
    t = math.tan(math.radians(float(angle_deg)))
    depth = w * t
    sgn = 1.0 if side == "outside" else -1.0
    so = min(float(stepover), 1.6 * r)
    segs = []
    for zl in TP.levels(depth, float(step)):                    # (levels are negative: 0 down to -depth)
        z = -zl
        inset = w - z / t                                        # the bevel at this depth: this far in from the edge
        k, d = 0, -inset + r
        while d <= r + 1e-9:
            g = G.offset(region, sgn * d)
            for poly in G.polys(g):
                for j, rg in enumerate(G.rings_of(poly)):
                    rg = G.oriented(rg, j != 0)
                    P = np.c_[np.vstack([rg, rg[:1]]), np.full(len(rg) + 1, -z)]
                    segs.append(dict(pts=P, feed=feed, plunge=plunge))
            k += 1
            d = -inset + r + k * so
            if d > r and d - so < r - 1e-9:
                d = r                                            # the last ring rides the edge itself
    return segs, depth


def dado(rect_pts, tool_dia, depth, step, feed, plunge, stepover=0.4, fit_tol=0.005):
    """a rectangle -> a dado: when the bit IS the rectangle's short side (within fit_tol), one centre-line pass per level, cut BOTH
    directions (zig-zag levels, Joe 10-11); otherwise a pocket of the rectangle. Returns segs, how ('centre line' | 'pocket')."""
    from . import toolpaths as TP
    P = np.asarray(rect_pts, float)
    x0, y0 = P.min(axis=0)
    x1, y1 = P.max(axis=0)
    w, h = x1 - x0, y1 - y0
    short = min(w, h)
    if abs(short - float(tool_dia)) <= fit_tol:
        r = float(tool_dia) / 2.0                                    # the line stops a radius short of each end: the cut stays in the drawing
        if w >= h:
            a, b = np.array([x0 + r, (y0 + y1) / 2]), np.array([x1 - r, (y0 + y1) / 2])
        else:
            a, b = np.array([(x0 + x1) / 2, y0 + r]), np.array([(x0 + x1) / 2, y1 - r])
        segs = []
        for k, zl in enumerate(TP.levels(float(depth), float(step))):
            s, e = (a, b) if k % 2 == 0 else (b, a)
            segs.append(dict(pts=np.array([[s[0], s[1], zl], [e[0], e[1], zl]]), feed=feed, plunge=plunge))
        return segs, "centre line"
    if short < float(tool_dia) - fit_tol:
        raise ValueError(f"the dado is {short:.4f} wide - narrower than the {tool_dia} in bit")
    from shapely.geometry import box
    return None, "pocket"
