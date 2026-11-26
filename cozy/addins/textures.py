"""Surface patterns, group B of the Fusion add-in map (10-20): our own code on numpy + shapely, nothing taken from an add-in.
Everything is clipped to a REGION (a shapely polygon in blank inches) and comes out ready for an op the shop already proves:

  scatter        shapes (circle, star, hex, diamond, square, triangle, leaf) dropped at random inside the region, never closer than
                 `gap` to each other (a seed repeats the same layout) -> closed vectors for a V-carve or pocket
  face_pattern   13 line patterns for a V-bit engrave: lines, crosshatch, diamonds, herringbone, chevron, brick, hex, fish_scale, dots,
                 concentric, sunburst, waves, spiral -> open (and closed) vectors
  wave_map       a wave surface (linear, ripple from the centre, or cross) as a relief heightmap -> the relief op (ball finish)
  basket_map     basket weave: square blocks of strands, each block turned 90 deg to its neighbours, each strand crowned across its
                 width and dipping at the block ends where it passes under the next block -> the relief op (Woven Amphora look)
  knurl_lines    diamond knurl: two crossing families of lines `pitch` apart; a 90 deg V engraved pitch/2 deep meets its neighbour
                 at a sharp ridge -> pyramids (engrave op, T25)
  maze           a perfect maze (one way between any two cells) grown inside the region: the corridors as centre lines for a channel
                 (a marble maze, a puzzle box lid), or the walls as lines to engrave"""
import math

import numpy as np
from shapely.geometry import LineString, MultiLineString, Point, Polygon, box
from shapely.ops import unary_union

STYLES = ("lines", "crosshatch", "diamonds", "herringbone", "chevron", "brick", "hex", "fish_scale", "dots", "concentric", "sunburst",
          "waves", "spiral")
SHAPES = ("circle", "star", "hex", "diamond", "square", "triangle", "leaf")


def _vec(coords, closed):
    pts = np.round(np.asarray(coords, float), 6)
    if closed and len(pts) > 1 and np.allclose(pts[0], pts[-1]):
        pts = pts[:-1]
    return dict(closed=bool(closed), pts=pts.tolist())


def _clip_lines(region, lines):
    """open lines clipped to the region one by one (clipping them all at once would split every line where two cross) -> open vectors;
    pieces shorter than 0.05 dropped"""
    out = []
    for ln in lines:
        if len(ln) < 2:
            continue
        g = region.intersection(LineString(ln))
        for part in getattr(g, "geoms", [g]):
            if isinstance(part, LineString) and part.length > 0.05:
                out.append(_vec(part.coords, False))
    return out


def _unique_edges(rings):
    """outlines that share edges (a hex tiling) -> each edge once, joined into long lines (cut once, fewer lifts)"""
    from shapely.ops import linemerge
    segs = {}
    for ring in rings:
        for a, b in zip(ring[:-1], ring[1:]):
            k = tuple(sorted((tuple(np.round(a, 5)), tuple(np.round(b, 5)))))
            segs[k] = k
    m = linemerge([LineString(k) for k in segs])
    return [list(g.coords) for g in getattr(m, "geoms", [m])]


def _closed_inside(region, polys):
    return [_vec(p.exterior.coords, True) for p in polys if not p.is_empty and region.contains(p)]


# ------------------------------------------------------------------------------------------------ scatter
def _shape(kind, cx, cy, r, rot):
    if kind == "circle":
        return Point(cx, cy).buffer(r, quad_segs=16)
    if kind == "star":
        a = np.arange(10) * math.pi / 5 + rot + math.pi / 2
        rr = np.where(np.arange(10) % 2 == 0, r, r * 0.45)
        return Polygon(np.c_[cx + rr * np.cos(a), cy + rr * np.sin(a)])
    n = dict(hex=6, diamond=4, square=4, triangle=3).get(kind)
    if n:
        off = dict(square=math.pi / 4, triangle=math.pi / 2, diamond=math.pi / 2).get(kind, 0.0)
        a = np.arange(n) * 2 * math.pi / n + off
        sx = 0.6 if kind == "diamond" else 1.0                  # a diamond is a narrow square standing on its point
        return _rot(Polygon(np.c_[cx + r * sx * np.cos(a), cy + r * np.sin(a)]), cx, cy, rot)
    if kind == "leaf":
        t = np.linspace(0, math.pi, 24)
        top = np.c_[-r + 2 * r * t / math.pi, 0.45 * r * np.sin(t)]
        pts = np.vstack([top, top[::-1][1:-1] * [1, -1]])
        return _rot(Polygon(pts + [cx, cy]), cx, cy, rot)
    raise ValueError(f"shape: one of {SHAPES}")


