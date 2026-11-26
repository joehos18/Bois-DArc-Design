"""Ladder #169 (10-23-2026, Sawyer's L14 arm_scroll_R): LAY A POSED PART FLAT ON ITS BLANK, then carve it from BOTH SIDES.

The parts of a chair sit POSED in the assembly (arm_scroll_R stands 25 in up, tilted). Fusion's R4 lane (designs/lady_chair/r4/
cam_prep_r4.py + cam/inst_b.py, LR03 A/B) laid each piece flat on its own grain line in a blank with a 2 in frame, carved side A from
the top to just past half the blank, turned the blank over about its long (Y) centre line - a ROTATED INSTANCE, never a WCS flip (the
10-2 trap: Fusion ignored the flip and side B cut the top again) - and carved side B the same way. This does that natively:

  lay        the design's triangles (inches, as posed) -> the blank frame: UP = the face that lies up (R4: the OUTER side), the grain
             (an edge, two points, a direction, or the part's longest principal axis) projected flat along the blank's Y, centred in
             the blank in X, Y and thickness. The design never moves: the 4x4 matrix is stored with the setup.
  heightmaps side A's model (the part's top surface seen from above) and side B's (its bottom surface seen from below, stored in the
             top view's orientation - the bottom-face setup mirrors it, as every BOTTOM op is): each clipped at its side's depth =
             the parting depth (side A) / the blank minus it (side B) + the OVERLAP, so a side's ops reach only half the part (short
             bits work). Round the part a MOAT (0.75 in) is cut to that depth from both sides, so the part comes free except for the
             SPRUES (R4's bars: 1/2 x 3/8 on both X sides, centred on the parting plane) that hold it to the FRAME, where the screws are.
  fit        the part + moat inside the blank with a wall left, the part's thickness inside the blank's, every screw clear of the moat
             on BOTH sides (side B's screws are side A's mirrored) - refused with the numbers otherwise.
  verify     side A's programs cut into the top of a column field, side B's (in the turned-over frame) into its bottom; the wood left
             is compared with the laid part column by column: gouges, stock left (on the surface and at the parting line), the
             moat cut through, the sprues standing, the undercuts neither side can reach - and a picture of the simulated part.

Registration (R4, as built 10-10): a squared blank; side A: G54 X0 Y0 = the front-left FENCE corner with the blank's front-left corner
on the 2x3x4 block, Z0 = the blank top; side B: the blank turned over END FOR END about its long (Y) edge - the front edge stays on the
front fence, the old RIGHT end goes to the block - Z0 touched off again on the new top (the old bottom face). Inches throughout."""
import math
from functools import lru_cache

import numpy as np

from ..units import parse as _size

OVERLAP = 0.05          # R4 LR03A went to -1.456 on the 2.813 blank: half (1.4065) + 0.05
MOAT = 0.75             # the channel cut round the part from both sides: a 1/2 bit + 1/4 room
WALL_MIN = 0.25         # frame left outside the moat, at least
SCREW_CLEAR = 0.125     # a screw's keep-out circle stays this far from the moat
SKIN_MIN = 0.02         # wood above and below the part at least (the faces cut clean)
FINISH_TOL = 0.003      # our audit's gouge tolerance (sim.GOUGE_TOL)
LEFT_TOL = 0.010        # stock left above this (normal to the surface) is counted


# ------------------------------------------------------------------------------------------------ the lay
def _vec(v, what):
    if v is None:
        return None
    if isinstance(v, str):
        s = v.strip().lower()
        if s in ("", "auto"):
            return None
        ax = {"+x": (1, 0, 0), "x": (1, 0, 0), "-x": (-1, 0, 0), "+y": (0, 1, 0), "y": (0, 1, 0), "-y": (0, -1, 0),
              "+z": (0, 0, 1), "z": (0, 0, 1), "-z": (0, 0, -1)}
        if s in ax:
            return np.array(ax[s], float)
        parts = [p for p in s.replace(";", ",").split(",") if p.strip()]
        try:
            from ..units import parse as _size
            vals = [float(_size(p)) for p in parts]
        except ValueError:
            raise ValueError(f"{what}: auto, an axis (+x, -y ...), a direction 'x, y, z' or two points 'x0, y0, z0; x1, y1, z1' (inches)")
        v = vals
    a = np.asarray(v, float).reshape(-1)
    if a.size == 6:                                            # two points: from the first to the second
        a = a[3:] - a[:3]
    if a.size != 3 or not np.isfinite(a).all() or np.linalg.norm(a) < 1e-9:
        raise ValueError(f"{what}: a direction needs 3 numbers (or two points, 6), not {list(np.round(a, 4))}")
    return a / np.linalg.norm(a)


def principal_axes(T):
    """Principal directions, longest first, area weighted over the surface (unitless)."""
    a, b, c = T[:, 0], T[:, 1], T[:, 2]
    A = 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)
    C = (a + b + c) / 3.0
    mu = (C * A[:, None]).sum(0) / max(A.sum(), 1e-12)
    X = C - mu
    w, v = np.linalg.eigh((X * A[:, None]).T @ X / max(A.sum(), 1e-12))
    return [g * (1.0 if g[int(np.argmax(np.abs(g)))] > 0 else -1.0) for g in v[:, np.argsort(w)[::-1]].T]


def principal_axis(T):
    """the part's longest principal axis (area weighted over its surface) - auto grain"""
    return principal_axes(T)[0]


def _extent(V, u):
    d = V @ u
    return float(d.max() - d.min())


def auto_up(V, g):
    """the face that lies UP: the thinnest direction across the grain (the part lies flat), snapped to a design axis when that is within
    3 % as thin (a chair part's outer face is usually square to one); its sign = the OUTER side (away from the design's vertical axis
    through the origin, R4's 'outer side up' - a right-hand part is at + X and lies + X up)"""
    e1 = np.cross(g, [0.0, 0.0, 1.0]) if abs(g[2]) < 0.9 else np.cross(g, [1.0, 0.0, 0.0])
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(g, e1)
    best = min(((_extent(V, math.cos(th) * e1 + math.sin(th) * e2), th) for th in np.radians(np.arange(0.0, 180.0, 1.0))))
    u = math.cos(best[1]) * e1 + math.sin(best[1]) * e2
    tmin = best[0]
    snap = None
    for ax in np.eye(3):
        q = ax - g * (ax @ g)
        if np.linalg.norm(q) < 0.9:
            continue
        q /= np.linalg.norm(q)
        tq = _extent(V, q)
        if tq <= tmin * 1.03 + 1e-9 and (snap is None or tq < snap[0]):
            snap = (tq, q)
    if snap is not None:
        u = snap[1]
    c = V.mean(axis=0)
    s = u @ np.array([c[0], c[1], 0.0])
    if abs(s) < 1e-6:
        s = u[int(np.argmax(np.abs(u)))]
    return u * (1.0 if s >= 0 else -1.0)


