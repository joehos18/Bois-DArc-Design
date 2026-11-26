"""TASK_001: the own audit of a large relief, faster - with the SAME wood.

  a) Field.stamp_path cuts the same heightfield as the loop it replaces (kept below as the reference), on flat, ball, V and tapered bits;
  b) a large relief's later programs start from the earlier program's CozyCheck wood (after_wood.npz) instead of cutting every earlier
     program again - and fall back to cutting them when that wood is missing or unreadable;
  c) a level pass costs a fraction of the profile evaluations (counted) and of the time (logged)."""
import math
import os
import time

import numpy as np
import pytest
from shapely.geometry import box

from cozy.vector import bits as B
from cozy.vector import program as PG
from cozy.vector import sim

TOL = 0.0005            # the ticket's limit; the fast path is in fact the same arithmetic on fewer cells, so the fields are EQUAL


def reference_stamp_path(fld, P, tool):
    """Field.stamp_path as it stood at 2bc9810, word for word: every merged sample cuts its whole (2n+1) x (2n+1) window"""
    f, r = tool if isinstance(tool, tuple) else B.profile_fn(tool)
    n = int(math.ceil(r / fld.res)) + 1
    P = np.asarray(P, float)
    pts = [P[:1]]
    for a, b in zip(P[:-1], P[1:]):
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        m = max(1, int(L / (fld.res * 0.5)))
        t = np.linspace(0, 1, m + 1)[1:, None]
        pts.append(a + (b - a) * t)
    Q = np.vstack(pts)
    q = np.round(Q[:, :2] / (fld.res * 0.25)).astype(np.int64)
    key = q[:, 0] * 10_000_019 + q[:, 1]
    order = np.lexsort((Q[:, 2], key))
    first = np.r_[True, key[order][1:] != key[order][:-1]]
    for x, y, z in Q[order][first]:
        ii = int(round((y - fld.y0) / fld.res))
        jj = int(round((x - fld.x0) / fld.res))
        a0, a1, b0, b1 = max(ii - n, 0), min(ii + n + 1, fld.ny), max(jj - n, 0), min(jj + n + 1, fld.nx)
        if a1 <= a0 or b1 <= b0:
            continue
        rho = np.hypot((fld.ys[a0:a1] - y)[:, None], (fld.xs[b0:b1] - x)[None, :])
        prof = f(rho).astype(np.float32)
        win = fld.S[a0:a1, b0:b1]
        np.minimum(win, np.float32(z) + prof, out=win)


def _paths(rng):
    """the moves that matter: long level rows along X, along Y and at an angle (a rough's z-levels, a pocket, a profile), a row that
    leaves the field, a ramp, stairs with straight plunges, a row cut again lower, a level row joined to sloping ones, and a random walk"""
    yield "level row along X", [(0.513, 1.207, -0.25), (5.781, 1.207, -0.25)]
    yield "level row along Y", [(2.303, 0.211, -0.4), (2.303, 2.659, -0.4)]
    yield "level row at an angle", [(0.31, 0.27, -0.3), (5.17, 2.43, -0.3)]
    yield "level row on the grid's own nodes", [(1.0, 1.0, -0.2), (4.0, 1.0, -0.2)]
    yield "level row off the field's edge", [(-1.2, 0.05, -0.15), (7.4, 0.05, -0.15)]
    yield "ramp", [(0.4, 0.6, 0.0), (5.2, 0.9, -0.6)]
    yield "zig-zag levels", [(0.5, 0.5, -0.1), (5.5, 0.5, -0.1), (5.5, 0.7, -0.1), (0.5, 0.7, -0.1), (0.5, 0.9, -0.1), (5.5, 0.9, -0.1)]
    yield "stairs with plunges", [(0.5, 1.5, 0.0), (0.5, 1.5, -0.2), (3.0, 1.5, -0.2), (3.0, 1.5, -0.45), (5.5, 1.5, -0.45)]
    yield "a row cut again lower", [(0.5, 2.0, -0.1), (5.0, 2.0, -0.1), (5.0, 2.0, -0.3), (0.5, 2.0, -0.3), (0.5, 2.0, -0.1), (2.0, 2.0, -0.1)]
    yield "level between slopes", [(0.4, 1.1, -0.05), (1.4, 1.1, -0.35), (4.4, 1.1, -0.35), (5.4, 1.4, -0.02)]
    yield "moves shorter than a cell", [(1.0, 1.0, -0.1), (1.004, 1.001, -0.12), (1.009, 1.0, -0.11), (1.2, 1.0, -0.11)]
    P = np.c_[rng.uniform(0.2, 5.8, 40), rng.uniform(0.2, 2.8, 40), -rng.uniform(0.0, 0.5, 40)]
    P[10:20, 2] = P[10, 2]                                    # a run of level moves in the walk
    yield "random walk", P


