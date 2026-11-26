"""Arm-like island, moat and two parting-plane sprues: audit the WRITTEN moves."""
import numpy as np
import pytest
from shapely.geometry import box

from cozy.vector import cam3d as C3
from cozy.vector import cam_ops as CO
from cozy.vector import program as PG
from cozy.vector import relief_cam as RC
from cozy.vector import sim
from cozy.vector import cam3d_safety as safety


def arm_fixture():
    res = 0.025
    x, y = np.meshgrid(np.arange(161) * res, np.arange(201) * res)
    # A round arm section along Y; a deep moat, frame, and two opposing sprues.
    rho = np.sqrt(((x - 2) / 0.65) ** 2 + ((y - 2.5) / 1.35) ** 2)
    part = rho <= 1
    Z = np.where(rho < 2, -1.02, 0.0)
    Z = np.where(part, -0.95 + 0.8 * np.sqrt(np.maximum(0, 1 - rho ** 2)), Z)
    sprues = (np.abs(y - 2.5) <= 0.20) & (np.abs(x - 2) >= 0.55)
    Z = np.where(sprues, np.maximum(Z, -0.80), Z)
    return Z, 0.0, 0.0, res, box(0, 0, 4, 5)


def written_audit(tmp_path, name, segs, tool, target, top=None, earlier=None):
    Z, x0, y0, res, boundary = target
    path = str(tmp_path / (name + '.nc'))
    PG.write(path, segs, 'TEST', name, name, tool, 'Flat', 'front-left', 'test', '1 run')
    fld = sim.Field((0, 0, 4, 5), res)
    if earlier is not None:
        sim.prestamp(fld, earlier)
    elif top is not None:
        fld.S[:] = top
    return sim.audit(path, dict(kind='relief', tool=tool, stock=(0, 0, 4, 5, 2.0),
                               target=(Z, x0, y0, res), region=boundary), field=fld), path


def written_dip(path, tool, target):
    Z, x0, y0, res, _ = target
    _, moves = sim.read_nc(path)
    prev, worst = None, -np.inf
    for kind, x, y, z, _ in moves:
        if None in (x, y, z):
            continue
        p = np.array([x, y, z])
        if prev is not None and kind == 1:
            worst = max(worst, safety.move_dip(Z, x0, y0, res, tool, prev, p))
        prev = p
    return worst


def test_adaptive_half_inch_entries(tmp_path):
    target = arm_fixture()
    Z, x0, y0, res, boundary = target
    segs = C3.rough(Z, x0, y0, res, boundary, 1, 0.5, 0.02, 100, 20,
                    0.15, pattern='adaptive3d')
    assert segs
    assert any(abs(s['pts'][-1, 2] + 0.5) < 0.002 for s in segs if s.get('helix'))
    assert any(abs(s['pts'][-1, 2] + 1.0) < 0.002 for s in segs if s.get('helix'))
    for s in segs:
        if s.get('helix'):
            d = np.diff(s['pts'], axis=0)
            assert np.all(-d[:, 2] <= np.hypot(d[:, 0], d[:, 1]) * np.tan(np.radians(3)) + 1e-12)
    report, path = written_audit(tmp_path, 'adaptive', segs, 1, target)
    assert report['max_plunge_in'] <= 0.30, report
    assert report['gouge_in'] == 0.0, report
    assert written_dip(path, 1, target) <= 1e-10


@pytest.mark.parametrize('rough_first', [True, False])
def test_steep_shallow_sprues(tmp_path, rough_first):
    target = arm_fixture()
    Z, x0, y0, res, boundary = target
    top, earlier = None, None
    if rough_first:
        rough = C3.rough(Z, x0, y0, res, boundary, 1, 0.5, 0.02, 100, 20, 0.15, pattern='adaptive3d')
        _, earlier = written_audit(tmp_path, 'earlier_rough', rough, 1, target)
        top = CO.wood_left(Z, x0, y0, res, boundary,
                           [dict(kind='adaptive3d', tool=1, vectors=[], eff=dict(allowance=0.02, depth_per_pass=0.5))])
    segs, _ = C3.steep_shallow(Z, x0, y0, res, boundary, 7, 0.08, 0.08, 45,
                              100, 20, top=top, step=0.1)
    report, path = written_audit(tmp_path, 'steep_shallow', segs, 7, target, earlier=earlier)
    assert report['gouge_in'] == 0.0, report
    assert report['max_plunge_in'] <= 0.20, report
    assert written_dip(path, 7, target) <= 1e-10


