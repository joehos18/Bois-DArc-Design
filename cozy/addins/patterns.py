"""Patterns, the Fusion add-in capabilities (Voronoi Sketch Generator, honeycomb / hex grids, buxtronix living-hinge): our own code on
scipy + shapely, no code taken. Every pattern comes out as closed vectors {closed, pts} in inches, ready for a pocket / profile op:

  voronoi    n cells over w x h (seeded = repeatable; Lloyd-relaxed so the cells even out), each cell shrunk by half the web so the
             webs between holes are `web` wide; corners rounded to the bit's radius (a round bit leaves them round anyway - now the
             drawing says so)
  honeycomb  hexagons `cell` across the flats, `web` apart, only the whole ones that fit inside the margin
  kerf       a living hinge: rows of slots (the bit's width) staggered half a slot, so a thin board bends along X.
             For JIGS and PATTERNS only - furniture stays solid wood (Joe's rule); the helper says so on every use."""
import math

import numpy as np
from shapely.geometry import MultiPoint, Polygon, box
from shapely.ops import unary_union


def _vec(poly):
    return dict(closed=True, pts=[[round(float(a), 6), round(float(b), 6)] for a, b in np.asarray(poly.exterior.coords)[:-1]])


def _cells(pts, frame):
    """bounded Voronoi cells of pts inside the frame (mirror the points across the 4 sides so every cell closes)"""
    from scipy.spatial import Voronoi
    x0, y0, x1, y1 = frame.bounds
    P = np.asarray(pts)
    allp = np.vstack([P, np.c_[2 * x0 - P[:, 0], P[:, 1]], np.c_[2 * x1 - P[:, 0], P[:, 1]], np.c_[P[:, 0], 2 * y0 - P[:, 1]],
                      np.c_[P[:, 0], 2 * y1 - P[:, 1]]])
    vor = Voronoi(allp)
    out = []
    for i in range(len(P)):
        reg = vor.regions[vor.point_region[i]]
        if not reg or -1 in reg:
            continue
        out.append(Polygon(vor.vertices[reg]).intersection(frame))
    return out


def voronoi(w, h, n=24, web=0.25, margin=0.5, seed=7, relax=3, bit_dia=0.25, x=0.0, y=0.0):
    rng = np.random.default_rng(int(seed))
    frame = box(x + margin, y + margin, x + w - margin, y + h - margin)
    if frame.is_empty or frame.area <= 0:
        raise ValueError("the margin leaves no room for the pattern")
    x0, y0, x1, y1 = frame.bounds
    P = np.c_[rng.uniform(x0, x1, int(n)), rng.uniform(y0, y1, int(n))]
    for _ in range(int(relax)):                                   # Lloyd: each point to its cell's centroid
        cs = _cells(P, frame)
        if len(cs) != len(P):
            break
        P = np.array([[c.centroid.x, c.centroid.y] for c in cs])
    out = []
    r = bit_dia / 2.0
    for c in _cells(P, frame):
        hole = c.buffer(-web / 2.0, join_style="mitre")
        if hole.is_empty:
            continue
        hole = hole.buffer(-r, join_style="round").buffer(r, quad_segs=8) if r > 0 else hole
        for g in getattr(hole, "geoms", [hole]):
            if isinstance(g, Polygon) and g.area > (bit_dia * 1.2) ** 2:
                out.append(_vec(g))
    return out


def honeycomb(w, h, cell=1.0, web=0.25, margin=0.5, bit_dia=0.25, x=0.0, y=0.0):
    """flat-top hexagons `cell` across the flats (centre to centre cell + web)"""
    frame = box(x + margin, y + margin, x + w - margin, y + h - margin)
    a = (cell / 2.0) / math.cos(math.radians(30))                 # circumradius from the across-flats size
    pitch = cell + web
    dx, dy = pitch * math.cos(math.radians(30)), pitch
    out = []
    x0, y0, x1, y1 = frame.bounds
    i = 0
    cx = x0 + a
    r = bit_dia / 2.0
    while cx <= x1 + a:
        cy = y0 + cell / 2 + (pitch / 2 if i % 2 else 0.0)
        while cy <= y1 + cell:
            hexp = Polygon([(cx + a * math.cos(math.radians(60 * k)), cy + a * math.sin(math.radians(60 * k))) for k in range(6)])
            if frame.contains(hexp):
                out.append(_vec(hexp.buffer(-r, join_style="round").buffer(r, quad_segs=8)))
            cy += dy
        cx += dx
        i += 1
    return out


def kerf(w, h, slot_len=2.0, bridge=0.25, row_gap=0.125, slot_w=0.25, margin=0.5, x=0.0, y=0.0):
    """a living hinge across w (slots run along Y, rows step along X): every other row offset half a slot; bridges `bridge` long hold
    the rows together; slots one bit wide (round ends)"""
    x0, y0, x1, y1 = x + margin, y + margin, x + w - margin, y + h - margin
    if slot_len <= slot_w:
        raise ValueError("slots must be longer than they are wide")
    out = []
    step = slot_len + bridge
    k = 0
    cx = x0 + slot_w / 2
    while cx <= x1 - slot_w / 2 + 1e-9:
        start = y0 - (step / 2 if k % 2 else 0.0)
        cy = start
        while cy < y1:
            a, b = max(cy, y0), min(cy + slot_len, y1)
            if b - a > slot_w + 0.05:
                from shapely.geometry import LineString
                out.append(_vec(LineString([(cx, a + slot_w / 2), (cx, b - slot_w / 2)]).buffer(slot_w / 2, quad_segs=8)))
            cy += step
        cx += slot_w + row_gap
        k += 1
    return out
