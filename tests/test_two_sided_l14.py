"""L14 Generate lifecycle; dimensions and clearances are in inches."""
import datetime
import os
from unittest.mock import patch

from common import ROOT, cleanup, needs_g, temp_engine
from cozy import rundate
from cozy.core.api import Cozy
from cozy.vector import workspace as W
from test_two_sided import box_tris


def test_generate_reports_progress_and_keeps_completed_programs_green():
    eng, directory = temp_engine()
    c, doc = Cozy("Sawyer", eng), "Generate Arm"
    try:
        c.mfg_setup(doc, w=5.5, h=8, t=1.25, date="10-23-2025")
        c.mfg_lay(doc, tris=box_tris(1.5, 4, 1).reshape(-1).tolist())
        progress, completed = [], []

        # Replace only the expensive geometry/audit backend. Exercise real planning,
        # state persistence, lights, ordering and progress around that boundary.
        def backend(cozy, name, setup, program, state, log):
            tree = W.tree(cozy, name, wait=False)
            lights = {q["id"]: q for s in tree["setups"] for q in s["programs"]}
            assert "Generating" in lights[program["id"]]["status"]
            assert all(lights[p]["light"] == "green" for p in completed)
            path = cozy.store.p(name, program["file"])
            with open(path, "w") as f:
                f.write("backend fixture")
            completed.append(program["id"])
            return dict(inputs_hash=W._inputs_hash(setup, program), file=path, sha=W._file_hash(path),
                        fails=[], masso_min=0, **{"pass": True})

        with patch.object(W, "_generate", side_effect=backend):
            result = W.generate_all(c, doc, log=lambda line: None, progress=lambda pct, step: progress.append((pct, step)))
        today = rundate.job_date()                                   # DATE-1b: the engine's one date source
        assert all(os.path.basename(p["file"]).startswith(today) for p in result)
        assert c.store.recipe(doc)["cam"]["date"] == "10-23-2025"
        assert len(result) == 6          # + Side A/B Carving (T8 tapered ball, 10-24)
        assert any("Generating 2 of 6" in step for _, step in progress)
        assert all("done" not in step.lower() for _, step in progress[:-1])
        assert progress[-1] == (100, "Generate done: 6 of 6 programs checked")
        assert W.tree(c, doc)["all_green"]
        from cozy.vector import readfirst as RF
        with patch.object(RF, "write", return_value=[]):
            manifest = W.publish(c, doc, os.path.join(directory, "published"))
        assert manifest["by"] == "Sawyer"
        assert all(p["file"].startswith(today) for p in manifest["programs"])
        # A real input change still invalidates the result.
        feed = W.tree(c, doc)["setups"][0]["programs"][0]["settings"]["feed"]
        c.mfg_set(doc, c.store.recipe(doc)["ops"][0]["id"], "feed", feed / 2)
        assert not W.tree(c, doc)["all_green"]
    finally:
        cleanup(directory)


def channel_tris():
    """A closed C section: top/bottom hide its recess; viewed from X it is reachable."""
    import numpy as np
    import trimesh
    from shapely.geometry import Polygon
    from shapely.ops import triangulate
    poly = Polygon([(-.5, -.4), (.5, -.4), (.5, -.25), (-.35, -.25),
                    (-.35, .25), (.5, .25), (.5, .4), (-.5, .4)])
    vertices, faces = [], []
    for tri in triangulate(poly):
        if not poly.covers(tri):
            continue
        face = []
        for xy in list(tri.exterior.coords)[:3]:
            if xy not in vertices:
                vertices.append(xy)
            face.append(vertices.index(xy))
        faces.append(face)
    mesh = trimesh.creation.extrude_triangulation(np.array(vertices), np.array(faces), 4)
    mesh.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [1, 0, 0]))
    return mesh.triangles



