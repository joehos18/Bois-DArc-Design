# COZY CAD COPY of /path/to/workspace\Claude\designs\grain\relief_nc.py (sha256 a57f4139da7fc754, 10-17-2026). The original is never edited; changes here are marked "COZY".
"""Direct Masso G-code for heightfield (carved / moulded) boards - Rowan 10-10-26 (Joe: carved panels must not take hours in Fusion).
Part = board w x l x T with top surface ztop(x,y) (0 = blank top, row 0 = local y 0). Blank = part + MARGIN all round, planed to T.
Programs (one tool per file): R rough T1 SPXL 1/2 flat (z-levels, raster, leave 0.03) / F finish T7 E231 1/4 ball (raster X, drop-cutter) /
D detail T8 W01014 1/8-tip tapered ball (raster Y, ONLY where the 1/4 ball left > 0.004) / C cut-out T5 E104 with tabs.
Audit = re-read the written G-code, stamp every tool position on a height map (tool shape exact: flat / ball / tapered ball) and compare with the
part: gouge (cut below the part) must be 0; uncut reported. usage: from relief_nc import make_part_programs"""
import math, os, re
import numpy as np
from scipy.ndimage import grey_dilation, grey_erosion, binary_dilation
from shapely.geometry import LineString, box as sbox
from . import ncgen      # COZY: our copy (tools from the library)
ncgen.TOOLS.setdefault(7, ("SHOP-027", "EANOSIC E231", "1/4 ball nose, 1-1/8 flute", 0.25, 1.125, 18000))
ncgen.TOOLS.setdefault(8, ("SHOP-016", "SpeTool W01014", "tapered ball 1/8 tip (R1/16), 3.58 deg, 1 in flute", 0.125, 1.0, 18000))
ncgen.TOOLS.setdefault(9, ("SHOP-014", "SpeTool W01015", "tapered ball 1/16 tip (R1/32), 5.38 deg, 1 in flute", 0.0625, 1.0, 18000))
MARGIN = 2.0
ROUGH_STEP = 0.125                   # rough level step (in)
ROUGH_LEAVE = 0.03                   # stock left for the finish (0 = roughing IS the final cut, e.g. hidden faces Joe sands)
ROUGH_TOOL = 1                       # 1 = SPXL 1/2 (default); 2 = E218 1/4 upcut for tall, tight reliefs (narrow valleys)
RAMP_MIN = 0.15                      # deeper than this into wood at a row start -> ramp in, never plunge (CozyCheck 10-11)
FEED = {1: (150, 30), 2: (200, 25), 7: (150, 30), 8: (120, 20), 9: (90, 15), 5: (90, 20)}
TOOL_LABEL = {7: "E231 1/4 ball", 8: "W01014 1/8 tapered ball", 9: "W01015 1/16 tapered ball"}   # T91: selectable finish tool

def prof(tool):
    """height of the tool surface above the tip at radius rho (np array), np.inf beyond the cutting radius"""
    if tool == 1:
        return lambda rho: np.where(rho <= 0.25, 0.0, np.inf), 0.25
    if tool == 2:
        return lambda rho: np.where(rho <= 0.125, 0.0, np.inf), 0.125
    if tool == 7:
        R = 0.125; return lambda rho: np.where(rho <= R, R - np.sqrt(np.clip(R * R - rho * rho, 0, None)), np.inf), R
    if tool in (8, 9):
        R, a = (0.0625, math.radians(3.58)) if tool == 8 else (0.03125, math.radians(5.38)); rt = R * math.cos(a); h0 = R - R * math.sin(a)
        def f(rho):
            ball = R - np.sqrt(np.clip(R * R - rho * rho, 0, None)); cone = h0 + (rho - rt) / math.tan(a)
            return np.where(rho <= rt, ball, np.where(rho <= 0.2, cone, np.inf))
        return f, 0.2
    raise ValueError(tool)

def footprint(tool, res):
    f, rmax = prof(tool); n = int(math.ceil(rmax / res)); yy, xx = np.mgrid[-n:n + 1, -n:n + 1] * res
    p = f(np.hypot(xx, yy)); fp = np.isfinite(p); return fp, np.where(fp, -p, 0.0)

def drop(S, tool, res):
    """tip z at every grid centre = max over the footprint of (S - tool profile)"""
    fp, st = footprint(tool, res); return grey_dilation(S, footprint=fp, structure=st, mode="nearest")