def _rot(p, cx, cy, ang):
    from shapely import affinity
    return affinity.rotate(p, ang, origin=(cx, cy), use_radians=True)


def scatter(region, shape="star", count=40, size=0.5, size_var=0.3, gap=0.15, seed=7, rotate=True, tries=60):
    """`count` shapes of `size` across (+- size_var of it) at random spots inside the region, at least `gap` apart"""
    if shape not in SHAPES:
        raise ValueError(f"shape: one of {SHAPES}")
    rng = np.random.default_rng(int(seed))
    x0, y0, x1, y1 = region.bounds
    placed, out = [], []
    for _ in range(int(count) * int(tries)):
        if len(placed) >= int(count):
            break
        r = float(size) / 2.0 * (1.0 + float(size_var) * rng.uniform(-1, 1))
        cx, cy = rng.uniform(x0 + r, x1 - r), rng.uniform(y0 + r, y1 - r)
        if any(math.hypot(cx - px, cy - py) < r + pr + float(gap) for px, py, pr in placed):
            continue
        p = _shape(shape, cx, cy, r, rng.uniform(0, 2 * math.pi) if rotate else 0.0)
        if not region.contains(p):
            continue
        placed.append((cx, cy, r))
        out.append(_vec(p.exterior.coords, True))
    if not out:
        raise ValueError("nothing fits - a bigger region or smaller shapes")
    return dict(vectors=out, placed=len(out), asked=int(count))


# ------------------------------------------------------------------------------------------------ face patterns
def _parallel(bounds, spacing, ang_deg, phase=0.0):
    x0, y0, x1, y1 = bounds
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    L = math.hypot(x1 - x0, y1 - y0) / 2 + spacing
    a = math.radians(ang_deg)
    d, n = np.array([math.cos(a), math.sin(a)]), np.array([-math.sin(a), math.cos(a)])
    k = int(L / spacing) + 1
    return [[tuple(np.array([cx, cy]) + n * (i * spacing + phase) - d * L), tuple(np.array([cx, cy]) + n * (i * spacing + phase) + d * L)]
            for i in range(-k, k + 1)]


