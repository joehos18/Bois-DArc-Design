"""CAM accuracy against Fusion (plan 7g): the same stock, the same simulator, two programs - the Fusion post and ours.

Both programs are cut into identical simulated wood (a height grid; every tool's real shape; G2/G3 arcs followed in the XY, XZ and YZ
planes, helical Z included) and the two finished surfaces are subtracted:
  max_dev / p99_dev   where the two surfaces differ (inches), over the stock
  ours_deeper         cells where OUR program cut deeper than Fusion's by more than the tolerance (a gouge, if Fusion's is right)
  ours_left           cells where we left wood Fusion removed (uncut)
  masso_min           CozyCheck's Masso time model for each program (read-only use of the shop's checker), and our/Fusion ratio
Pass (7g): deviation <= 0.001 in (joinery / flat) or 0.002 in (3D), no cell deeper, no cell left, time within 10 % or better.
Tools: from the program header - Fusion writes "(T13 D=0.125 CR=0. - ... FLAT END MILL)", "BALL END MILL", "TAPER=3.6DEG ... TAPERED
MILL"; our programs name a shop-catalog bit (CozyCheck's tool shapes, or the vector bits' V / tapered shapes CozyCheck does not know).
Results go to cam_accuracy.md, one row per program.

ONE simulator (10-18, M3 merge): this module absorbed M3's cozy/vector/refsim.py (now a thin shim over it):
  * flat end mills are cut as exact polygons (R2); every other shape is stamped EXACTLY - the profile at the true distance from each
    sampled centre (M3: snapping the centre to a cell made a ball's steep rim look like a 0.02 in gouge);
  * several programs can be cut in order into one stock (rough + finish + detail against Fusion's one file);
  * sections + Masso minutes per section (CozyCheck's own parser stops on Fusion's arc-heavy files);
  * compare() can also judge both programs against the DESIGN surface (gouge / wood left) - the numbers Joe asked to see beside the
    strict "within 0.002 of Fusion" rule."""
import math
import os
import re
import sys

import numpy as np

HEADER = re.compile(r"\(T(\d+)\s+D=([\d.]+)\s+CR=([\d.]+)(?:\s+TAPER=([\d.]+)DEG)?[^)]*?(FLAT END MILL|BALL END MILL|TAPERED MILL|BULL NOSE END MILL|CHAMFER MILL)?\)",
                    re.I)
COZYCHECK = r"/path/to/workspace\Claude\cozycheck"


class Tool:
    """a tool's profile: height of its surface above the tip at radius rho (inf outside the tool)"""

    def __init__(self, dia, cr=0.0, taper_deg=0.0, shank=None):
        self.r, self.cr, self.taper = dia / 2.0, min(cr, dia / 2.0), taper_deg
        self.rmax = max(self.r, shank or 0.0)

    def height(self, rho):
        rho = np.asarray(rho, dtype=float)
        h = np.full(rho.shape, np.inf)
        if self.taper > 0:                                            # tapered ball: a ball of radius cr, then a cone
            a = math.radians(self.taper)
            rt = self.cr * math.cos(a)
            zt = self.cr - self.cr * math.sin(a)
            ball = rho <= rt
            h[ball] = self.cr - np.sqrt(np.maximum(self.cr ** 2 - rho[ball] ** 2, 0))
            cone = (rho > rt) & (rho <= self.rmax)
            h[cone] = zt + (rho[cone] - rt) / math.tan(a)
            return h
        flat = self.r - self.cr
        h[rho <= flat] = 0.0
        tor = (rho > flat) & (rho <= self.r)
        h[tor] = self.cr - np.sqrt(np.maximum(self.cr ** 2 - (rho[tor] - flat) ** 2, 0))
        return h


def header_tools(path):
    tools = {}
    with open(path, encoding="utf-8", errors="replace") as f:
        for _, line in zip(range(400), f):
            m = HEADER.search(line)
            if m:
                t, d, cr, tp, kind = int(m.group(1)), float(m.group(2)), float(m.group(3)), float(m.group(4) or 0), (m.group(5) or "").upper()
                if "TAPER" in kind and tp > 0:
                    tools[t] = Tool(max(d, 2 * cr), cr, tp, shank=0.125)
                else:
                    tools[t] = Tool(d, cr)
    return tools