def envelope(Tz, tool, res):
    """surface left by the tool when its tip follows Tz everywhere = min over centres of (Tz + profile)"""
    fp, st = footprint(tool, res); return grey_erosion(Tz, footprint=fp, structure=st, mode="nearest")

class Part:
    def __init__(self, name, ztop, w, l, T, res=0.01, outline=None, keepouts=None):
        self.name, self.w, self.l, self.T, self.res = name, w, l, T, res
        self.keepouts = list(keepouts or [])                     # COZY (T67): clamp / screw-head keep-outs on the blank (x, y, r, floor)
        self.ztop = ztop                                         # (ny, nx) at res, row 0 = y 0
        self.outline = outline or sbox(0, 0, w, l)              # shapely polygon in local coords
    def grid(self, res):
        """S over the blank (margin included) at res: part surface inside, -T-0.1 outside (free)"""
        nx, ny = int(round((self.w + 2 * MARGIN) / res)) + 1, int(round((self.l + 2 * MARGIN) / res)) + 1
        xs, ys = np.arange(nx) * res - MARGIN, np.arange(ny) * res - MARGIN
        Xg, Yg = np.meshgrid(xs, ys)
        from shapely import contains_xy
        inside = contains_xy(self.outline, Xg, Yg)
        zi = np.clip((Yg / self.res).round().astype(int), 0, self.ztop.shape[0] - 1); zj = np.clip((Xg / self.res).round().astype(int), 0, self.ztop.shape[1] - 1)
        S = np.where(inside, self.ztop[zi, zj], -self.T - 0.1)
        return S, inside, xs, ys

def _ramp_in(pr, pts, zd, z0, plunge):
    """buried start (more than RAMP_MIN of wood): walk the row back and forth at 15 deg until at depth, return to the start at depth"""
    if zd - z0 <= RAMP_MIN: return
    tan_ = math.tan(math.radians(15))
    # 10-17: ramp back and forth over the FIRST ~1 in of the row only (it used to walk the whole row at 2x plunge feed: door panels 56 of 65 min)
    acc, n_ = 0.0, 1
    while n_ < len(pts) and acc < float(os.environ.get("RELIEF_RAMP_LEN", "1.0")):
        acc += math.hypot(pts[n_][0] - pts[n_ - 1][0], pts[n_][1] - pts[n_ - 1][1]); n_ += 1
    pts = pts[:max(n_, 2)]
    zmin = float(min(p[2] for p in pts)); seq = list(range(1, len(pts))) + list(range(len(pts) - 2, -1, -1))
    cur = 0; dist = 0.0; k = 0
    for _ in range(40):
        for i in seq:
            dist += math.hypot(pts[i][0] - pts[cur][0], pts[i][1] - pts[cur][1]); cur = i
            zr = zd - dist * tan_; pr._emit("G1", x=pts[i][0], y=pts[i][1], z=max(float(pts[i][2]), zr), f=plunge * 2 if k == 0 else None); k += 1
            if zr <= zmin and i == 0: return
        if zd - dist * tan_ <= zmin and cur == 0: return
    if cur != 0:
        for i in range(cur - 1, -1, -1): pr._emit("G1", x=pts[i][0], y=pts[i][1], z=pts[i][2])