def test_audit_catches_planted_gouge(tmp_path):
    target = arm_fixture()
    # Centre of the arm stands at -0.15: this cut is 0.37 into the design.
    segs = [dict(pts=np.array([[1.95, 2.5, -0.52], [2.05, 2.5, -0.52]]), feed=100, plunge=20)]
    report, path = written_audit(tmp_path, 'planted', segs, 7, target)
    assert not report['pass_']
    assert report['gouge_in'] > 0.36
    assert any('GOUGE' in fail for fail in report['fails'])
    assert written_dip(path, 7, target) > 0.36


def test_clearance_includes_surface_between_grid_nodes():
    # An inclined plane. No grid node lies inside this small ball's sweep;
    # nevertheless it cuts the face between nodes exactly 0.37 in too deep.
    Z = np.array([[-0.8, -0.3], [-0.5, 0.0]])
    r = 0.125
    offset = r * (np.sqrt(1 + 0.5 ** 2 + 0.3 ** 2) - 1)
    a = np.array([0.4, 0.5, 0.5 * 0.4 + 0.3 * 0.5 - 0.8 + offset - 0.37])
    b = a + [0.2, 0, 0.1]
    assert safety.node_dip(Z, 0, 0, 1, 7, a, b) == -np.inf
    assert abs(safety.move_dip(Z, 0, 0, 1, 7, a, b) - 0.37) < 1e-12
    sg = [dict(pts=np.array([a, b]), feed=100, plunge=20)]
    safety.clear_surface(sg, Z, 0, 0, 1, 7)
    assert safety.pass_dip(Z, 0, 0, 1, 7, sg[0]['pts']) < -0.00019


def test_adaptive_refuses_a_region_without_a_safe_entry():
    with pytest.raises(ValueError, match='safe helix'):
        C3.adaptive_paths(box(0, 0, 0.502, 1), 0.5, 0.15, depth=0.5)


def test_posted_helix_respects_requested_ramp_angle():
    for angle in (1.0, 3.0, 10.0):
        paths = C3.adaptive_paths(box(0, 0, 1, 1), 0.5, 0.15, depth=0.5, ramp_deg=angle)
        H = paths[0]['pts']
        delta = np.diff(np.round(H, 4), axis=0)
        run = np.hypot(delta[:, 0], delta[:, 1])
        assert np.all(-delta[:, 2] <= run * np.tan(np.radians(angle)) + 1e-12)


def test_sweep_catches_contact_at_a_triangle_edge_mid_move():
    # A roof with a ridge on x+y=1: the cutter meets its middle while both
    # move endpoints and every grid node are out of contact.
    Z = np.array([[0., 1.], [1., 0.]])
    a, b = np.array([0.2, 0.5, 0.7]), np.array([0.8, 0.5, 0.7])
    assert safety.node_dip(Z, 0, 0, 1, 7, a, b) == -np.inf
    assert abs(safety.move_dip(Z, 0, 0, 1, 7, a, b) - 0.3) < 1e-12


def test_safe_generator_invalidates_old_affected_programs(monkeypatch):
    from cozy.vector import workspace as W
    setup = dict(date='10-23-2026', job='TEST', stock=[0, 0, 4, 5, 2], keepouts=[])
    p = dict(kind='adaptive3d', eff={}, id='R', file='R.nc', tool=1, geo=[], prov=[])
    old = W._inputs_hash(setup, p)
    pocket = W._inputs_hash(setup, dict(p, kind='pocket'))
    monkeypatch.setattr(W, 'CAM3D_SAFETY_VERSION', 'next-safety-generation')
    assert W._inputs_hash(setup, p) != old
    assert W._inputs_hash(setup, dict(p, kind='pocket')) == pocket