def face_pattern(region, style="crosshatch", spacing=0.375, angle=0.0, size=None):
    """one of STYLES across the region; `spacing` = the pattern's pitch, `angle` turns it, `size` = dot / tile size where it applies"""
    if style not in STYLES:
        raise ValueError(f"style: one of {STYLES}")
    s = float(spacing)
    if s < 0.05:
        raise ValueError("spacing: at least 0.05 in (the V-bit's lines would run together)")
    x0, y0, x1, y1 = region.bounds
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    R = math.hypot(x1 - x0, y1 - y0) / 2 + s
    from shapely import affinity

    def turned(lines):
        if not angle:
            return lines
        return [list(affinity.rotate(LineString(ln), angle, origin=(cx, cy)).coords) for ln in lines]

    if style == "lines":
        return _clip_lines(region, _parallel(region.bounds, s, angle))
    if style == "crosshatch":
        return _clip_lines(region, _parallel(region.bounds, s, angle + 45) + _parallel(region.bounds, s, angle - 45))
    if style == "diamonds":
        r = float(size or s * 0.4)
        polys = []
        for i in np.arange(x0, x1 + s, s):
            for j in np.arange(y0, y1 + s, s):
                for (u, v) in ((i, j), (i + s / 2, j + s / 2)):
                    polys.append(_rot(Polygon([(u - r * 0.6, v), (u, v + r), (u + r * 0.6, v), (u, v - r)]), cx, cy, math.radians(angle)))
        return _closed_inside(region, polys)
    if style == "herringbone":
        L = float(size or 3 * s)
        lines = []
        for i, u in enumerate(np.arange(x0 - L, x1 + L, s)):
            for j, v in enumerate(np.arange(y0 - L, y1 + L, L)):
                k = int(round((u - x0) / s)) + j
                if k % 2:
                    lines.append([(u, v), (u + L * 0.7, v + L * 0.7)])
                else:
                    lines.append([(u + L * 0.7, v), (u, v + L * 0.7)])
        return _clip_lines(region, turned(lines))
    if style == "chevron":
        w = float(size or 2 * s)
        lines = []
        for v in np.arange(y0 - w, y1 + w, s):
            xs = np.arange(x0 - w, x1 + 2 * w, w)
            lines.append([(u, v + (w / 2 if k % 2 else 0)) for k, u in enumerate(xs)])
        return _clip_lines(region, turned(lines))
    if style == "brick":
        bw = float(size or 2 * s)
        lines = [[(x0 - R, v), (x1 + R, v)] for v in np.arange(y0, y1 + s, s)]
        for row, v in enumerate(np.arange(y0, y1, s)):
            off = bw / 2 if row % 2 else 0.0
            lines += [[(u, v), (u, v + s)] for u in np.arange(x0 - bw + off, x1 + bw, bw)]
        return _clip_lines(region, turned(lines))
    if style == "hex":
        r = s / math.sqrt(3)
        polys = []
        for row, v in enumerate(np.arange(y0 - s, y1 + s, 1.5 * r)):
            for u in np.arange(x0 - s + (s / 2 if row % 2 else 0), x1 + s, s):
                a = np.arange(6) * math.pi / 3 + math.pi / 6
                polys.append(Polygon(np.c_[u + r * np.cos(a), v + r * np.sin(a)]))
        lines = _unique_edges([list(p.exterior.coords) for p in polys])
        return _clip_lines(region, turned(lines))
    if style == "fish_scale":
        r = s / 2
        lines = []
        for row, v in enumerate(np.arange(y0 - s, y1 + s, r)):
            for u in np.arange(x0 - s + (r if row % 2 else 0), x1 + s, s):
                t = np.linspace(math.pi, 2 * math.pi, 17)
                lines.append(list(zip(u + r * np.cos(t), v + r + r * np.sin(t))))
        return _clip_lines(region, turned(lines))
    if style == "dots":
        r = float(size or s * 0.25) / 1.0
        polys = [Point(u + (s / 2 if k % 2 else 0), v).buffer(r, quad_segs=8) for k, v in enumerate(np.arange(y0, y1 + s, s * math.sqrt(3) / 2))
                 for u in np.arange(x0, x1 + s, s)]
        return _closed_inside(region, polys)
    if style == "concentric":
        rings = [list(Point(cx, cy).buffer(rr, quad_segs=48).exterior.coords) for rr in np.arange(s, R, s)]
        return _clip_lines(region, rings)
    if style == "sunburst":
        n = max(8, int(2 * math.pi * R / (s * 4)))
        lines = [[(cx + s * math.cos(a), cy + s * math.sin(a)), (cx + R * math.cos(a), cy + R * math.sin(a))]
                 for a in np.arange(n) * 2 * math.pi / n + math.radians(angle)]
        return _clip_lines(region, lines)
    if style == "waves":
        amp = float(size or s * 0.35)
        u = np.arange(x0 - R, x1 + R, s / 8)
        lines = [list(zip(u, v + amp * np.sin(2 * math.pi * u / (4 * s)))) for v in np.arange(y0 - R, y1 + R, s)]
        return _clip_lines(region, turned(lines))
    # spiral (archimedes, arms `spacing` apart)
    t = np.arange(0, R / s * 2 * math.pi, 0.05)
    rr = s * t / (2 * math.pi)
    return _clip_lines(region, [list(zip(cx + rr * np.cos(t + math.radians(angle)), cy + rr * np.sin(t + math.radians(angle))))])