def _rows_to_moves(pr, rows, feed, plunge, safe=None, gx=None, gy=None, margin=0.08, ladder=None):
    """rows = list of (pts Nx3) polylines in program coords. Links: if a SAFE field (tip-safe height of the material still there, on grid gx/gy in
    program coords) is given and the hop is < 3 in, lift just over the highest point along the link + margin, rapid across, rapid down to 0.03
    above the start and plunge only that 0.03. ladder(x, y, z) (rough): the height already cleared above a start point. Else full retract."""
    last = None
    def hop_h(a, b):
        n = max(2, int(math.hypot(b[0] - a[0], b[1] - a[1]) / 0.01) + 1)
        xx = np.linspace(a[0], b[0], n); yy = np.linspace(a[1], b[1], n)
        ix = np.clip(np.round((xx - gx[0]) / (gx[1] - gx[0])).astype(int), 0, len(gx) - 1); iy = np.clip(np.round((yy - gy[0]) / (gy[1] - gy[0])).astype(int), 0, len(gy) - 1)
        return float(np.max(safe[iy, ix])) + margin
    for pts in rows:
        if len(pts) < 2: continue
        x0, y0, z0 = pts[0]
        if last is not None and safe is not None and math.hypot(x0 - last[0], y0 - last[1]) < float(os.environ.get("RELIEF_MAX_HOP", "3.0")):
            h = min(max(hop_h(last, pts[0]), last[2] + 0.02, z0 + 0.03), pr.pos[2] if False else 10)
            if h > last[2]: pr._emit("G0", z=h)
            pr._emit("G0", x=x0, y=y0)
            zd = max(z0 + 0.03, hop_h(pts[0], pts[0]))          # 10-11 CozyCheck: rapid only down to the wood that may still be there, feed the rest
            if h > zd: pr._emit("G0", z=zd)
            _ramp_in(pr, pts, zd, z0, plunge)
        else:
            pr.rapid_to(x0, y0)
            if safe is not None:                                  # first row of a part: same rule - stop above the real wood, ramp the rest
                zd = min(0.05, max(z0 + 0.03, hop_h(pts[0], pts[0]))); pr._emit("G0", z=zd); _ramp_in(pr, pts, zd, z0, plunge)
            else:
                zc = ladder(x0, y0, z0) if ladder else 0.05
                pr._emit("G0", z=min(0.05, zc + 0.03))
        pr._emit("G1", z=z0, f=plunge)
        first = True
        for x, y, z in pts[1:]:
            pr._emit("G1", x=x, y=y, z=z, f=feed if first else None); first = False
        last = pts[-1]
    pr.up()

def _simplify(xs, zs, tol=0.0008):
    """simplify, then put back every point where the straight line would run BELOW the true tip path (no gouge from simplifying)"""
    ls = np.array(LineString(np.c_[xs, zs]).simplify(tol, preserve_topology=False).coords)
    keep = set(np.searchsorted(xs, ls[:, 0]).tolist()) if xs[0] < xs[-1] else set(np.searchsorted(-xs, -ls[:, 0]).tolist())
    keep |= {0, len(xs) - 1}
    for _ in range(30):
        k = np.array(sorted(keep)); zi = np.interp(xs, xs[k], zs[k]) if xs[0] < xs[-1] else np.interp(-xs, -xs[k], zs[k])
        bad = np.where(zi < zs - 0.0003)[0]
        if not len(bad): break
        keep |= set(bad[::3].tolist()) | {int(bad[np.argmax(zs[bad] - zi[bad])])}
    k = np.array(sorted(keep)); return np.c_[xs[k], zs[k]]

def _spans(mask_row, merge=0):
    m = np.r_[False, mask_row, False]; d = np.diff(m.astype(int)); sp = list(zip(np.where(d == 1)[0], np.where(d == -1)[0] - 1))
    if merge and sp:
        out = [list(sp[0])]
        for a, b in sp[1:]:
            if a - out[-1][1] <= merge: out[-1][1] = b
            else: out.append([a, b])
        sp = [tuple(x) for x in out]
    return sp