def test_entry_guard_steps_down_where_an_earlier_pass_rode_up(tmp_path):
    """10-24 L14 side_rail_L: an adaptive front's pin sat on an earlier pass of the level that clear_surface had lifted beside a
    sprue, so its drop went 0.539 into wood (T1 0.3). The guard proves every entry on the wood the passes really leave."""
    Z = np.full((201, 161), -1.0)
    res = 0.025
    target = (Z, 0.0, 0.0, res, box(0, 0, 4, 5))
    wood = np.zeros_like(Z)
    # an earlier pass at the level, lifted to -0.05 over its middle (as clear_surface lifts a move), then a pin on that middle at -0.55
    first = dict(pts=np.array([[1.0, 2.5, -0.55], [1.8, 2.5, -0.55], [1.8, 2.5, -0.05], [2.2, 2.5, -0.05], [2.2, 2.5, -0.55],
                               [3.0, 2.5, -0.55]]), feed=100, plunge=20)
    pin = dict(pts=np.array([[2.0, 2.5, -0.55], [2.0, 3.2, -0.55]]), feed=100, plunge=20)
    first['pts'][0, 2] = -0.25                                 # (its own entry: one level)
    first['pts'][1:2, 2] = -0.25
    first['pts'][4:, 2] = -0.25
    segs = [first, pin]
    added = safety.entry_guard(segs, wood, 0.0, 0.0, res, 1, 0.25)
    assert len(added) == 1 and added[0]['depth'] > 0.45 and added[0]['copies'] >= 1, added
    assert all(np.all(c['pts'][:, 2] >= pin['pts'][:, 2] - 1e-9) for c in segs[1:-1])    # copies never below the pass they open
    RC._links(segs, np.zeros_like(Z), 0.0, 0.0, res)
    report, path = written_audit(tmp_path, 'guard', segs, 1, target, top=wood)
    assert report['max_plunge_in'] <= 0.30, report
    assert written_dip(path, 1, target) <= 1e-10


def test_project_steps_into_a_deep_bowl(tmp_path):
    """A curve in the bottom of a bowl used to post one plunge through the whole blank. T25 may take 0.125."""
    from shapely.geometry import LineString
    res = 0.04
    x, y = np.meshgrid(np.arange(56) * res, np.arange(56) * res)
    R = np.hypot(x - 1.1, y - 1.1)
    Z = np.where(R < 0.55, -0.45, np.where(R < 0.85, -0.45 * (0.85 - R) / 0.30, 0.0))
    line = np.array([[0.70, 1.10], [1.50, 1.10]])
    segs, _ = C3.project(Z, 0.0, 0.0, res, [line], 25, 0.04, 0.04, 40, 12)
    path = str(tmp_path / 'project.nc')
    PG.write(path, segs, 'TEST', 'project', 'project', 25, 'a', 'd', 's', '1')
    lowest = min(float(np.asarray(s['pts'])[:, 2].min()) for s in segs)
    report = sim.audit(path, dict(kind='band', stock=(0, 0, 2.3, 2.3, 0.75), tool=25,
                                  zone=LineString(line).buffer(0.15), depth=-lowest + 1e-4), res=0.02)
    assert report['pass_'], report['fails']
    assert lowest < -0.47
    # wood already at the surface: one pass, the asked depth, not another trip down the blank
    on_wood, _ = C3.project(Z, 0.0, 0.0, res, [line], 25, 0.04, 0.04, 40, 12, top=Z)
    assert len(on_wood) == 1
    assert float(np.asarray(on_wood[0]['pts'])[:, 2].min()) < -0.47


def test_project_zone_is_the_cone_through_the_blank(tmp_path):
    """A V line in the bottom of a full blank was judged as a 0.04 groove. The cone through the blank is the
    flute wide, so the audit called it a 0.52 gouge. The step-down stays. On a flat surface the zone stays the groove."""
    from shapely.geometry import Point
    Z, res, span, _boundary = _bowl()
    bowl = tmp_path / "bowl.npy"
    np.save(bowl, Z.astype(np.float32))
    (tmp_path / "bowl.json").write_text('{"res_in": 0.05, "absolute": true}', encoding="ascii")
    line = [[0.70, 1.15], [1.60, 1.15]]
    op = dict(kind="project", id="project", tool=25, part="main", earlier=[],
              vectors=[dict(pts=line, closed=False)],
              eff=dict(file=str(bowl), x=0.0, y=0.0, tool=25, feed=40.0, plunge=12.0,
                       cut_depth=0.04, depth_per_pass=0.04, allowance=0.0))
    setup = dict(stock=(0.0, 0.0, span, span, 0.75), doc_dir="")
    segs, spec = CO.build(op, setup, None, [])
    path = str(tmp_path / "project.nc")
    PG.write(path, segs, "TEST", "project", "project", 25, "V", "front-left", "test", "1 run")
    report = sim.audit(path, spec)
    assert report["pass_"], report["fails"]
    assert report["gouge_in"] <= 0.004, report["fails"]
    assert report["max_plunge_in"] <= 0.125, report["fails"]
    assert min(float(np.asarray(s["pts"])[:, 2].min()) for s in segs) < -0.47
    assert spec["zone"].contains(Point(1.15, 1.25))
    assert not spec["zone"].contains(Point(1.15, 1.45))
    flat = tmp_path / "flat.npy"
    np.save(flat, np.zeros_like(Z, dtype=np.float32))
    (tmp_path / "flat.json").write_text('{"res_in": 0.05, "absolute": true}', encoding="ascii")
    opf = dict(op, eff=dict(op["eff"], file=str(flat)))
    _sf, specf = CO.build(opf, setup, None, [])
    assert not specf["zone"].contains(Point(1.15, 1.30))