# ------------------------------------------------------------------------------------------------ heightmaps (relief op)
def _grid(w, h, res):
    nx, ny = int(math.ceil(w / res)) + 1, int(math.ceil(h / res)) + 1
    if nx * ny > 16_000_000:
        raise ValueError("the area is too big for this cell size - raise res")
    Y, X = np.mgrid[0:ny, 0:nx] * res
    return X, Y


def wave_map(w, h, wavelength=1.0, depth=0.125, angle=0.0, style="linear", res=0.01):
    """a wave surface w x h: 0 = the crests (blank top), -depth = the troughs. linear: straight waves across at `angle`; ripple: rings
    from the centre; cross: two linear sets at right angles (an egg-crate)"""
    if style not in ("linear", "ripple", "cross"):
        raise ValueError("style: linear, ripple or cross")
    X, Y = _grid(float(w), float(h), float(res))
    k = 2 * math.pi / float(wavelength)
    a = math.radians(float(angle))
    if style == "linear":
        z = np.cos(k * (X * math.cos(a) + Y * math.sin(a)))
    elif style == "ripple":
        z = np.cos(k * np.hypot(X - float(w) / 2, Y - float(h) / 2))
    else:
        z = 0.5 * (np.cos(k * (X * math.cos(a) + Y * math.sin(a))) + np.cos(k * (-X * math.sin(a) + Y * math.cos(a))))
    return (z - 1.0) / 2.0 * float(depth)


def basket_map(w, h, strand=0.5, strands=3, depth=0.125, gap=0.04, res=0.01):
    """basket weave w x h: blocks of `strands` strands `strand` wide (with a `gap` groove between them); neighbouring blocks turn 90 deg.
    A strand is crowned across its width and dips toward the block ends (it passes under the next block there)."""
    X, Y = _grid(float(w), float(h), float(res))
    B = float(strand) * int(strands)
    bi, bj = np.floor(X / B).astype(int), np.floor(Y / B).astype(int)
    u, v = X - bi * B, Y - bj * B                               # inside the block
    along = np.where((bi + bj) % 2 == 0, u, v)                  # strands run along X in the even blocks, along Y in the odd ones
    across = np.where((bi + bj) % 2 == 0, v, u)
    c = np.mod(across, float(strand)) - float(strand) / 2       # from the strand's centre line
    half = max(float(strand) / 2 - float(gap) / 2, 1e-6)
    crown = np.sqrt(np.clip(1 - (c / half) ** 2, 0, 1))         # round across the strand, 0 in the groove
    dip = 0.55 + 0.45 * np.sin(math.pi * along / B)             # high in the middle of the block, lower where it ducks under
    z = crown * dip
    return (z - 1.0) * float(depth)


# ------------------------------------------------------------------------------------------------ knurl
def knurl_lines(region, pitch=0.2, angle=30.0):
    """two families of parallel lines at +-angle from X, `pitch` apart (measured square to the lines)"""
    if not 0.05 <= float(pitch) <= 1.0:
        raise ValueError("pitch: 0.05 .. 1 in")
    return _clip_lines(region, _parallel(region.bounds, float(pitch), 90 + float(angle)) + _parallel(region.bounds, float(pitch), 90 - float(angle)))