@pytest.mark.parametrize("tool,res", [(1, 0.02), (1, 0.01), (2, 0.01), (29, 0.02), (7, 0.01), (25, 0.003), (26, 0.003), (8, 0.01), (10, 0.01)])
def test_stamp_path_cuts_the_same_wood_as_the_reference(tool, res):
    rng = np.random.default_rng(1100 + tool)
    rect = (0.0, 0.0, 6.0, 3.0) if res >= 0.01 else (0.0, 0.0, 1.5, 0.75)
    k = 1.0 if res >= 0.01 else 0.25                          # the V-bit field is small (0.003 cells): the same paths, scaled into it
    worst = 0.0
    for name, P in _paths(rng):
        P = np.asarray(P, float) * (k, k, k)
        new, ref = sim.Field(rect, res), sim.Field(rect, res)
        new.S[:] = ref.S[:] = -rng.uniform(0.0, 0.05, new.S.shape).astype(np.float32)      # wood that is not flat to begin with
        new.stamp_path(P, tool)
        reference_stamp_path(ref, P, tool)
        d = float(np.max(np.abs(new.S - ref.S)))
        worst = max(worst, d)
        assert d <= TOL, f"T{tool} {name}: the field differs by {d:.6f} in from the reference"
        assert np.array_equal(new.S, ref.S), f"T{tool} {name}: not the same field as the reference (max {d:.2e})"
    print(f"T{tool} res {res}: max difference from the reference {worst:.1e} in")


@pytest.mark.parametrize("tool,res", [(1, 0.02), (29, 0.02), (7, 0.01), (8, 0.01), (25, 0.003), (24, 0.003)])
def test_stamp_path_matches_on_single_moves_of_every_slope_and_heading(tool, res):
    """one straight move at a time, buried in the wood: every heading, level to steeper than the bit's own side, both ways"""
    rng = np.random.default_rng(2200 + tool)
    k = 1.0 if res >= 0.01 else 0.25
    rect = (0.0, 0.0, 3.0 * k, 3.0 * k)
    r = B.bit(tool)["dia"] / 2.0
    for rise in (0.0, 0.01, 0.05, 0.2, 0.5, 1.0, 2.5, 6.0):
        for _ in range(4):
            ang = rng.uniform(0.0, 2.0 * math.pi)
            L = rng.uniform(0.3, 1.2) * k
            a = np.array([1.5 * k, 1.5 * k]) + rng.uniform(-0.2, 0.2, 2) * k - 0.5 * L * np.array([math.cos(ang), math.sin(ang)])
            b = a + L * np.array([math.cos(ang), math.sin(ang)])
            z0 = -rng.uniform(0.5, 1.5) * r                    # deep enough that the bit's whole side cuts
            za, zb = (z0, z0 - rise * L) if rng.random() < 0.5 else (z0 - rise * L, z0)
            P = [(a[0], a[1], za), (b[0], b[1], zb)]
            new, ref = sim.Field(rect, res), sim.Field(rect, res)
            new.stamp_path(P, tool)
            reference_stamp_path(ref, P, tool)
            d = float(np.max(np.abs(new.S - ref.S)))
            assert d <= TOL and np.array_equal(new.S, ref.S), f"T{tool} rise {rise} heading {math.degrees(ang):.1f}: differs by {d:.6f} in"