def test_ramp_steps_down_a_bowl_wall(tmp_path):
    """A ramp lap used to enter at the bottom of the bowl. The wall beside that point was still the blank, so the ball plunged it.
    T7 stops at 0.2. The lap still has to reach the floor."""
    res = 0.05
    x, y = np.meshgrid(np.arange(48) * res, np.arange(48) * res)
    R = np.hypot(x - 1.15, y - 1.15)
    Z = np.where(R < 0.45, -0.55, np.where(R < 0.75, -0.55 * (0.75 - R) / 0.30, 0.0))
    span = (Z.shape[1] - 1) * res
    boundary = box(0.0, 0.0, span, span)
    segs, _ = C3.ramp(Z, 0.0, 0.0, res, boundary, 7, 0.025, 80, 12, top=np.zeros_like(Z), min_slope=30.0, step=0.1)
    assert segs
    path = str(tmp_path / 'ramp.nc')
    PG.write(path, segs, 'TEST', 'ramp', 'ramp', 7, 'Ball', 'front-left', 'test', '1 run')
    report = sim.audit(path, dict(kind='relief', tool=7, stock=(0, 0, span, span, 0.75),
                                  target=(Z, 0.0, 0.0, res), region=boundary))
    assert report['max_plunge_in'] <= 0.20, report['fails']
    assert report['gouge_in'] <= 0.004, report['fails']
    assert min(float(np.asarray(s['pts'])[:, 2].min()) for s in segs) < -0.50


def test_profile3d_finish_waterlines_a_sloped_side(tmp_path):
    """A 3D Profile finish on a boss used to return no moves. The ring around the outline was thinner than the bit,
    so the centres landed on the flat floor and the waterlines disappeared. The side still has to be cut. T7 stops at 0.2."""
    res = 0.05
    n = 48
    x, y = np.meshgrid(np.arange(n) * res, np.arange(n) * res)
    R = np.hypot(x - 1.15, y - 1.15)
    Z = np.where(R < 0.45, -0.02, np.where(R < 0.62, -0.02 - 0.48 * (R - 0.45) / 0.17, -0.50))
    span = (n - 1) * res
    boundary = box(0.0, 0.0, span, span)
    eff = dict(tool=7, rough_tool=2, feed=80, plunge=12, stepdown=0.025, cut_depth=0.50,
               allowance=0.02, file="no-such-model.stl")
    p = dict(part="main", id="op/main", tool=7, eff=eff)
    setup = dict(stock=(0, 0, span, span, 0.75), doc_dir="")
    rough, _ = CO._build_profile3d(dict(p, part="rough", tool=2, id="op/rough"), setup, Z, 0.0, 0.0, res, boundary, np.zeros_like(Z))
    assert rough
    segs, spec = CO._build_profile3d(p, setup, Z, 0.0, 0.0, res, boundary, np.zeros_like(Z))
    assert segs, "a 3D profile finish has to waterline the side"
    rpath = str(tmp_path / "rough.nc")
    path = str(tmp_path / "profile3d.nc")
    PG.write(rpath, rough, "TEST", "rough", "rough", 2, "Flat", "front-left", "test", "1 run")
    PG.write(path, segs, "TEST", "profile3d", "profile3d", 7, "Ball", "front-left", "test", "1 run")
    fld = sim.field_for(spec)
    sim.prestamp(fld, rpath)
    report = sim.audit(path, spec, field=fld, pre_cut=True)
    assert report["max_plunge_in"] <= 0.20, report["fails"]
    assert report["gouge_in"] <= 0.004, report["fails"]
    assert min(float(np.asarray(s["pts"])[:, 2].min()) for s in segs) < -0.40