def test_auto_lay_scores_every_fitting_pose_instead_of_stopping_at_first():
    import numpy as np
    from cozy.vector import two_sided as TS
    eng, directory = temp_engine()
    c, doc = Cozy("Sawyer", eng), "Channel"
    try:
        tris = channel_tris()
        c.mfg_setup(doc, w=5.5, h=8, t=1.25)
        first = next(TS.lay_candidates(tris, 5.5, 8, 1.25))
        # Both poses fit; the first hides a .5 in recess under the flanges.
        assert abs(first[2]["up"][2]) > .99
        _, _, cover, top, bot, _, hi = TS.heightmaps(first[0], 5.5, 8, 1.25, res=.05, overlap=.175)
        first_cost = TS.lay_cost(first[0], top, bot, cover, hi, 1.25, [7, 7])
        assert first_cost["undercut_max"] >= .49
        result = c.mfg_lay(doc, tris=tris.reshape(-1).tolist(), res=.05, ops=False)
        lay = result["model"]["lay"]
        assert abs(lay["up"][0]) > .99, lay
        assert lay["cost"]["undercut_cells"] == 0
        assert lay["cost"]["undercut_max"] < .01
        assert lay["candidates_scored"] > 1
        assert lay["cost"]["total"] < first_cost["total"]
        np.testing.assert_allclose(np.abs(lay["grain"]), [0, 1, 0], atol=.02)
    finally:
        cleanup(directory)


def test_thick_part_moat_depth_is_not_capped_by_the_finishing_ball():
    from cozy.vector import bits as B
    eng, directory = temp_engine()
    c, doc = Cozy("Sawyer", eng), "Thick Post"
    try:
        c.mfg_setup(doc, w=5.5, h=8, t=2.5)
        result = c.mfg_lay(doc, tris=box_tris(1.5, 4, 2.3).reshape(-1).tolist(),
                           grain="+y", up="+z", res=.05)
        lay = result["model"]["lay"]
        # T29 R=.25 needs .30 overlap: 1.55 deep. T1 reaches 3; T29 stays <=1.5.
        assert lay["overlap"] == .3, lay
        assert lay["side_depth_a"] == lay["side_depth_b"] == 1.55
        for setup in W.plan(c, doc)["setups"]:
            rough, finish = setup["programs"][:2]
            assert rough["eff"]["max_depth"] == 1.55
            assert finish["eff"]["max_depth"] <= B.reach(finish["tool"])
        import numpy as np
        a = np.load(c.store.p(doc, *result["model"]["file"].split("/")))
        b = np.load(c.store.p(doc, *result["model"]["file_b"].split("/")))
        # The straight moat beside the part, away from the deliberately standing sprues.
        assert float(a[40, 25] + b[40, 25]) < -2.5
    finally:
        cleanup(directory)


def test_lay_refuses_thick_moat_when_no_measured_roughing_reach_is_available():
    import pytest
    from cozy.vector import bits as B
    eng, directory = temp_engine()
    c, doc = Cozy("Sawyer", eng), "Short Roughing Bits"
    try:
        c.mfg_setup(doc, w=5.5, h=8, t=2.5)
        before = c.store.recipe(doc)
        short = {n: dict(bit, reach=min(B.reach(n), 1.4)) for n, bit in B.BITS.items()}
        with patch.dict(B.BITS, short, clear=True):
            with pytest.raises(ValueError, match="each side reaches.*moat needs.*part stays in the frame.*blank can be at most.*longer bit"):
                c.mfg_lay(doc, tris=box_tris(1.5, 4, 2.3).reshape(-1).tolist(), grain="+y", up="+z", res=.05)
        assert c.store.recipe(doc) == before
        # T47 (Amana 46596) is a reduced-neck bit: its record carries a 5 in reach (031065c92), not its 7 in OAL,
        # and the shank cap (OAL less 3/4 in for the collet) still holds it below the body
        assert B.reach(47) == 5.0
        assert B.reach(47) <= B.BITS[47]["oal"] - 0.75
    finally:
        cleanup(directory)


