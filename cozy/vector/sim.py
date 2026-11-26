"""Our own audit for vector programs: read the WRITTEN .nc back, cut a heightfield with the real bit shape, and compare it with what the
op is supposed to make. Independent of CozyCheck (which runs after us and must pass too).

  gouge   wood removed where it must stay (the part outside a profile, the wall of a pocket, beyond a V-carve's edge) or below the
          op's floor                                          -> FAIL above GOUGE_TOL
  uncut   wood left where the op should have removed it (pocket floor, V-carve surface), corners a round bit cannot reach excluded
          -> FAIL above the op's uncut limit
  moves   every rapid above the stock top (CLEAR), no plunge deeper than the bit's peck limit into fresh wood, nothing below the
          through-cut floor (stock bottom - 0.035), straight lines only"""
import math
import re

import numpy as np
from shapely import contains_xy

from ..post.redline import g53_kind
from . import bits as B
from . import geom as G

GOUGE_TOL = 0.003
# COZY (Dory T50, S2-2): stand-in tip-to-nut stand-off for a V / tapered bit (no measured stand-off)
V_STICK_STANDIN = 1.0
NUT_EXTRA = 0.25


def read_nc(path):
    """(tool, moves [(kind 0/1, x, y, z, line)]) from our own programs (absolute, inch, G0/G1)"""
    tool, mode, pos, moves = None, None, [None, None, None], []
    with open(path, encoding="ascii") as fh:
        text = fh.read()
    for n, raw in enumerate(text.splitlines(), 1):
        code = re.sub(r"\([^)]*\)", "", raw).strip().upper()
        if not code:
            continue
        m = re.search(r"T(\d+)\s*M0?6", code)
        if m:
            tool = int(m.group(1))
            continue
        if code.startswith(("G28", "G4", "G90", "G20", "G54", "S", "M")):
            continue
        k53 = g53_kind(code)                                      # TASK_011: Tango's "G53 G0 Z0." = Z to the MACHINE top, above
        if k53 == "other":                                        # every work Z - not a G0 to the blank top. Any other G53
            raise ValueError(f"line {n}: {code} - a G53 machine-coordinate move our audit cannot place on the blank")   # refused
        if k53 == "retract":
            continue
        g = re.findall(r"\bG0?([0-3])\b", code)
        if g:
            mode = int(g[-1])
            if mode in (2, 3):
                raise ValueError(f"line {n}: arc - our vector programs are straight lines only")
        c = dict(re.findall(r"([XYZ])(-?\d*\.?\d+)", code))
        if not c:
            continue
        pos = [float(c[k]) if k in c else pos[i] for i, k in enumerate("XYZ")]
        moves.append((mode, pos[0], pos[1], pos[2], n))
    return tool, moves


STRIP_MIN = 8             # samples: a straight move shorter than this cuts whole windows (setting a strip up costs about that much)
STRIP_CHUNK = 400_000     # cells cut in one go by Field._cut_cells
V_STEEP = 0.95            # a V-bit on a move steeper than this (rise x the tan of its half angle): whole windows


def _reach_along(b, r, g):
    """on a straight move sampled every `sp`, how far ALONG it the sample that leaves a cell lowest can lie from that cell: (a length,
    a count of sp) - or None when it can be anywhere under the bit (whole windows). g = the move's rise per inch.

    The bit's surface over a cell, sample after sample along the move, is a bowl (every bit's profile here rises with the radius, and
    curves up); the lowest sample is one of the two next to the bowl's bottom.
      level move, any bit: the bottom is where the move passes the cell - the NEAREST sample, half a sample away at most;
      ball on a slope g:   the bottom is r * g / sqrt(1 + g^2) downhill at most (the ball touches a slope off its centre line);
      V on a slope g:      t = tan(half angle): r * g t / sqrt(1 - g^2 t^2) downhill at most, never past the bit's radius;
      flat or tapered bit on a slope: the bottom is the bit's far edge - anywhere under it.
    The counts leave a quarter of a sample to spare over the half / the one sample the bowl allows: a sample left out is then higher
    than the lowest by far more than the arithmetic's rounding, so leaving it out cannot change a cell."""
    if g == 0.0:
        return 0.0, 0.75
    g = abs(g)
    if b["shape"] == "ball":
        return r * g / math.sqrt(1.0 + g * g), 1.25
    if b["shape"] == "v":
        gt = g * math.tan(math.radians(b["angle"] / 2.0))
        if gt < V_STEEP:
            return min(r, r * gt / math.sqrt(1.0 - gt * gt)), 1.25
    return None