def lay_rotation(up, grain):
    """rows = the blank's X, Y, Z in design coordinates: Z = up, Y = the grain made square to it (cam_prep_r4.rot), X = Y x Z"""
    z = np.asarray(up, float) / np.linalg.norm(up)
    y = np.asarray(grain, float) - z * (np.asarray(grain, float) @ z)
    if np.linalg.norm(y) < 0.2:
        raise ValueError("the grain line runs (nearly) straight up out of the face that lies up - pick another grain line or face")
    y /= np.linalg.norm(y)
    R = np.vstack([np.cross(y, z), y, z])
    if np.linalg.det(R) < 0:
        R[0] = -R[0]
    return R


def _nz(o):
    """every -0.0 in a lay info -> 0.0 (same value): eigh's last-bit noise rounds to -0.0, and json.dumps writes the sign into the
    bytes hashed for the laid model's asset names (Esme 11-03 ruling c; the Rust port's lay does the same)"""
    if isinstance(o, float):
        return 0.0 if o == 0 else o
    if isinstance(o, dict):
        return {k: _nz(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_nz(v) for v in o]
    return o


def lay(tris, w, h, t, grain=None, up=None, grain_axis="y"):
    """the part's triangles (flat x y z, inches, the design's own frame, as posed) -> (triangles in the blank frame: x y from the
    blank's front-left corner, z from its top; the 4x4 design -> blank matrix; info). Centred in X, Y and thickness."""
    T = np.asarray(tris, float).reshape(-1, 3, 3)
    if len(T) < 4 or not np.isfinite(T).all():
        raise ValueError("lay a part: give its triangles (the body from the window)")
    V = T.reshape(-1, 3)
    g_in = _vec(grain, "grain")
    g = g_in if g_in is not None else principal_axis(T)
    u_in = _vec(up, "up")
    u = u_in if u_in is not None else auto_up(V, g)
    R = lay_rotation(u, g)
    if grain_axis == "x":
        R = np.vstack([R[1], -R[0], R[2]])
    F = V @ R.T
    lo, hi = F.min(axis=0), F.max(axis=0)
    size = hi - lo
    tr = np.array([w / 2.0 - (lo[0] + hi[0]) / 2.0, h / 2.0 - (lo[1] + hi[1]) / 2.0, -(t - size[2]) / 2.0 - hi[2]])
    M = np.eye(4)
    M[:3, :3] = R
    M[:3, 3] = tr
    Tb = (F + tr).reshape(-1, 3, 3)
    tilt = math.degrees(math.acos(min(1.0, abs(float(g @ R[1])))))
    info = _nz(dict(size=[round(float(s), 4) for s in size], thickness=round(float(size[2]), 4), grain=[round(float(x), 6) for x in g],
                grain_from="given" if g_in is not None else "auto (the part's longest principal axis)",
                up=[round(float(x), 6) for x in R[2]], up_from="given" if u_in is not None else "auto (thinnest across the grain, outer side up)",
                grain_off_y_deg=round(tilt, 2), grain_axis=grain_axis, matrix=M.round(9).tolist(),
                skin_top=round(float(-(Tb[:, :, 2].max())), 4), skin_bottom=round(float(t + Tb[:, :, 2].min()), 4)))
    return Tb, M, info


def lay_candidates(tris, w, h, t, grain=None, up=None):
    """Finite auto poses for a typed blank (inches); explicit directions (unitless) retain their pose."""
    if _vec(grain, "grain") is not None or _vec(up, "up") is not None:
        yield lay(tris, w, h, t, grain=grain, up=up)
        return
    along = "y" if h >= w else "x"
    first = lay(tris, w, h, t, grain_axis=along)
    seen = {tuple(np.round(first[1][:3, :3].reshape(-1), 6))}
    yield first
    T = np.asarray(tris, float).reshape(-1, 3, 3)
    axes = principal_axes(T)
    # Also try the design faces: a modelled outer face can be square to X/Y/Z
    # even when surface-weighted principal axes lean away from it.
    ups = [(f"principal axis {i + 1}", u) for i, u in enumerate(axes)] + [(f"design {name}", u) for name, u in zip("XYZ", np.eye(3))]
    for name, u in ups:
        g = max((a for a in axes if abs(a @ u) < 0.95), key=lambda a: _extent(T.reshape(-1, 3), a - (a @ u) * u))
        for flip_up in (1, -1):
            for flip_grain in (1, -1):
                Tb, M, info = lay(tris, w, h, t, grain=flip_grain * g, up=flip_up * u, grain_axis=along)
                key = tuple(np.round(M[:3, :3].reshape(-1), 6))
                if key in seen:
                    continue
                seen.add(key)
                info.update(grain_from=f"auto (principal grain along blank {along.upper()})", up_from=f"auto ({name}, flip {flip_up:+d})")
                yield Tb, M, info


# ------------------------------------------------------------------------------------------------ heightmaps
def zbuffers(Tb, res, nx, ny):
    """(top: highest triangle over each node, bottom: lowest) on the blank grid (node j at x = j * res), nan where none"""
    from ..cam_more_api import zbuffer
    top = zbuffer(Tb, 0.0, 0.0, res, nx, ny)
    Tn = Tb.copy()
    Tn[:, :, 2] *= -1.0
    bot = -zbuffer(Tn, 0.0, 0.0, res, nx, ny)
    top = np.where(np.isfinite(top), top, np.nan)
    bot = np.where(np.isfinite(bot), bot, np.nan)
    return top, bot


def sprue_rule(thickness, length):
    """R4's sprues (cam/cam_prep.py sprues): bars at 50 % of the part's length (25 / 75 % past 6 in, 18 / 50 / 82 % past 20 in), both X
    sides; 1/2 wide x 3/8 thick up to a 3 in part, else 3/4 x 1/2"""
    fr = [0.5] if length < 6 else ([0.28, 0.72] if length < 20 else [0.18, 0.5, 0.82])
    w, hh = (0.5, 0.375) if thickness <= 3.0 else (0.75, 0.5)
    return fr, w, hh


def heightmaps(Tb, w, h, t, res=None, parting=None, overlap=OVERLAP, moat=MOAT, sprues=True):
    """(side A's model, side B's model (B's depths, in the top view's orientation), the part's cover, info) - every array on the blank
    grid, node (i, j) at (j * res, i * res) from the blank's front-left corner. parting: the depth (from the blank top) where the two
    sides meet - default half the part's thickness (= R4's: the blank's half for a centred part)."""
    from scipy import ndimage
    res = _size(res) if res not in (None, "") else max(0.01, round(math.sqrt(w * h / 2.5e6), 3))
    nx, ny = int(math.ceil(w / res)) + 1, int(math.ceil(h / res)) + 1
    top, bot = zbuffers(Tb, res, nx, ny)
    cover = np.isfinite(top)
    if cover.sum() < 9:
        raise ValueError("the laid part covers less than 9 grid cells of the blank")
    ztop, zbot = float(np.nanmax(top)), float(np.nanmin(bot))
    th = ztop - zbot
    p_def = -ztop + th / 2.0
    p = _size(parting) if parting not in (None, "") else p_def
    ov = _size(overlap if overlap not in (None, "") else OVERLAP)
    moat = _size(moat) if moat not in (None, "") else MOAT
    if not (-ztop < p < -zbot):
        raise ValueError(f"parting depth {p:.4f}: it must lie inside the part ({-ztop:.4f} .. {-zbot:.4f} below the blank top)")
    # 10-24 (#192): the default (auto_overlap) is the finishing ball's radius + 0.05, 0.30 for T29's 1/2 in ball, and the old
    # 1/4 in cap refused it on arm_mid. The cap is the largest ball's radius + 0.05 with room to type: 1/2 in.
    if not 0.0 <= ov <= 0.5:
        raise ValueError(f"overlap {ov}: 0 .. 1/2 in (each side cuts this far past the parting plane so the halves meet)")
    dA, dB = p + ov, (t - p) + ov                      # each side's deepest cut, from its own top

    # R01 (card c3, Rowan CALL 62): no side is ever laid deeper than the blank, at ANY parting. Each side cuts from its own
    # top - side A p + overlap, side B (t - p) + overlap - so side A stays inside the blank only while p <= t - overlap,
    # and side B only while p >= overlap. Past that a side cuts through the blank from its face (Rowan: parting 0.4,
    # overlap 0.5, a 2.0 in blank -> side B 2.1 in). The bound holds at every parting, not only where the thinner side is
    # >= 1/2 in (the old hole: applied only above 1/2 in, so a parting under it still laid a side through).
    if dA > t + 1e-9 or dB > t + 1e-9:
        if 2 * ov > t + 1e-9:
            raise ValueError(f"overlap {ov:g} in is over half the {t:g} in blank - no parting keeps both sides inside it; "
                             f"type an overlap under {t / 2:.3f} in")
        raise ValueError(f"a side would be laid deeper than the {t:g} in blank: side A cuts {dA:.3f} in and side B {dB:.3f} in "
                         f"from its own top (parting {p:.4f}, overlap {ov:g}). The thinner side of the parting must be at least the "
                         f"overlap; a parting of {ov:.3f} .. {t - ov:.3f} in keeps both sides inside the blank")
    dist = ndimage.distance_transform_edt(~cover) * res
    ring = (~cover) & (dist <= float(moat))
    ZA = np.zeros((ny, nx))
    ZB = np.zeros((ny, nx))
    ZA[cover] = np.maximum(top[cover], -dA)
    ZB[cover] = np.maximum(-t - bot[cover], -dB)
    ZA[ring], ZB[ring] = -dA, -dB
    spec = []
    sprue_mask = np.zeros_like(cover)
    if sprues:
        ys = np.arange(ny) * res
        xs = np.arange(nx) * res
        rows_any = np.nonzero(cover.any(axis=1))[0]
        y0p, y1p = ys[rows_any[0]], ys[rows_any[-1]]
        fr, sw, sh = sprue_rule(th, y1p - y0p)
        for f in fr:
            yc = y0p + f * (y1p - y0p)
            band = np.abs(ys - yc) <= sw / 2.0
            cb = cover[band].any(axis=0)
            if not cb.any():
                continue
            j0, j1 = int(np.nonzero(cb)[0][0]), int(np.nonzero(cb)[0][-1])
            for side, sel in (("+X", xs > xs[j1] - 0.02), ("-X", xs < xs[j0] + 0.02)):
                m = np.zeros_like(cover)
                m[np.ix_(band, sel)] = True
                m &= (~cover) & (dist <= float(moat) + 2 * res)
                if not m.any():
                    continue
                ZA[m] = np.maximum(ZA[m], -(p - sh / 2.0))
                ZB[m] = np.maximum(ZB[m], -(t - p - sh / 2.0))
                sprue_mask |= m
                spec.append(dict(side=side, y=round(float(yc), 3), w=sw, h=sh, z_top=round(-(p - sh / 2.0), 4), z_bottom=round(-(p + sh / 2.0), 4)))
    # what the clip leaves: part surface beyond its side's reach (an up-facing surface below the parting plane, a down-facing one above)
    left_A = np.where(cover, np.maximum(-dA - top, 0.0), 0.0)
    left_B = np.where(cover, np.maximum(bot - (-(t - dB)), 0.0), 0.0)
    best = best_parting(top, bot, cover, t, ov)
    xs_c, ys_c = np.nonzero(cover.any(axis=0))[0], np.nonzero(cover.any(axis=1))[0]
    info = dict(res=res, nx=nx, ny=ny, parting=round(p, 4), parting_default=round(p_def, 4), overlap=ov, side_depth_a=round(dA, 4),
                side_depth_b=round(dB, 4), moat=float(moat), sprues=spec, part_top=round(ztop, 4), part_bottom=round(zbot, 4),
                thickness=round(th, 4), covered_pct=round(float(cover.mean() * 100), 1),
                footprint=[round(float(xs_c[0] * res), 3), round(float(ys_c[0] * res), 3), round(float(xs_c[-1] * res), 3), round(float(ys_c[-1] * res), 3)],
                clip_left_max=round(float(max(left_A.max(), left_B.max())), 4),
                clip_left_cells=int(((left_A > LEFT_TOL) | (left_B > LEFT_TOL)).sum()),
                best_parting=best, sprue_mask=sprue_mask)        # (the mask: the API keeps it in the part's outline file, not in the record)
    return ZA, ZB, cover, top, bot, ring, info


DETAIL_TOOL = 7         # the 1/4 ball detail pass after a long 1/2 ball finish (two_sided_api.DETAIL_TOOL)
FINISH_STEPOVER = 0.05  # the 3D Parallel finish rows (cam_ops' default for the balls)
DETAIL_STEPOVER = 0.02  # the detail's rows (two_sided_api.DETAIL)
DETAIL_COARSE = 0.02    # the detail estimate's grid: at least this (a 1/4 ball spans 12 cells)
# a pose losing more than this share of a side's surface to detail out of the 1/4 ball's reach ranks after every pose that does not:
# arm_scroll_R's auto pose lost 11.4 % on side A and its Detail failed its audit at 6.2 % uncut (limit 3 %); R4's pose lost 1.3 / 3.2 %
# and its Details left 0.91 / 1.82 %. The audit's uncut ran 0.55-0.7 x this share, so 6 % is about the audit's 3-4 %.
DETAIL_LOST_MAX = 0.06


def detail_out_of_reach(Z, cover, res, finish_tool):
    """Ladder #196 (10-24): the share of the part's surface (cover) where the finishing ball leaves wood the 1/4 detail ball would take
    (its reach + ridges better by more than 0.012, the audit's scallop) but DEEPER than the detail's depth limit (its reach - 0.025),
    so nothing takes it: the grooves the 1/2 ball cannot enter, below 1.1 in. Z: the side's model (from its own top), inches. 0 when
    the finish is the detail ball itself. arm_scroll_R side A: the auto pose 11.5 % (its Side A Detail failed at 6.2 % uncut),
    R4's pose 1.3 % (0.91 % uncut)."""
    from . import bits as B
    from . import relief_cam as RC
    from . import geom as G
    if finish_tool == DETAIL_TOOL:
        return 0.0
    if not cover.any():
        return 0.0
    rows, cols = np.nonzero(cover)                            # only round the part (the frame and most of the moat are flat)
    m = int(math.ceil(0.4 / res))
    sl = (slice(max(0, rows.min() - m), rows.max() + m + 1), slice(max(0, cols.min() - m), cols.max() + m + 1))
    k = max(1, int(round(DETAIL_COARSE / res)))
    Zc, cv, r = Z[sl][::k, ::k], cover[sl][::k, ::k], res * k
    if not cv.any():
        return 0.0
    ny, nx = Zc.shape
    bnd = G.Polygon([(0, 0), ((nx - 1) * r, 0), ((nx - 1) * r, (ny - 1) * r), (0, (ny - 1) * r)])
    left_f = RC.after(Zc, 0, 0, r, bnd, finish_tool) + RC.scallop(Zc, r, finish_tool, FINISH_STEPOVER, 45.0)
    left_d = RC.after(Zc, 0, 0, r, bnd, DETAIL_TOOL) + RC.scallop(Zc, r, DETAIL_TOOL, DETAIL_STEPOVER, 45.0)
    limit = B.reach(DETAIL_TOOL) - 0.025
    lost = cv & (left_f - left_d > 0.012) & (Zc < -limit)
    return float(lost.sum()) / float(cv.sum())


def lay_cost(Tb, top, bot, cover, info, t, finish_tools, models=None):
    """Dimensionless machining loss, not a promise that an NC audit will pass.
    models: (ZA, ZB) - with them the detail the 1/4 ball cannot reach counts too (detail_out_of_reach, #196).

    Hidden column gaps, clipped faces, ball contact beyond measured reach, and
    side depth/reach all count. Equal costs retain the longest-axis grain pose.
    Areas are projected grid areas, consistently compared on the same blank.
    """
    from scipy import ndimage
    from . import bits as B
    res = info["res"]
    H, n = column_hits(Tb, 0.0, 0.0, res, info["nx"], info["ny"])
    occupied = np.zeros(cover.shape)
    for k in range(0, H.shape[2] - 1, 2):
        a, b = H[:, :, k], H[:, :, k + 1]
        occupied += np.where(np.isfinite(a) & np.isfinite(b), b - a, 0.0)
    lo = np.min(np.where(np.isfinite(H), H, np.inf), axis=2)
    hi = np.max(np.where(np.isfinite(H), H, -np.inf), axis=2)
    gap = np.where(cover & (n >= 2) & (n % 2 == 0), np.maximum(hi - lo - occupied, 0), 0)
    # An overflowed crossing list cannot establish visibility: penalize it fully.
    gap = np.where(n >= H.shape[2], t, gap)
    hidden = gap > LEFT_TOL
    count = int(cover.sum())
    steep = 0
    excess = []
    _, nearest = ndimage.distance_transform_edt(~cover, return_indices=True)
    for surface, depth, tool in zip((top, -t - bot), (info["side_depth_a"], info["side_depth_b"]), finish_tools):
        reach, radius = B.reach(tool), B.bit(tool)["dia"] / 2.0
        filled = surface[tuple(nearest)]
        gy, gx = np.gradient(filled, res)
        cos = 1.0 / np.sqrt(1.0 + gx * gx + gy * gy)
        # A sloped face touches above the ball tip; a vertical wall needs a full radius.
        steep += int((cover & (-surface + radius * (1.0 - cos) > reach + FINISH_TOL)).sum())
        excess.append(max(0.0, depth - reach))
    terms = dict(undercut_cells=int(hidden.sum()), undercut_area=float(hidden.sum() * res * res),
                 undercut_max=float(gap.max()), clipped_cells=info["clip_left_cells"], clip_left_max=info["clip_left_max"],
                 side_depth_a=info["side_depth_a"], side_depth_b=info["side_depth_b"],
                 finish_reach_a=B.reach(finish_tools[0]), finish_reach_b=B.reach(finish_tools[1]),
                 depth_excess_a=excess[0], depth_excess_b=excess[1], steep_share=steep / (2.0 * count))
    detail = ([detail_out_of_reach(Z, cover, res, tool) for Z, tool in zip(models, finish_tools)] if models is not None else [0.0, 0.0])
    terms.update(detail_lost_a=round(detail[0], 4), detail_lost_b=round(detail[1], 4))
    terms["total"] = (terms["detail_lost_a"] + terms["detail_lost_b"] + terms["undercut_cells"] / count + terms["undercut_max"] / t
                      + terms["clipped_cells"] / count + terms["clip_left_max"] / t
                      + sum(excess) / t + terms["steep_share"])
    return terms


def best_parting(top, bot, cover, t, ov):
    """the parting depth that leaves the least part surface out of both sides' reach (scanned in 0.01 steps) - a suggestion"""
    tz, bz = top[cover], bot[cover]
    best = None
    for p in np.arange(-np.nanmax(tz) + 0.02, -np.nanmin(bz) - 0.02, 0.01):
        v = float(np.maximum(-(p + ov) - tz, 0).sum() + np.maximum(bz + (p - ov), 0).sum())
        if best is None or v < best[0] - 1e-12:
            best = (v, float(p))
    return None if best is None else round(best[1], 3)


def zone_vectors(cover, ring, res):
    """the part + its moat as closed vectors in blank inches (the side ops' boundary)"""
    from . import cam3d as C3
    P = C3.mask_polys(cover | ring, 0.0, 0.0, res).buffer(res, join_style=2).simplify(0.003)
    out = []
    for g in getattr(P, "geoms", [P]):
        if g.is_empty:
            continue
        out.append(dict(closed=True, pts=[[round(x, 4), round(y, 4)] for x, y in list(g.exterior.coords)[:-1]]))
    return out


BALL_MARGIN = 0.05      # past the ball's radius: room for a touch-off / blank-thickness error at the flip (auto_overlap's default)


def ball_overlap(overlap, tool, what="the overlap"):
    """(problem, note) for the two sides' finishing balls meeting at the parting line (ladder #207, 10-24).

    A ball riding a vertical wall touches it only at its centre's height; below the centre it curves away. With its tip `overlap`
    past the parting plane, side A's centre is (r - overlap) above the plane and side B's the same below it, so the two balls meet
    on the wall when overlap >= r. Short by d = r - overlap, each ball stands off the wall at the plane by r - sqrt(r^2 - d^2): the
    ridge round the parting line. Accepted while that ridge is within FINISH_TOL (0.003, our audit's own surface tolerance): the
    least overlap is r - sqrt(2 r tol - tol^2) (T29 0.211, T7 0.098). Below it the balls certainly leave a ridge over tolerance
    on a near-vertical wall the flat rougher only stepped down (its 1/4 levels) -> problem. From there to r + 0.05 it is accepted with
    a note: the balls meet, but with no margin for a touch-off error, so the parting line relies on the Two-Sided Check
    (R4's real arm programs ran at ~0.245 with T29). r + 0.05 and over -> (None, None). Lengths in inches."""
    from . import bits as B
    r = B.bit(tool)["dia"] / 2.0
    want = r + BALL_MARGIN
    least = r - math.sqrt(2.0 * r * FINISH_TOL - FINISH_TOL ** 2)
    overlap = _size(overlap)
    if overlap >= want - 1e-6:
        return None, None
    d = max(0.0, r - overlap)
    ridge = r - math.sqrt(max(0.0, r * r - d * d)) if d < r else r
    ball = f"T{tool}'s {2 * r:g} in ball"
    if overlap < least - 1e-6:
        return (f"{what} {overlap:.3f} in is short of the {least:.3f} in {ball} needs ({want:.3f} in with the 0.05 margin): a ball "
                f"cleans a wall only down to its centre, so each side's ball must reach about its radius ({r:g} in) past the parting "
                f"line for the two to meet; at {overlap:.3f} in they leave a ridge {ridge:.3f} in proud round the parting line (over "
                f"the {FINISH_TOL:g} in tolerance). Type an overlap of at least {least:.3f} in, or leave it blank for {want:.3f} in"), None
    return None, (f"{what} {overlap:.3f} in is under {ball}'s radius + 0.05 ({want:.3f} in): the balls meet at the parting line "
                  f"(ridge {ridge:.4f} in, within {FINISH_TOL:g}) with no margin for a touch-off error - the parting line relies on "
                  "the Two-Sided Check")


def moat_reach_problem(p, t, overlap, reaches):
    """A conservative through-moat contract: preserve the full wall-cleaning overlap."""
    required = (p + overlap, t - p + overlap)
    if all(reach >= depth - 1e-6 for reach, depth in zip(reaches, required)):
        return None
    def pair(values):
        return f"{values[0]:.3f}" if abs(values[0] - values[1]) < 1e-6 else f"A {values[0]:.3f} / B {values[1]:.3f}"
    maximum = max(0.0, sum(reaches) - 2.0 * overlap)
    return (f"each side reaches {pair(reaches)} in of the {pair(required)} in the moat needs: "
            f"the part stays in the frame; the blank can be at most {maximum:.3f} in thick, "
            "or measure/choose a longer bit (then Lay Part on Blank again)")


def moat_access_problem(ZA, ZB, cover, info, tools):
    """Optimistic flat-cutter sweeps at the parting plane, excluding intentional sprues.

    A centre must fit its whole inflated cutter below the plane. Dilating those
    centres by the real radius gives every column any possible path can clear.
    If even that cannot open the moat, no per-program target audit can rescue it.
    """
    from scipy import ndimage
    from . import bits as B
    res, p = info["res"], info["parting"]
    radius = max(B.bit(n)["dia"] / 2.0 for n in tools)
    if info["moat"] < 2 * radius + 1.2 * res:
        return (f"the {info['moat']:g} in moat is too narrow for the {2 * radius:g} in roughing bit: "
                "the part stays in the frame; widen the moat or choose a bit that fits and reaches")
    dist = ndimage.distance_transform_edt(~cover) * res
    spr = ndimage.binary_dilation(info["sprue_mask"], iterations=max(1, int(round(0.3 / res))))
    middle = ~cover & (dist > 0.3) & (dist <= info["moat"] - 0.1) & ~spr
    if not middle.any():
        return "the moat has no checkable through channel: the part stays in the frame; widen the moat"
    opened = []
    # The second model is measured from the opposite top.
    t = info["side_depth_a"] + info["side_depth_b"] - 2 * info["overlap"]
    for Z, depth, tool in zip((ZA, ZB), (p, t - p), tools):
        r = B.bit(tool)["dia"] / 2.0
        centres = ndimage.distance_transform_edt(Z < -depth - 0.001) * res >= r + 0.6 * res
        opened.append(ndimage.distance_transform_edt(~centres) * res <= r)
    blocked = middle & ~(opened[0] & opened[1])
    if blocked.any():
        return (f"the moat has {int(blocked.sum())} tool-inaccessible cells at the parting plane: "
                "the part stays in the frame; widen the moat, change the sprues or choose a bit that fits and reaches")
    return None


def refuse_unsafe_moat(cozy, doc, pl):
    """Generate/Publish also catch older ball-capped models and edited tools/depths."""
    from . import bits as B
    rec = cozy.store.recipe(doc)
    lay = (rec.get("model") or {}).get("lay")
    if not lay:
        return
    t, p = float(rec["stock"]["t"]), float(lay["parting"])
    # The lay's overlap must let the biggest finishing ball meet the other side's at the parting line (ball_overlap: refused only
    # where the ridge is certain, #207). The rougher must then reach the lay's own side depths, however far a short ball goes (#203).
    balls = {q["tool"] for s in pl["setups"] for q in s["programs"] if B.bit(q["tool"])["shape"] == "ball"}
    overlap = float(lay["overlap"])
    if balls:
        problem, _ = ball_overlap(overlap, max(balls, key=lambda n: B.bit(n)["dia"]), "the lay's overlap")
        if problem:
            raise ValueError(problem + " - then Lay Part on Blank again")
    reaches, rough_ops = [], []
    for face, key in (("top", "side_depth_a"), ("bottom", "side_depth_b")):
        ops = [q for s in pl["setups"] for q in s["programs"]
               if q.get("face", "top") == face and q["kind"] in ("adaptive3d", "pocket3d", "zlevel")
               and B.bit(q["tool"])["shape"] == "flat"]
        def depth(q):
            return min(float(lay[key]), B.reach(q["tool"]), float(q["eff"].get("max_depth", 0)),
                       float(q["eff"].get("depth_limit", t))) - max(0.0, float(q["eff"].get("allowance", 0)))
        best = max(ops, key=depth, default=None)
        reaches.append(depth(best) if best is not None else 0.0)
        rough_ops.append(best)
    problem = moat_reach_problem(p, t, overlap, reaches)
    if problem:
        raise ValueError(problem)

    model = rec["model"]
    Tb = np.load(cozy.store.p(doc, *lay["part"].split("/")))
    _, _, cover, _, _, _, hi = heightmaps(Tb, float(rec["stock"]["w"]), float(rec["stock"]["h"]), t,
        res=float(model["res"]), parting=p, overlap=float(lay["overlap"]), moat=float(lay["moat"]), sprues=bool(lay["sprues"]))
    targets = [np.load(cozy.store.p(doc, *model[k].split("/"))) for k in ("file", "file_b")]
    if any(Z.shape != cover.shape or not np.isfinite(Z).all() for Z in targets):
        raise ValueError("the moat model no longer matches the blank - Lay Part on Blank again before Generate")
    targets = [np.maximum(Z + max(0.0, float(q["eff"].get("allowance", 0))), -d)
               for Z, q, d in zip(targets, rough_ops, reaches)]
    problem = moat_access_problem(*targets, cover, hi, [q["tool"] for q in rough_ops])
    if problem:
        raise ValueError(problem)


def fit_problems(info, w, h, t, ring, cover, holddown, tool_r=0.25):
    """every reason the laid part does not fit its blank (empty = it fits), with the numbers"""
    from scipy import ndimage
    res = info["res"]
    out = []
    if info["thickness"] + 2 * SKIN_MIN > t + 1e-9:
        out.append(f"the part lies {info['thickness']:.3f} thick - the {t:g} blank needs to be at least {info['thickness'] + 2 * SKIN_MIN:.3f} "
                   f"({SKIN_MIN} of wood above and below it)")
    cut = cover | ring
    js, is_ = np.nonzero(cut.any(axis=0))[0], np.nonzero(cut.any(axis=1))[0]
    x0, x1, y0, y1 = js[0] * res, js[-1] * res, is_[0] * res, is_[-1] * res
    walls = dict(left=x0, right=w - x1, front=y0, back=h - y1)
    thin = {k: v for k, v in walls.items() if v < WALL_MIN - 1e-9}
    if thin:
        sx = info["footprint"][2] - info["footprint"][0]
        sy = info["footprint"][3] - info["footprint"][1]
        need_w, need_h = sx + 2 * (info["moat"] + WALL_MIN), sy + 2 * (info["moat"] + WALL_MIN)
        out.append(f"the part ({sx:.3f} x {sy:.3f} laid flat) + its {info['moat']:g} in moat leaves only "
                   + ", ".join(f"{v:.3f} at the {k}" for k, v in thin.items())
                   + f" of frame (at least {WALL_MIN}) - the blank must be at least {need_w:.3f} x {need_h:.3f} (it is {w:g} x {h:g})")
    pts = (holddown or {}).get("points") or []
    kind = (holddown or {}).get("kind", "screws")
    if kind in ("screws", "clamps") and pts:
        r = float((holddown or {}).get("r") or 0.25) + float(tool_r) + SCREW_CLEAR      # head + the widest bit's edge past the moat + clear
        dist = ndimage.distance_transform_edt(~cut) * res
        for side, P in (("side A", pts), ("side B (the blank turned over)", [[w - a, b] for a, b in pts])):
            for k, (a, b) in enumerate(P):
                # in the blank frame both sides' moats are the same (side B's is the mirror of the mirror)
                aa = a if side == "side A" else w - a
                jj, ii = int(round(aa / res)), int(round(b / res))
                if not (0 <= ii < dist.shape[0] and 0 <= jj < dist.shape[1]):
                    out.append(f"{kind[:-1]} {k + 1} ({a:.3f}, {b:.3f}) on {side} is off the blank")
                    continue
                if dist[ii, jj] < r - 1e-9:
                    out.append(f"{kind[:-1]} {k + 1} at ({a:.3f}, {b:.3f}) in on {side} is {dist[ii, jj]:.3f} in from the cut round the part - it needs "
                               f"{r:.3f} in clear (its {r - SCREW_CLEAR - float(tool_r):g} in head + the bit's {float(tool_r):g} in edge + {SCREW_CLEAR} in safety), "
                               f"misses by {r - dist[ii, jj]:.3f} in; "
                               "move it to the frame or grow the blank")
    return out


# ------------------------------------------------------------------------------------------------ verify: side A then side B, in wood
@lru_cache(maxsize=1)
def _column_kernel():
    """Compile once: pose scoring visits the same rasterizer many times."""
    import numba

    @numba.njit
    def run(T, x0, y0, res, nx, ny, K):
        H = np.full((ny, nx, K), np.nan)
        n = np.zeros((ny, nx), np.int64)
        for t in range(T.shape[0]):
            ax, ay, az = T[t, 0, 0], T[t, 0, 1], T[t, 0, 2]
            bx, by, bz = T[t, 1, 0], T[t, 1, 1], T[t, 1, 2]
            cx, cy, cz = T[t, 2, 0], T[t, 2, 1], T[t, 2, 2]
            det = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
            if abs(det) < 1e-14:
                continue
            j0 = max(int(math.floor((min(ax, bx, cx) - x0) / res)), 0)
            j1 = min(int(math.ceil((max(ax, bx, cx) - x0) / res)), nx - 1)
            i0 = max(int(math.floor((min(ay, by, cy) - y0) / res)), 0)
            i1 = min(int(math.ceil((max(ay, by, cy) - y0) / res)), ny - 1)
            for i in range(i0, i1 + 1):
                y = y0 + i * res
                for j in range(j0, j1 + 1):
                    x = x0 + j * res
                    l1 = ((by - cy) * (x - cx) + (cx - bx) * (y - cy)) / det
                    l2 = ((cy - ay) * (x - cx) + (ax - cx) * (y - cy)) / det
                    l3 = 1.0 - l1 - l2
                    if l1 >= 0.0 and l2 >= 0.0 and l3 > 0.0 and n[i, j] < K:     # half-open: a shared edge counts once
                        H[i, j, n[i, j]] = l1 * az + l2 * bz + l3 * cz
                        n[i, j] += 1
        return H, n
    return run


def column_hits(Tb, x0, y0, res, nx, ny, K=8):
    """Sorted surface crossings per grid node; n == K means the list may be truncated."""
    H, n = _column_kernel()(np.ascontiguousarray(Tb, dtype=np.float64), float(x0), float(y0), float(res), int(nx), int(ny), int(K))
    return np.sort(H, axis=2), n


def stamp_mirrored(fld, nc_path, x_sum):
    """cut a side B program into a field on side A's grid: every move's X turned over (x -> x_sum - x, x_sum = the blank's x0 + x1),
    so the bit is stamped EXACTLY where it cut, seen from side A (sim.prestamp's runs, mirrored)"""
    from . import sim
    tool, mv = sim.read_nc(nc_path)
    run, prev = [], None
    for k, x, y, z, ln in mv:
        if None in (x, y, z):
            continue
        p = (x_sum - x, y, z)
        if k == 1 and prev is not None:
            if not run:
                run = [prev]
            run.append(p)
        elif run:
            fld.stamp_path(np.array(run), tool)
            run = []
        prev = p
    if run:
        fld.stamp_path(np.array(run), tool)


def simulate(files_a, files_b, rect, t, res=0.01):
    """the wood after side A's programs, then side B's (cut in the turned-over frame): (wood top, wood bottom) on a G54 grid over the
    blank rect = (x0, y0, x1, y1), both as z from side A's top (bottom = -t where side B cut nothing).
    Side B is stamped with its X turned over onto side A's own grid (10-24, lower_back_rail): resampling B's field at the mirrored
    x (x0 + x1 - x falls between B's nodes unless the blank is a whole number of cells wide - 5.8125 / 0.01 is 581.25) blended each
    vertical wall with the moat beside it: where a wall falls in the wrong part of a cell, the wall's whole height read as a 'gouge'
    along that edge with the bit only touching it (0.7 in on a test box; lower_back_rail's 0.163 on one long edge is the case)."""
    from . import sim
    x0, y0, x1, y1 = rect
    fa = sim.Field((x0, y0, x1, y1), res)
    for f in files_a:
        sim.prestamp(fa, f)
    fb = sim.Field((x0, y0, x1, y1), res)
    for f in files_b:
        stamp_mirrored(fb, f, x0 + x1)
    return fa, fa.S.astype(float), -float(t) - fb.S.astype(float)


def _wall_resolved(g, has, z, cliff=0.1):
    """g on the part's wall nodes (a non-part neighbour, or a jump of more than `cliff` to a neighbour) limited to the largest g of
    the part nodes beside it (4-neighbours); interior nodes unchanged"""
    from scipy import ndimage
    zz = np.where(has, z, 0.0)
    jump = np.zeros_like(zz)
    for ax in (0, 1):
        d = np.abs(np.diff(zz, axis=ax))
        sl_a = [slice(None)] * 2
        sl_b = [slice(None)] * 2
        sl_a[ax], sl_b[ax] = slice(1, None), slice(None, -1)
        jump[tuple(sl_a)] = np.maximum(jump[tuple(sl_a)], d)
        jump[tuple(sl_b)] = np.maximum(jump[tuple(sl_b)], d)
    wall = has & (~ndimage.minimum_filter(has, size=3, mode="constant", cval=False) | (jump > cliff))
    if not wall.any():
        return g
    interior = has & ~wall
    gn = np.where(interior, g, -np.inf)                       # only INTERIOR neighbours speak (an edge's own line all reads alike)
    best = np.full_like(gn, -np.inf)
    best[1:, :] = np.maximum(best[1:, :], gn[:-1, :])
    best[:-1, :] = np.maximum(best[:-1, :], gn[1:, :])
    best[:, 1:] = np.maximum(best[:, 1:], gn[:, :-1])
    best[:, :-1] = np.maximum(best[:, :-1], gn[:, 1:])
    out = g.copy()
    ok = wall & np.isfinite(best)                             # a wall node with no interior neighbour (a thin fin) stays strict
    out[ok] = np.minimum(g[ok], best[ok])
    return out


def _bit_wide(g):
    """g with every over-tolerance cell that is not part of a 2 x 2 block of over-tolerance cells held to the tolerance"""
    from scipy import ndimage
    m = g > FINISH_TOL
    if not m.any():
        return g
    keep = ndimage.binary_opening(m, structure=np.ones((2, 2), bool))
    return np.where(m & ~keep, np.minimum(g, FINISH_TOL), g)


def compare(Tb, rect, t, top_w, bot_w, res, parting, overlap, moat, sprues, fa):
    """the simulated wood (top_w / bot_w on fa's G54 grid) against the laid part (Tb in the blank frame) - numbers"""
    from scipy import ndimage
    x0, y0 = rect[0], rect[1]
    ny, nx = top_w.shape
    # the part on the same nodes (G54 node j = x0 + j * res = blank j * res)
    K = 16                                                     # 10-24: K=8 cut short the L14 side rails / front rail / back panel
    while True:                                                # (10-12 crossings): a truncated list read the part's top LOW and could
        H, n = column_hits(Tb, 0.0, 0.0, res, nx, ny, K=K)     # hide a gouge. Never judge on a full list: widen until none is full
        if not (n >= K).any():
            break
        K *= 2
    has = n >= 2
    ztop = np.where(has, np.nanmax(np.where(np.isfinite(H), H, -np.inf), axis=2), np.nan)
    zbot = np.where(has, np.nanmin(np.where(np.isfinite(H), H, np.inf), axis=2), np.nan)
    occ = np.zeros((ny, nx))
    for k in range(0, H.shape[2] - 1, 2):
        a, b = H[:, :, k], H[:, :, k + 1]
        occ += np.where(np.isfinite(a) & np.isfinite(b), b - a, 0.0)
    undercut = np.where(has, (ztop - zbot) - occ, 0.0)
    # the part wood each side really took: the SOLID stretches of the column (crossing pairs) above side A's wood / below side B's.
    # 'top - wood' counted a column's undercut gap as part (back_panel 10-25: 0.22 in 'gouges' under its edge moulding's overhang,
    # 0.14-0.19 in of undercut there). Where nothing solid was taken, the old signed reading is kept (how far the wood stands off).
    took_t = np.zeros((ny, nx))
    took_b = np.zeros((ny, nx))
    for k in range(0, H.shape[2] - 1, 2):
        a, b = H[:, :, k], H[:, :, k + 1]
        ok = np.isfinite(a) & np.isfinite(b)
        took_t += np.where(ok, np.clip(b - np.maximum(a, top_w), 0.0, None), 0.0)
        took_b += np.where(ok, np.clip(np.minimum(b, bot_w) - a, 0.0, None), 0.0)
    gouge_t = np.where(has, np.where(took_t > 0, took_t, ztop - top_w), -1.0)   # > 0: side A took part wood
    gouge_b = np.where(has, np.where(took_b > 0, took_b, bot_w - zbot), -1.0)   # > 0: side B took part wood
    # On a vertical wall's own line the column only grazes the face: its "part top / bottom" there has no answer (back_panel 10-25:
    # 1,878 'gouge' cells, every one a single line on the panel's outer edges x 2.01 / 13.11, y 2.03 / 3.46). A wall node's gouge
    # counts only where a part node beside it (one cell in) shows it too: any cut a cell or more into a wall still fails; what the
    # grid cannot resolve (under one 0.01 cell sideways) is not called a gouge. Every other node keeps the strict vertical reading.
    gouge_t = _wall_resolved(gouge_t, has, ztop)
    gouge_b = _wall_resolved(gouge_b, has, zbot)
    # A bit that cuts more than FINISH_TOL into the part leaves a mark at least 2 sqrt(2 r tol) wide - 0.039 in even for the 1/8 tapered
    # ball's tip (r 1/16), wider for every other bit. A 'gouge' one cell (0.01) wide is no bit's cut: it is a sliver of mesh no bit can
    # leave standing (back_panel 10-25: a 0.012 in wide, 0.14 in tall lip at the panel's very edge, x 2.008-2.016, under its moulding)
    # or a column grazing a face. Counted: gouge cells at least 2 cells wide both ways (half the narrowest real mark).
    gouge_t = _bit_wide(gouge_t)
    gouge_b = _bit_wide(gouge_b)
    dist = ndimage.distance_transform_edt(~has) * res
    # the sprues (stand by design; the balls leave a fillet round them) and the moat's middle (must be cut through)
    ys = np.arange(ny) * res
    spr = np.zeros_like(has)
    for s in sprues or []:
        spr[np.abs(ys - s["y"]) <= s["w"] / 2.0 + res, :] = True
    spr &= ~has & (dist <= moat + 3 * res)
    spr_near = ndimage.binary_dilation(spr, iterations=max(1, int(round(0.3 / res)))) & ~has
    inner = ndimage.distance_transform_edt(has) * res
    # the sprue's ROOT: where it meets the part (its band + 0.15, 0.15 into the part) - sawn off and sanded, so not judged as stock
    root = np.zeros_like(has)
    for s in sprues or []:
        root[np.abs(ys - s["y"]) <= s["w"] / 2.0 + 0.15, :] = True
    root &= has & (inner <= 0.15)
    moat_m = ~has & (dist > 0.3) & (dist <= moat - 0.1) & ~spr_near
    web = np.where(moat_m, top_w - bot_w, -1.0)
    # stock left = the distance from the simulated wood's surface to the part (any direction - a heightmap's vertical reading is
    # meaningless on a wall): the part's surface sampled densely, every wood surface point near the part measured to it
    import trimesh
    from scipy.spatial import cKDTree
    m = trimesh.Trimesh(Tb.reshape(-1, 3), np.arange(len(Tb) * 3).reshape(-1, 3), process=True)
    P, _ = trimesh.sample.sample_surface(m, 1_500_000, seed=169)
    kd = cKDTree(np.vstack([P, m.vertices]))
    sample_err = float(np.sqrt(m.area / 1.5e6) * 0.6)
    near = (dist <= 0.35) & ((top_w - bot_w) > 1e-3) & ~spr_near & ~root
    Xb, Yb = np.meshgrid(np.arange(nx) * res, np.arange(ny) * res)
    left_t = np.full((ny, nx), np.nan)
    left_b = np.full((ny, nx), np.nan)
    band_all, d_all = [], []
    for Zs, L in ((top_w, left_t), (bot_w, left_b)):
        Q = np.c_[Xb[near], Yb[near], Zs[near]]
        d, _ = kd.query(Q, workers=-1)                          # (a wood point inside the part would be a gouge - the column test
                                                               # above holds every one within FINISH_TOL, so it reads as ~0 here)
        L[near] = d
        band_all.append(((inner[near] <= 0.1) | ~has[near]) & (np.abs(Zs[near] + parting) <= max(0.1, overlap + 0.05)))
        d_all.append(d)
    d_all, band_all = np.concatenate(d_all), np.concatenate(band_all)
    out = dict(
        res=res,
        part_cells=int(has.sum()),
        max_gouge_top=round(float(gouge_t[has].max()), 4), max_gouge_bottom=round(float(gouge_b[has].max()), 4),
        gouge_cells_over_tol=int(((gouge_t > FINISH_TOL) | (gouge_b > FINISH_TOL)).sum()),
        stock_left=dict(max=round(float(d_all.max()), 4), p99=round(float(np.percentile(d_all, 99)), 4), mean=round(float(d_all.mean()), 4),
                        over_tol_pct=round(float((d_all > LEFT_TOL + sample_err).mean() * 100), 2), sample_error=round(sample_err, 4)),
        parting_line=dict(
            points=int(band_all.sum()),
            max_gouge=round(float(max(gouge_t[has & (inner <= 0.1)].max(), gouge_b[has & (inner <= 0.1)].max())), 4),
            max_left=round(float(d_all[band_all].max()), 4) if band_all.any() else 0.0,
            p99_left=round(float(np.percentile(d_all[band_all], 99)), 4) if band_all.any() else 0.0,
            band=round(max(0.1, overlap + 0.05), 4),
            elsewhere_max_left=round(float(d_all[~band_all].max()), 4) if (~band_all).any() else 0.0,
            elsewhere_p99_left=round(float(np.percentile(d_all[~band_all], 99)), 4) if (~band_all).any() else 0.0),
        moat_cut_through=bool((web <= 1e-3).all()) if moat_m.any() else None,
        moat_web_max=round(float(web[moat_m].max()), 4) if moat_m.any() else None,
        sprue_thickness_median=round(float(np.median((top_w - bot_w)[spr])), 4) if spr.any() else None,
        sprue_root_columns=int(root.sum()),
        undercut_max=round(float(undercut.max()), 4), undercut_cells=int((undercut > LEFT_TOL).sum()),
    )
    out["pass_"] = bool(out["max_gouge_top"] <= FINISH_TOL and out["max_gouge_bottom"] <= FINISH_TOL
                        and out["moat_cut_through"] is not False and out["parting_line"]["max_gouge"] <= FINISH_TOL)
    maps = dict(has=has, ztop=ztop, zbot=zbot, left_t=left_t, left_b=left_b, gouge_t=gouge_t, gouge_b=gouge_b, spr=spr, undercut=undercut,
                root=root)
    return out, maps


def picture(path, top_w, bot_w, maps, rect, title):
    """the simulated part: side A seen from above, side B from below (shaded), what is left / gouged on each side, and a 3D view"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    has, spr = maps["has"], maps["spr"]
    keep = has | spr
    res = (rect[2] - rect[0]) / max(top_w.shape[1] - 1, 1)

    def shade(Z, from_below=False):
        Zs = np.where(keep, Z, np.nan)
        gy, gx = np.gradient(np.nan_to_num(Zs, nan=np.nanmin(Zs) if np.isfinite(Zs).any() else 0.0), res)
        if from_below:
            gx = -gx
        s = np.clip(0.55 + 0.45 * (-gx - gy) / np.sqrt(1 + gx ** 2 + gy ** 2), 0, 1)
        rgb = np.stack([0.86 * s + 0.1, 0.70 * s + 0.08, 0.46 * s + 0.05], -1)
        rgb[~keep] = (0.12, 0.12, 0.13)
        return np.clip(rgb, 0, 1)
    ext = (rect[0], rect[0] + (top_w.shape[1] - 1) * res, rect[1], rect[1] + (top_w.shape[0] - 1) * res)
    fig = plt.figure(figsize=(16, 9.5), facecolor="white")
    ax1 = fig.add_subplot(2, 3, 1)
    ax1.imshow(shade(top_w), origin="lower", extent=ext)
    ax1.set_title("side A, seen from above (simulated wood)", fontsize=10)
    ax2 = fig.add_subplot(2, 3, 2)
    ax2.imshow(shade(-bot_w, True)[:, ::-1], origin="lower", extent=ext)
    ax2.set_title("side B, seen from below (turned over about Y)", fontsize=10)
    dev = np.fmax(maps["left_t"], maps["left_b"])
    g = np.where(has, np.maximum(maps["gouge_t"], maps["gouge_b"]), np.nan)
    ax3 = fig.add_subplot(2, 3, 4)
    im = ax3.imshow(np.clip(dev, 0, 0.03), origin="lower", extent=ext, cmap="viridis", vmin=0, vmax=0.03)
    fig.colorbar(im, ax=ax3, fraction=0.046, label="stock left, in (wood surface to the part)")
    ax3.set_title("stock left on the part (0 .. 0.03 in)", fontsize=10)
    ax4 = fig.add_subplot(2, 3, 5)
    im = ax4.imshow(np.clip(g, -0.003, 0.01), origin="lower", extent=ext, cmap="RdYlGn_r", vmin=-0.003, vmax=0.01)
    fig.colorbar(im, ax=ax4, fraction=0.046, label="gouge, in (> 0.003 fails)")
    ax4.set_title("gouges (part wood taken), top or bottom", fontsize=10)
    ax5 = fig.add_subplot(1, 3, 3, projection="3d")
    st = max(1, int(round(0.03 / res)))
    Xg, Yg = np.meshgrid(np.arange(top_w.shape[1]) * res + rect[0], np.arange(top_w.shape[0]) * res + rect[1])
    sl = (slice(None, None, st), slice(None, None, st))
    Zt = np.where(keep, top_w, np.nan)[sl]
    Zb = np.where(keep, bot_w, np.nan)[sl]
    ax5.plot_surface(Xg[sl], Yg[sl], Zt, color="#d9b77e", linewidth=0, antialiased=False, shade=True)
    ax5.plot_surface(Xg[sl], Yg[sl], Zb, color="#b8955c", linewidth=0, antialiased=False, shade=True)
    ax5.set_box_aspect((ext[1] - ext[0], ext[3] - ext[2], max(1e-3, float(np.nanmax(Zt) - np.nanmin(Zb)))))
    ax5.view_init(elev=28, azim=-60)
    ax5.set_title("the simulated part (A + B), 3D", fontsize=10)
    for a in (ax1, ax2, ax3, ax4):
        a.set_xlabel("X (in, G54)")
        a.set_ylabel("Y (in, G54)")
    fig.suptitle(title, fontsize=12)
    fig.tight_layout()
    fig.savefig(path, dpi=110, facecolor="white")
    plt.close(fig)
    return path