def test_stamp_path_profile_pair_is_cut_as_before():
    """a (profile, rmax) pair - a bit the table does not know (cam3d_safety) - may be any shape: it keeps the whole window"""
    f = lambda rho: np.where(rho <= 0.2, 0.05 * np.cos(rho * 40.0) + 0.05, 0.3)       # not rising, and finite past its radius
    P = [(0.5, 1.0, -0.25), (5.5, 1.0, -0.25), (5.5, 2.0, -0.1)]
    new, ref = sim.Field((0.0, 0.0, 6.0, 3.0), 0.02), sim.Field((0.0, 0.0, 6.0, 3.0), 0.02)
    new.stamp_path(P, (f, 0.2))
    reference_stamp_path(ref, P, (f, 0.2))
    assert np.array_equal(new.S, ref.S)


def _written(tmp_path, name, segs, tool):
    path = str(tmp_path / name)
    PG.write(path, segs, "TEST", name, name, tool, "blank", "front-left", "test", "1 run")
    return path


def _audit_numbers(a):
    return {k: a[k] for k in ("pass_", "fails", "gouge_in", "uncut_pct", "max_plunge_in", "lowest_z")}


def test_audit_verdicts_match_the_reference(tmp_path, monkeypatch):
    """gouge, uncut, plunge and collet-nut readings of whole programs: a pocket, a profile through the board and a relief finish"""
    pocket = box(1.0, 1.0, 4.0, 3.0)
    rows = [dict(pts=[[1.25, y, -z], [3.75, y, -z]], feed=100.0, plunge=20.0) for z in (0.125, 0.25) for y in np.arange(1.25, 2.76, 0.1)]
    cases = [(_written(tmp_path, "pocket.nc", rows, 1), dict(kind="pocket", region=pocket, depth=0.25, tool=1, stock=(0.0, 0.0, 5.0, 4.0, 0.75))),
             (_written(tmp_path, "profile.nc", [dict(pts=[[0.75, 0.75, -z], [4.25, 0.75, -z], [4.25, 3.25, -z], [0.75, 3.25, -z], [0.75, 0.75, -z]],
                                                       feed=90.0, plunge=20.0) for z in (0.17, 0.34, 0.51, 0.68, 0.785)], 1),
              dict(kind="profile", region=pocket, side="outside", depth=0.785, tool=1, stock=(0.0, 0.0, 5.0, 4.0, 0.75))),
             (_written(tmp_path, "deep.nc", [dict(pts=[[1.0, 2.0, -4.9], [3.0, 2.0, -4.9]], feed=100.0, plunge=25.0)], 29),
              dict(kind="relief", stock=(0.0, 0.0, 4.0, 4.0, 6.0), tool=29, target=(np.full((21, 21), -4.9), 0.0, 0.0, 0.2), region=box(0, 0, 4, 4)))]
    for path, spec in cases:
        new = sim.audit(path, dict(spec))
        with monkeypatch.context() as mp:
            mp.setattr(sim.Field, "stamp_path", reference_stamp_path)
            ref = sim.audit(path, dict(spec))
        assert _audit_numbers(new) == _audit_numbers(ref), os.path.basename(path)
        assert np.array_equal(new["field"].S, ref["field"].S), os.path.basename(path)
    assert any("collet nut" in x for x in sim.audit(*cases[2])["fails"])      # the deep cut IS refused, by both


class _Counted:
    """a bit's profile that counts the cells it is asked about"""

    def __init__(self, tool):
        self.f, self.r = B.profile_fn(tool)
        self.cells = 0

    def __call__(self, rho):
        self.cells += int(np.size(rho))
        return self.f(rho)