class Field:
    def __init__(self, rect, res, top=0.0):
        x0, y0, x1, y1 = rect
        self.x0, self.y0, self.res = x0, y0, res
        self.nx, self.ny = int(math.ceil((x1 - x0) / res)) + 1, int(math.ceil((y1 - y0) / res)) + 1
        self.S = np.full((self.ny, self.nx), top, np.float32)
        self.xs = x0 + np.arange(self.nx) * res
        self.ys = y0 + np.arange(self.ny) * res

    def stamp_path(self, P, tool):
        """cut along the 3D polyline P (G1 moves) with tool T# (or a (profile, rmax) pair). EXACT: the bit's profile is evaluated at the true
        distance from each sampled centre to every cell (no snapping the centre to a cell - that made a ball's steep rim look like a gouge).

        The wood is the lowest the bit's surface comes over each cell, of every sample. On a long straight move most of a sample's window
        cannot hold that lowest value (the sample beside it is nearer the cell), so there only the cells along the bit's own diameter
        ACROSS the move are asked (_reach_along says how far along the move the lowest sample can lie from a cell). The samples, their
        merging and the arithmetic of every value are the ones the whole-window loop uses: the field is the same, cell for cell
        (tests/test_sim_relief_speed.py keeps that loop and compares). TASK_001, a 37 3/4 x 6 in relief 3 in deep: its 1/2 in ball
        finish audited in 17 s where it took 130 s, its rough in 6 s where it took 20 s."""
        f, r = tool if isinstance(tool, tuple) else B.profile_fn(tool)
        shape = None if isinstance(tool, tuple) else B.bit(tool)             # a (profile, rmax) pair may be any shape: whole windows
        n = int(math.ceil(r / self.res)) + 1
        P = np.asarray(P, float)
        pts, moves, row = [P[:1]], [], 1
        for a, b in zip(P[:-1], P[1:]):
            L = math.hypot(b[0] - a[0], b[1] - a[1])
            m = max(1, int(L / (self.res * 0.5)))
            t = np.linspace(0, 1, m + 1)[1:, None]
            pts.append(a + (b - a) * t)
            if shape is not None and m >= STRIP_MIN:
                moves.append((row, m, L, a, b))
            row += m
        Q = np.vstack(pts)
        q = np.round(Q[:, :2] / (self.res * 0.25)).astype(np.int64)          # merge only points closer than a quarter cell
        key = q[:, 0] * 10_000_019 + q[:, 1]
        order = np.lexsort((Q[:, 2], key))
        first = np.r_[True, key[order][1:] != key[order][:-1]]
        whole = np.zeros(len(Q), bool)                                       # the samples that cut their whole window
        whole[order[first]] = True
        if moves:
            kept = np.r_[0, np.cumsum(whole)]
            for row, m, L, a, b in moves:
                if kept[row + m] - kept[row] != m:                           # one of its samples was merged into another move's: as before
                    continue
                reach = _reach_along(shape, r, (b[2] - a[2]) / L)
                if reach is None:
                    continue
                ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
                # a sample's own cell is up to half a cell off it each way: that much more along the move
                half = reach[0] + reach[1] * (L / m) + 0.5 * self.res * (abs(ux) + abs(uy))
                da, db = self._strip(n, r, ux, uy, half)
                if len(da) * 2 > (2 * n + 1) ** 2:                           # (a steep move: hardly less than the window)
                    continue
                self._cut_cells(Q[row + 1:row + m - 1], da, db, f)           # the first and last sample keep their whole window:
                whole[row + 1:row + m - 1] = False                           # past the move's ends they ARE the nearest
        for x, y, z in Q[whole]:
            ii = int(round((y - self.y0) / self.res))
            jj = int(round((x - self.x0) / self.res))
            a0, a1, b0, b1 = max(ii - n, 0), min(ii + n + 1, self.ny), max(jj - n, 0), min(jj + n + 1, self.nx)
            if a1 <= a0 or b1 <= b0:
                continue
            rho = np.hypot((self.ys[a0:a1] - y)[:, None], (self.xs[b0:b1] - x)[None, :])
            prof = f(rho).astype(np.float32)
            win = self.S[a0:a1, b0:b1]
            np.minimum(win, np.float32(z) + prof, out=win)

    def _strip(self, n, r, ux, uy, half):
        """the cells of a sample's window (as offsets from its own cell) no more than `half` from it ALONG the move (ux, uy) and within
        the bit's radius of where the sample can be in its cell"""
        d = np.arange(-n, n + 1)
        DA, DB = np.meshgrid(d, d, indexing="ij")
        near = np.hypot(np.maximum(np.abs(DA) - 0.500001, 0.0), np.maximum(np.abs(DB) - 0.500001, 0.0)) * self.res <= r * (1 + 1e-9)
        keep = near & (np.abs(DB * ux + DA * uy) * self.res <= half)
        return DA[keep], DB[keep]

    def _cut_cells(self, Q, da, db, f):
        """cut the samples Q into the cells at offsets (da, db) from each one's own cell - the values of the whole-window loop, on these
        cells only"""
        nx, ny = self.nx, self.ny
        flat = self.S.reshape(-1) if self.S.flags.c_contiguous else None
        step = max(1, STRIP_CHUNK // max(1, len(da)))
        for s in range(0, len(Q), step):
            C = Q[s:s + step]
            ii = np.round((C[:, 1] - self.y0) / self.res).astype(np.int64)   # (np.round and round() both take a half to the even cell)
            jj = np.round((C[:, 0] - self.x0) / self.res).astype(np.int64)
            a = (ii[:, None] + da[None, :]).ravel()
            b = (jj[:, None] + db[None, :]).ravel()
            k = np.repeat(np.arange(len(C)), len(da))
            ok = (a >= 0) & (a < ny) & (b >= 0) & (b < nx)
            if not ok.all():
                a, b, k = a[ok], b[ok], k[ok]
            if not len(a):
                continue
            rho = np.hypot(self.ys[a] - C[k, 1], self.xs[b] - C[k, 0])
            val = C[:, 2].astype(np.float32)[k] + f(rho).astype(np.float32)
            if flat is not None:
                np.minimum.at(flat, a * nx + b, val)
            else:
                np.minimum.at(self.S, (a, b), val)

    def top_under(self, x, y, tool):
        f, r = B.profile_fn(tool)
        n = int(math.ceil(r / self.res))
        i, j = int(round((y - self.y0) / self.res)), int(round((x - self.x0) / self.res))
        yy, xx = np.mgrid[-n:n + 1, -n:n + 1] * self.res
        prof = f(np.hypot(xx, yy) + 0.7072 * self.res)
        ok = np.isfinite(prof) & (np.hypot(xx, yy) <= r - 1.5 * self.res)
        a0, b0 = i - n, j - n
        best = -1e3
        for (di, dj) in zip(*np.nonzero(ok)):
            a, b = a0 + di, b0 + dj
            if 0 <= a < self.ny and 0 <= b < self.nx:
                best = max(best, float(self.S[a, b] - prof[di, dj]))
        return best

    def mask(self, geom, grow=0.0):
        """cells whose centre is inside geom (grown by `grow`; negative shrinks)"""
        g = G.offset(geom, grow) if grow else geom
        X, Y = np.meshgrid(self.xs, self.ys)
        if g.is_empty:
            return np.zeros(X.shape, bool)
        return contains_xy(g, X, Y)


def prestamp(fld, nc_path):
    """cut an EARLIER program of the same setup into the field first (the wood the next program really meets)"""
    tool, mv = read_nc(nc_path)
    run, prev = [], None
    for k, x, y, z, ln in mv:
        if None in (x, y, z):
            continue
        if k == 1 and prev is not None:
            if not run:
                run = [prev]
            run.append((x, y, z))
        elif run:
            fld.stamp_path(np.array(run), tool)
            run = []
        prev = (x, y, z)
    if run:
        fld.stamp_path(np.array(run), tool)


def field_from_wood(spec, npz_path):
    """the field of `spec` holding the wood CozyCheck saved after an EARLIER program of the same setup (its after_wood.npz: z over the
    blank's rectangle, x0, y0, res) - the same side up, as it is: nothing is turned over (cozycheck_m4.flip_initial is for side B).
    Each cell takes the saved cell it lies in; on a large relief both grids are 0.02 from the blank's corner, so that is cell for
    cell. The half inch of field round the blank, which CozyCheck does not save, stays as a new field has it.
    It is CozyCheck's wood, not ours: CozyCheck sets each sample on its nearest cell, so on a steep wall its wood sits up to a cell
    off the wood prestamp cuts (TASK_001's 3 in deep leg: 99.0 % of cells within 0.01 in, 0.7 % lower, on walls; no cell below the
    finished surface less the audit's tolerance, so no gouge of the next program can hide in it; its audit read the same gouge and
    plunge, and 1.76 % uncut for 1.77 %).
    Raises ValueError / OSError when the file is not such wood, or not this blank's: the caller cuts the earlier programs instead."""
    import zipfile
    from scipy.ndimage import map_coordinates
    try:
        with np.load(npz_path) as d:
            if not {"z", "x0", "y0", "res"} <= set(d.files):
                raise ValueError(f"not CozyCheck's saved wood (it holds {sorted(d.files)})")
            z, wx0, wy0, res = np.asarray(d["z"], np.float32), float(d["x0"]), float(d["y0"]), float(d["res"])
    except (zipfile.BadZipFile, EOFError, KeyError, TypeError, AttributeError) as e:     # cut short, or not an npz at all
        raise ValueError(f"{npz_path}: cannot be read ({type(e).__name__}: {e})") from e
    except ValueError as e:
        raise ValueError(f"{npz_path}: {e}") from e
    if z.ndim != 2 or min(z.shape) < 2 or not np.isfinite(z).all() or not (res > 0 and math.isfinite(wx0) and math.isfinite(wy0)):
        raise ValueError(f"{npz_path}: not a finished heightfield (shape {z.shape}, cell {res})")
    sx0, sy0, sx1, sy1 = (float(v) for v in spec["stock"][:4])
    wx1, wy1 = wx0 + (z.shape[1] - 1) * res, wy0 + (z.shape[0] - 1) * res
    if max(abs(wx0 - sx0), abs(wy0 - sy0), abs(wx1 - sx1), abs(wy1 - sy1)) > 1.5 * res:
        raise ValueError(f"{npz_path}: the wood of another blank (X {wx0:g}..{wx1:g} Y {wy0:g}..{wy1:g}, this one X {sx0:g}..{sx1:g} "
                         f"Y {sy0:g}..{sy1:g})")
    # only the blank's own wood: a blank that does not end on a cell (37 3/4 in on the 0.02 grid) is saved with one more column, past
    # its edge, at the blank's BOTTOM - air to CozyCheck, but here the field round the blank is uncut wood (as prestamp leaves it)
    eps = 1e-6
    wx, wy = wx0 + np.arange(z.shape[1]) * res, wy0 + np.arange(z.shape[0]) * res
    z = np.where(((wy >= sy0 - eps) & (wy <= sy1 + eps))[:, None] & ((wx >= sx0 - eps) & (wx <= sx1 + eps))[None, :], z, np.nan)
    fld = field_for(spec)
    X, Y = np.meshgrid(fld.xs, fld.ys)
    vals = map_coordinates(z, [(Y - wy0) / res, (X - wx0) / res], order=0, mode="constant", cval=np.nan)
    blank = (X >= sx0 - eps) & (X <= sx1 + eps) & (Y >= sy0 - eps) & (Y <= sy1 + eps)
    fld.S = np.where(blank & np.isfinite(vals), vals, fld.S).astype(np.float32)
    return fld


def exact_part_dz(fld, S, dz, inside, pe, allow=0.0):
    """wood minus target where the laid PART is under the cell, from the part's mesh at the field's own nodes - not the target heightmap
    blended between its nodes. On a steep slope the blend is not the surface: the seat's Side A Detail (10-24, c9e1f89) failed on a
    'GOUGE 0.0321' in one cell where the mesh is 0.061 BELOW the wood (target nodes 0.015 apart, 0.11 in of drop between them). Exact
    both ways: a cut the blend hid is caught too. Cells with no part under them keep the heightmap's reading (moat, frame).
    pe: tris (the laid mesh, blank frame), w, t, x0, y0 (the blank's G54 corner), face, floor (the side's depth, as z), allow."""
    from . import two_sided as TS
    ii, jj = np.nonzero(inside)
    ny_, nx_ = inside.shape                                   # one node of margin: the wall test below looks at each node's neighbours
    i0, i1 = max(int(ii.min()) - 1, 0), min(int(ii.max()) + 2, ny_)
    j0, j1 = max(int(jj.min()) - 1, 0), min(int(jj.max()) + 2, nx_)
    Tb = np.load(pe["tris"]).astype(float)
    if pe.get("face") == "bottom":                             # side B looks up at the part's underside, turned over in X
        Tb = Tb.copy()
        Tb[:, :, 0] = float(pe["w"]) - Tb[:, :, 0]
        Tb[:, :, 2] = -float(pe["t"]) - Tb[:, :, 2]
    K = 16
    H, n = TS.column_hits(Tb, fld.xs[j0] - float(pe["x0"]), fld.ys[i0] - float(pe["y0"]), fld.res, j1 - j0, i1 - i0, K=K)
    has = (n >= 1) & (n < K)                                   # a full list may be cut short (its top lost): the heightmap reading stays
    # only where the part is solid all round the node: on a vertical wall's own line "the part's top here" has no answer (back_panel
    # 10-24: Side A Detail read 0.0193 'gouges' along y = 4.030, the panel's edge, wood 0.02 under a top the next node does not have).
    # There the heightmap reading stays, as before; the Two-Sided Check judges walls by distance to the mesh.
    from scipy import ndimage as _nd
    top0 = np.where(has, np.nanmax(np.where(np.isfinite(H), H, -np.inf), axis=2), np.nan)
    t_ = np.where(has, top0, 0.0)
    jump = np.zeros_like(t_)
    jump[:, 1:] = np.maximum(jump[:, 1:], np.abs(np.diff(t_, axis=1)))
    jump[:, :-1] = np.maximum(jump[:, :-1], np.abs(np.diff(t_, axis=1)))
    jump[1:, :] = np.maximum(jump[1:, :], np.abs(np.diff(t_, axis=0)))
    jump[:-1, :] = np.maximum(jump[:-1, :], np.abs(np.diff(t_, axis=0)))
    solid = has & _nd.minimum_filter(has, size=3, mode="constant", cval=False) & (jump <= 0.1)   # CLIFF (relief_cam): no wall here
    exact = np.maximum(top0, float(pe["floor"])) + float(pe.get("allow", 0.0)) + allow
    out = dz.copy()
    sub = out[i0:i1, j0:j1]
    ins = inside[i0:i1, j0:j1]
    dz_mesh = S[i0:i1, j0:j1] - exact
    use = solid & ins
    sub[use] = dz_mesh[use]
    # on a wall node one of the two readings is the wall itself (the mesh's column grazing the face, or the heightmap blended across
    # the step): a gouge there only where the wood is under BOTH (arm_support_R Side B Detail 10-24: 0.0171 'gouge' on a node where the
    # mesh is 0.063 BELOW the wood, the heightmap blended up from the -0.63 shelf one cell over). The Two-Sided Check judges walls in 3D.
    wall = has & ~solid & ins
    sub[wall] = np.maximum(sub[wall], dz_mesh[wall])
    # just OUTSIDE a wall (no part in the column, a part node within two cells): the true target is the moat floor, so again a gouge only
    # under BOTH readings (front_rail Side B Finish 10-25: a 0.278 'gouge' 0.02 in off the rail's edge, the heightmap blended up from
    # the edge, the wood still 0.24 above the moat floor). Sprue bars stand in the moat by design: their band keeps the heightmap reading.
    near = (n == 0) & ins & _nd.binary_dilation(has, iterations=2)
    if near.any():
        ys_ = fld.ys[i0:i1][:, None] - float(pe["y0"])
        for sp in pe.get("sprues") or []:
            near &= ~(np.abs(ys_ - float(sp["y"])) <= float(sp["w"]) / 2.0 + 2 * fld.res)
        dz_floor = S[i0:i1, j0:j1] - (float(pe["floor"]) + float(pe.get("allow", 0.0)) + allow)
        sub[near] = np.maximum(sub[near], dz_floor[near])
    return out


# COZY (Dory K04, S2-2): the 47.5 x 47.5 in cutting area (CozyCheck TRAVEL)
TRAVEL = (0.0, 0.0, 47.5, 47.5)

# ------------------------------------------------------------------------------------------------ tabs (T1, 11-17-2026)
TAB_MIN_WOOD = 0.0625    # a tab that leaves less wood than this across the cut does not hold the part (Joe's to change)
LESS_TOL = 0.004          # T1c: a tab this little under the width typed is not called LESS (coordinates are written to 0.0001 and
#                            arcs as chords: 0.374 against 3/8 is the same tab to a woodworker)
TAB_MIN_HEIGHT = 0.046875  # 3/64 - T1b: a tab shorter than this does not hold. The engine cuts 0.035 below the blank's typed bottom for
#                            a blank that is not quite the thickness typed; a tab no taller than that allowance may not exist in the wood
THROUGH_TOL = 1e-6        # T1d: a tip this little above the blank's bottom still counts as through (coordinates are written to 0.0001)


def goes_through(z, T):
    """T1d: THE through-cut decision - the bit's tip at z (inches, Z0 the blank's top) is at or below the bottom of a blank T thick.
    The own audit asks it of every move it reads; the Why line asks it of the lowest pass the program will have."""
    return float(z) <= -float(T) + THROUGH_TOL


def ring_members(region, r):
    """the parts each offset ring of the cut goes round (T1c: more than one = parts drawn closer than the bit, cut as ONE piece)"""
    parts = G.polys(region)
    return [m for m in ([P for P in parts if ring.contains(P.representative_point())] for ring in G.polys(G.offset(region, r))) if m]


def not_cut_apart(name, merged, dia, tool):
    """T1c's words for parts on one ring (merged: the parts on each such ring)"""
    return (f"PARTS NOT CUT APART - {name}: {sum(merged)} parts are drawn closer together than the {_inch(dia)} bit T{tool} "
            f"(in {len(merged)} place{'s' if len(merged) > 1 else ''}): it cannot pass between them, so they are cut round as "
            "ONE piece and come off the machine joined by full-thickness wood. Move them at least the bit's width apart, use a "
            "smaller bit, or join them in the drawing")


def held_by(part, keepouts):
    """T1e: does a hold-down named in the setup hold this PART (not just the blank)? A screw whose centre is inside it, or a VacuDog
    whose seal is wholly under it. Clamps and mag locks hold the blank, not a part cut out of it."""
    from shapely.geometry import Point, box
    for k in keepouts or []:
        name = str(k.get("name", "")).lower()
        if k.get("type") == "circle" and name.startswith("screw") and part.contains(Point(float(k["x"]), float(k["y"]))):
            return True
        if k.get("type") == "rect" and name.startswith("vacudog") and part.contains(box(*map(float, k["rect"]))):
            return True
    return False


def _inch(v):
    """a length a woodworker reads: the shop fraction when it is one to the 1/64, else three decimals"""
    from ..units import frac
    v = float(v)
    return f"{frac(v)} in" if v > 0 and abs(v * 64 - round(v * 64)) < 0.03 else f"{v:.3f} in"


def tab_bridges(mv, dia, T, region):
    """the wood a cut-out's tabs REALLY leave, from the written program's own moves (R4 bull plaque: 12 tabs typed 1/4 wide, a 1/2 in
    bit, no wood left - the tab width is the length of PATH the bit is lifted over, and a round bit takes its own diameter out of it).

    Exact geometry, no grid: THROUGH = everywhere the bit's circle goes with its tip at or below the blank's bottom (Z -T); KERF =
    everywhere it goes on a feed move at any height (a tab taller than the blank is passed over in the air). The wood left in the
    kerf is KERF less THROUGH; a piece of it that touches both the part and the waste is a tab. Its WIDTH is the shortest straight
    way, not across open cut, from the cut on one side of it to the cut on the other: on a straight run that is the lift's length
    less the bit's diameter, on a corner or an arc it is less. Its HEIGHT is the lowest pass along the cut's centre line over it,
    above the blank's bottom. Returns dict(cut_through, bridges=[dict(at, wood_in, height_in, all_round)])."""
    from shapely import STRtree
    from shapely.geometry import LineString, MultiLineString, Polygon
    from shapely.ops import nearest_points, unary_union
    r, T = float(dia) / 2.0, float(T)
    zt = -T + THROUGH_TOL                                     # (T1d: the bottom goes_through reads; a slope is split there)
    deep, cut, over = {}, {}, {}                              # 2-point pieces, each once: through / any feed move / above through (its
                                                              # lowest pass), keyed by their ends whichever way they were travelled

    def put(d, a, b, z=None):
        a, b = (round(a[0], 6), round(a[1], 6)), (round(b[0], 6), round(b[1], 6))
        if a != b:
            k = (a, b) if a < b else (b, a)
            d[k] = d.get(k, (a, b)) if z is None else min(d.get(k, z), z)

    def lines(d):
        """the pieces joined end to end where the bit travelled them one after the other (one long line buffers far faster than many)"""
        out = []
        for a, b in d.values():
            if out and out[-1][-1] == a:
                out[-1].append(b)
            else:
                out.append([a, b])
        return MultiLineString(out)

    prev = None
    for k, x, y, z, ln in mv:
        here = None if None in (x, y, z) else (x, y, z)
        if k == 1 and prev is not None and here is not None:
            a, b = prev, here
            put(cut, a, b)
            if goes_through(a[2], T) != goes_through(b[2], T):  # a slope through the bottom: only its low part cuts through
                t = (zt - a[2]) / (b[2] - a[2])
                c = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, zt)
                lo, hi = ((a, c), (c, b)) if goes_through(a[2], T) else ((c, b), (a, c))
                put(deep, *lo)
                put(over, *hi, min(hi[0][2], hi[1][2]))
            elif goes_through(a[2], T):
                put(deep, a, b)
            else:
                put(over, a, b, min(a[2], b[2]))
        prev = here
    if not cut:
        return dict(cut_through=False, bridges=[], between=[], groups=[])
    path = lines(cut)
    kerf = path.buffer(r, quad_segs=G.QUAD)
    deep_lines = lines(deep) if deep else None
    through = deep_lines.buffer(r, quad_segs=G.QUAD) if deep else Polygon()
    wood = kerf.difference(through) if deep else kerf
    # T1c: the WASTE in its pieces - the outside waste, and any waste cut free inside a hole (a hole's own cut gets no tabs)
    env = kerf.envelope.buffer(1.0)
    wastes = [q for q in G.polys(env.difference(unary_union([kerf] + G.polys(region)))) if q.area > 1e-6]
    outside = max((k for k, q in enumerate(wastes) if q.distance(env.exterior) < 1e-6), key=lambda k: wastes[k].area, default=0)
    keys = list(over)
    tree = STRtree([LineString(list(k)) for k in keys]) if keys else None
    # T1b: the PARTS, one group per ring the bit cut round them (parts closer than the bit's width share a ring: wood joins them)
    parts = G.polys(region)
    members = ring_members(region, r)                         # (T1e: the one ring function, shared with the no-tabs check)
    groups = [unary_union(m) for m in members] or [region]
    members = [len(m) for m in members] or [1]                # T1c: parts on one ring = parts drawn closer than the bit
    shared, lifts_n = [0] * len(groups), [0] * len(groups)
    if len(groups) > 1 and deep and over:
        # the LIFTS (path the bit never travels through), each to the group it was cut round; a lift is SHARED when another group's
        # through cut runs within a bit's width of it - that neighbour's cut takes its wood, or leaves it as a bridge between parts
        from shapely.ops import linemerge

        def flat(g):
            if g.is_empty:
                return []
            if g.geom_type == "LineString":
                return [g]
            return [x for q in getattr(g, "geoms", []) for x in flat(q)]
        own = [[] for _ in groups]
        for ln in flat(deep_lines):
            own[min(range(len(groups)), key=lambda i: groups[i].distance(ln.interpolate(0.5, normalized=True)))].append(ln)
        own = [MultiLineString(x) if x else None for x in own]
        nv = MultiLineString([list(k) for k in over]).difference(deep_lines.buffer(1e-5))
        nv = linemerge(flat(nv)) if flat(nv) else nv
        for ln in flat(nv):
            if ln.length < 1e-3:
                continue
            gi = min(range(len(groups)), key=lambda i: groups[i].distance(ln.interpolate(0.5, normalized=True)))
            lifts_n[gi] += 1
            if any(j != gi and own[j] is not None and ln.distance(own[j]) < 2 * r - 1e-6 for j in range(len(groups))):
                shared[gi] += 1
    out, between, in_hole = [], [], []                       # T1c: in_hole = tabs to waste that is cut free inside a hole
    for w in G.polys(wood):
        if w.area < 1e-8:
            continue
        touch = [i for i, g in enumerate(groups) if w.distance(g) <= 1e-4]
        waste = [k for k, q in enumerate(wastes) if w.distance(q) <= 1e-4]
        to_waste = outside in waste                          # (tabs to the OUTSIDE waste, as T1 counted them)
        if not touch or (not waste and len(touch) < 2):
            continue                                           # a sliver against one wall joins nothing
        x0, y0, x1, y1 = w.bounds
        box = Polygon([(x0 - 0.01, y0 - 0.01), (x1 + 0.01, y0 - 0.01), (x1 + 0.01, y1 + 0.01), (x0 - 0.01, y1 + 0.01)])
        near = through.intersection(box).intersection(w.buffer(0.002)) if deep else Polygon()
        faces = [f for f in G.polys(near) if f.area > 1e-10]   # the cut on each side of this piece of wood
        best = None
        for i in range(len(faces)):
            for j in range(i + 1, len(faces)):
                sg = LineString(nearest_points(faces[i], faces[j]))
                if (best is None or sg.length < best.length) and sg.intersection(through).length < 1e-4:
                    best = sg                                  # (a way across open cut is not wood: a short slot's two ends)
        if best is not None:
            width, at, all_round = best.length, best.interpolate(0.5, normalized=True), False
        else:                                                  # the cut does not close in on it from two sides: the wood along the cut
            width, at, all_round = float(path.intersection(w).length), w.representative_point(), not faces
        zs = [over[keys[i]] for i in tree.query(w, predicate="intersects")] if tree is not None else []
        top = min(zs) if zs else 0.0                           # the lowest pass along the cut's centre line over this wood
        (out if to_waste else between if len(touch) > 1 else in_hole).append(
            dict(at=[round(at.x, 3), round(at.y, 3)], wood_in=round(float(width), 4), height_in=round(float(min(T, max(0.0, T + min(top, 0.0)))), 4),
                 all_round=bool(all_round), parts=touch, waste=waste))
    return dict(cut_through=bool(deep), bridges=out, between=between, in_hole=in_hole, wastes=len(wastes), outside=outside,
                groups=[dict(lifts=lifts_n[i], shared=shared[i], members=members[i]) for i in range(len(groups))], regions=groups)


