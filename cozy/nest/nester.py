"""True-shape nesting (3m). Raster search with FFT correlation (every legal spot of a part at once), then an EXACT shapely check of
the spot it takes:

  * parts never closer than `gap` (a cut path between them: bit diameter + 1/8 by default);
  * every part inside the board less `margin` and clear of the board's DEFECTS (knots, checks, wane - real boards);
  * GRAIN LOCK: a grain part turns 0 or 180 deg only (its L along the board's grain = the board's X); a free part also 90 / 270;
  * the CUT PATH of a part (the band one bit diameter around its edge, and inside its holes) never crosses a keep-out on the bed:
    dog holes (a dog may stand in one) and VacuDog seals. A part may sit OVER a hole - only the cut matters;
  * parts go in biggest first, each at the left-most then front-most legal spot, so the offcut is one long piece at the right end.

Coordinates: board coordinates (0, 0 = the board's front-left corner, X along its grain); the caller places the board on the bed."""
import math

import numpy as np
from scipy.signal import fftconvolve
from shapely import affinity
from shapely.geometry import Point, Polygon, box
from shapely.ops import unary_union

CELL = 1.0 / 16.0


def _raster(geom, x0, y0, nx, ny, cell=CELL, grow_cells=1):
    """cells (ny, nx) covered by geom (a cell counts when any part of it is covered: the polygon is grown by one cell diagonal)"""
    import cv2
    img = np.zeros((ny, nx), np.uint8)
    g = geom.buffer(cell * 0.75 * grow_cells, quad_segs=8) if grow_cells else geom
    polys = [g] if isinstance(g, Polygon) else [p for p in getattr(g, "geoms", []) if isinstance(p, Polygon)]

    def pts(ring):
        a = np.asarray(ring.coords)
        return np.round(np.c_[(a[:, 0] - x0) / cell, (a[:, 1] - y0) / cell] * 16).astype(np.int32)
    for p in polys:
        if p.is_empty:
            continue
        cv2.fillPoly(img, [pts(p.exterior)], 1, shift=4)
        for h in p.interiors:
            cv2.fillPoly(img, [pts(h)], 0, shift=4)
    return img.astype(np.float32)


def band(P, dia, extra=0.0625):
    """where the bit goes when it cuts P out: a ring one bit diameter (+ 1/16 clearance, so CozyCheck's keep-out test is never on the
    edge) wide outside P, and inside each hole"""
    dia = dia + extra
    out = P.buffer(dia, quad_segs=16).difference(P)
    for h in P.interiors:
        hp = Polygon(h)
        out = out.union(hp.difference(hp.buffer(-dia, quad_segs=16)))
    return out


def orient(P, angle):
    return affinity.rotate(P, angle, origin=(0, 0), use_radians=False)


def nest_best(parts, boards, gap=0.375, margin=0.25, dia=0.25, keepouts_fn=None, max_boards=50):
    """several part orders x two spot rules; the result with the fewest sheets, then the emptiest last sheet, wins"""
    orders = [lambda p: -p["poly"].area, lambda p: -max(p["poly"].bounds[2] - p["poly"].bounds[0], p["poly"].bounds[3] - p["poly"].bounds[1]),
              lambda p: -min(p["poly"].bounds[2] - p["poly"].bounds[0], p["poly"].bounds[3] - p["poly"].bounds[1])]
    best, score = None, None
    for oi, key in enumerate(orders):
        for spot in ("x", "y"):
            r = nest(sorted(parts, key=key), boards, gap, margin, dia, keepouts_fn, max_boards, spot=spot, presorted=True)
            last = sum(q["poly"].area for q in r["sheets"][-1]["placements"]) if r["sheets"] else 0.0
            sc = (len(r["unplaced"]), len(r["sheets"]), last)
            if score is None or sc < score:
                best, score = dict(r, variant=dict(order=["area", "length", "width"][oi], spot=spot)), sc
    return best