def _level_rows(n_rows=12, length=20.0):
    P = []
    for k in range(n_rows):                                   # a rough's z-level: zig-zag rows 0.2 apart, all at one depth
        xs = (0.5, 0.5 + length) if k % 2 == 0 else (0.5 + length, 0.5)
        P += [(xs[0], 0.5 + 0.2 * k, -0.25), (xs[1], 0.5 + 0.2 * k, -0.25)]
    return np.array(P)


def test_level_pass_asks_the_profile_about_far_fewer_cells(monkeypatch):
    P = _level_rows()
    counts = {}
    for name, stamp in (("new", sim.Field.stamp_path), ("reference", reference_stamp_path)):
        c = _Counted(1)
        monkeypatch.setattr(B, "profile_fn", lambda tool, c=c: (c, c.r))
        stamp(sim.Field((0.0, 0.0, 21.0, 3.2), 0.02), P, 1)
        counts[name] = c.cells
    monkeypatch.undo()
    print(f"profile evaluations on 12 level rows of 20 in: reference {counts['reference']:,}, new {counts['new']:,} "
          f"({counts['reference'] / counts['new']:.1f} x fewer)")
    assert counts["new"] * 5 <= counts["reference"]


def test_level_pass_is_measurably_faster():
    P = _level_rows()
    took = {}
    for name, stamp in (("reference", reference_stamp_path), ("new", sim.Field.stamp_path)):
        best = 1e9
        for _ in range(2):
            fld = sim.Field((0.0, 0.0, 21.0, 3.2), 0.02)
            t = time.perf_counter()
            stamp(fld, P, 1)
            best = min(best, time.perf_counter() - t)
        took[name] = best
    print(f"12 level rows of 20 in, T1 at 0.02: reference {took['reference']:.2f} s, new {took['new']:.2f} s "
          f"({took['reference'] / took['new']:.1f} x)")
    assert took["new"] * 3 <= took["reference"]


# ------------------------------------------------------------------------------------------------ b) the earlier program's wood
STOCK = (2.0, 3.0, 22.0, 13.5, 1.5)                          # 20 x 10 1/2 = 210 sq in: a large relief (0.02 cells)


def _wood_npz(folder, z, x0=STOCK[0], y0=STOCK[1], res=0.02):
    d = os.path.join(folder, "cozycheck_run", "check")
    os.makedirs(d)
    np.savez_compressed(os.path.join(d, "after_wood.npz"), z=z.astype(np.float32), x0=float(x0), y0=float(y0), res=res)
    return os.path.join(d, "after_wood.npz")


def _spec(stock=STOCK):
    return dict(kind="relief", stock=stock, tool=29, target=(np.zeros((3, 3)), 0.0, 0.0, 20.0), region=box(*stock[:4]))


def _cozycheck_wood(rng):
    """wood as CozyCheck saves it: the blank's own rectangle on the 0.02 grid"""
    nx, ny = int(round((STOCK[2] - STOCK[0]) / 0.02)) + 1, int(round((STOCK[3] - STOCK[1]) / 0.02)) + 1
    return -rng.uniform(0.1, 1.2, (ny, nx)).astype(np.float32)


def test_field_from_wood_is_that_wood_the_same_way_up(tmp_path):
    z = _cozycheck_wood(np.random.default_rng(7))
    z[:, :50] = -1.25                                         # the LEFT end is the deep one: a flipped load would put it on the right
    fld = sim.field_from_wood(_spec(), _wood_npz(str(tmp_path), z))
    assert fld.res == 0.02
    j0, i0 = int(round((STOCK[0] - fld.x0) / 0.02)), int(round((STOCK[1] - fld.y0) / 0.02))
    assert np.array_equal(fld.S[i0:i0 + z.shape[0], j0:j0 + z.shape[1]], z)                 # cell for cell: the grids are the same
    outside = np.ones(fld.S.shape, bool)
    outside[i0:i0 + z.shape[0], j0:j0 + z.shape[1]] = False
    assert np.all(fld.S[outside] == 0.0)                      # the half inch of field round the blank is as a new field has it


