"""Stopped/tapered joint geometry survives the body-job recipe boundary."""
import math

import pytest
from shapely.geometry import Point

from cozy.cam import body_jobs as BJ
from cozy.vector import workspace as W


def joint(stopped=True, tapered=True, high=False):
    depth, neck, run = 0.38, 0.385, 10.0
    start, taper = (1.0 if stopped else 0.0), (0.0625 if tapered else 0.0)
    q = math.hypot(1.0, taper / (2 * (run - start)))
    return dict(variant=1, stopped=stopped, tapered=tapered, start=start,
                stop=0.75 if stopped else 0.0, taper=taper, run_length=run,
                depth=depth, neck=neck, wide=neck + 2 * depth * math.tan(math.radians(14)) * q,
                fit=0.005, front_high=high,
                line=[[2.0, run], [2.0, 0.0]] if high else [[2.0, 0.0], [2.0, run]])


@pytest.mark.parametrize("stopped,tapered", [(True, False), (False, True), (True, True)])
def test_variant_strip_is_the_varying_rounded_region(stopped, tapered):
    g = joint(stopped, tapered)
    floor = BJ._strip(g, g["wide"])
    assert floor.geom_type == "Polygon"
    assert floor.bounds[1] == pytest.approx(BJ.MARGIN + (g["stop"] if stopped else 0), abs=0.00001)
    assert floor.bounds[3] == pytest.approx(BJ.MARGIN + 10)
    if stopped:
        assert not floor.contains(Point(2 + BJ.MARGIN + 0.2, BJ.MARGIN + 0.751))
    if tapered:
        assert not floor.contains(Point(2 + BJ.MARGIN + g["wide"] / 2 - 0.002, BJ.MARGIN + 2))


@pytest.mark.parametrize("high", [False, True])
def test_stopped_approach_is_only_the_chosen_open_back(high):
    g = joint(high=high)
    ends = BJ._approach(g, 0.4, 0.5)
    assert len(ends) == 1
    assert ends[0].bounds[1 if high else 3] == pytest.approx(BJ.MARGIN - 0.5 if high else BJ.MARGIN + 10.5)


def test_through_taper_keeps_both_approaches():
    assert len(BJ._approach(joint(stopped=False), 0.4, 0.5)) == 2


@pytest.mark.parametrize("high", [False, True])
@pytest.mark.parametrize("stopped,tapered", [(True, False), (False, True), (True, True)])
@pytest.mark.parametrize("view", ["-x", "+x"])
def test_end_up_tail_preserves_front_and_variant_dimensions(high, stopped, tapered, view):
    g = joint(stopped=stopped, tapered=tapered, high=high)
    g.update(half="tail", width=10.0, thickness=0.75, view=view, centre_z=-0.375)
    spec = BJ._tail_spec("Test", "Shelf", g, "pine", "Shelf")
    op = spec["ops"][0]
    assert op["front_high"] == high
    assert op["start"] == (1.0 if stopped else 0.0)
    assert op["taper"] == (0.0625 if tapered else 0.0)
    assert op["run_length"] == 10.0
    assert spec["objects"][0]["vectors"][0]["pts"][0][0] == (10.0 if high != (view == "-x") else 0.0)


def test_legacy_strip_stays_a_rectangle_tuple():
    assert BJ._strip(dict(line=[[2, 0], [2, 10]]), 0.5) == (2.5, 0.75, 3.0, 10.75)


def test_variant_flat_setup_rotates_to_narrow_x_without_reversing_front():
    g = joint()
    spec = dict(blank=[16.0, 11.5, 0.75], objects=[dict(vectors=[dict(pts=g["line"], closed=False)])],
                ops=[dict(type="sliding_dovetail", **g)], note="")
    BJ._orient_variant_flat(spec)
    assert spec["blank"] == [11.5, 16.0, 0.75]
    assert spec["objects"][0]["vectors"][0]["pts"] == [[11.5, 2.0], [1.5, 2.0]]
    assert "front-left" in spec["note"]


def test_workspace_rejects_saved_variant_recipe_missing_dimensions():
    with pytest.raises(ValueError, match="start"):
        W._sliding_recipe_check(dict(id="s", variant=1, stopped=True, tapered=True))


def test_workspace_rejects_nonfinite_saved_variant_dimensions():
    g = joint()
    g["taper"] = float("nan")
    with pytest.raises(ValueError, match="finite inches"):
        W._sliding_recipe_check(g)