def nest(parts, boards, gap=0.375, margin=0.25, dia=0.25, keepouts_fn=None, max_boards=50, spot="x", presorted=False):
    """parts: [{id, poly (shapely, part coords, grain along X), grain (True = locked)}]; boards: [{name, w, l, defects [[x0,y0,x1,y1]],
    repeat (True = a stock sheet: as many as needed)}]; keepouts_fn(board_index) -> list of shapely keep-outs in BOARD coords
    (the bed's dog holes / VacuDog seals under that board). Returns dict(sheets=[...], unplaced=[...])."""
    g = gap / 2.0
    todo = list(parts) if presorted else sorted(parts, key=lambda p: -p["poly"].area)
    sheets = []
    bi = 0
    queue = list(boards)
    while todo and queue and len(sheets) < max_boards:
        bd = queue[0]
        if not bd.get("repeat"):
            queue.pop(0)
        B = box(0, 0, bd["l"], bd["w"])
        Bm = B.buffer(-margin, join_style="mitre")
        defects = [box(*d) for d in bd.get("defects", [])]
        keep = list(keepouts_fn(len(sheets)) if keepouts_fn else [])
        pad = dia + 1.0
        x0, y0 = -pad, -pad
        nx, ny = int(math.ceil((bd["l"] + 2 * pad) / CELL)) + 1, int(math.ceil((bd["w"] + 2 * pad) / CELL)) + 1
        domain = box(x0, y0, x0 + nx * CELL, y0 + ny * CELL)
        occ = _raster(domain.difference(Bm.buffer(g, join_style="mitre")), x0, y0, nx, ny, grow_cells=0)
        for d in defects:
            occ = np.maximum(occ, _raster(d.buffer(g), x0, y0, nx, ny))
        kmask = np.zeros_like(occ)
        for k in keep:
            kmask = np.maximum(kmask, _raster(k, x0, y0, nx, ny))
        placed, placed_geo = [], []
        left = []
        for p in todo:
            best = None
            for ang in ((0, 180) if p.get("grain", True) else (0, 90, 180, 270)):
                Q = orient(p["poly"], ang)
                bx0, by0, bx1, by1 = Q.buffer(dia + 0.0625).bounds
                Q = affinity.translate(Q, -bx0, -by0)                  # the band's box starts at (0, 0)
                kw, kh = int(math.ceil((bx1 - bx0) / CELL)) + 1, int(math.ceil((by1 - by0) / CELL)) + 1
                if kw >= nx or kh >= ny:
                    continue
                kg = _raster(Q.buffer(g), 0, 0, kw, kh)
                kb = _raster(band(Q, dia), 0, 0, kw, kh)
                c1 = fftconvolve(occ, kg[::-1, ::-1], mode="valid")
                ok = c1 < 0.5
                if keep:
                    ok &= fftconvolve(kmask, kb[::-1, ::-1], mode="valid") < 0.5
                if not ok.any():
                    continue
                ii, jj = np.nonzero(ok)
                order = np.argsort(jj * 100000 + ii if spot == "x" else ii * 100000 + jj, kind="stable")   # left-most (or front-most) first
                for k in order[:300]:                                    # the raster is a filter; the exact check decides
                    if best is not None and ((jj[k], ii[k]) if spot == "x" else (ii[k], jj[k])) >= ((best[0], best[1]) if spot == "x" else (best[1], best[0])):
                        break
                    ox, oy = x0 + jj[k] * CELL, y0 + ii[k] * CELL
                    R = affinity.translate(Q, ox, oy)
                    if _exact_ok(R, Bm, placed_geo, defects, keep, gap, dia):
                        best = (jj[k], ii[k], ang, R, ox, oy, bx0, by0)
                        break
            if best is None:
                left.append(p)
                continue
            _, _, ang, R, ox, oy, bx0, by0 = best
            placed_geo.append(R)
            occ = np.maximum(occ, _raster(R.buffer(g), x0, y0, nx, ny))
            # the transform part -> board: rotate by ang about (0, 0), then move by (ox - bx0, oy - by0)
            placed.append(dict(id=p["id"], angle=ang, dx=round(ox - bx0, 6), dy=round(oy - by0, 6), poly=R))
        if not placed:
            if bd.get("repeat"):
                break                                                   # nothing fits even an empty sheet
            todo = left
            continue
        sheets.append(dict(board=bd, placements=placed, keepouts=keep, free=_free(B, Bm, placed_geo, defects, gap)))
        todo = left
        bi += 1
    return dict(sheets=sheets, unplaced=[p["id"] for p in todo])


