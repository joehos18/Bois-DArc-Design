"""Unit tests for deep 4-Turn relief auto-bit selection (T1/T47 + T29) and vertical-cliff _stairs protection."""
import numpy as np
from shapely.geometry import box

from cozy.vector import bits as B
from cozy.vector import geom as G
from cozy.vector import relief_cam as RC


def test_long_reach_bits_defined():
    assert B.reach(1) == 3.0
    assert B.reach(29) == 4.5
    assert B.reach(47) == 5.0
    assert B.reach(3) == 2.0
    assert (3, "relief_rough") in B.DEFAULT_FEEDS
    assert (47, "relief_rough") in B.DEFAULT_FEEDS


def test_sim_uses_reduced_neck_reach_not_flute():
    """Reduced-neck long-reach bits (T29: 1 in flute, 4.5 in reach) must not trigger false collet-nut fails at Z=-3.0."""
    import os, tempfile
    from cozy.vector import program as PG, sim
    stock_t = (0.0, 0.0, 4.0, 4.0, 6.0)
    bnd = box(0.0, 0.0, 4.0, 4.0)
    Z = np.full((21, 21), -3.0, dtype=float)
    segs = [dict(pts=[[1.0, 2.0, -3.0], [3.0, 2.0, -3.0]], feed=100.0, plunge=25.0)]
    with tempfile.TemporaryDirectory() as td:
        nc = os.path.join(td, "t29_deep.nc")
        PG.write(nc, segs, "test", "t29", "t29", 29, "4x4", "fl", "walnut", 1)
        au = sim.audit(nc, dict(kind="relief", stock=stock_t, tool=29, target=(Z, 0.0, 0.0, 0.2), region=bnd))
        assert not any("collet nut" in f for f in au["fails"]), f"Unexpected collet nut fail: {au['fails']}"


def test_rough_and_rest_rough_use_stairs_on_vertical_cliff():
    """A 1 in square clamping shoulder dropping 1.5 in in one cell must step level-then-down (no diagonal corner clip)."""
    res = 0.05
    nx, ny = 80, 40
    Z = np.full((ny, nx), -1.5, dtype=float)
    Z[:, :20] = 0.0   # 1 in square clamping end at left
    Z[:, -20:] = 0.0  # 1 in square clamping end at right
    bnd = box(0.0, 0.0, (nx - 1) * res, (ny - 1) * res)

    for fn, args in [
        (RC.rough, (Z, 0.0, 0.0, res, bnd, 1, 0.25, 0.02, 150.0, 30.0)),
        (RC.rest_rough, (Z, 0.0, 0.0, res, bnd, 2, 1, 0.125, 0.02, 200.0, 30.0)),
    ]:
        segs = fn(*args)
        assert len(segs) > 0
        # Verify no diagonal drop crosses a steep vertical cliff (> 0.05 in Z change while moving > 0.01 in XY)
        for sg in segs:
            pts = np.asarray(sg["pts"], float)
            for p, q in zip(pts[:-1], pts[1:]):
                dxy = float(np.hypot(q[0] - p[0], q[1] - p[1]))
                dz = abs(float(q[2] - p[2]))
                assert not (dz > 0.06 and dxy > 0.01), f"diagonal cliff cut detected: dxy={dxy:.4f}, dz={dz:.4f}"


def test_large_relief_sim_field_matches_cozycheck_res():
    """Large reliefs (>= 200 sq in) use 0.02 in sim.Field resolution matching CozyCheck, while small reliefs keep 0.01 in."""
    from cozy.vector import sim
    f_large = sim.field_for(dict(kind="relief", stock=(0.0, 0.0, 37.75, 6.0, 6.0)))
    f_small = sim.field_for(dict(kind="relief", stock=(0.0, 0.0, 10.0, 10.0, 1.5)))
    assert f_large.res == 0.02
    assert f_small.res == 0.01


# ------------------------------------------------------------------------------------------------ TASK_005: the T29 finish's time
def _leg(length=12.0, width=3.0, deep=1.5, res=0.05, ends=1.0):
    """a 4-Turn leg side, scaled down: square clamping ends at Z 0, between them the upper half of a turned profile (a taper and a bead)
    whose axis is `deep` down, cut to that centre plane outside it - laid out exactly as workspace.build lays a relief (padded, nothing
    outside the boundary)"""
    from shapely import contains_xy
    nx, ny = int(round(length / res)) + 1, int(round(width / res)) + 1
    x, y = np.arange(nx) * res, np.arange(ny) * res
    X, Y = np.meshgrid(x, y)
    u = np.clip((x - ends) / (length - 2 * ends), 0, 1)
    r = np.minimum(0.62 * width / 2 * (1.0 - 0.35 * u) + 0.25 * np.exp(-((u - 0.5) / 0.05) ** 2), deep - 0.02)[None, :]
    dy = np.abs(Y - width / 2)
    Z = np.where(dy < r, -deep + np.sqrt(np.maximum(r * r - dy * dy, 0.0)), -deep)
    Z = np.minimum(np.where((X <= ends) | (X >= length - ends), 0.0, Z), 0.0)
    bnd = box(0.0, 0.0, length, width)
    pad = int(np.ceil((0.25 + 0.05) / res))
    Z = np.pad(Z, pad, constant_values=0.0)
    x0 = y0 = -pad * res
    Xp, Yp = np.meshgrid(x0 + np.arange(Z.shape[1]) * res, y0 + np.arange(Z.shape[0]) * res)
    Z = np.where(contains_xy(bnd, Xp, Yp), Z, 0.0)
    return Z, x0, y0, res, bnd, (0.0, 0.0, length, width, 2 * deep)