def test_generate_refuses_an_old_ball_capped_overlap_before_building_any_program():
    import pytest
    eng, directory = temp_engine()
    c, doc = Cozy("Sawyer", eng), "Old Thick Post"
    try:
        c.mfg_setup(doc, w=5.5, h=8, t=2.5)
        c.mfg_lay(doc, tris=box_tris(1.5, 4, 2.3).reshape(-1).tolist(), grain="+y", up="+z", res=.05)
        rec = c.store.recipe(doc)
        # an overlap capped well under T29's radius: the balls leave a ridge (#207 keeps this refused, in its own words)
        rec["model"]["lay"].update(overlap=.15, side_depth_a=1.4, side_depth_b=1.4)
        c.store.save_recipe(doc, rec)
        p = W.plan(c, doc)["setups"][0]["programs"][0]
        with patch.object(W, "_generate", side_effect=AssertionError("unsafe overlap reached the backend")):
            with pytest.raises(ValueError, match=r"the lay's overlap 0\.150 in is short of the 0\.211 in .*ridge") as e:
                W.generate(c, doc, p["id"], log=lambda line: None)
            assert "moat needs" not in str(e.value)
            with pytest.raises(ValueError, match="the lay's overlap 0.150"):
                W.generate_all(c, doc, log=lambda line: None)
    finally:
        cleanup(directory)


def test_generate_refuses_a_moat_the_roughing_bit_cannot_reach():
    """#203 stays: the moat is the rougher's reach, whatever the ball does"""
    import pytest
    from cozy.vector import bits as B, two_sided as TS
    eng, directory = temp_engine()
    c, doc = Cozy("Sawyer", eng), "Short Rougher Post"
    try:
        c.mfg_setup(doc, w=5.5, h=8, t=2.5)
        c.mfg_lay(doc, tris=box_tris(1.5, 4, 2.3).reshape(-1).tolist(), grain="+y", up="+z", res=.05)
        pl = W.plan(c, doc)
        short = {n: (dict(bit, reach=1.4) if bit["shape"] == "flat" else bit) for n, bit in B.BITS.items()}
        with patch.dict(B.BITS, short, clear=True):
            with pytest.raises(ValueError, match="each side reaches 1.400 in of the 1.550 in the moat needs.*part stays in the frame"):
                TS.refuse_unsafe_moat(c, doc, pl)
    finally:
        cleanup(directory)


def test_typed_overlap_at_the_ball_radius_is_laid_with_a_note_and_generates():
    """#207: arm_mid's lay with a typed 1/4 overlap (T29's radius) was refused with the moat-reach wording; R4 ran at ~0.245"""
    import pytest
    from cozy.vector import two_sided as TS
    eng, directory = temp_engine()
    c, doc = Cozy("Sawyer", eng), "Arm Mid"
    tris = box_tris(1.5, 4, 2.2).reshape(-1).tolist()
    try:
        c.mfg_setup(doc, w=5.5, h=8, t=2.35)
        for typed in (.25, .245):
            r = c.mfg_lay(doc, tris=tris, grain="+y", up="+z", res=.05, overlap=typed)
            lay = r["model"]["lay"]
            assert abs(lay["side_depth_a"] - (1.175 + float(lay["overlap"]))) < 1e-3
            assert "relies on the Two-Sided Check" in r["said"] and "relies on the Two-Sided Check" in lay["overlap_note"]
            finish = [p for s in W.plan(c, doc)["setups"] for p in s["programs"] if p["label"].endswith("Finish")]
            assert {p["tool"] for p in finish} == {29}
            TS.refuse_unsafe_moat(c, doc, W.plan(c, doc))          # Generate's gate takes it too
        r = c.mfg_lay(doc, tris=tris, grain="+y", up="+z", res=.05)  # the default (radius + 0.05): no note
        assert r["model"]["lay"]["overlap"] == .3 and "NOTE" not in r["said"] and "overlap_note" not in r["model"]["lay"]
        before = c.store.recipe(doc)
        with pytest.raises(ValueError, match=r"the typed overlap 0\.150 in is short of the 0\.211 in T29's 0\.5 in ball needs "
                                             r"\(0\.300 in with the 0\.05 margin\): a ball cleans a wall only down to its centre.*"
                                             r"ridge 0\.021 in proud") as e:
            c.mfg_lay(doc, tris=tris, grain="+y", up="+z", res=.05, overlap=.15)
        assert "moat needs" not in str(e.value) and "each side reaches" not in str(e.value)
        assert c.store.recipe(doc) == before
    finally:
        cleanup(directory)


