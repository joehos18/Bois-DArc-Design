"""Written-program regressions for stopped and tapered sliding dovetails."""
import copy
from pathlib import Path

import numpy as np
import pytest

from cozy.vector import program as PG
from cozy.vector import sliding_dovetail as SD
from test_sliding_dovetail import _program


def variant(half, part, stop=0.75, taper=0.0625, reverse=False):
    d, neck = (0.38, 0.385) if half == "socket" else (0.375, 0.375)
    start = stop + 0.25 if stop else 0.0
    m = taper / (2 * (10 - start))
    eff = dict(variant=1, half=half, stopped=bool(stop), tapered=bool(taper),
               start=start, stop=stop, taper=taper, run_length=10., depth=d,
               neck=neck, wide=neck + 2*d*np.tan(np.radians(14))*np.hypot(1,m),
               feed=45., plunge=15., board=[0., .75],
               clear_feeds=dict(feed=100., plunge=15., depth_per_pass=.125))
    line = [[1., 1.375], [11., 1.375]]
    if reverse:
        line.reverse()
    p = dict(id=f"{half}/{part}", part=part, tool=2 if part == "clear" else 10, eff=eff)
    return SD.build(p, dict(stock=(1., 1., 11., 1.75, .75)), None,
                    [dict(closed=False, pts=line)])


def write(path, segs, tool):
    PG.write(str(path), segs, "TEST", "test", "test", tool, "test", "test", "test", "1 run")
    return path


@pytest.mark.parametrize("half", ["socket", "tail"])
@pytest.mark.parametrize("part", ["clear", "main"])
def test_straight_written_bytes_are_unchanged(half, part, tmp_path):
    segs, spec = _program(half, part, [[1., 1.375], [11., 1.375]],
                          (1., 1., 11., 1.75, .75), board=[0., .75])
    nc = write(tmp_path / "legacy.nc", segs, spec["tool"])
    got = b"\n".join(ln for ln in nc.read_bytes().splitlines() if not ln.startswith(b"(MACHINE:"))
    exp = b"\n".join(ln for ln in (Path(__file__).parent / "fixtures" /
                                   "sliding_dovetail_legacy" / f"{half}_{part}.nc").read_bytes().splitlines()
                     if not ln.startswith(b"(MACHINE:"))
    assert got == exp


@pytest.mark.parametrize("half", ["socket", "tail"])
@pytest.mark.parametrize("stop,taper", [(.75, 0.), (0., .0625), (.75, .0625)])
@pytest.mark.parametrize("reverse", [False, True])
def test_variants_roundtrip_the_written_cutter_sweep(half, stop, taper, reverse, tmp_path):
    clear_file = None
    for part in ("clear", "main"):
        segs, spec = variant(half, part, stop, taper, reverse)
        nc = write(tmp_path / f"{part}.nc", segs, spec["tool"])
        dv = copy.deepcopy(spec["dovetail"])
        if clear_file:
            dv["clear_nc"] = str(clear_file)
        check = SD.section_check(str(nc), dv, finishing=part == "main")
        assert check["pass_"], check
        assert check["over_in"] <= .0005
        if part == "main":
            assert check["under_in"] <= .0005
        clear_file = nc


def test_stopped_socket_has_only_back_entry_and_a_transverse_return():
    segs, spec = variant("socket", "main", .75, .0625)
    pts = np.asarray(segs[0]["pts"])
    local = (pts[:, :2] - spec["dovetail"]["p0"]) @ np.asarray(spec["dovetail"]["u"])
    assert local[0] > 10 and local[-1] > 10
    assert local.min() == pytest.approx(1.)
    assert sum(abs(local - 1.) < 1e-9) >= 2


def test_ignored_stop_is_rejected_after_posting(tmp_path):
    segs, spec = variant("socket", "main")
    # Move the closed-end return 0.01 in into the material which must remain.
    pts = segs[0]["pts"]
    pts[1:3, :2] -= .01 * np.asarray(spec["dovetail"]["u"])
    nc = write(tmp_path / "overrun.nc", segs, 10)
    check = SD.section_check(str(nc), spec["dovetail"], finishing=True)
    assert not check["pass_"], check