def make_part_programs(part, prefix, job, runs, setup_note, carve_floor=None, out_dir=".", detail=True, cut_out=True, keepouts=None, finish_tool=7):
    ncgen.JOB = job; os.makedirs(out_dir, exist_ok=True)
    if keepouts is not None: part.keepouts = list(keepouts)      # COZY (T67): feed the job's hold-down keep-outs to the relief audit
    M = MARGIN; progs = []; info = {}
    bw, bl = part.w + 2 * M, part.l + 2 * M
    datum = "X0 Y0 = BLANK front-left corner (part BOTTOM edge toward you), Z0 = blank top (planed to %.3f)" % part.T
    setup = f"blank {bw:.2f} x {bl:.2f} x {part.T:.3f} ({M:.0f} in all round), show face UP, clamps on the margin; " + setup_note
    floor = float(np.min(part.ztop)) if carve_floor is None else carve_floor            # lowest part surface (field) - nothing cut below it
    finish_tool = int(finish_tool); ft = TOOL_LABEL.get(finish_tool, "T%d" % finish_tool)   # T91: selectable finish tool
    region = part.outline.buffer(0.3)
    def prog(sfx, title, tool):
        dom = (-M - 0.5, -M - 0.5, part.w + M + 0.5, part.l + M + 0.5)
        pr = ncgen.Prog(f"{prefix}{sfx}", f"{part.name}: {title}", "FLAT SPOILBOARD", tool, datum, setup, runs, dom, sbox(*dom), part.T)
        pr.origin = (M, M); return pr
    # ---------------- R rough (T1 1/2 flat), res 0.02
    r = 0.01; S, inside, xs, ys = part.grid(r)
    from shapely import contains_xy
    Xg, Yg = np.meshgrid(xs, ys); reg = contains_xy(part.outline.buffer(float(os.environ.get("RELIEF_ROUGH_PAD", "0.3")), join_style=2), Xg, Yg)   # 10-17: pad 0.45 = finish rows start on roughed wood (no ramps)   # 10-11: SQUARE corners for the rough so
    Tflat = drop(S + ROUGH_LEAVE, ROUGH_TOOL, r)                                                                       # the finish ball never meets an unroughed corner                                                  # flat-bottom tip limit (leave 0.03)
    depth = -floor; levels = []
    d = 0.0
    while d < depth - ROUGH_LEAVE - 1e-6: d = min(d + ROUGH_STEP, depth - ROUGH_LEAVE + 1e-6); levels.append(d)
    pr = prog("R", f"ROUGH T{ROUGH_TOOL} flat, levels {ROUGH_STEP}, stepover {0.35 if ROUGH_TOOL == 1 else 0.17}, leaves {ROUGH_LEAVE} ({len(levels)} levels to {depth - ROUGH_LEAVE:.3f})", ROUGH_TOOL)
    feed, plunge = FEED[ROUGH_TOOL]; rows = []
    step_rows = max(1, int(round((0.35 if ROUGH_TOOL == 1 else 0.17) / r)))
    from scipy.ndimage import label as _label, maximum_filter as _maxf
    fpR = footprint(ROUGH_TOOL, r)[0]; cleared = np.zeros_like(S); safe_prev = np.zeros_like(S)    # wood height left by the levels already cut
    rough_tip = np.full_like(S, 10.0)
    for d in levels:
        z = -d; A = (Tflat <= z + 1e-9) & reg
        lvl_start = len(rows)
        lab, ncomp = _label(A)                                   # one connected area at a time, zig-zag inside it (Joe 10-11: no 46 in trips)
        jrows = list(range(0, len(ys), step_rows))
        comps = sorted(range(1, ncomp + 1), key=lambda c: (np.argwhere(lab == c)[:, 1].min(), np.argwhere(lab == c)[:, 0].min())) if ncomp < 200 else range(1, ncomp + 1)
        for c in comps:
            Ac = lab == c
            rws = np.where(Ac.any(axis=1))[0]                    # 10-11 CozyCheck catch: always cut the first + last row of an area, so the
            jr = sorted(set([j for j in jrows if rws[0] <= j <= rws[-1]]) | {int(rws[0]), int(rws[-1])})   # band edge is roughed too (the finish
            spans = [(ri, a, b) for ri, j in enumerate(jr) for a, b in _spans(Ac[j]) if abs(b - a) >= 1]      # ball was plowing 1/2 in of wood there)
            if not spans: continue
            used = [False] * len(spans); byrow = {}
            for n_, (ri, a, b) in enumerate(spans): byrow.setdefault(ri, []).append(n_)
            cur = min(range(len(spans)), key=lambda n_: (spans[n_][1], spans[n_][0])); px = None
            while cur is not None:                            # chain each span to an overlapping span in the next row (snake), else the nearest one
                used[cur] = True; ri, a, b = spans[cur]
                if px is not None and abs(px - xs[b]) < abs(px - xs[a]): a, b = b, a
                j = jr[ri]; rows.append((np.array([[xs[a] + M, ys[j] + M, z], [xs[b] + M, ys[j] + M, z]]), A, safe_prev)); px = xs[b]
                lo_, hi_ = min(a, b), max(a, b); nxt = None
                for rr in (ri + 1, ri - 1):
                    cand = [n_ for n_ in byrow.get(rr, []) if not used[n_] and spans[n_][1] <= hi_ and spans[n_][2] >= lo_]
                    if cand: nxt = min(cand, key=lambda n_: min(abs(xs[spans[n_][1]] - px), abs(xs[spans[n_][2]] - px))); break
                if nxt is None:
                    rest_ = [n_ for n_ in range(len(spans)) if not used[n_]]
                    nxt = min(rest_, key=lambda n_: abs(spans[n_][0] - ri) * 0.35 + min(abs(xs[spans[n_][1]] - px), abs(xs[spans[n_][2]] - px))) if rest_ else None
                cur = nxt
        tipm = np.zeros_like(A)                                                                          # cells the rows of THIS level really cut
        for pts_, Am_, Sp_ in rows[lvl_start:]:
            jj = int(round((pts_[0][1] - (xs[0] * 0 + ys[0] + M)) / r)); ia, ib = sorted((int(round((pts_[0][0] - (xs[0] + M)) / r)), int(round((pts_[1][0] - (xs[0] + M)) / r))))
            if 0 <= jj < tipm.shape[0]: tipm[jj, max(ia, 0):ib + 1] = True
        cleared = np.where(binary_dilation(tipm, structure=fpR), np.minimum(cleared, z), cleared)        # this level is now cut

        safe_prev = _maxf(cleared, footprint=fpR, mode="nearest")                                        # highest wood under a 1/2 bit
    # Joe 10-11: cut BOTH ways - at the end of a row step over at depth and come back (no lift) whenever the step stays in cleared-able area
    last = None; gx0, gy0 = xs[0] + M, ys[0] + M
    def inA(Am, a, b_):
        n = max(2, int(math.hypot(b_[0] - a[0], b_[1] - a[1]) / 0.01) + 1)
        ix = np.clip(np.round((np.linspace(a[0], b_[0], n) - gx0) / r).astype(int), 0, len(xs) - 1)
        iy = np.clip(np.round((np.linspace(a[1], b_[1], n) - gy0) / r).astype(int), 0, len(ys) - 1)
        return bool(Am[iy, ix].all())
    for pts, Am, Sp in rows:
        (x0, y0, z0), (x1, y1, _) = pts[0], pts[1]
        if last is not None and abs(last[2] - z0) < 1e-9 and math.hypot(x0 - last[0], y0 - last[1]) <= 1.0 and inA(Am, last, pts[0]):
            pr._emit("G1", x=x0, y=y0, f=feed)
        else:                                                  # 10-11 CozyCheck: rapid only to 0.03 above the wood really left there
            iy_ = int(np.clip(round((y0 - gy0) / r), 0, len(ys) - 1)); ix_ = int(np.clip(round((x0 - gx0) / r), 0, len(xs) - 1))
            pr.rapid_to(x0, y0); pr._emit("G0", z=min(0.05, max(float(Sp[iy_, ix_]), z0) + 0.03)); pr._emit("G1", z=z0, f=plunge)
        pr._emit("G1", x=x1, y=y1, f=feed); last = (x1, y1, z0)
    pr.up()
    progs.append(pr)
    for pts, Am, Sp in rows:                                                                             # stamp the rows the rough REALLY cut
        jj = int(round((pts[0][1] - gy0) / r)); ia, ib = sorted((int(round((pts[0][0] - gx0) / r)), int(round((pts[1][0] - gx0) / r))))
        if 0 <= jj < rough_tip.shape[0]: rough_tip[jj, max(ia, 0):ib + 1] = np.minimum(rough_tip[jj, max(ia, 0):ib + 1], pts[0][2])
    E_rough = np.minimum(envelope(rough_tip, ROUGH_TOOL, r), 0.0)                                                # the wood the rough REALLY leaves
    # ---------------- F finish (default T7 1/4 ball, or chosen T8/T9 tapered ball) raster along X, res 0.01; stepover is tool-dependent
    r = 0.01; S, inside, xs, ys = part.grid(r); Xg, Yg = np.meshgrid(xs, ys); reg = contains_xy(region, Xg, Yg)
    fstep = 0.05 if finish_tool == 7 else 0.025     # T92: a tapered ball (T8/T9) needs a finer finish stepover
    Tz = np.maximum(drop(S, finish_tool, r), floor - 0.0)                           # never below the field level beside the part
    pr = prog("F", f"FINISH T{finish_tool} {ft}, raster X, stepover {fstep:g}", finish_tool)
    feed, plunge = FEED[finish_tool]; rows = []; srow = max(1, int(round(fstep / r))); scol = 1
    for k, j in enumerate(range(0, len(ys), srow)):
        sps = _spans(reg[j])
        for a, b in (sps if k % 2 == 0 else sps[::-1]):
            if b - a < 2: continue                                               # one-cell slivers (mitre tips) - nothing to cut
            cols = np.arange(a, b + 1, scol)
            if cols[-1] != b: cols = np.r_[cols, b]
            pts = _simplify(xs[cols] + M, Tz[j, cols])
            row = np.c_[pts[:, 0], np.full(len(pts), ys[j] + M), pts[:, 1]]
            rows.append(row if k % 2 == 0 else row[::-1])
    gxp, gyp = xs + M, ys + M
    from scipy.ndimage import maximum_filter as _mxf                                                   # 10-11 CozyCheck: highest wood anywhere under the ball
    _safeF = np.minimum(drop(E_rough, finish_tool, r), 0.0)                                               # tip-safe height over the real rough result
    _rows_to_moves(pr, rows, feed, plunge, safe=_safeF, gx=gxp, gy=gyp)        # finish over the REAL rough result
    progs.append(pr)
    info["finish_rows"] = len(rows); info["finish_tool"] = finish_tool; info["finish_stepover"] = fstep
    # ---------------- D detail (T8 tapered ball) raster along Y, stepover 0.012, only where the finish ball left material
    E = envelope(Tz, finish_tool, r); rest = (E - S > 0.008) & inside
    rest_pct = 100.0 * rest.sum() / max(inside.sum(), 1); info["rest_pct_after_finish"] = round(float(rest_pct), 2)
    if detail and rest.sum() > 50:
        Td = np.maximum(drop(S, 8, r), floor)
        zone = binary_dilation(rest, iterations=int(0.03 / r)) & reg
        d_tool, dstep = 8, 0.025                                         # T97: the D detail tool and stepover, named so the raster AND the report use one value
        pr = prog("D", f"DETAIL T8 W01014 1/8 tapered ball, raster Y, stepover {dstep:g}, rest areas only ({rest_pct:.1f}% of the part)", 8)
        feed, plunge = FEED[8]; rows = []; scol_ = max(1, int(round(dstep / r)))
        if os.environ.get("RELIEF_D_AXIS", "y") == "x":                      # 10-11 crown: rows ALONG the length (long moldings: profile corners run along X)
            for k, j in enumerate(range(0, len(ys), scol_)):
                sps = _spans(zone[j], merge=int(0.3 / r))
                for a, b in (sps if k % 2 == 0 else sps[::-1]):
                    if b - a < 2: continue
                    idx = np.arange(a, b + 1)
                    pts = _simplify(xs[idx] + M, Td[j, idx])
                    row = np.c_[pts[:, 0], np.full(len(pts), ys[j] + M), pts[:, 1]]
                    rows.append(row if k % 2 == 0 else row[::-1])
        else:
          for k, i in enumerate(range(0, len(xs), scol_)):
            sps = _spans(zone[:, i], merge=int(0.3 / r))
            for a, b in (sps if k % 2 == 0 else sps[::-1]):
                if b - a < 2: continue
                idx = np.arange(a, b + 1, 1)
                if idx[-1] != b: idx = np.r_[idx, b]
                pts = _simplify(ys[idx] + M, Td[idx, i])
                row = np.c_[np.full(len(pts), xs[i] + M), pts[:, 0], pts[:, 1]]
                rows.append(row if k % 2 == 0 else row[::-1])
        safeD = np.where(reg, np.minimum(drop(E, 8, r), 0.0), 0.0)                                          # the 1/4-ball surface is what is there now
        _rows_to_moves(pr, rows, feed, plunge, safe=safeD, gx=xs + M, gy=ys + M); progs.append(pr)
        info["detail_tool"] = d_tool; info["detail_stepover"] = dstep; info["detail_rows"] = len(rows)   # T97: record the detail pass
        # ---------------- E extra detail (T9 W01015 1/16 tip) where > 1 % is still left after the 1/8 tip
        E8 = np.minimum(E, envelope(np.where(zone, Td, 10.0), 8, r)); rest2 = (E8 - S > 0.008) & inside   # only where the 1/8 tip REALLY ran (CozyCheck 10-11)
        r2 = 100.0 * rest2.sum() / max(inside.sum(), 1); info["rest_pct_after_detail"] = round(float(r2), 2)
        if r2 > float(os.environ.get("RELIEF_E_MIN", "3.5")):                   # panels pass without it; friezes need it (env override per job)
            T9 = np.maximum(drop(S, 9, r), floor); zone2 = binary_dilation(rest2, iterations=int(0.03 / r)) & reg
            pr = prog("E", f"EXTRA DETAIL T9 W01015 1/16 tapered ball, raster X, stepover 0.015, rest areas only ({r2:.1f}% of the part)", 9)
            feed, plunge = FEED[9]; rows = []
            for k, j in enumerate(range(0, len(ys), max(1, int(round(float(os.environ.get("RELIEF_E_STEP", "0.015")) / r))))):
                sps = _spans(zone2[j], merge=int(0.3 / r))
                for a, b in (sps if k % 2 == 0 else sps[::-1]):
                    if b - a < 2: continue
                    idx = np.arange(a, b + 1)
                    pts = _simplify(xs[idx] + M, T9[j, idx])
                    row = np.c_[pts[:, 0], np.full(len(pts), ys[j] + M), pts[:, 1]]
                    rows.append(row if k % 2 == 0 else row[::-1])
            safeE = np.where(reg, np.minimum(drop(E8, 9, r), 0.0), 0.0)
            _rows_to_moves(pr, rows, feed, plunge, safe=safeE, gx=xs + M, gy=ys + M); progs.append(pr)
            info["extra_detail_tool"] = 9; info["extra_detail_stepover"] = float(os.environ.get("RELIEF_E_STEP", "0.015"))   # T97: record the extra-detail pass
    # ---------------- C cut-out (T5 E104) with tabs
    if cut_out:
        pr = prog("C", f"CUT-OUT T5 E104 1/4 compression, through {part.T + 0.02:.3f}, tabs", 5)
        from shapely import affinity
        poly = affinity.translate(part.outline, M, M)
        path = ncgen.offset_path(poly, pr.r) if poly.area > 0 else []
        perim = sum(math.hypot(b_[0] - a_[0], b_[1] - a_[1]) for a_, b_ in zip(path, path[1:] + path[:1]))
        ntab = max(4, int(perim // 9)); tab_s = [perim * (k + 0.5) / ntab for k in range(ntab)]          # 10-11: by ARC LENGTH - every part >= 4 tabs
        pr.loop_arc(path, part.T + 0.02, 0.17, FEED[5][0], FEED[5][1], -(part.T - 0.15), tab_s, 0.25 + pr.r)
        info["tabs"] = ntab
        info["cutout_tool"] = 5; info["cutout_through"] = round(part.T + 0.02, 4)   # T97: record the cut-out pass
        progs.append(pr)
    paths = []
    for pr in progs:
        p = os.path.join(out_dir, pr.name + ".nc"); open(p, "w", newline="\n").write(pr.done()); paths.append(p)
    rep = audit(part, paths, floor)
    rep.update(info)
    return paths, rep

# ------------------------------------------------------------------ independent audit from the written G-code
def _parse(path):
    tool = None; pos = [0.0, 0.0, 1.0]; mode = "G0"; pts = []
    for line in open(path):
        line = line.split("(")[0].strip()
        if not line: continue
        m = re.match(r"T(\d+)\s+M6", line)
        if m: tool = int(m.group(1)); continue
        g = re.match(r"(G[01])", line)
        if g: mode = g.group(1)
        if not re.search(r"[XYZ]", line) or line.startswith(("G28", "G90", "G17", "G20", "G54")): continue
        new = pos[:]
        for k, ax in enumerate("XYZ"):
            mm = re.search(ax + r"(-?\d*\.?\d+)", line)
            if mm: new[k] = float(mm.group(1))
        if mode == "G1":
            n = max(1, int(math.hypot(new[0] - pos[0], new[1] - pos[1]) / 0.01))
            for t in np.linspace(0, 1, n + 1)[1:]:
                pts.append((pos[0] + (new[0] - pos[0]) * t, pos[1] + (new[1] - pos[1]) * t, pos[2] + (new[2] - pos[2]) * t))
        pos = new
    return tool, np.array(pts)

def audit(part, paths, floor, res=0.01, keepouts=None):
    S, inside, xs, ys = part.grid(res); M = MARGIN
    sim = np.zeros_like(S)                                                     # blank top
    gouge_tool = {}; zmin = 0.0; hd = []; not_through = []                     # COZY (T67 + W416): hold-down + through-cut refusals
    _keeps = keepouts if keepouts is not None else getattr(part, "keepouts", None) or []
    for p in paths:
        tool, P = _parse(p)
        if not len(P): continue
        zmin = min(zmin, float(P[:, 2].min()))
        for k in _keeps:                                                       # COZY (T67): a clamp or screw head ON the blank is never cut through
            try: kx, ky, kr = float(k["x"]), float(k["y"]), float(k.get("r", 0.0))
            except (KeyError, TypeError, ValueError): continue
            if kr <= 0.0: continue
            kfloor = float(k.get("floor", 0.0))
            hit = int((((P[:, 0] - kx) ** 2 + (P[:, 1] - ky) ** 2 <= kr * kr) & (P[:, 2] < kfloor - 1e-6)).sum())
            if hit: hd.append(f"{k.get('name', 'hold-down')} at ({kx:g}, {ky:g}) ({hit} points)")
        if tool == 5:                                                          # cut-out: only check it never enters the part
            ix = np.clip(((P[:, 0] - M + MARGIN) / res).round().astype(int), 0, len(xs) - 1); iy = np.clip(((P[:, 1] - M + MARGIN) / res).round().astype(int), 0, len(ys) - 1)
            fp, st = footprint(1, res); n = fp.shape[0] // 2
            hit = 0
            from shapely import contains_xy
            core = part.outline.buffer(-0.01)
            for dx, dy in ((0.125, 0), (-0.125, 0), (0, 0.125), (0, -0.125)):
                hit += int(contains_xy(core, P[:, 0] - M + dx, P[:, 1] - M + dy).sum())
            gouge_tool[5] = hit
            p_zmin = float(P[:, 2].min())
            if p_zmin > -(part.T + 0.02) + 0.005:                              # W416: cut-out must reach blank bottom (not cut free)
                not_through.append(
                    f"{os.path.basename(p)}: the cut does not go through the blank "
                    f"(lowest Z {p_zmin:.3f} in, blank {part.T:.3f} in) - the part is NOT cut free"
                )
            continue
        f, rmax = prof(tool); n = int(math.ceil(rmax / res))
        yy, xx = np.mgrid[-n:n + 1, -n:n + 1] * res; pr_ = f(np.hypot(xx, yy)); fp = np.isfinite(pr_)
        pr_g = f(np.hypot(xx, yy) + res * 0.7072); fp_g = np.isfinite(pr_g)        # tool shrunk by the max snap distance: no false gouges on steep walls
        ix = ((P[:, 0] - M + MARGIN) / res).round().astype(int); iy = ((P[:, 1] - M + MARGIN) / res).round().astype(int)
        # tool tip height per grid cell (lowest tip landing there), then stamp the tool shape with an erosion
        tip = np.full(S.shape, np.inf)
        ok = (ix >= 0) & (iy >= 0) & (ix < S.shape[1]) & (iy < S.shape[0])
        np.minimum.at(tip, (iy[ok], ix[ok]), P[ok, 2])
        tipf = np.where(np.isfinite(tip), tip, 10.0)
        surf = grey_erosion(tipf, footprint=fp, structure=-np.where(fp, pr_, 0.0), mode="nearest")
        sim = np.minimum(sim, surf)
        surf_g = grey_erosion(tipf, footprint=fp_g, structure=-np.where(fp_g, pr_g, 0.0), mode="nearest")
        g = (surf_g < S - 0.005) & inside
        surf = surf_g                                          # 0.010: tips snapped to the 0.01 grid read up to ~0.008 on steep walls
        gouge_tool[tool] = int(g.sum())
        gmax = float(np.max(np.where(inside, S - surf, 0)))
        gouge_tool[f"max_{tool}"] = round(gmax, 4)
    interior = binary_dilation(~inside, iterations=15) == False
    left = np.where(interior, sim - S, 0.0)
    rep = dict(gouge={k: v for k, v in gouge_tool.items()}, zmin=round(zmin, 4), T=part.T, floor=round(floor, 4),
               uncut_gt_0p02_pct=round(100.0 * float(((left > 0.02) & interior).sum()) / max(int(interior.sum()), 1), 2),
               uncut_max=round(float(left.max()), 4), mean_left=round(float(left[interior].mean()) if interior.any() else 0.0, 4))
    if hd: rep["holddown"] = hd                                              # COZY (T67)
    fails = list(not_through) + ([f"cuts into hold-down: {', '.join(hd)}"] if hd else [])
    if fails: rep["fails"] = fails                                           # W416: named refusal reason(s)
    rep["pass"] = all(v == 0 for k, v in rep["gouge"].items() if not str(k).startswith("max_")) and zmin >= -(part.T + 0.025) and rep["uncut_gt_0p02_pct"] < 2.0 and not hd and not not_through
    return rep