def test_ball_overlap_rule_from_the_geometry():
    import math
    from cozy.vector import two_sided as TS
    for tool, r in ((29, .25), (7, .125)):
        least = r - math.sqrt(2 * r * TS.FINISH_TOL - TS.FINISH_TOL ** 2)
        # just at the least overlap the ridge is the tolerance; a hair less is refused
        assert TS.ball_overlap(least + 1e-4, tool)[0] is None
        assert TS.ball_overlap(least - 2e-3, tool)[0] is not None
        assert TS.ball_overlap(r, tool) == (None, TS.ball_overlap(r, tool)[1]) and TS.ball_overlap(r, tool)[1]
        assert TS.ball_overlap(r + .05, tool) == (None, None)
        d = r - (least - 2e-3)
        assert r - math.sqrt(r * r - d * d) > TS.FINISH_TOL


def test_relay_installs_safe_finish_limits_on_preexisting_side_ops():
    from cozy.vector import bits as B
    eng, directory = temp_engine()
    c, doc = Cozy("Sawyer", eng), "Relay Post"
    try:
        c.mfg_setup(doc, w=5.5, h=8, t=2.5)
        tris = box_tris(1.5, 4, 2.3).reshape(-1).tolist()
        c.mfg_lay(doc, tris=tris, grain="+y", up="+z", res=.05)
        rec = c.store.recipe(doc)
        for op in rec["ops"]:
            if op["label"].endswith("Finish"):
                op.pop("depth", None)  # an existing job from before the separate rough/finish limits
        c.store.save_recipe(doc, rec)
        result = c.mfg_lay(doc, tris=tris, grain="+y", up="+z", res=.05)
        assert result["ops_added"] == []
        assert len(c.store.recipe(doc)["ops"]) == 8          # + Side A/B Carving (T8 tapered ball, 10-24)
        for setup in W.plan(c, doc)["setups"]:
            for program in setup["programs"]:
                assert program["eff"]["max_depth"] <= B.reach(program["tool"])
    finally:
        cleanup(directory)


def test_thick_part_generated_roughing_programs_cut_the_moat_through():
    import numpy as np
    from scipy import ndimage
    from cozy.vector import program as PG, two_sided as TS
    eng, directory = temp_engine()
    c, doc = Cozy("Sawyer", eng), "Thick Moat NC"
    try:
        c.mfg_setup(doc, w=5.5, h=8, t=2.5)
        result = c.mfg_lay(doc, tris=box_tris(1.5, 4, 2.3).reshape(-1).tolist(), grain="+y", up="+z", res=.025)
        files = {}
        for setup in W.plan(c, doc)["setups"]:
            p = setup["programs"][0]
            segments, _ = W.build(p, setup)
            path = c.store.p(doc, p["file"])
            PG.write(path, segments, "TEST", p["label"], p["label"], p["tool"], "blank", setup["zero"], setup["setup"], "1 run")
            files[setup["id"]] = [path]
        field, top_w, bot_w = TS.simulate(files["S-blank"], files["S-bottom"], (2, 2, 7.5, 10), 2.5, .025)
        tb = np.load(c.store.p(doc, *result["model"]["lay"]["part"].split("/")))
        _, _, cover, _, _, ring, hi = TS.heightmaps(tb, 5.5, 8, 2.5, res=.025, overlap=.3)
        dist = ndimage.distance_transform_edt(~cover) * .025
        sprue_near = ndimage.binary_dilation(hi["sprue_mask"], iterations=12)
        moat = ring & (dist > .3) & (dist <= .65) & ~sprue_near
        assert moat.any()
        assert np.max((top_w - bot_w)[moat]) <= .001
        assert np.median((top_w - bot_w)[hi["sprue_mask"]]) > .3
    finally:
        cleanup(directory)