# ------------------------------------------------------------------------------------------------ maze
def maze(region, cell=0.5, seed=7, cut="paths"):
    """a perfect maze in the cells (cell x cell squares) that lie whole inside the region (the biggest connected group of them).
    cut=paths: corridor centre lines (cut a channel the bit's width; cell >= 2 x the bit), entrance at the left-most cell, exit at the
    cell farthest from it; cut=walls: the walls between cells as lines (and the outline) to engrave."""
    if cut not in ("paths", "walls"):
        raise ValueError("cut: paths or walls")
    c = float(cell)
    x0, y0, x1, y1 = region.bounds
    nx, ny = int((x1 - x0) // c), int((y1 - y0) // c)
    if nx < 2 or ny < 2:
        raise ValueError("the region is less than 2 cells across - smaller cells")
    ox, oy = x0 + ((x1 - x0) - nx * c) / 2, y0 + ((y1 - y0) - ny * c) / 2
    ok = {(i, j) for i in range(nx) for j in range(ny) if region.contains(box(ox + i * c, oy + j * c, ox + (i + 1) * c, oy + (j + 1) * c))}
    # the biggest connected group
    best, seen = set(), set()
    for s in ok:
        if s in seen:
            continue
        comp, stack = set(), [s]
        while stack:
            p = stack.pop()
            if p in comp:
                continue
            comp.add(p)
            stack += [q for q in ((p[0] + 1, p[1]), (p[0] - 1, p[1]), (p[0], p[1] + 1), (p[0], p[1] - 1)) if q in ok and q not in comp]
        seen |= comp
        best = comp if len(comp) > len(best) else best
    if len(best) < 4:
        raise ValueError("fewer than 4 whole cells fit - smaller cells or a bigger region")
    rng = np.random.default_rng(int(seed))
    start = min(best, key=lambda p: (p[0], p[1]))
    tree = {start: None}
    order, stack = [start], [start]
    while stack:                                                 # randomized depth-first growth = long winding corridors
        p = stack[-1]
        nb = [q for q in ((p[0] + 1, p[1]), (p[0] - 1, p[1]), (p[0], p[1] + 1), (p[0], p[1] - 1)) if q in best and q not in tree]
        if not nb:
            stack.pop()
            continue
        q = nb[int(rng.integers(len(nb)))]
        tree[q] = p
        order.append(q)
        stack.append(q)
    depth = {start: 0}
    for q in order[1:]:
        depth[q] = depth[tree[q]] + 1
    end = max(best, key=lambda p: depth[p])
    ctr = lambda p: (ox + (p[0] + 0.5) * c, oy + (p[1] + 0.5) * c)      # noqa: E731
    if cut == "paths":
        kids = {}
        for q, p in tree.items():
            if p is not None:
                kids.setdefault(p, []).append(q)
        out = []
        todo = [(start, [(ctr(start)[0] - c / 2, ctr(start)[1]), ctr(start)])]      # the entrance comes in from the left
        while todo:                                              # one polyline per branch: fewer lifts
            p, line = todo.pop()
            ks = kids.get(p, [])
            if not ks:
                out.append(_vec(line, False))
                continue
            todo.append((ks[0], line + [ctr(ks[0])]))
            todo += [(k, [ctr(p), ctr(k)]) for k in ks[1:]]
        sol = [end]
        while tree[sol[-1]] is not None:
            sol.append(tree[sol[-1]])
        return dict(vectors=out, cells=len(best), start=ctr(start), end=ctr(end), solution=[list(ctr(p)) for p in sol[::-1]],
                    corridors=len(out))
    # walls: every cell side not crossed by a corridor, plus the outline of the cell group (with the entrance and exit open)
    open_ = {frozenset((p, q)) for q, p in tree.items() if p is not None}
    lines = []
    for (i, j) in best:
        for (di, dj, a, b) in ((1, 0, (i + 1, j), (i + 1, j + 1)), (0, 1, (i, j + 1), (i + 1, j + 1)), (-1, 0, (i, j), (i, j + 1)),
                               (0, -1, (i, j), (i + 1, j))):
            q = (i + di, j + dj)
            if q in best and (frozenset(((i, j), q)) in open_ or (di, dj) in ((-1, 0), (0, -1))):
                continue
            if (i, j) == start and (di, dj) == (-1, 0):
                continue                                         # the entrance
            if (i, j) == end and q not in best and (di, dj) == (1, 0):
                continue                                         # the exit (when the end cell has an outside right side)
            lines.append(LineString([(ox + a[0] * c, oy + a[1] * c), (ox + b[0] * c, oy + b[1] * c)]))
    merged = unary_union(lines)
    from shapely.ops import linemerge
    m = linemerge(merged) if not isinstance(merged, LineString) else merged
    out = [_vec(g.coords, False) for g in getattr(m, "geoms", [m])]
    return dict(vectors=out, cells=len(best), start=ctr(start), end=ctr(end), walls=len(out))