def holds(b):
    """T1's holding measure: a piece of wood holds when it leaves TAB_MIN_WOOD across the cut and stands TAB_MIN_HEIGHT tall"""
    return b["wood_in"] >= TAB_MIN_WOOD - 1e-6 and (b["height_in"] >= TAB_MIN_HEIGHT - 1e-6 or (b["all_round"] and b["height_in"] > 0.001))


def loose_parts(tb):
    """T1g: THE one decision whether each part (tab_bridges' groups) is held - joined to the waste OUTSIDE by wood that holds, through
    other parts if need be - judged from the wood the WRITTEN program leaves, never from a spec's tab count. The indices of the loose
    ones ([] when the cut does not go through)."""
    if not tb.get("cut_through"):
        return []
    ng = len(tb.get("groups") or [None])
    good = [b for b in tb.get("bridges", []) if holds(b)]
    inner = [b for b in tb.get("in_hole", []) if holds(b)]
    bw = [b for b in tb.get("between", []) if holds(b)]
    nw = max(1, tb.get("wastes", 1))
    anchor = ng + tb.get("outside", 0)                          # T1c: the waste OUTSIDE is what holds; waste in a hole may be loose
    link = list(range(ng + nw))

    def top(i):
        while link[i] != i:
            link[i] = link[link[i]]
            i = link[i]
        return i
    for b in good + inner + bw:
        ends = list(b.get("parts", [0])) + [ng + k for k in b.get("waste", [tb.get("outside", 0)] if b in good else [])]
        for j in ends[1:]:
            link[top(j)] = top(ends[0])
    return [i for i in range(ng) if top(i) != top(anchor)]