def test_lay_refuses_a_moat_the_roughing_cutter_cannot_enter():
    import pytest
    eng, directory = temp_engine()
    c, doc = Cozy("Sawyer", eng), "Narrow Moat"
    try:
        c.mfg_setup(doc, w=5.5, h=8, t=2.5)
        before = c.store.recipe(doc)
        with pytest.raises(ValueError, match="moat.*part stays in the frame"):
            c.mfg_lay(doc, tris=box_tris(1.5, 4, 2.3).reshape(-1).tolist(),
                      grain="+y", up="+z", moat=.4, res=.025)
        assert c.store.recipe(doc) == before
    finally:
        cleanup(directory)


def test_finish_enters_a_wall_top_the_rough_left_within_the_ball_plunge_limit():
    """#208 (arm_heel_R, 2 in blank): T7 finishes a side 1.174 deep with a 1.12 depth limit; the rough's levels are 0.235 apart
    (not its 0.25 step) and its traced edge stops a cell short of a wall's top, so the finish's wood estimate sat up to a level
    low there and its step-down entry plunged 0.208 (T7 0.2). A tilted box, its top 0.2 under the blank top, does the same."""
    import math
    import numpy as np
    import trimesh
    from cozy.vector import bits as B, cam_ops as CO, program as PG, sim, two_sided as TS
    eng, directory = temp_engine()
    c, doc = Cozy("Sawyer", eng), "Tilted Heel Box"
    try:
        m = trimesh.creation.box(extents=(1.2, 2.5, 1.6))
        m.apply_transform(trimesh.transformations.rotation_matrix(math.radians(25), [0, 0, 1]))
        c.mfg_setup(doc, w=4.5, h=5.5, t=2.0)
        # the job as 962e250 made it (overlap 0.175, T7 finishing to its 1.12 reach); since #218 Lay picks T29 for a side T7
        # cannot finish, so the lay and the ops are pinned to that job here
        with patch.object(TS, "ball_overlap", return_value=(None, None)):
            c.mfg_lay(doc, tris=m.triangles.reshape(-1).tolist(), grain="+y", up="+z", res=.01, overlap=.175)
        rec = c.store.recipe(doc)
        rec["ops"] = [o for o in rec["ops"] if not o["label"].endswith("Detail")]
        for o in rec["ops"]:
            if o["label"].endswith("Finish"):
                o.update(tool=7, depth=1.12)
        c.store.save_recipe(doc, rec)
        setup = W.plan(c, doc)["setups"][0]
        rough, finish = setup["programs"][:2]
        assert finish["tool"] == 7 and finish["eff"]["depth_limit"] == 1.12 and rough["eff"]["max_depth"] == 1.175
        files = []
        for p in (rough, finish):
            segments, spec = W.build(p, setup)
            files.append(c.store.p(doc, p["file"]))
            PG.write(files[-1], segments, "TEST", p["label"], p["label"], p["tool"], "blank", setup["zero"], setup["setup"], "1 run")
        field = sim.field_for(spec)
        sim.prestamp(field, files[0])
        wood = field.S.copy()
        audit = sim.audit(files[1], spec, field=field, pre_cut=True)
        assert audit["max_plunge_in"] <= B.PECK_MAX.get(7, .2) + .005, audit["fails"]
        # the estimate the finish steps down from is never below the wood the rough really left (the one-cell edge, its levels)
        Z, x0, y0, res, bnd = CO._target(finish, setup)
        full = CO._target(dict(finish, eff={k: v for k, v in finish["eff"].items() if k != "depth_limit"}), setup)[0]
        estimate = CO.wood_left(Z, x0, y0, res, bnd, finish["earlier"], full=full)
        from scipy.ndimage import map_coordinates
        X, Y = np.meshgrid(x0 + np.arange(Z.shape[1]) * res, y0 + np.arange(Z.shape[0]) * res)
        real = np.maximum(map_coordinates(wood, [(Y - field.y0) / field.res, (X - field.x0) / field.res], order=0, mode="nearest"), Z)
        from cozy.vector import cam3d as C3
        # on the part's faces and walls (above -1.0; the old estimate sat 0.122 low here), where the T1 centre may go
        faces = C3._inside(C3._clip(bnd, 1, res), Z, x0, y0, res) & (Z > -1.0)
        assert float(np.max((real - estimate)[faces])) < .005
    finally:
        cleanup(directory)