def test_a_tail_board_typed_as_fractions_stays_those_faces():
    """The tail's two faces are inches. A typed 3/4 used to die in float."""
    from types import SimpleNamespace
    class Shop:
        def feed(self, *args):
            raise KeyError("use tested default feeds")
    cozy = SimpleNamespace(shop=Shop())
    recipe = dict(stock=dict(t=0.75, x=1, y=1, w=12, h=2), material="pine", vertical=True)
    vecs = [dict(closed=False, pts=[[1.0, 1.375], [11.0, 1.375]])]
    op = dict(id="tail", type="sliding_dovetail", half="tail", depth="3/8", neck="3/8",
              board=["0", "3/4"])
    eff, _why, _region, _closed = W.helper_op(cozy, recipe, op, vecs)
    assert eff["board"] == pytest.approx([0.0, 0.75])
    from cozy.vector.sliding_dovetail_paths import helper
    vop = dict(id="vtail", variant=1, half="tail", stopped=False, tapered=False,
               front_high=False, depth="3/8", neck="3/8", start="0", stop="0",
               taper="0", run_length="10", fit="1/200", board=["0", "3/4"])
    veff, why = {}, {}
    helper(cozy, recipe, vop, vecs[0], veff, why)
    assert veff["board"] == pytest.approx([0.0, 0.75])


def test_stopped_dovetail_lengths_typed_as_fractions_stay_those_sizes():
    """A stopped joint typed the way the shop types sizes keeps those inches."""
    from types import SimpleNamespace
    class Shop:
        def feed(self, *args):
            raise KeyError("use tested default feeds")
    op = dict(id="s", type="sliding_dovetail", half="socket", variant=1,
              stopped=True, tapered=True, front_high=False,
              depth="3/8", neck="25/64", start="1", stop="3/4", taper="1/16",
              run_length="10", fit="1/200")
    recipe = dict(stock=dict(t=0.75, x=0, y=0, w=4, h=12), material="pine")
    vecs = [dict(closed=False, pts=[[0.0, 0.0], [10.0, 0.0]])]
    eff, why, _region, _closed = W.helper_op(SimpleNamespace(shop=Shop()), recipe, op, vecs)
    assert eff["depth"] == pytest.approx(0.375)
    assert eff["neck"] == pytest.approx(0.390625)
    assert eff["start"] == pytest.approx(1.0)
    assert eff["stop"] == pytest.approx(0.75)
    assert eff["taper"] == pytest.approx(0.0625)
    assert eff["run_length"] == pytest.approx(10.0)
    assert eff["fit"] == pytest.approx(0.005)
    assert "0.3750" in why["depth"]


def test_workspace_rejects_variant_flat_recipe_with_machine_x_as_long_dimension():
    from types import SimpleNamespace
    from cozy.vector import job as J
    r = J.new_recipe("Wrong Orientation", 16, 11.5, 0.75, "pine", 2, 2)
    r["ops"] = [dict(type="sliding_dovetail", **joint())]
    cozy = SimpleNamespace(store=SimpleNamespace(recipe=lambda doc: r))
    with pytest.raises(ValueError, match="narrow dimension across machine X"):
        W.plan(cozy, r["name"])


@pytest.mark.parametrize("exclusive", [False, True])
def test_stopped_exclusion_does_not_hide_wood_outside_the_rounded_stop(exclusive):
    from shapely.affinity import translate
    g = joint()
    floor = translate(BJ._strip(g, g["wide"]), -BJ.MARGIN, -BJ.MARGIN)
    bounds = [1.5 * BJ.MM, 0.7 * BJ.MM, -0.5 * BJ.MM, 2.5 * BJ.MM, 10 * BJ.MM, 0.1 * BJ.MM]
    outside = dict(min=[2.19 * BJ.MM, 0.75 * BJ.MM, -0.3 * BJ.MM],
                   max=[2.20 * BJ.MM, 0.76 * BJ.MM, -0.2 * BJ.MM])
    inside = dict(min=[1.99 * BJ.MM, 2.0 * BJ.MM, -0.3 * BJ.MM],
                  max=[2.01 * BJ.MM, 2.01 * BJ.MM, -0.2 * BJ.MM])
    assert not BJ._inside(outside, dict(bounds=bounds, region=floor, exclusive=exclusive))
    assert BJ._inside(inside, dict(bounds=bounds, region=floor, exclusive=exclusive))