def _cc():
    from . import cozycheck_m4 as cc
    return cc


def catalog_tool(t):
    """our shop catalog through CozyCheck (read-only): relief shapes T1/T7/T8/T9, flat end mills for the rest"""
    cc = _cc()

    try:
        f, rmax = cc.tool_shape(t)
    except (ValueError, KeyError):                                    # V-bits etc.: the vector bit table
        from ..vector import bits as VB
        f, rmax = VB.profile_fn(t)

    class _T:
        pass
    o = _T()
    o.rmax = rmax
    o.height = lambda rho, f=f: np.asarray(f(np.asarray(rho, dtype=float)), dtype=float)
    return o


SECTION = re.compile(r"^\s*\((.*) - (.*)\)\s*$")


def moves(path, sections=False):
    """[(tool, kind, x, y, z, feed)] with arcs broken into short chords; kind 0 = rapid, 1 = cut (+ the section comment when sections)"""
    out, tool, mode, plane, feed = [], None, None, 17, 0.0
    pos = [0.0, 0.0, 1.0]
    absolute = True
    sec = ""
    with open(path, encoding="utf-8", errors="replace") as f:
        for raw in f:
            cm = SECTION.match(raw)
            if cm and not HEADER.search(raw):
                sec = cm.group(2)
            code = re.sub(r"\([^)]*\)", "", raw).strip().upper()
            if not code:
                continue
            code = re.sub(r"^N\d+\s*", "", code)
            mt = re.search(r"T(\d+)\s*M0?6\b", code)
            if mt:
                tool = int(mt.group(1))
                continue
            if code.startswith("G28"):
                continue
            for g in re.findall(r"\bG(\d+)", code):
                g = int(g)
                if g in (0, 1, 2, 3):
                    mode = g
                elif g in (17, 18, 19):
                    plane = g
                elif g == 90:
                    absolute = True
                elif g == 91:
                    absolute = False
            fm = re.search(r"F([\d.]+)", code)
            if fm:
                feed = float(fm.group(1))
            w = dict(re.findall(r"([XYZIJKR])(-?\d*\.?\d+)", code))
            if not any(k in w for k in "XYZ") or mode is None or not absolute:
                continue
            new = [float(w[k]) if k in w else pos[i] for i, k in enumerate("XYZ")]
            if mode in (2, 3):
                ax = {17: (0, 1, 2, "I", "J"), 18: (2, 0, 1, "K", "I"), 19: (1, 2, 0, "J", "K")}[plane]
                a, b, c, ka, kb = ax
                ca, cb = pos[a] + float(w.get(ka, 0)), pos[b] + float(w.get(kb, 0))
                r0 = math.hypot(pos[a] - ca, pos[b] - cb)
                t0, t1 = math.atan2(pos[b] - cb, pos[a] - ca), math.atan2(new[b] - cb, new[a] - ca)
                cw = mode == 2
                if plane == 18:
                    cw = not cw                                       # G18 looks at the XZ plane from +Y
                sweep = (t0 - t1) if cw else (t1 - t0)
                sweep %= 2 * math.pi
                if sweep < 1e-9 and math.hypot(new[a] - pos[a], new[b] - pos[b]) < 1e-9:
                    sweep = 2 * math.pi                               # a full circle
                n = max(2, int(abs(sweep) * r0 / 0.005) + 1)
                for k in range(1, n + 1):
                    s = k / n
                    th = t0 - sweep * s if cw else t0 + sweep * s
                    p = [0.0, 0.0, 0.0]
                    p[a], p[b] = ca + r0 * math.cos(th), cb + r0 * math.sin(th)
                    p[c] = pos[c] + (new[c] - pos[c]) * s
                    out.append((tool, 1, p[0], p[1], p[2], feed) + ((sec,) if sections else ()))
                pos = new
                continue
            out.append((tool, 0 if mode == 0 else 1, new[0], new[1], new[2], feed) + ((sec,) if sections else ()))
            pos = new
    return out