def test_detail_out_of_reach_is_the_groove_the_long_ball_leaves_below_the_detail_limit():
    """#196: a 0.3 in groove (narrower than T29, wider than T7) below the 1/4 ball's 1.1 in limit is lost; above it, it is not"""
    import numpy as np
    from cozy.vector import two_sided as TS
    res = .01
    y, x = np.mgrid[0:300, 0:300] * res
    groove = np.abs(x - 1.5) < .15
    cover = np.ones(x.shape, bool)
    deep = np.where(groove, -1.6, -1.0)
    shallow = np.where(groove, -.9, -.4)
    lost = TS.detail_out_of_reach(deep, cover, res, 29)
    assert .05 < lost < .1, lost                      # the groove's floor (0.3 of 3 in wide), less its flanks the 1/2 ball does reach
    assert TS.detail_out_of_reach(shallow, cover, res, 29) == 0.0
    assert TS.detail_out_of_reach(deep, cover, res, 7) == 0.0     # the finish is the 1/4 ball itself: no detail pass


@needs_g
def test_auto_lay_on_arm_scroll_R_keeps_its_detail_in_reach_and_ranks_r4_above_its_pick():
    """#196 (Sawyer 1024q): auto picked a pose (up 0.88, 0.20, -0.42) whose Side A Detail failed at 6.2 % uncut; R4's (up +x) left
    0.91 %. The cost now counts the detail the 1/4 ball cannot reach (that pose loses 11 % of side A) and ranks it last."""
    import shutil
    import tempfile
    import sys
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import two_sided_proof as P
    from cozy.vector import two_sided as TS
    if not os.path.exists(P.L14):                 # Joe's own chair file on G: (gone since the Build Ladder deck was cleared 10-25)
        import pytest
        pytest.skip(f"needs Joe's L14 file, not on this machine: {P.L14}")
    tmp = tempfile.mkdtemp(prefix="l14_copy_")
    eng, directory = temp_engine()
    try:
        copy = os.path.join(tmp, "L14 copy.solidcraft")
        shutil.copy2(P.L14, copy)                     # Joe's file is only copied, never written
        tris = P.body_tris(copy, "arm_scroll_R").tolist()
        c, doc = Cozy("Sawyer", eng), "Arm Scroll R auto"
        c.mfg_setup(doc, w=6.78, h=7.67, t=2.813, x=2, y=2, holddown="screws")
        auto = c.mfg_lay(doc, tris=tris, ops=False)
        cost = auto["model"]["lay"]["cost"]
        assert max(cost["detail_lost_a"], cost["detail_lost_b"]) <= TS.DETAIL_LOST_MAX, cost
        assert abs(abs(auto["model"]["lay"]["up"][0]) - 1) < 1e-3, auto["model"]["lay"]["up"]      # up +/- x, as R4 laid it
        assert "detail out of the 1/4 ball's reach" in auto["said"] and "WARNING" not in auto["said"]
        r4 = c.mfg_lay(doc, tris=tris, grain="-0.1603, 0.9871, 0.0052", up="+x", ops=False)["model"]["lay"]["cost"]
        assert r4["total"] <= cost["total"], (r4["total"], cost["total"])
    finally:
        cleanup(directory)
        shutil.rmtree(tmp, ignore_errors=True)