def test_deep_wide_mouth_can_be_eroded_for_t2():
    # The end radius at the mouth is < T2 radius + allowance, but the broad
    # transverse centre region still admits the cutter. Refusing on radius
    # alone incorrectly rejects a machinable 0.48 in deep socket.
    from cozy.vector.sliding_dovetail_paths import helper
    class Shop:
        def feed(self, *args):
            raise KeyError("use tested default feeds")
    class C:
        shop = Shop()
    op = dict(id="deep", variant=1, half="socket", depth=.48, neck=.6,
              stopped=True, tapered=False, start=1., stop=.75, taper=0., run_length=10.)
    eff = {}
    helper(C(), dict(stock=dict(y=0), material="pine"), op,
           dict(pts=[[0.,0.],[10.,0.]]), eff, {})
    assert eff["depth"] == .48


def test_steep_tail_roughing_uses_normal_t2_allowance(tmp_path):
    # A short contact run amplifies a compensation error otherwise hidden by
    # the allowance on a gently tapered furniture joint.
    e = dict(variant=1,half="tail",stopped=True,tapered=True,start=1.,stop=.75,
             taper=.2,run_length=1.1,depth=.375,neck=.7,wide=.7+2*.375*np.tan(np.radians(14))*np.sqrt(2),
             feed=45.,plunge=15.,board=[0.,1.2],
             clear_feeds=dict(feed=100.,plunge=15.,depth_per_pass=.125))
    segs,spec = SD.build(dict(id="steep",eff=e,part="clear",tool=2),
                        dict(stock=(1.,1.,2.1,2.2,.75)),None,
                        [dict(closed=False,pts=[[1.,1.6],[2.1,1.6]])])
    check=SD.section_check(str(write(tmp_path/"steep.nc",segs,2)),spec["dovetail"],False)
    assert check["pass_"],check


@pytest.mark.parametrize("change,reason", [
    (dict(stop=10.,start=10.25), "contact run"),
    (dict(neck=.2), "tip width"),
])
def test_uncuttable_variant_dimensions_are_blocked(change,reason):
    from cozy.vector.sliding_dovetail_paths import dimensions
    e=dict(half="socket",depth=.38,neck=.385,stopped=True,tapered=True,
           start=1.,stop=.75,taper=.0625,run_length=10.)
    e.update(change)
    with pytest.raises(ValueError,match=reason):
        dimensions(e,10.)


def test_bottom_flip_preserves_the_chosen_front_of_an_open_joint_line():
    from common import temp_engine, cleanup
    from cozy.core.api import Cozy
    from cozy.vector import job as J, workspace as W
    eng,directory=temp_engine()
    try:
        c=Cozy("Rowan",eng)
        r=J.new_recipe("Flip",4.,12.,.75)
        r["objects"]=[dict(id="run",type="vectors",vectors=[dict(closed=False,pts=[[1.,1.],[1.,11.]])])]
        r["ops"]=[dict(id="s",type="sliding_dovetail",objects=["run"],half="socket",face="bottom",
                       depth=.38,neck=.385,variant=1,stopped=True,tapered=True,start=1.,stop=.75,
                       taper=.0625,run_length=10.,fit=.005,front_high=False)]
        c.store.save_recipe("Flip",r)
        plan=W.plan(c,"Flip")
        pts=plan["setups"][0]["programs"][0]["vectors"][0]["pts"]
        assert pts==[[5.,3.],[5.,13.]]
    finally:
        cleanup(directory)


@pytest.mark.parametrize("stop,taper",[(.75,0.),(0.,.0625),(.75,.0625)])
def test_clearing_heightfield_envelope_contains_every_written_cut(stop,taper,tmp_path):
    segs,spec=variant("socket","clear",stop,taper)
    nc=write(tmp_path/"clear.nc",segs,2)
    result=SD.audit(str(nc),spec,dict(programs=[]),dict(id="s/clear",part="clear"),{})
    assert result["pass_"],result
    assert result["gouge_in"]==0