def test_band_layers_never_cut_more_than_a_layer_or_below_the_finish():
    """relief_cam._band: a row that meets a 1 in wall of wood the rough left over a floor. Every point stays on or over the finish;
    wherever the bit goes, it never stands more than a layer below the lowest it (or the wood) was at that sample before; it ends on
    the finish at the band's start, so the final pass carries on from there"""
    n = 60
    back = np.c_[np.arange(n) * 0.0375, np.zeros(n)]
    zt = np.full(n, -1.5)                                       # the finish: a floor 1-1/2 down
    wt = zt.copy()
    wt[20:40] = -0.5                                            # the rough left a block of wood 1 in over it
    st = 0.2
    pts, zc = RC._band(back, zt, wt, 20, 39, st, came=True)
    P = np.asarray(pts)
    k = np.rint(P[:, 0] / 0.0375).astype(int)                   # each point's sample
    assert np.all(P[:, 2] >= zt[k] - 1e-9)                      # never below the finish
    low = wt.copy()
    for q, z in zip(k, P[:, 2]):
        assert z >= low[q] - st - 1e-6, (q, z, low[q])          # never more than a layer into what stood there
        low[q] = min(low[q], z)
    assert np.allclose(P[-1], [back[20, 0], back[20, 1], zt[20]])
    assert np.all(low[20:40] <= zt[20:40] + st + 0.005 + 1e-9)  # at most a layer left over the finish: the final pass takes it
    assert len(zc) == len(P)


def test_safe_sample_on_a_grid_line_reads_that_line_not_the_wall_beside_it():
    """exact_nodes: a point ON a grid line beside a wall reads the line's own nodes (the drop there); off the lines it is the old sample"""
    T = np.zeros((5, 5))
    T[:3, :] = -2.0                                             # rows 0-2 deep, rows 3-4 a wall at 0
    xs, ys = np.array([1.0, 1.5, 1.25]), np.array([2.0, 2.0, 2.5])
    old = RC._safe_sample(T, 0.0, 0.0, 1.0, xs, ys)
    new = RC._safe_sample(T, 0.0, 0.0, 1.0, xs, ys, exact_nodes=True)
    assert list(old[:2]) == [0.0, 0.0]                          # max of the 4 nodes: row 3's wall, for a point ON row 2
    assert list(new[:2]) == [-2.0, -2.0]                        # its own line
    assert new[2] == old[2]                                     # between the lines: unchanged


def test_four_turn_leg_t29_finish_audits_green_with_few_links():
    """TASK_005: the T29 finish of a (scaled-down) 4-Turn leg - rough first - passes our own audit with no plunge past T29's peck, and
    links little: before, every step-down layer of every band was its own segment, linked over the row's wood (the 37 3/4 in leg:
    23 600 segments, 19-28 h, 22 h of it climbing and plunging between them)"""
    import os, tempfile
    from cozy.vector import program as PG, sim
    Z, x0, y0, res, bnd, stock = _leg()
    top = np.minimum(RC.after(Z, x0, y0, res, bnd, 1, 0.02, inflate=1.1 * res) + 0.04, 0.0)
    segs, _ = RC.finish(Z, x0, y0, res, bnd, 29, 45.0, 0.05, 140.0, 30.0, top=top, step=0.2, cross=True, rest=None)
    rows = len(list(RC._rows(G.offset(bnd, -0.25), 45.0, 0.05, res))) * 2
    assert len(segs) < 3 * rows, (len(segs), rows)              # ~1-2 segments a row, not one per layer per band
    with tempfile.TemporaryDirectory() as td:
        rough, fin = os.path.join(td, "rough.nc"), os.path.join(td, "main.nc")
        PG.write(rough, RC.rough(Z, x0, y0, res, bnd, 1, 0.25, 0.02, 150.0, 30.0), "T", "rough", "rough", 1, "a", "d", "s", "1")
        PG.write(fin, segs, "T", "main", "main", 29, "a", "d", "s", "1")
        spec = dict(kind="relief", stock=stock, tool=29, target=(Z, x0, y0, res), region=bnd, finish=True, uncut_limit_pct=3.0,
                    scallop_grid=RC.scallop(Z, res, 29, 0.05, 45.0, True))
        fld = sim.field_for(spec)
        sim.prestamp(fld, rough)
        a = sim.audit(fin, spec, field=fld, pre_cut=True)
    assert a["pass_"], a["fails"]
    assert a["max_plunge_in"] <= B.PECK_MAX[29] + 1e-9