def judge_tabs(name, mv, tool, dia, T, region, asked):
    """the verdict on a cut-out's tabs and the words a woodworker reads. asked: count (on each outside ring), width and height as
    typed. A tab HOLDS when it leaves at least TAB_MIN_WOOD across the cut and stands at least TAB_MIN_HEIGHT tall (T1b).
    FAIL (T1b): a part keeps fewer holding tabs than were asked for on its ring - less those its own lifts lose where ANOTHER part's
    cut runs within a bit's width (closely nested parts) - or a part is joined to the waste by no wood that holds, counting wood
    between parts (bridges). A tab that holds but leaves less than the width typed is said so in the message (not a failure).
    asked["width_is"] == "wood" (T2, tab_width_is_wood on): the width typed is the wood wanted, the lift was the width + the bit.
    asked["on_the_line"] (T1b): a through cut ON the line with tabs typed - the engine places none, the inside piece is judged."""
    n, w, h = int(asked["count"]), float(asked["width"]), float(asked["height"])
    as_wood = asked.get("width_is") == "wood"
    ring_polys = G.polys(G.offset(region, dia / 2.0))
    rings = max(1, len(ring_polys))
    want = n * rings
    tb = tab_bridges(mv, dia, T, region)
    br, bw = tb["bridges"], tb.get("between", [])

    good = [b for b in br if holds(b)]
    hold = sum(n if b["all_round"] else 1 for b in good)
    widths = [b["wood_in"] for b in br if not b["all_round"]]
    less = any(b["wood_in"] < w - LESS_TOL or b["height_in"] < min(h, T) - LESS_TOL for b in good if not b["all_round"])
    groups = tb.get("groups") or [dict(lifts=n, shared=0)]
    ng, shared = len(groups), sum(g["shared"] for g in groups)
    inner = [b for b in tb.get("in_hole", []) if holds(b)]
    own = [sum(n if b["all_round"] else 1 for b in good + inner if i in b.get("parts", [0])) for i in range(ng)]
    short = [i for i in range(ng) if own[i] < n - groups[i]["shared"]]
    loose = loose_parts(tb)                                     # T1g: the one decision whether each part is held
    island = [i for i in loose if any(i in b.get("parts", []) for b in inner)]
    merged = [g["members"] for g in groups if g.get("members", 1) > 1] if tb["cut_through"] else []
    bridges = [b for b in bw if holds(b)]
    path = min((p.exterior.length for p in ring_polys), default=0.0)
    room = path / n if n else 0.0                               # the path each tab has on the shortest ring
    too_long = not as_wood and w + dia > room + 1e-6 and room > 0
    if too_long:
        advice = (f"For {_inch(w)} of wood a tab would need {_inch(w + dia)} of path (the wood wanted plus the bit's diameter), more than "
                  + (f"the whole {_inch(path)} path round the part" if n == 1 else f"the {_inch(room)} each of the {n} tabs has on this "
                     f"{_inch(path)} path") + ": type fewer tabs")
    else:
        advice = f"For {_inch(w)} of wood type a tab width of {_inch(w + dia)} (the wood wanted plus the bit's diameter)"
    type_it = (f"The tab width typed, {_inch(w)}, is the length of path the {_inch(dia)} bit T{tool} is lifted over, not the wood left: "
               f"the bit takes its own diameter out of it. {advice}"
               + ("; a tab on a corner or a curve leaves less than one on a straight run"
                  if widths and min(widths) < w - dia - LESS_TOL and not too_long else ""))
    if as_wood:
        type_it = (f"The tab width typed, {_inch(w)}, is the wood wanted (tab_width_is_wood is on): the {_inch(dia)} bit T{tool} is lifted "
                   f"over {_inch(w + dia)} of path, which leaves {_inch(w)} on a straight run"
                   + ("; a tab on a corner or a curve leaves less - type a wider tab" if widths and min(widths) < w - LESS_TOL else ""))
    if asked.get("on_the_line"):
        type_it = ("ON THE LINE the engine places NO tabs - only an outside cut-out gets them - so this through cut leaves the inside "
                   "piece loose: make it an outside cut-out, or set tabs to 0 and hold the part another way")
    nested = (f"{shared} of the {want} {'lies' if shared == 1 else 'lie'} where the next part's cut runs within a bit's width of "
              f"{'it' if shared == 1 else 'them'}" if shared else "")
    fail = None
    if merged:                                                  # T1c: one ring round parts drawn closer than the bit - ONE piece
        fail = msg = not_cut_apart(name, merged, dia, tool)
    elif island and not short and len(island) == len(loose):
        k = len(island)
        fail = msg = (f"TABS DO NOT HOLD - {name}: {k} part{'s' if k > 1 else ''} inside a hole of another part come{'s' if k == 1 else ''} "
                      f"loose: the cut round the hole gets no tabs (the engine places tabs only on an outside ring), so the waste in the "
                      f"hole is cut free all round, and {'its tabs hold it' if k == 1 else 'their tabs hold them'} only to that loose "
                      "waste. Cut the inside part out with its own profile op, or move it out of the hole")
    elif short or loose:
        weak = [x for x in widths if 0 < x < TAB_MIN_WOOD - 1e-6]
        low = [b["height_in"] for b in br if not b["all_round"] and b["wood_in"] >= TAB_MIN_WOOD - 1e-6 and b["height_in"] < TAB_MIN_HEIGHT - 1e-6]
        gone = want - hold - len(weak) - len(low) - shared
        left = " and ".join(
            ([f"the weakest leaves {_inch(min(weak))} of wood across the cut, and a tab must leave at least {_inch(TAB_MIN_WOOD)}"] if weak else [])
            + ([f"the lowest stands only {_inch(min(low))} tall, and a tab must stand at least {_inch(TAB_MIN_HEIGHT)}"] if low else [])
            + ([f"{gone} leave{'s' if gone == 1 else ''} no wood across the cut at all"] if gone > 0 and (weak or low or good) else [])
            + ([nested] if nested else [])
        ) or "NO wood is left across the cut"
        if ng > 1 and loose and (hold or bridges):
            left += (f"; {len(loose)} of the {ng} parts {'is' if len(loose) == 1 else 'are'} joined to the waste by no wood that holds, "
                     "not even through another part - cut loose on the last passes")
        if island:
            left += (f"; {len(island)} of them {'sits' if len(island) == 1 else 'sit'} inside a hole whose waste is cut free all round "
                     "(no tabs on a cut round a hole)")
        fail = msg = (f"TABS DO NOT HOLD - {name}: {hold} of {want} tabs hold the part{'s' if ng > 1 else ''}; {left}"
                      + ((" - the parts come loose" if ng > 1 else " - the part will come loose") + " on the last passes" if not hold and not bridges
                         else "") + f". {type_it}")
    elif any(b["all_round"] for b in good):
        skin = (("the tabs run together, so the cut never goes through" if tb["cut_through"] else
                 "the cut does not go through the blank") + ": a skin "
                f"{_inch(min(b['height_in'] for b in good))} tall at its thinnest is left all the way round and the part is NOT cut free")
        if asked.get("wanted_through"):
            fail = msg = f"TABS DO NOT HOLD - {name}: {skin}. {type_it}"
        else:
            msg = f"TABS: {skin}"
    else:
        lo, hi = min(widths), max(widths)
        msg = (f"TABS: {hold} of {want} hold - wood left across the cut {_inch(lo)}" + (f" to {_inch(hi)}" if hi - lo > 0.001 else "")
               + f" at the narrowest, {_inch(min(b['height_in'] for b in good))} tall")
        if shared:
            msg += (f"; {nested}, and every part is still joined to the waste"
                    + (f" ({len(bridges)} piece{'s' if len(bridges) > 1 else ''} of wood also join{'s' if len(bridges) == 1 else ''} part to "
                       f"part, {_inch(min(b['wood_in'] for b in bridges))} at the narrowest)" if bridges else ""))
        if less:
            msg += f". That is LESS than typed ({_inch(w)} wide x {_inch(h)} tall). {type_it}"
        elif as_wood:
            msg += f", as typed. {type_it}"
    return dict(pass_=fail is None, fail=fail, message=msg, asked=dict(count=want, on_each_ring=n, rings=rings, width_in=w, height_in=h),
                found=len(br), hold=hold, min_wood_in=TAB_MIN_WOOD, min_height_in=TAB_MIN_HEIGHT, less_than_typed=bool(less),
                cut_through=tb["cut_through"], wood_in=[min(widths), max(widths)] if widths else None, each=br,
                between_parts=bw, parts=ng, shared=shared, loose_parts=len(loose), short_parts=len(short),
                in_a_hole=len(island), parts_on_one_ring=sum(merged))