def simulate(path, stock, res=0.005, tools=None, shift=(0.0, 0.0), pad=0.5, S=None):
    """stock = dict(rect=[x0, y0, x1, y1], top, bottom) -> (X, Y, S, inside) the finished surface after the program; shift moves the
    program in XY first (two programs with different datums: ours sits 2 in off the fences, Fusion's zero is often the part corner).
    path may be a LIST of programs: they are cut in that order into the same wood (e.g. our rough + finish + detail)."""
    x0, y0, x1, y1 = stock["rect"]
    xs = np.arange(x0 - pad, x1 + pad + res / 2, res)
    ys = np.arange(y0 - pad, y1 + pad + res / 2, res)
    X, Y = np.meshgrid(xs, ys)
    inside = (X >= x0 - 1e-9) & (X <= x1 + 1e-9) & (Y >= y0 - 1e-9) & (Y <= y1 + 1e-9)
    if S is None:
        S = np.where(inside, stock["top"], stock["bottom"]).astype(np.float64)
    if isinstance(path, (list, tuple)):
        for p_ in path:
            simulate(p_, stock, res, tools, shift, pad, S)
        return X, Y, S, inside
    tools = dict(tools or {})
    tools.update(header_tools(path))
    mv = moves(path)
    prev, chain, ctool = None, None, None
    by_tool = {}                                                      # tool -> [chains of path points (a rapid ends a chain)]
    for (t, k, x, y, z, _) in mv:
        x, y = x + shift[0], y + shift[1]
        if k == 1 and t is not None and prev is not None:
            if chain is None or ctool != t:
                chain, ctool = [prev], t
                by_tool.setdefault(t, []).append(chain)
            chain.append((x, y, z))
        else:
            chain = None
        prev = (x, y, z)
    for t, chains in by_tool.items():                                 # cut tool by tool (the program's own order of tools)
        tool = tools.get(t) or catalog_tool(t)
        chains = [np.array(c, dtype=float) for c in chains]
        if getattr(tool, "cr", None) == 0.0 and not getattr(tool, "taper", 0):
            _flat_cut(S, xs[0], ys[0], res, chains, tool.r)           # flat end mill: exact polygons (fast)
            continue
        segs = []
        for c in chains:                                              # other shapes: stamped along the path every half cell
            if len(c) == 1:
                segs.append(c)
            for a_, b_ in zip(c[:-1], c[1:]):
                L = math.hypot(*(b_[:2] - a_[:2])) + abs(b_[2] - a_[2])
                s = np.linspace(0, 1, max(1, int(L / (res / 2))) + 1)[1:, None]
                segs.append(a_ + (b_ - a_) * s)
        _stamp_exact(S, xs, ys, res, np.vstack(segs), tool)
    return X, Y, S, inside


def _stamp_exact(S, xs, ys, res, P, tool):
    """every sampled centre: the tool profile at the TRUE distance to each cell nearby (no snapping); points closer than a quarter cell
    are merged, keeping the lowest"""
    n = int(math.ceil(tool.rmax / res)) + 1
    q = np.round(P[:, :2] / (res * 0.25)).astype(np.int64)
    key = q[:, 0] * 10_000_019 + q[:, 1]
    order = np.lexsort((P[:, 2], key))
    first = np.r_[True, key[order][1:] != key[order][:-1]]
    ny, nx = S.shape
    for x, y, z in P[order][first]:
        ii, jj = int(round((y - ys[0]) / res)), int(round((x - xs[0]) / res))
        a0, a1, b0, b1 = max(ii - n, 0), min(ii + n + 1, ny), max(jj - n, 0), min(jj + n + 1, nx)
        if a1 <= a0 or b1 <= b0:
            continue
        rho = np.hypot((ys[a0:a1] - y)[:, None], (xs[b0:b1] - x)[None, :])
        win = S[a0:a1, b0:b1]
        np.minimum(win, z + tool.height(rho), out=win)