@pytest.mark.parametrize("exclusive", [False, True])
def test_connected_gap_bbox_empty_corners_require_exclusive_source_history(exclusive):
    from shapely.affinity import translate
    g = joint()
    floor = translate(BJ._strip(g, g["wide"]), -BJ.MARGIN, -BJ.MARGIN)
    bounds = [1.5 * BJ.MM, 0.7 * BJ.MM, -0.5 * BJ.MM, 2.5 * BJ.MM, 10 * BJ.MM, 0.1 * BJ.MM]
    component = dict(min=[1.70 * BJ.MM, 0.74 * BJ.MM, -0.3 * BJ.MM],
                     max=[2.30 * BJ.MM, 10 * BJ.MM, -0.2 * BJ.MM])
    assert BJ._inside(component, dict(bounds=bounds, region=floor, exclusive=exclusive)) == exclusive


@pytest.mark.parametrize("mismatch", ["match", "gap", "ignored_stop"])
def test_body_floor_check_blocks_small_missing_band_and_ignored_stop(mismatch, monkeypatch):
    from shapely.affinity import translate
    from shapely.geometry import box
    from cozy.vector import sliding_dovetail as SD
    g = joint()
    g.update(half="socket", face="top", strip=[1.5, 0.75, 2.5, 10.0])
    floor = translate(BJ._strip(g, g["neck"]), -BJ.MARGIN, -BJ.MARGIN)
    if mismatch == "gap":
        floor = floor.difference(box(0, 5, 10, 5.002))
    elif mismatch == "ignored_stop":
        floor = floor.union(box(1.9, 0, 2.1, 1.1))
    polys = getattr(floor, "geoms", [floor])
    rings = [[[x * BJ.MM, y * BJ.MM] for x, y in p.exterior.coords] for p in polys]
    a = dict(size_mm=[16 * BJ.MM, 10 * BJ.MM, 0.75 * BJ.MM],
             top=dict(floors=[dict(depth_mm=g["depth"] * BJ.MM, rings=rings)]))
    monkeypatch.setattr(SD, "in_part", lambda j, a, mm: g)
    blocked = []
    out = BJ._dovetails("Side", a, [dict(name="socket")], box(BJ.MARGIN, BJ.MARGIN, 16 + BJ.MARGIN, 10 + BJ.MARGIN), blocked)
    assert bool(blocked) == (mismatch != "match")
    assert bool(out["sockets"]["top"]) == (mismatch == "match")
    if mismatch == "match":
        # The body view sees floor only through the mouth; protection reserves the full hidden undercut too.
        assert out["protect"]["top"].bounds[2] > 2 + BJ.MARGIN + g["neck"] / 2 + 0.05


def test_rotated_relief_preserves_physical_spacing_and_absolute_z(tmp_path):
    import json
    import numpy as np
    from cozy.vector import relief_cam as RC
    path = tmp_path / "relief.npy"
    z = np.array([[0.0, -0.1, -0.2], [-0.3, -0.4, -0.5]])
    np.save(path, z)
    path.with_suffix(".json").write_text(json.dumps(dict(res_in=0.125, absolute=True)))
    spec = dict(blank=[16, 11.5, 0.75], objects=[], note="",
                ops=[dict(type="relief", file=str(path), x=2.0, y=3.0, depth=0.5)])
    BJ._orient_variant_flat(spec)
    op = spec["ops"][0]
    rz, rx, ry, res = RC.load(op["file"], op["x"], op["y"], op["depth"])
    assert np.array_equal(rz, np.rot90(z, -1))
    assert (rx, ry, res) == (8.375, 2.0, 0.125)


@pytest.mark.parametrize("high", [False, True])
@pytest.mark.parametrize("other_notch", [False, True])
def test_leaf_cutback_excludes_its_flat_cutout_corner_but_keeps_unrelated_corner(high, other_notch):
    from shapely.geometry import box
    from shapely.affinity import translate
    outer = box(0, 0, 8, 4).difference(box(0, 3 if high else 0, 0.375, 4 if high else 1))
    if other_notch:
        outer = outer.difference(box(6, 0, 6.75, 1))
    outer = translate(outer, BJ.MARGIN, BJ.MARGIN)
    t = joint(high=high)
    t["footprint"] = [0, 0, 0.375, 4]
    round_left = outer.buffer(0.125).buffer(-0.125).difference(outer)
    remaining = round_left.difference(BJ._tail_cutbacks([t]))
    assert round_left.area > 0.0005
    assert (remaining.area > 0.0005) == other_notch


def test_through_and_legacy_tails_do_not_exclude_cutout_corner_work():
    t = joint(stopped=False)
    t["footprint"] = [0, 0, 0.375, 4]
    assert BJ._tail_cutbacks([t]).is_empty
    t.update(stopped=True, start=1)
    del t["variant"]
    assert BJ._tail_cutbacks([t]).is_empty