def field_for(spec):
    sx0, sy0, sx1, sy1, T = spec["stock"]
    if spec["kind"] in ("vcarve", "engrave"):
        res = 0.003
    elif spec["kind"] == "relief" and (sx1 - sx0) * (sy1 - sy0) >= 200.0:
        res = 0.02
    else:
        res = 0.01
    return Field((sx0 - 0.5, sy0 - 0.5, sx1 + 0.5, sy1 + 0.5), res)


def audit(nc_path, spec, field=None, res=None, pre_cut=False):
    """spec: kind (profile|pocket|vcarve|drill|engrave), region (shapely) or lines, side, depth, tool, stock (x0, y0, x1, y1, T),
    vbit max_depth. Returns dict(pass_, fails, gouge_in, uncut_pct, max_plunge_in, lowest_z, field).
    pre_cut: `field` already holds wood an earlier setup took (side B starts from side A's wood, flipped) - gouges and depths are
    judged only where THIS program cut, so side A's through cut-out kerf is not this program's gouge."""
    tool, mv = read_nc(nc_path)
    b = B.bit(tool)
    r = b["dia"] / 2.0
    sx0, sy0, sx1, sy1, T = spec["stock"]
    _def_res = 0.003 if spec["kind"] in ("vcarve", "engrave") else (0.02 if spec["kind"] == "relief" and (sx1 - sx0) * (sy1 - sy0) >= 200.0 else 0.01)
    res = field.res if field is not None else (res or _def_res)
    rect = (sx0 - 0.5, sy0 - 0.5, sx1 + 0.5, sy1 + 0.5)
    fld = field or Field(rect, res)
    S0 = fld.S.copy() if (pre_cut and field is not None) else None
    fails = []
    mvx = [x for k, x, y, z, ln in mv if x is not None]                          # COZY (Dory K04, S2-2)
    mvy = [y for k, x, y, z, ln in mv if y is not None]
    if mvx and (min(mvx) < TRAVEL[0] - 1e-6 or min(mvy) < TRAVEL[1] - 1e-6
                or max(mvx) > TRAVEL[2] + 1e-6 or max(mvy) > TRAVEL[3] + 1e-6):
        fails.append("outside the 47.5 x 47.5 travel: "
                     f"X {min(mvx):.3f}..{max(mvx):.3f}  Y {min(mvy):.3f}..{max(mvy):.3f}")
    max_plunge = 0.0
    lowest = 9.0
    prev = None
    run = []
    for k, x, y, z, ln in mv:
        if None in (x, y, z):
            prev = (x, y, z)
            continue
        if k == 0:
            if run:
                fld.stamp_path(np.array(run), tool)
                run = []
            if prev is not None and None not in prev and not (abs(x - prev[0]) + abs(y - prev[1]) < 1e-9 and z >= prev[2]) and min(z, prev[2]) < 0.1:
                if not (abs(x - prev[0]) + abs(y - prev[1]) < 1e-9 and spec["kind"] == "drill"):
                    fails.append(f"line {ln}: rapid below the stock top + 0.1")
            prev = (x, y, z)
            continue
        if prev is not None and None not in prev:
            if not run:
                run = [prev]
            if abs(x - prev[0]) + abs(y - prev[1]) < 1e-9 and z < prev[2] - 1e-9:
                fld.stamp_path(np.array(run), tool)
                run = [prev]
                dep = fld.top_under(x, y, tool) - z
                max_plunge = max(max_plunge, dep)
            run.append((x, y, z))
            lowest = min(lowest, z)
        prev = (x, y, z)
    if run:
        fld.stamp_path(np.array(run), tool)
    peck = B.PECK_MAX.get(tool, {1: 0.30, 2: 0.25, 5: 0.20, 7: 0.20, 4: 0.15}.get(tool, 0.2))
    if max_plunge > peck + 0.005:
        fails.append(f"a straight plunge {max_plunge:.3f} in into wood - T{tool} limit {peck}")
    # COZY (Dory K05, S2-2): the ER20 collet nut's bottom sits reach + 0.25 above the tip (reduced-neck bits use B.reach)
    flute = B.reach(tool)
    if b.get("shape") not in ("v", "tapered_ball", "dovetail") and lowest < -(flute + NUT_EXTRA) - 1e-6:
        fails.append(f"the collet nut reaches {(-lowest) - (flute + NUT_EXTRA):.3f} into the wood at Z {lowest:.4f} "
                     f"(T{tool} reach {flute}, nut stands {NUT_EXTRA} above it) - a longer bit or less depth")
    if lowest < -(T + 0.035) - 1e-6:
        fails.append(f"cuts to Z {lowest:.4f}, below the through-cut floor {-(T + 0.035):.3f}")
    # COZY (Dory T50, S2-2): a V / tapered bit's holder rule (stand-in tip-to-nut, fail closed on a deeper cut)
    if b.get("shape") in ("v", "tapered_ball"):
        _stand = V_STICK_STANDIN + NUT_EXTRA
        if lowest < -_stand - 1e-6:
            fails.append(f"the collet nut (STAND-IN {_stand:.3f} in above the tip) reaches {(-lowest) - _stand:.3f} into the wood at Z {lowest:.4f} "
                         f"(T{tool} {b.get('shape')}; stick-out is a STAND-IN - confirm the nut clearance)")
    S = fld.S
    tabs = None
    Sg = S if S0 is None else np.where(S < S0 - 1e-6, S, 0.0)      # gouge view: a cell this program did not cut counts as untouched
    kind = spec["kind"]
    gouge, uncut = 0.0, 0.0
    gtol = GOUGE_TOL
    sh = 1.5 * fld.res
    stock_m = fld.mask(G.Polygon([(sx0, sy0), (sx1, sy0), (sx1, sy1), (sx0, sy1)]), -sh)
    if kind == "profile":
        reg = spec["region"]
        keep = fld.mask(reg, -sh) if spec["side"] in ("outside", "on") else (stock_m & ~fld.mask(reg, sh))
        if spec["side"] == "on":
            keep = fld.mask(reg, -(r + sh))
        gouge = float(max(0.0, -Sg[keep].min())) if keep.any() else 0.0
        floor = -float(spec["depth"])
        deeper = float(max(0.0, floor - Sg.min()))
        if deeper > GOUGE_TOL:
            fails.append(f"cuts {deeper:.4f} below the profile depth")
        claimed = bool(spec.get("tabs") and int(spec["tabs"].get("count") or 0) > 0)
        if claimed and spec["side"] in ("outside", "on"):
            import os                                            # T1 11-17-2026: do the tabs hold? measured from the written program
            on = spec["side"] == "on"                            # T1b: on the line, the piece inside the cut is the part judged
            part = G.offset(reg, -r) if on else reg
            if part is not None and not part.is_empty:
                tabs = judge_tabs(os.path.basename(nc_path), mv, tool, b["dia"], T, part,
                                  dict(spec["tabs"], on_the_line=on, wanted_through=goes_through(-float(spec["depth"]), T)))
                if tabs["fail"]:
                    fails.append(tabs["fail"])
        if spec["side"] in ("outside", "on") and goes_through(lowest, T):
            # T1e/T1f/T1g: a cut that goes through (its lowest pass, the one rule). Is each part - on the line, the piece inside - held?
            # ONE decision (loose_parts): the wood the WRITTEN program leaves, by T1's holding measure - whatever the spec says about
            # tabs - and the hold-downs handed over (none handed over = none: unknown is not a hold).
            import os
            on = spec["side"] == "on"
            if not on and not claimed:                          # (with tabs claimed, judge_tabs says it: T1c)
                merged = [len(m) for m in ring_members(reg, r) if len(m) > 1]
                if merged:
                    fails.append(not_cut_apart(os.path.basename(nc_path), merged, b["dia"], tool))
            inner = G.offset(reg, -r) if on else reg
            if inner is not None and not inner.is_empty:
                tb = tab_bridges(mv, b["dia"], T, inner)
                regions = tb.get("regions") or [inner]
                loose = loose_parts(tb)
                free = [regions[i] for i in loose if not held_by(regions[i], spec.get("keepouts"))]
                if free and not claimed:                        # T1g-2: tabs claimed - judge_tabs says it (one decision, one message)
                    left = [x for x in tb.get("bridges", []) if not holds(x)]
                    fails.append(f"PART CUT LOOSE - {os.path.basename(nc_path)}: this cut goes through the {_inch(T)} board with no tabs: the "
                                 "part will come loose - add tabs or cut it 0.02 short"
                                 + (f" (the program's {len(left)} tab{'s' if len(left) > 1 else ''} leave{'s' if len(left) == 1 else ''} too "
                                    "little wood to hold by T1's measure)" if left else "")
                                 + (f" ({len(free)} of the {len(regions)} parts held by nothing)" if len(regions) > 1 else "")
                                 + "; or hold it down: a screw into the part, or a VacuDog wholly under it")
    elif kind == "pocket":
        reg = spec["region"]
        outside = stock_m & ~fld.mask(reg, sh)
        gouge = float(max(0.0, -Sg[outside].min())) if outside.any() else 0.0
        floor = -float(spec["depth"])
        gouge = max(gouge, float(max(0.0, floor - Sg.min())))
        reach = G.offset(G.offset(reg, -r), r)                  # what a round bit can reach (corners excluded)
        inner = fld.mask(reach, -sh)
        if inner.any():
            uncut = float(np.mean(S[inner] > floor + 0.005) * 100)
    elif kind == "vcarve":
        reg = spec["region"]
        tan = math.tan(math.radians(b["angle"] / 2.0))
        sd = float(spec.get("start_depth") or 0.0)               # Start Depth (cam full batch 6): the V begins sd down on the line
        outside = stock_m & ~fld.mask(reg, sh)
        if sd and outside.any():                                 # outside the line the wood may go only as low as the cone from a tip there
            from shapely import distance as sh_distance, points as sh_points
            Xo, Yo = np.meshgrid(fld.xs, fld.ys)
            band = outside & fld.mask(reg.buffer(sd * tan + fld.res), sh)       # (holes included: they are outside the region)
            allowed = np.zeros(Sg.shape)
            if band.any():
                e = sh_distance(sh_points(np.c_[Xo[band], Yo[band]]), reg)
                allowed[band] = np.minimum(0.0, -sd + e / tan)
            gouge = float(max(0.0, (allowed - Sg)[outside].max()))
        else:
            gouge = float(max(0.0, -Sg[outside].min())) if outside.any() else 0.0
        gtol = max(GOUGE_TOL, 0.75 * fld.res / tan + 0.001)       # a tip snapped to the grid moves the cone by up to 0.7 cell
        inside = fld.mask(reg, -sh)
        if spec.get("uncut_exclude") is not None:                 # the flat floor is the flat bit's job (its own program)
            inside_u = inside & ~fld.mask(spec["uncut_exclude"], sh)
        else:
            inside_u = inside
        if inside.any():
            from shapely import distance as sh_distance, points as sh_points
            X, Y = np.meshgrid(fld.xs, fld.ys)
            d = sh_distance(sh_points(np.c_[X[inside], Y[inside]]), reg.boundary)
            ideal = -np.minimum(d / tan, spec["max_depth"]) - sd
            dz = S[inside] - ideal
            gouge = max(gouge, float(max(0.0, -dz.min())))
            sel = inside_u[inside]
            uncut = float(np.mean(dz[sel] > 0.01) * 100) if sel.any() else 0.0
            spec.setdefault("_stats", {})["v_mean_left_in"] = round(float(np.mean(np.maximum(dz[sel], 0))), 5) if sel.any() else 0.0
    elif kind == "band":                                         # chamfer, fluting, texture, moulding, rest: cut ONLY inside the zone
        zone = fld.mask(spec["zone"], sh)
        outside = stock_m & ~zone
        gouge = float(max(0.0, -Sg[outside].min())) if outside.any() else 0.0
        floor = -float(spec["depth"])
        deeper = float(max(0.0, floor - Sg.min()))
        if deeper > GOUGE_TOL:
            fails.append(f"cuts {deeper:.4f} below its depth {spec['depth']}")
    elif kind == "relief":                                       # Carveco-style relief: never below the target surface
        from scipy import ndimage as _nd
        Zt, rx0, ry0, rres = spec["target"]
        X, Y = np.meshgrid(fld.xs, fld.ys)
        T_ = _nd.map_coordinates(Zt, [(Y - ry0) / rres, (X - rx0) / rres], order=1, mode="constant", cval=0.0)
        inside = fld.mask(spec["region"], -sh)
        allow = float(spec.get("allowance", 0.0))
        gtol = max(GOUGE_TOL, 1.5 * max(fld.res, rres))            # the grid steps of BOTH heightmaps
        dz = S - (T_ + allow)
        if spec.get("part_exact") is not None and inside.any():
            dz = exact_part_dz(fld, S, dz, inside, spec["part_exact"], allow)
        # with earlier wood in the field (pre_cut), a gouge is judged only where THIS program cut (the docstring's rule; each earlier
        # program has its own audit, the Two-Sided Check judges the wood together). 10-24 arm_mid_L Side B Finish: a 'GOUGE 0.0271' in
        # one cell this program never touched - side A's wood turned over onto B's grid (CC4.flip_initial, nearest cell) at a wall
        mine = inside if S0 is None else (inside & (S < S0 - 1e-6))
        gouge = float(max(0.0, -dz[mine].min())) if mine.any() else 0.0
        outside = stock_m & ~fld.mask(spec["region"], r + sh)
        if outside.any():
            gouge = max(gouge, float(max(0.0, -Sg[outside].min())))
        core = fld.mask(G.offset(spec.get("uncut_region") or spec["region"], -r), -sh)   # a detail zone judges uncut only inside it
        if spec.get("finish") and core.any():
            # uncut is judged against what THIS bit can reach (a 1/4 ball cannot get into detail the tapered ball takes next)
            from . import relief_cam as _RC
            f_, rr_ = B.profile_fn(tool)
            # the SAME conservative reach the program was planned with. A depth-limited pass (the two-sided Detail: T7 to 1.1) is
            # judged against its own clipped target: the deep walls under its limit are the finish ball's, not wood THIS bit left
            # (#196, 10-24: deep chair parts failed their Details at 4-12.7 % uncut, counted between 1.1 and the 1.6 side depth)
            Zr = spec["reach_target"][0] if spec.get("reach_target") is not None else Zt
            tipg = _RC.drop(Zr, rres, tool)
            n_ = int(math.ceil(rr_ / rres))
            yy_, xx_ = np.mgrid[-n_:n_ + 1, -n_:n_ + 1] * rres
            pr_ = f_(np.hypot(xx_, yy_))
            fp_ = np.isfinite(pr_)
            reach = _nd.grey_erosion(tipg, footprint=fp_, structure=-np.where(fp_, pr_, 0.0), mode="nearest")
            Rg = _nd.map_coordinates(reach, [(Y - ry0) / rres, (X - rx0) / rres], order=1, mode="nearest")
            if spec.get("scallop_grid") is not None:             # + the ridges this raster leaves by its own stepover (relief_cam.scallop)
                Rg = Rg + _nd.map_coordinates(spec["scallop_grid"], [(Y - ry0) / rres, (X - rx0) / rres], order=1, mode="nearest")
            gy_, gx_ = np.gradient(reach, rres)
            norm_scale = np.sqrt(1.0 + _nd.map_coordinates(gx_ * gx_ + gy_ * gy_, [(Y - ry0) / rres, (X - rx0) / rres], order=1, mode="nearest"))
            uncut = float(np.mean(((S - Rg) / norm_scale)[core] > float(spec.get("scallop", 0.012))) * 100)
            spec.setdefault("_stats", {})["design_mean_left_in"] = round(float(np.mean(np.maximum(dz[core], 0))), 5)
    elif kind == "drill":
        pass
    elif kind == "engrave":
        band = G.offset(spec["lines_geom"], r + sh)
        outside = stock_m & ~fld.mask(band, 0)
        gouge = float(max(0.0, -Sg[outside].min())) if outside.any() else 0.0
    if gouge > gtol:
        fails.append(f"GOUGE {gouge:.4f} in where the wood must stay")
    lim = spec.get("uncut_limit_pct", 2.0)
    if uncut > lim:
        fails.append(f"{uncut:.1f} % of the area left uncut (limit {lim} %)")
    return dict(pass_=not fails, fails=fails, gouge_in=round(gouge, 4), uncut_pct=round(uncut, 2), max_plunge_in=round(max_plunge, 4),
                lowest_z=round(lowest, 4), tool=tool, field=fld, stats=spec.get("_stats", {}), **({"tabs": tabs} if tabs else {}))