def _flat_cut(S, x0, y0, res, segs, r):
    """a flat end mill: every stretch of path at one depth, buffered by the tool radius (shapely), filled into the grid at that
    depth (cv2) - exact to the grid; a ramp or helix is cut piece by piece at each piece's lower end (never shallower than real)"""
    import cv2
    from shapely.geometry import LineString, Point

    def fill(poly, z):
        polys = getattr(poly, "geoms", [poly])
        for pg in polys:
            if pg.is_empty:
                continue
            bx0, by0, bx1, by1 = pg.bounds
            j0, i0 = max(int((bx0 - x0) / res) - 1, 0), max(int((by0 - y0) / res) - 1, 0)
            j1, i1 = min(int((bx1 - x0) / res) + 2, S.shape[1]), min(int((by1 - y0) / res) + 2, S.shape[0])
            if j1 <= j0 or i1 <= i0:
                continue
            m = np.zeros((i1 - i0, j1 - j0), np.uint8)
            rings = [np.asarray(pg.exterior.coords)] + [np.asarray(h.coords) for h in pg.interiors]
            pts = [np.round(np.c_[(c[:, 0] - x0) / res - j0, (c[:, 1] - y0) / res - i0] * 16).astype(np.int32) for c in rings]
            cv2.fillPoly(m, pts[:1], 1, lineType=cv2.LINE_8, shift=4)
            if len(pts) > 1:
                cv2.fillPoly(m, pts[1:], 0, lineType=cv2.LINE_8, shift=4)
            sub = S[i0:i1, j0:j1]
            np.minimum(sub, np.where(m.astype(bool), z, np.inf), out=sub)

    for seg in segs:
        z = seg[:, 2]
        flat = np.r_[True, np.abs(np.diff(z)) < 1e-7]
        k = 0
        while k < len(seg):
            if k + 1 < len(seg) and flat[k + 1]:                     # a run at one depth
                e = k + 1
                while e + 1 < len(seg) and flat[e + 1]:
                    e += 1
                pts = seg[k:e + 1, :2]
                g = LineString(pts) if len(np.unique(pts, axis=0)) > 1 else Point(pts[0])
                fill(g.buffer(r, quad_segs=32), float(z[k]))
                k = e
            else:                                                     # a ramp piece
                if k + 1 < len(seg):
                    g = LineString(seg[k:k + 2, :2]) if np.any(seg[k, :2] != seg[k + 1, :2]) else Point(seg[k, :2])
                    fill(g.buffer(r, quad_segs=32), float(min(z[k], z[k + 1])))
                else:
                    fill(Point(seg[k, :2]).buffer(r, quad_segs=32), float(z[k]))
                k += 1


def section_minutes(path):
    """Masso minutes per section (the "(JOB - SECTION)" comments Fusion writes before each operation) + TOTAL"""
    cc = _cc()
    per = {}
    for (_, k, x, y, z, f, sec) in moves(path, sections=True):
        per.setdefault(sec or "program", []).append((k, x, y, z, f, 0))
    out = {k: round(cc.times(v)[1], 1) for k, v in per.items() if len(v) > 1}
    out["TOTAL"] = round(sum(out.values()), 1)
    return out


def masso_minutes(path):
    cc = _cc()
    # CozyCheck's Masso model on the arc-followed moves (its own parser reads an arc as one straight line, short on arc-heavy posts)
    return cc.times([(k, x, y, z, f, 0) for (_, k, x, y, z, f) in moves(path)])[1]


def _slack(So, Sf):
    """per cell, the smallest difference to the other surface within one cell sideways: a wall that sits a fraction of a cell
    apart (two programs sample a curve at different points) is not a full-depth error; anything wider than a cell still is"""
    best = np.abs(So - Sf)
    sgn = So - Sf
    for di in (-1, 0, 1):
        for dj in (-1, 0, 1):
            if di == dj == 0:
                continue
            sh = np.roll(np.roll(Sf, di, 0), dj, 1)
            d = So - sh
            better = np.abs(d) < best
            best = np.where(better, np.abs(d), best)
            sgn = np.where(better, d, sgn)
    return sgn


def _minutes(p, sections=None):
    """Masso minutes of a program (or a list), or of only its named sections (substring match)"""
    if isinstance(p, (list, tuple)):
        return sum(_minutes(q, sections) for q in p)
    if not sections:
        return masso_minutes(p)
    return sum(v for k, v in section_minutes(p).items() if k != "TOTAL" and any(s in k for s in sections))