def test_lay_checks_the_blank_of_the_jobs_last_setup_and_names_it():
    """#209 (Sawyer 1024r): arm_scroll_R auto Lay on R4's 6.78 x 7.67 x 2.813 was refused 'thickness misses 0.355' - checked against
    a 2 in blank the job still held from an earlier Setup. Lay reads the job's blank (the last Setup) and now names it when it refuses."""
    import pytest
    eng, directory = temp_engine()
    c, doc = Cozy("Sawyer", eng), "Lady's Chair"
    tris = box_tris(1.5, 4, 2.3).reshape(-1).tolist()
    try:
        c.mfg_setup(doc, w=5.5, h=8, t=2.0)                         # an earlier part's 2 in blank
        with pytest.raises(ValueError, match=r"does not fit the job's blank 5\.5 x 8 x 2 in \(from its last Setup.*thickness 0\.340"):
            c.mfg_lay(doc, tris=tris, grain="+y", up="+z", res=.05, ops=False)
        c.mfg_setup(doc, w=5.5, h=8, t=2.5)                         # typed again: the new blank replaces the stored one
        r = c.mfg_lay(doc, tris=tris, grain="+y", up="+z", res=.05, ops=False)
        assert "blank 5.5 x 8 x 2.5 in" in r["said"] and c.store.recipe(doc)["stock"]["t"] == 2.5
    finally:
        cleanup(directory)


def test_a_depth_limited_detail_is_judged_on_what_it_can_reach_above_its_limit():
    """#196 (c9e1f89 chair batch: back_rail 27.1 %, front_leg_R 12.5 %, arm_support 12.7 %, arm_mid_R side B 3.6 % uncut): the T7
    Detail is held to 1.1 deep, but its audit judged it against what T7 could reach on the WHOLE part - the walls and grooves below
    1.1 that belong to the T29 finish. On arm_mid_R's real Side B Detail 98.8 % of the counted uncut lay below the limit (3.61 % ->
    0.03 % judged on its clipped target). Here: a groove the 1/2 ball cannot enter, below the limit - not the detail's uncut."""
    import tempfile
    import numpy as np
    from cozy.vector import geom as G, relief_cam as RC, sim
    stock = (0.0, 0.0, 3.0, 3.0, 2.5)
    fld = sim.field_for(dict(kind="relief", stock=stock))
    X, Y = np.meshgrid(fld.xs, fld.ys)
    Zt = np.where(np.abs(X - 1.5) < .15, -1.8, -1.2)                     # a 0.3 groove, 1.8 deep, in a face 1.2 deep (under 1.1)
    region = G.Polygon([(0.3, 0.3), (2.7, 0.3), (2.7, 2.7), (0.3, 2.7)])
    whole = G.Polygon([(-.5, -.5), (3.5, -.5), (3.5, 3.5), (-.5, 3.5)])
    fld.S = (RC.after(Zt, fld.x0, fld.y0, fld.res, whole, 29)).astype(np.float32)     # what the 1/2 ball finish left
    spec = dict(kind="relief", stock=stock, tool=7, target=(Zt, fld.x0, fld.y0, fld.res), region=region, finish=True,
                uncut_limit_pct=3.0, scallop=0.012, uncut_region=region)
    with tempfile.TemporaryDirectory() as d:
        nc = os.path.join(d, "detail.nc")
        with open(nc, "w", encoding="ascii") as f:
            f.write("T7 M6\nG0 X0 Y0 Z1\nG0 X0.1 Y0 Z1\n")                  # the detail found nothing above its limit to cut
        clipped = dict(spec, reach_target=(np.maximum(Zt, -1.1), fld.x0, fld.y0, fld.res))
        f2 = sim.field_for(dict(kind="relief", stock=stock))
        f2.S = fld.S.copy()
        f1 = sim.field_for(dict(kind="relief", stock=stock))
        f1.S = fld.S.copy()
        old = sim.audit(nc, dict(spec), field=f1, pre_cut=True)
        new = sim.audit(nc, clipped, field=f2, pre_cut=True)
    assert old["uncut_pct"] > 3.0, old                                   # the groove counted against T7 on the whole part
    assert new["uncut_pct"] < .5 and new["pass_"], new


