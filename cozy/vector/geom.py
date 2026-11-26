"""Vector geometry for M3 (plain JSON in, shapely inside).

A VECTOR is {"layer": str, "closed": bool, "pts": [[x, y], ...]} in inches, Y up - the same shape every importer returns.
Closed vectors become REGIONS by even-odd nesting (a letter O = outer ring + hole), so a region is exactly what VCarve would pocket
or V-carve. Open vectors stay lines (engrave / on-the-line profile)."""
import math

import numpy as np
from shapely import affinity
from shapely.geometry import LinearRing, LineString, MultiPolygon, Point, Polygon
from shapely.ops import unary_union

QUAD = 32            # arc segments per quarter circle for offsets (chord error at r = 1/8: 0.00004 in)


def bbox(vectors):
    pts = np.array([p for v in vectors for p in v["pts"]], float)
    if not len(pts):
        return [0.0, 0.0, 0.0, 0.0]
    return [float(pts[:, 0].min()), float(pts[:, 1].min()), float(pts[:, 0].max()), float(pts[:, 1].max())]


def regions(vectors):
    """closed vectors -> one (Multi)Polygon by even-odd nesting: depth 0 = outside boundary, depth 1 = hole, depth 2 = island ..."""
    rings = []
    for v in vectors:
        if not v.get("closed") or len(v["pts"]) < 3:
            continue
        r = Polygon(v["pts"])
        if not r.is_valid:
            r = r.buffer(0)
        if r.is_empty or r.area < 1e-9:
            continue
        for g in getattr(r, "geoms", [r]):
            rings.append(Polygon(g.exterior))
    rings.sort(key=lambda p: -p.area)
    depth = []
    for i, r in enumerate(rings):
        pt = r.representative_point()
        depth.append(sum(1 for j in range(i) if rings[j].contains(pt)))
    out = []
    for i, r in enumerate(rings):
        if depth[i] % 2:
            continue
        holes = [rings[j] for j in range(i + 1, len(rings)) if depth[j] == depth[i] + 1 and r.contains(rings[j].representative_point())]
        out.append(r.difference(unary_union(holes)) if holes else r)
    if not out:
        return Polygon()
    u = unary_union(out)
    return u


def polys(geom):
    """a (Multi)Polygon / GeometryCollection -> list of Polygons"""
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, Polygon):
        return [geom]
    return [g for g in getattr(geom, "geoms", []) if isinstance(g, Polygon) and not g.is_empty]


def offset(geom, d):
    """+d grows, -d shrinks; round joins (a round bit leaves round outside corners)"""
    if abs(d) < 1e-12:
        return geom
    return geom.buffer(d, quad_segs=QUAD, join_style="round")


def rings_of(poly):
    """the exterior and every hole of a Polygon as coordinate arrays (closed: last = first dropped)"""
    out = [np.asarray(poly.exterior.coords)[:-1]]
    out += [np.asarray(h.coords)[:-1] for h in poly.interiors]
    return out


def oriented(ring, ccw):
    """a ring's points in CCW (True) or CW order"""
    r = LinearRing(ring)
    if r.is_ccw != ccw:
        return np.asarray(ring)[::-1]
    return np.asarray(ring)


def lines(vectors):
    return [LineString(v["pts"]) for v in vectors if not v.get("closed") and len(v["pts"]) >= 2]


def length(pts, closed=False):
    p = np.asarray(pts, float)
    if closed:
        p = np.vstack([p, p[:1]])
    return float(np.sum(np.hypot(*np.diff(p, axis=0).T))) if len(p) > 1 else 0.0


def transform(vectors, dx=0.0, dy=0.0, scale=1.0, rotate_deg=0.0, mirror_x=False, about=(0.0, 0.0)):
    """move / scale / rotate / mirror vectors (returns new vectors)"""
    out = []
    c, s = math.cos(math.radians(rotate_deg)), math.sin(math.radians(rotate_deg))
    for v in vectors:
        p = np.asarray(v["pts"], float) - about
        if mirror_x:
            p[:, 0] = -p[:, 0]
        p = p * scale
        p = np.c_[p[:, 0] * c - p[:, 1] * s, p[:, 0] * s + p[:, 1] * c] + about + (dx, dy)
        pts = p if not mirror_x else p[::-1]
        out.append(dict(v, pts=np.round(pts, 6).tolist()))
    return out


def rect(x0, y0, x1, y1, layer="0", r=0.0):
    """a rectangle (optional corner radius) as a closed vector"""
    p = Polygon([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
    if r > 0:
        p = p.buffer(-r, join_style="mitre").buffer(r, quad_segs=QUAD)
    return dict(layer=layer, closed=True, pts=np.round(np.asarray(p.exterior.coords)[:-1], 6).tolist())


def from_polygon(poly, layer="0"):
    out = []
    for p in polys(poly):
        for k, ring in enumerate(rings_of(p)):
            out.append(dict(layer=layer, closed=True, pts=np.round(ring, 6).tolist()))
    return out


def simplify(pts, tol, keep_mask=False):
    """Douglas-Peucker on an (N, k) array (works on 3D points: z kept along). keep_mask: also return which points were kept (so data
    carried per point stays with its point)"""
    P = np.asarray(pts, float)
    if len(P) < 3:
        return (P, np.ones(len(P), bool)) if keep_mask else P
    keep = np.zeros(len(P), bool)
    keep[0] = keep[-1] = True
    stack = [(0, len(P) - 1)]
    while stack:
        a, b = stack.pop()
        if b <= a + 1:
            continue
        A, B = P[a], P[b]
        AB = B - A
        L2 = float(AB @ AB)
        seg = P[a + 1:b] - A
        if L2 < 1e-18:
            d = np.linalg.norm(seg, axis=1)
        else:
            t = np.clip(seg @ AB / L2, 0, 1)
            d = np.linalg.norm(seg - np.outer(t, AB), axis=1)
        k = int(np.argmax(d))
        if d[k] > tol:
            m = a + 1 + k
            keep[m] = True
            stack += [(a, m), (m, b)]
    return (P[keep], keep) if keep_mask else P[keep]


def unit_area(geom):
    return float(geom.area) if geom is not None else 0.0


__all__ = ["bbox", "regions", "polys", "offset", "rings_of", "oriented", "lines", "length", "transform", "rect", "from_polygon",
           "simplify", "MultiPolygon", "Polygon", "LineString", "Point", "affinity"]