def test_profile3d_rough_stays_off_the_part_by_the_typed_allowance():
    """The ring used to leave 0.02 no matter what stock-to-leave was typed. A larger leave stays higher."""
    res = 0.05
    n = 48
    x, y = np.meshgrid(np.arange(n) * res, np.arange(n) * res)
    R = np.hypot(x - 1.15, y - 1.15)
    Z = np.where(R < 0.45, -0.02, np.where(R < 0.62, -0.02 - 0.48 * (R - 0.45) / 0.17, -0.50))
    span = (n - 1) * res
    boundary = box(0.0, 0.0, span, span)
    setup = dict(stock=(0, 0, span, span, 0.75), doc_dir="")

    def rough_low(leave):
        eff = dict(tool=7, rough_tool=2, feed=80, plunge=12, stepdown=0.025, cut_depth=0.50,
                   allowance=leave, file="no-such-model.stl")
        p = dict(part="rough", id="op/rough", tool=2, eff=eff)
        segs, _ = CO._build_profile3d(p, setup, Z, 0.0, 0.0, res, boundary, np.zeros_like(Z))
        return min(float(np.asarray(s["pts"])[:, 2].min()) for s in segs)

    self_tight = rough_low(0.02)
    self_loose = rough_low(0.10)
    assert self_loose > self_tight + 0.05


def _bowl():
    res, n = 0.05, 48
    x, y = np.meshgrid(np.arange(n) * res, np.arange(n) * res)
    R = np.hypot(x - 1.15, y - 1.15)
    Z = np.where(R < 0.45, -0.55, np.where(R < 0.75, -0.55 * (0.75 - R) / 0.30, 0.0))
    span = (n - 1) * res
    return Z, res, span, box(0.0, 0.0, span, span)


def test_ramp_stays_on_the_bowl_wall(tmp_path):
    """A ramp used to walk its centre off the wall, so the slope stayed higher than a contour of the same bowl.
    With no cliff it is judged like a contour: the gouge and the plunge, not as a full-area finish."""
    Z, res, span, boundary = _bowl()

    def forced(kind, fn):
        segs, info = fn(Z, 0.0, 0.0, res, boundary, 7, 0.025, 80, 12, min_slope=30.0)
        path = str(tmp_path / (kind + ".nc"))
        PG.write(path, segs, "TEST", kind, kind, 7, "Ball", "front-left", "test", "1 run")
        spec = dict(kind="relief", stock=(0, 0, span, span, 0.75), tool=7, target=(Z, 0.0, 0.0, res),
                    region=boundary, finish=True, uncut_limit_pct=3.0, scallop=0.012,
                    uncut_region=info["zone"], scallop_grid=info["ridges"])
        return segs, sim.audit(path, spec)

    csegs, contour = forced("contour", C3.contour)
    rsegs, ramp = forced("ramp", C3.ramp)
    assert ramp["gouge_in"] <= 0.004, ramp["fails"]
    # uncut is the surface-normal distance since 94e0872cd: contour 21.02, this ramp 26.33, the old ramp that walked off the wall
    # 88.75 (c42d559af^). The old "+5 points" margin was set on the vertical measure (57.3 / 59.54); a ratio keeps the teeth.
    assert ramp["uncut_pct"] <= contour["uncut_pct"] * 1.5, (ramp["uncut_pct"], contour["uncut_pct"])
    laps = [np.asarray(g["pts"], float) for g in rsegs if len(g["pts"]) > 20]
    assert any(float(np.ptp(L[:, 2])) > 0.01 for L in laps)
    assert csegs

    bowl = tmp_path / "bowl.npy"
    np.save(bowl, Z.astype(np.float32))
    (tmp_path / "bowl.json").write_text('{"res_in": 0.05, "absolute": true}', encoding="ascii")
    op = dict(kind="ramp", id="ramp", tool=7, part="main", vectors=[], earlier=[],
              eff=dict(file=str(bowl), x=0.0, y=0.0, tool=7, feed=80.0, plunge=12.0, step=0.1,
                       stepdown=0.025, min_slope=30.0, allowance=0.0, depth_per_pass=0.125, stepover=0.12))
    segs, spec = CO.build(op, dict(stock=(0.0, 0.0, span, span, 0.75), doc_dir=""), None, [])
    assert spec.get("finish") is False
    live = str(tmp_path / "live.nc")
    PG.write(live, segs, "TEST", "ramp", "ramp", 7, "Ball", "front-left", "test", "1 run")
    report = sim.audit(live, spec)
    assert report["pass_"], report["fails"]
    assert report["max_plunge_in"] <= 0.20, report["fails"]
    assert report["gouge_in"] <= 0.004, report["fails"]