def test_relief_gouge_is_judged_on_the_part_mesh_not_the_blended_heightmap():
    """seat_upholstered Side A Detail (10-24): a steep slope sampled 0.015 apart, the audit's field 0.01 apart and 0.667 cell off - the
    blended target read a 0.032 'gouge' where the mesh is 0.06 below the wood. On the mesh: no gouge; a real cut below it still is one."""
    import tempfile
    import numpy as np
    from cozy.vector import sim
    w, h, t = 2.0, 1.0, 1.0
    # a V crease 7 in per in each side (the seat's 0.11 in between two 0.015 nodes is a crease the nodes straddle), as four triangles
    def z_of(x):
        return -0.55 + 7.0 * np.abs(x - 0.95)
    xa, xm, xb = 0.9, 0.95, 1.0
    Tb = np.array([[[a, 0, z_of(a)], [b, 0, z_of(b)], [b, h, z_of(b)]] for a, b in ((xa, xm), (xm, xb))]
                  + [[[a, 0, z_of(a)], [b, h, z_of(b)], [a, h, z_of(a)]] for a, b in ((xa, xm), (xm, xb))], float)
    tmp = tempfile.mkdtemp(prefix="exact_part_")
    try:
        path = os.path.join(tmp, "part.npy")
        np.save(path, Tb)
        fld = sim.Field((-0.5, -0.5, w + 0.5, h + 0.5), 0.01)
        X, Y = np.meshgrid(fld.xs, fld.ys)
        on = (X > xa + 0.025) & (X < xb - 0.025) & (Y > 0.1) & (Y < 0.9)   # clear of the part's own walls (Two-Sided Check judges those)
        fld.S = np.where(on, z_of(X) + 0.002, 0.0).astype(np.float32)        # the wood 0.002 above the true plane
        # the target heightmap the way Lay writes it: nodes 0.015 apart, offset from the field's
        res, x0 = 0.015, 0.0 - 0.01 / 1.5
        xs = x0 + np.arange(int(w / res) + 2) * res
        Zt = np.where((xs > xa) & (xs < xb), z_of(xs), 0.0)[None, :].repeat(int(h / res) + 2, 0)
        # what the blend reads between two nodes on the slope: up to 7 x 0.015 / 4 = 0.026 too high at a node's neighbour
        from scipy import ndimage as nd
        T_ = nd.map_coordinates(Zt, [(Y - x0) / res, (X - x0) / res], order=1, mode="constant", cval=0.0)
        inside = on.copy()
        dz = np.where(inside, fld.S - T_, 0.0)
        pe = dict(tris=path, w=w, t=t, x0=0.0, y0=0.0, face="top", floor=-t, allow=0.0)
        ex = sim.exact_part_dz(fld, fld.S.astype(float), dz, inside, pe)
        assert -dz[inside].min() > 0.015                                   # the blend: a 'gouge' over the audit's tolerance
        assert -ex[inside].min() <= 0.0005, -ex[inside].min()              # the mesh: none
        fld.S = np.where(on & (np.abs(X - 0.95) < 0.006), z_of(X) - 0.03, fld.S).astype(np.float32)   # a real 0.03 cut into the part
        ex = sim.exact_part_dz(fld, fld.S.astype(float), dz, inside, pe)
        assert -ex[inside].min() > 0.025
    finally:
        cleanup(tmp)