def _exact_ok(R, Bm, placed, defects, keep, gap, dia):
    if not Bm.buffer(1e-6).contains(R):
        return False
    for q in placed:
        if R.distance(q) < gap - 1e-6:
            return False
    for d in defects:
        if R.distance(d) < gap / 2.0 - 1e-6:
            return False
    if keep:
        bnd = band(R, dia)
        for k in keep:
            if bnd.intersects(k):
                return False
    return True


def _free(B, Bm, placed, defects, gap):
    used = unary_union([p.buffer(gap / 2.0) for p in placed] + defects)
    return Bm.difference(used)


def offcuts(free_geom, min_w=2.0, min_l=6.0, n=3):
    """the biggest empty rectangles left on a board (axis-aligned, greedy) - the pieces worth keeping"""
    if free_geom.is_empty:
        return []
    x0, y0, x1, y1 = free_geom.bounds
    nx, ny = int(math.ceil((x1 - x0) / CELL)) + 1, int(math.ceil((y1 - y0) / CELL)) + 1
    m = _raster(free_geom, x0, y0, nx, ny, grow_cells=0) > 0.5
    m = m & (_raster(free_geom.buffer(-CELL), x0, y0, nx, ny, grow_cells=0) > 0.5)
    out = []
    for _ in range(n):
        r = _max_rect(m)
        if r is None:
            break
        i0, j0, i1, j1 = r
        w, l = (i1 - i0) * CELL, (j1 - j0) * CELL
        if min(w, l) < min_w or max(w, l) < min_l:
            break
        out.append(dict(x0=round(x0 + j0 * CELL, 3), y0=round(y0 + i0 * CELL, 3), l=round(l, 3), w=round(w, 3)))
        m[i0:i1, j0:j1] = False
    return out


def _max_rect(m):
    """largest all-True rectangle (i0, j0, i1, j1) by the histogram method"""
    ny, nx = m.shape
    h = np.zeros(nx, int)
    best, area = None, 0
    for i in range(ny):
        h = np.where(m[i], h + 1, 0)
        st = []
        for j in range(nx + 1):
            cur = h[j] if j < nx else 0
            start = j
            while st and st[-1][1] >= cur:
                s, hh = st.pop()
                a = hh * (j - s)
                if a > area:
                    area, best = a, (i - hh + 1, s, i + 1, j)
                start = s
            st.append((start, cur))
    return best


def keepouts_on_board(bed, board_xy, board_l, board_w, dia):
    """the bed's dog holes + VacuDog seals under a board placed with its front-left corner at board_xy (G54), in BOARD coords"""
    bx, by = board_xy
    out = []
    r = bed["dog_keepout_dia_in"] / 2.0
    for (x, y) in bed["dog_holes"]:
        if bx - 1 <= x <= bx + board_l + 1 and by - 1 <= y <= by + board_w + 1:
            out.append(Point(x - bx, y - by).buffer(r, quad_segs=16))
    s = bed["vacudog_seal_in"] / 2.0
    for (x, y) in bed["vacudogs"]:
        if bx <= x <= bx + board_l and by <= y <= by + board_w:
            out.append(box(x - bx - s, y - by - s, x - bx + s, y - by + s))
    for (x0, y0, x1, y1) in bed.get("mag_pockets", []):            # flush mag locks: no cut over their steel face
        if x1 >= bx and x0 <= bx + board_l and y1 >= by and y0 <= by + board_w:
            out.append(box(x0 - bx, y0 - by, x1 - bx, y1 - by))
    return out