def test_field_from_wood_takes_no_air_from_past_the_blanks_edge():
    """a 37 3/4 in blank does not end on a 0.02 cell: CozyCheck's saved wood then carries one column past the edge, at the blank's
    BOTTOM (air). Our field calls the half inch round the blank uncut wood - the saved air must not be taken for a 6 in deep cut."""
    import tempfile
    stock = (0.0, 0.0, 37.75, 6.0, 6.0)
    z = np.full((301, 1889), -1.0, np.float32)                # x = 0 .. 37.76
    z[:, -1] = -6.0
    with tempfile.TemporaryDirectory() as d:
        fld = sim.field_from_wood(_spec(stock), _wood_npz(d, z, x0=0.0, y0=0.0))
    assert float(fld.S.min()) == -1.0
    assert np.all(fld.S[:, fld.xs > 37.75 + 1e-9] == 0.0) and np.all(fld.S[:, (fld.xs >= 0.0) & (fld.xs <= 37.75)][50:300] == -1.0)


@pytest.mark.parametrize("bad", ["not an npz", "cut short", "no z", "wrong shape", "not finite", "another blank"])
def test_field_from_wood_refuses_wood_it_cannot_trust(tmp_path, bad):
    z = _cozycheck_wood(np.random.default_rng(8))
    f = _wood_npz(str(tmp_path), z)
    if bad == "not an npz":
        open(f, "wb").write(b"this is not a zip file")
    elif bad == "cut short":                                  # a CozyCheck stopped while it was saving
        whole = open(f, "rb").read()
        open(f, "wb").write(whole[:len(whole) // 2])
    elif bad == "no z":
        np.savez_compressed(f, x0=2.0, y0=3.0, res=0.02)
    elif bad == "wrong shape":
        np.savez_compressed(f, z=z[0], x0=2.0, y0=3.0, res=0.02)
    elif bad == "not finite":
        z[5, 5] = np.nan
        np.savez_compressed(f, z=z, x0=2.0, y0=3.0, res=0.02)
    else:
        np.savez_compressed(f, z=z, x0=30.0, y0=30.0, res=0.02)                           # wood of a blank somewhere else on the bed
    with pytest.raises((ValueError, OSError)):
        sim.field_from_wood(_spec(), f)


def _setup(tmp_path, ids, stock=STOCK):
    """a setup of relief programs, each with a written (level row) program in its own run folder; all green"""
    s = dict(id="S-blank", stock=stock, programs=[dict(id=i, kind="relief", part=i.split("/")[1]) for i in ids])
    st = {}
    for k, i in enumerate(ids[:-1]):
        folder = str(tmp_path / f"run{k}")
        os.makedirs(os.path.join(folder, "NC"))
        y = stock[1] + 2.0 + k
        nc = os.path.join(folder, "NC", f"p{k}.nc")
        PG.write(nc, [dict(pts=[[stock[0] + 2.0, y, -0.3], [stock[0] + 8.0, y, -0.3]], feed=100.0, plunge=20.0)],
                 "TEST", f"p{k}", f"p{k}", 1, "blank", "front-left", "test", "1 run")
        st[i] = {"pass": True, "file": nc, "folder": folder, "tool": 1}
    return s, st


def _cut_again(spec, st, ids):
    fld = sim.field_for(spec)
    for i in ids:
        sim.prestamp(fld, st[i]["file"])
    return fld


def _prestamps(monkeypatch):
    seen = []
    real = sim.prestamp
    monkeypatch.setattr(sim, "prestamp", lambda fld, nc: (seen.append(os.path.basename(nc)), real(fld, nc))[1])
    return seen


def test_large_relief_starts_from_the_earlier_cozycheck_wood(tmp_path, monkeypatch):
    from cozy.vector import workspace as W
    s, st = _setup(tmp_path, ["op1/rough", "op1/finish"])
    z = _cozycheck_wood(np.random.default_rng(9))
    _wood_npz(st["op1/rough"]["folder"], z)
    seen = _prestamps(monkeypatch)
    fld = W._relief_start_field(_spec(), s, s["programs"][-1], st)
    assert seen == []                                         # the rough is in that wood already: it is not cut again
    assert np.array_equal(fld.S, sim.field_from_wood(_spec(), os.path.join(st["op1/rough"]["folder"], "cozycheck_run", "check", "after_wood.npz")).S)


def test_large_relief_still_cuts_the_programs_after_that_wood(tmp_path, monkeypatch):
    """rough (its wood saved), then a green rest rough with NO saved wood, then the finish: the rest rough is cut into the loaded wood"""
    from cozy.vector import workspace as W
    s, st = _setup(tmp_path, ["op1/rough", "op1/rest", "op1/finish"])
    z = np.zeros_like(_cozycheck_wood(np.random.default_rng(1)))
    f = _wood_npz(st["op1/rough"]["folder"], z)
    seen = _prestamps(monkeypatch)
    fld = W._relief_start_field(_spec(), s, s["programs"][-1], st)
    assert seen == ["p1.nc"]
    want = sim.field_from_wood(_spec(), f)
    sim.prestamp(want, st["op1/rest"]["file"])
    assert np.array_equal(fld.S, want.S) and float(fld.S.min()) == pytest.approx(-0.3)


def test_large_relief_starts_from_the_latest_saved_wood(tmp_path, monkeypatch):
    """rough, finish, detail - the rough's and the finish's wood both saved. Since dead4f4 the finish's CozyCheck starts from the
    rough's wood the same side up (initial_from same_side=True), so the finish's saved wood holds the rough AND the finish. The detail's
    audit starts from that latest wood and cuts nothing again (TASK_005)."""
    from cozy.vector import workspace as W
    s, st = _setup(tmp_path, ["op1/rough", "op1/finish", "op1/detail"])
    _wood_npz(st["op1/rough"]["folder"], np.full_like(_cozycheck_wood(np.random.default_rng(4)), -0.2))
    cumulative = np.full_like(_cozycheck_wood(np.random.default_rng(4)), -0.35)          # the rough's -0.2 and the finish's cuts below it
    f = _wood_npz(st["op1/finish"]["folder"], cumulative)
    seen = _prestamps(monkeypatch)
    fld = W._relief_start_field(_spec(), s, s["programs"][-1], st)
    assert seen == []                                         # every green program is in that wood already
    assert np.array_equal(fld.S, sim.field_from_wood(_spec(), f).S)
    inside = fld.mask(box(*STOCK[:4]), -0.04)
    assert float(fld.S[inside].max()) == pytest.approx(-0.35)  # the latest wood, everywhere on the blank


def test_large_relief_with_unreadable_latest_wood_falls_back_to_the_one_before(tmp_path, monkeypatch):
    """the finish's saved wood is cut short: said in the log, the rough's wood is used and the finish is cut into it"""
    from cozy.vector import workspace as W
    s, st = _setup(tmp_path, ["op1/rough", "op1/finish", "op1/detail"])
    z = _cozycheck_wood(np.random.default_rng(5))
    f = _wood_npz(st["op1/rough"]["folder"], z)
    open(_wood_npz(st["op1/finish"]["folder"], z), "wb").write(b"cut short")
    said = []
    seen = _prestamps(monkeypatch)
    fld = W._relief_start_field(_spec(), s, s["programs"][-1], st, log=said.append)
    assert seen == ["p1.nc"]
    want = sim.field_from_wood(_spec(), f)
    sim.prestamp(want, st["op1/finish"]["file"])
    assert np.array_equal(fld.S, want.S)
    assert any("after_wood.npz" in x for x in said)           # said in the log, not swallowed


def test_large_relief_with_no_readable_wood_cuts_every_earlier_program(tmp_path, monkeypatch):
    from cozy.vector import workspace as W
    s, st = _setup(tmp_path, ["op1/rough", "op1/finish", "op1/detail"])
    z = _cozycheck_wood(np.random.default_rng(6))
    for i in ("op1/rough", "op1/finish"):
        open(_wood_npz(st[i]["folder"], z), "wb").write(b"cut short")
    seen = _prestamps(monkeypatch)
    fld = W._relief_start_field(_spec(), s, s["programs"][-1], st)
    assert seen == ["p0.nc", "p1.nc"]
    assert np.array_equal(fld.S, _cut_again(_spec(), st, ["op1/rough", "op1/finish"]).S)


def test_finish_top_reads_the_saved_wood_through_the_one_loader(tmp_path):
    """build()'s prev_npz goes through sim.field_from_wood: wood that is not this blank's is refused (None, logged), and the column
    CozyCheck saves past a blank that does not end on a cell is not read as air"""
    from cozy.vector import workspace as W
    setup = dict(stock=STOCK)
    xs, ys = STOCK[0] + np.arange(0, 20.0, 0.05), STOCK[1] + np.arange(0, 10.5, 0.05)
    X_, Y_ = np.meshgrid(xs, ys)
    z = np.full_like(_cozycheck_wood(np.random.default_rng(7)), -0.25)
    real = W._real_wood_top(setup, _wood_npz(str(tmp_path / "a"), z), X_, Y_, 0.05)
    assert real is not None and float(real.max()) == pytest.approx(-0.25) and float(real.min()) == pytest.approx(-0.25)
    other = W._real_wood_top(dict(stock=(STOCK[0] + 5.0, *STOCK[1:])), _wood_npz(str(tmp_path / "b"), z), X_, Y_, 0.05)
    assert other is None                                      # another blank's wood: not trusted


@pytest.mark.parametrize("why", ["missing", "unreadable", "the earlier program is not green"])
def test_large_relief_falls_back_to_cutting_the_earlier_programs(tmp_path, monkeypatch, why):
    from cozy.vector import workspace as W
    s, st = _setup(tmp_path, ["op1/rough", "op1/finish"])
    if why == "unreadable":
        open(_wood_npz(st["op1/rough"]["folder"], _cozycheck_wood(np.random.default_rng(2))), "wb").write(b"cut short")
    elif why != "missing":
        _wood_npz(st["op1/rough"]["folder"], _cozycheck_wood(np.random.default_rng(3)))
        st["op1/rough"]["pass"] = False                       # a red program's wood is not used, and (as before) it is not cut either
    said = []
    seen = _prestamps(monkeypatch)
    fld = W._relief_start_field(_spec(), s, s["programs"][-1], st, log=said.append)
    green = [i for i in ["op1/rough"] if st[i]["pass"]]
    assert seen == ["p0.nc"] * len(green)
    assert np.array_equal(fld.S, _cut_again(_spec(), st, green).S)
    if why == "unreadable":
        assert any("after_wood.npz" in x for x in said)       # said in the log, not swallowed


def test_small_relief_cuts_the_earlier_programs_as_before(tmp_path, monkeypatch):
    from cozy.vector import workspace as W
    small = (2.0, 3.0, 12.0, 13.0, 1.5)                       # 100 sq in: the 0.01 grid, CozyCheck's wood is not on it
    s, st = _setup(tmp_path, ["op1/rough", "op1/finish"], stock=small)
    _wood_npz(st["op1/rough"]["folder"], np.full((501, 501), -0.5, np.float32), res=0.02)
    seen = _prestamps(monkeypatch)
    fld = W._relief_start_field(_spec(small), s, s["programs"][-1], st)
    assert seen == ["p0.nc"] and fld.res == 0.01
    assert np.array_equal(fld.S, _cut_again(_spec(small), st, ["op1/rough"]).S)


def test_cozycheck_wood_reads_like_the_rough_cut_again(tmp_path):
    """the two ways to the finish's starting wood, on a real rough: CozyCheck M4's own after_wood.npz against our audit cutting the
    rough again. They are two simulators (CozyCheck snaps the bit to a cell; ours does not), so not equal - but the same wood: the
    same floor, and the finish's audit reads the same verdict from either."""
    from cozy.cam import cozycheck_m4 as CC4
    from cozy.vector import relief_cam as RC
    res = 0.04
    nx, ny = int(round(20.0 / res)) + 1, int(round(10.5 / res)) + 1
    X, Y = np.meshgrid(STOCK[0] + np.arange(nx) * res, STOCK[1] + np.arange(ny) * res)
    Z = -0.5 * np.exp(-(((X - 12.0) / 6.0) ** 2 + ((Y - 8.25) / 3.0) ** 2))               # a shallow dish, 1/2 in deep: 1 in of backing wood
    Z = np.pad(Z, 8, constant_values=0.0)
    x0, y0 = STOCK[0] - 8 * res, STOCK[1] - 8 * res
    bnd = box(*STOCK[:4])
    folder = str(tmp_path / "rough")
    os.makedirs(os.path.join(folder, "NC"))
    rough = os.path.join(folder, "NC", "rough.nc")
    PG.write(rough, RC.rough(Z, x0, y0, res, bnd, 1, 0.25, 0.04, 150.0, 30.0), "TEST", "rough", "rough", 1, "blank", "front-left", "test", "1 run")
    job = dict(name="rough", out=os.path.join(folder, "cozycheck_run", "check"), res=0.02,
               stock=dict(rect=list(STOCK[:4]), top=0.0, bottom=-STOCK[4]), floor=-(STOCK[4] + 0.035),
               domain=[STOCK[0] - 1.0, STOCK[1] - 1.0, STOCK[2] + 1.0, STOCK[3] + 1.0],
               programs=[dict(file=rough, picture="after.png", picture_title="rough")])
    CC4.run_job(job)
    spec = dict(kind="relief", stock=STOCK, tool=29, target=(Z, x0, y0, res), region=bnd, finish=True, uncut_limit_pct=3.0)
    loaded = sim.field_from_wood(spec, os.path.join(job["out"], "after_wood.npz"))
    cut = sim.field_for(spec)
    sim.prestamp(cut, rough)
    inside = cut.mask(bnd, -0.04)
    d = np.abs(loaded.S - cut.S)[inside]
    print(f"CozyCheck wood against the rough cut again: median {np.median(d):.4f}, 99 % under {np.percentile(d, 99):.4f}, max {d.max():.4f} in")
    assert float(loaded.S.min()) == pytest.approx(float(cut.S.min()), abs=0.001)          # the same floor
    assert np.percentile(d, 99) <= 0.02                       # the same wood but for the cells on a wall (a cell's snap)
    top = np.minimum(RC.after(Z, x0, y0, res, bnd, 1, 0.04, inflate=1.1 * res) + 0.04, 0.0)
    segs, _ = RC.finish(Z, x0, y0, res, bnd, 29, 0.0, 0.05, 140.0, 30.0, top=top, step=0.2, rest=0.004)
    fin = os.path.join(folder, "NC", "finish.nc")
    PG.write(fin, segs, "TEST", "finish", "finish", 29, "blank", "front-left", "test", "1 run")
    a, b = sim.audit(fin, dict(spec), field=loaded, pre_cut=True), sim.audit(fin, dict(spec), field=cut, pre_cut=True)
    print("finish on CozyCheck's wood:", _audit_numbers(a), "\nfinish on the rough cut again:", _audit_numbers(b))
    assert a["pass_"] == b["pass_"]
    assert abs(a["gouge_in"] - b["gouge_in"]) <= 0.003 and abs(a["uncut_pct"] - b["uncut_pct"]) <= 0.5
    assert a["lowest_z"] == b["lowest_z"]