def _name(p):
    return " + ".join(os.path.basename(q) for q in p) if isinstance(p, (list, tuple)) else os.path.basename(p)


def compare(fusion_nc, ours_nc, stock, res=0.001, tol=0.001, our_tools=None, ours_shift=(0.0, 0.0), target=None, mask=None,
            fusion_sections=None, slack=True):
    """res: the grid; one cell of sideways slack is allowed, so res must not be coarser than the tolerance.
    fusion_nc / ours_nc: a program or a list (cut in order). target: the DESIGN surface on the same grid (array, or f(X, Y)) - then both
    programs are also judged against it (design_*). mask: where to compare (array or f(X, Y); default the stock). fusion_sections: time
    only those sections of Fusion's file (when it also cuts other features)."""
    X, Y, Sf, inside = simulate(fusion_nc, stock, res)
    _, _, So, _ = simulate(ours_nc, stock, res, our_tools, shift=ours_shift)
    m = inside if mask is None else ((mask(X, Y) if callable(mask) else mask) & inside)
    D = (_slack(So, Sf) if slack else (So - Sf))[m]
    a = np.abs(D)
    tf, to = _minutes(fusion_nc, fusion_sections), _minutes(ours_nc)
    out = dict(fusion=_name(fusion_nc), ours=_name(ours_nc), res=res, tol=tol, cells=int(m.sum()),
               max_dev=round(float(a.max()), 5), p99_dev=round(float(np.percentile(a, 99)), 5),
               ours_deeper=int((D < -tol).sum()), ours_left=int((D > tol).sum()),
               fusion_masso_min=round(tf, 2), ours_masso_min=round(to, 2), time_ratio=round(to / tf, 3) if tf else None)
    out["pct_within_tol"] = round(float(np.mean(a <= tol) * 100), 2)
    out["pass"] = bool(out["max_dev"] <= tol and out["ours_deeper"] == 0 and out["ours_left"] == 0 and (out["time_ratio"] or 0) <= 1.10)
    if target is not None:
        T = target(X, Y) if callable(target) else target
        for nm, S_ in (("fusion", Sf), ("ours", So)):
            e = (S_ - T)[m]
            out[f"design_{nm}_gouge"] = round(float(max(0.0, -e.min())), 5)
            out[f"design_{nm}_mean_left"] = round(float(np.mean(np.maximum(e, 0))), 5)
            out[f"design_{nm}_p99_left"] = round(float(np.percentile(np.maximum(e, 0), 99)), 5)
    out["_surfaces"] = (X, Y, Sf, So, m)
    return out


def compare_surfaces(Sa, Sb, target, mask, tol=0.002):
    """how two cut surfaces differ (a - b) and how each sits on the target, inside mask (M3's old refsim.compare)"""
    d = (Sa - Sb)[mask]
    ea, eb = (Sa - target)[mask], (Sb - target)[mask]
    return dict(cells=int(mask.sum()), max_abs_diff_in=round(float(np.abs(d).max()), 4), mean_abs_diff_in=round(float(np.abs(d).mean()), 5),
                pct_within_tol=round(float(np.mean(np.abs(d) <= tol) * 100), 2),
                a_gouge_in=round(float(max(0.0, -ea.min())), 4), b_gouge_in=round(float(max(0.0, -eb.min())), 4),
                a_mean_left_in=round(float(np.mean(np.maximum(ea, 0))), 5), b_mean_left_in=round(float(np.mean(np.maximum(eb, 0))), 5))


def md_row(c, part=""):
    return (f"| {part} | {c['fusion']} | {c['ours']} | {c['max_dev']:.4f} | {c['p99_dev']:.4f} | {c['ours_deeper']} | {c['ours_left']} | "
            f"{c['fusion_masso_min']} / {c['ours_masso_min']} ({c['time_ratio']}) | {'PASS' if c['pass'] else 'FAIL'} |")


MD_HEADER = ("| Part | Fusion program | Cozy program | Max dev (in) | 99 % dev (in) | Cells deeper | Cells left | Masso min Fusion / Cozy "
             "(ratio) | Result |\n|---|---|---|---|---|---|---|---|---|")
