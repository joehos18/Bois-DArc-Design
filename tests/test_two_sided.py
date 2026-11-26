"""Ladder #169 (10-23-2026, Sawyer's L14 arm_scroll_R): Lay Part on Blank + two-sided 3D carving.

  lay        a part POSED in the design (turned, tilted, 20 in up) lands flat in the blank: its grain along Y, centred, the matrix
             stored with the setup reproduces it, the design's triangles untouched; R4's own orientation for arm_scroll_R reproduced
  fit        a blank too small, a part too thick, a screw in the moat: refused with the numbers
  message    the posed part refused by Manufacturing Model ('stands ... above the blank top') names Lay Part on Blank; laid, it is fine
  depth      a 3D op on a deep model: refused past its bit's reach, made with a depth limit - and the limit really limits (no pass below it)
  A + B      a capsule laid and carved from both sides (programs built and written as Generate writes them, then simulated in one
             block of wood): no gouge, the moat cut through, no ridge at the parting line, the sprues standing

The slow end (CozyCheck on every program, the real arm) is the proof script scripts/two_sided_proof.py."""
import math
import os
import tempfile
import unittest

import numpy as np

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.vector import two_sided as TS


def box_tris(sx, sy, sz):
    import trimesh
    return trimesh.creation.box(extents=(sx, sy, sz)).triangles


def posed(T, deg_z=35.0, deg_x=12.0, lift=(5.0, -3.0, 20.0)):
    """a part as an assembly holds it: turned about Z, tilted about X, moved up"""
    az, ax = math.radians(deg_z), math.radians(deg_x)
    Rz = np.array([[math.cos(az), -math.sin(az), 0], [math.sin(az), math.cos(az), 0], [0, 0, 1]])
    Rx = np.array([[1, 0, 0], [0, math.cos(ax), -math.sin(ax)], [0, math.sin(ax), math.cos(ax)]])
    R = Rz @ Rx
    return (np.asarray(T, float).reshape(-1, 3) @ R.T + np.asarray(lift)).reshape(-1, 3, 3), R


def capsule_tris(r=0.45, length=3.0):
    """a capsule lying along Y (its widest outline at its axis: the parting plane for a centred part)"""
    import trimesh
    m = trimesh.creation.capsule(height=length - 2 * r, radius=r, count=[48, 48])
    m.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, [1, 0, 0]))
    return m.triangles


class Lay(unittest.TestCase):
    def test_a_posed_box_lies_flat_grain_along_y_centred(self):
        T0 = box_tris(1.5, 4.0, 1.0)                           # grain = its 4 in length (Y before posing)
        T, R = posed(T0)
        before = T.copy()
        Tb, M, info = TS.lay(T.reshape(-1), 4.0, 7.0, 1.25)
        np.testing.assert_allclose(T, before)                 # the design never moves
        self.assertAlmostEqual(info["size"][1], 4.0, places=6)  # the grain (longest axis) along the blank's Y
        self.assertAlmostEqual(info["thickness"], 1.0, places=6)
        self.assertAlmostEqual(min(info["size"][0], 1.5), 1.5, places=6)
        V = T.reshape(-1, 3)
        Vb = (np.c_[V, np.ones(len(V))] @ np.asarray(M).T)[:, :3]  # the stored matrix reproduces the laid part
        np.testing.assert_allclose(Vb, Tb.reshape(-1, 3), atol=1e-7)
        lo, hi = Tb.reshape(-1, 3).min(0), Tb.reshape(-1, 3).max(0)
        self.assertAlmostEqual((lo[0] + hi[0]) / 2, 2.0, places=6)  # centred in X, Y and the thickness
        self.assertAlmostEqual((lo[1] + hi[1]) / 2, 3.5, places=6)
        self.assertAlmostEqual(-hi[2], 0.125, places=6)
        self.assertAlmostEqual(lo[2], -1.125, places=6)
        self.assertAlmostEqual(abs(np.linalg.det(np.asarray(M)[:3, :3])), 1.0, places=9)

    def test_r4s_orientation_for_the_arm_is_reproduced(self):
        """cam_prep_r4.py: up = chair +X (outer side), flat Y = the grain made square to it - its chair_to_flat rotation for
        arm_scroll_R (r4/cam/flat/plan.json)"""
        R4 = np.array([[0.0, 0.005268, -0.999986], [0.0, 0.999986, 0.005268], [1.0, 0.0, 0.0]])
        R = TS.lay_rotation(TS._vec("+x", "up"), TS._vec("-0.1603, 0.9871, 0.0052", "grain"))
        np.testing.assert_allclose(R, R4, atol=2e-6)

    def test_grain_from_two_points_and_a_bad_grain(self):
        g = TS._vec("0, 0, 0; 1, 2, 2", "grain")
        np.testing.assert_allclose(g, [1 / 3, 2 / 3, 2 / 3])
        g2 = TS._vec("0, 0, 0; 1/2, 0, 1", "grain")
        np.testing.assert_allclose(g2, np.array([0.5, 0.0, 1.0]) / np.sqrt(1.25))
        with self.assertRaises(ValueError):
            TS._vec("1, 2", "grain")
        with self.assertRaises(ValueError):                    # grain straight out of the face that lies up
            TS.lay_rotation([0, 0, 1], [0, 0, 1])


class JobTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng, cls.d = temp_engine()
        cls.c = Cozy("Joe", cls.eng)

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.d)

    def test_empty_body_is_refused_before_laying_on_typed_blank(self):
        c, doc = self.c, "Empty Arm"
        c.mfg_setup(doc, w="6.78", h="7.67", t="2.813", holddown="screws")
        before = c.store.recipe(doc)
        for tris in ([], box_tris(2, 3, 0).reshape(-1).tolist()):
            with self.assertRaisesRegex(ValueError, "Arm Scroll R has no solid to lay - pick a body with volume"):
                c.mfg_lay(doc, tris=tris, label="Arm Scroll R")
        self.assertEqual(c.store.recipe(doc), before)

    def test_auto_lay_tries_the_side_that_fits_the_typed_blank(self):
        c, doc = self.c, "Side Fit"
        T = box_tris(1.2, 4.0, 0.8)
        c.mfg_setup(doc, w=3.0, h=8.5, t=1.4, holddown="screws")
        r = c.mfg_lay(doc, tris=T.reshape(-1).tolist(), ops=False)
        np.testing.assert_allclose(r["model"]["lay"]["size"], [0.8, 4, 1.2], atol=0.01)
        self.assertGreaterEqual(r["model"]["lay"]["skin_top"], TS.SKIN_MIN)
        c.mfg_setup("Side Fit Long X", w=8.5, h=3.0, t=1.4, holddown="screws")
        x = c.mfg_lay("Side Fit Long X", tris=T.reshape(-1).tolist(), ops=False)
        np.testing.assert_allclose(x["model"]["lay"]["size"], [4, 0.8, 1.2], atol=0.01)
        c.mfg_setup("No Side Fits", w=2.5, h=5, t=0.6, holddown="screws")
        before = c.store.recipe("No Side Fits")
        with self.assertRaisesRegex(ValueError, "best orientation.*miss.*in"):
            c.mfg_lay("No Side Fits", tris=T.reshape(-1).tolist(), ops=False)
        self.assertEqual(c.store.recipe("No Side Fits"), before)

    def test_ladder_job_name_adds_ops_with_dated_program_names(self):
        import datetime
        from cozy.vector import workspace as W
        c, doc = self.c, "L14 Arm Scroll R"
        c.mfg_setup(doc, w=5.5, h=8, t=1.25, holddown="screws")
        result = c.mfg_lay(doc, tris=box_tris(1.5, 4, 1).reshape(-1).tolist())
        self.assertEqual(len(result["ops_added"]), 6)        # + Side A/B Carving (T8 tapered ball, 10-24)
        date = datetime.date.today().strftime("%m-%d-%Y")
        files = [p["file"] for s in W.plan(c, doc)["setups"] for p in s["programs"]]
        self.assertIn(f"{date} Arm Scroll R Side A Rough.nc", files)  # the L14 code is dropped (Joe 10-14)

    def test_a_moat_an_overlap_and_a_cell_typed_as_fractions_stay_those_sizes(self):
        c, doc = self.c, "Frac Lay"
        c.mfg_setup(doc, w=5.5, h=8, t=1.25, holddown="screws")
        r = c.mfg_lay(doc, tris=box_tris(1.5, 4, 1).reshape(-1).tolist(), moat="3/4", overlap="5/16", res="1/8", ops=False)
        lay = r["model"]["lay"]
        self.assertAlmostEqual(lay["moat"], 0.75, places=4)
        self.assertAlmostEqual(lay["overlap"], 0.3125, places=4)
        self.assertAlmostEqual(r["model"]["res"], 0.125, places=4)
        prob, _ = TS.ball_overlap("5/16", 29)
        self.assertIsNone(prob)

    def test_fit_is_checked_with_the_numbers(self):
        c = self.c
        T, _ = posed(box_tris(1.5, 4.0, 1.0))
        c.mfg_setup("Fit Small", w="3", h="5", t="1.25", x=2, y=2, holddown="screws")
        with self.assertRaises(ValueError) as e:
            c.mfg_lay("Fit Small", tris=T.reshape(-1).tolist(), ops=False)
        self.assertIn("the blank must be at least", str(e.exception))
        c.mfg_setup("Fit Thin", w="6", h="8", t="1", x=2, y=2, holddown="screws")
        with self.assertRaises(ValueError) as e:
            c.mfg_lay("Fit Thin", tris=T.reshape(-1).tolist(), ops=False)
        self.assertIn("1.040", str(e.exception))                # 1.0 thick + 0.02 above and below
        c.mfg_setup("Fit Screw", w="5", h="8", t="1.25", x=2, y=2, holddown="screws", points=[[2.5, 1.2], [0.5, 0.5]])
        with self.assertRaises(ValueError) as e:
            c.mfg_lay("Fit Screw", tris=T.reshape(-1).tolist(), ops=False)
        self.assertIn("screw 1", str(e.exception))
        self.assertIn("from the cut round the part", str(e.exception))

    def test_the_posed_part_is_laid_and_the_old_message_names_the_lay(self):
        c, doc = self.c, "Laid Box"
        T, _ = posed(box_tris(1.5, 4.0, 1.0))
        c.mfg_setup(doc, w="5.5", h="8", t="1.25", x=2, y=2, holddown="screws")
        with self.assertRaises(ValueError) as e:                # as posed (20 in up): the plain model refuses it, and says what to do
            c.mfg_model(doc, tris=(T - [0, 0, 0]).reshape(-1).tolist())
        self.assertIn("stands", str(e.exception))
        self.assertIn("Lay Part on Blank", str(e.exception))
        r = c.mfg_lay(doc, tris=T.reshape(-1).tolist())
        lay = r["model"]["lay"]
        self.assertAlmostEqual(lay["parting"], 0.625, places=2)  # half the part (= the blank's half for a centred part)
        self.assertAlmostEqual(lay["overlap"], 0.175, places=3)   # the 1/4 ball's radius + 0.05: the two balls meet past the plane
        self.assertAlmostEqual(lay["side_depth_a"], 0.8, places=3)
        self.assertEqual(len(r["ops_added"]), 6)        # + Side A/B Carving (T8 tapered ball, 10-24)
        rec = c.store.recipe(doc)
        self.assertEqual([o["face"] for o in rec["ops"]], ["top"] * 3 + ["bottom"] * 3)
        self.assertEqual([o["type"] for o in rec["ops"]][:2], ["adaptive3d", "parallel"])
        self.assertEqual([o["tool"] for o in rec["ops"]], [1, 7, 8, 1, 7, 8])
        self.assertTrue(all(o["objects"] == ["laid_zone"] for o in rec["ops"]))   # never over the frame and its screws
        from cozy.vector import workspace as W
        pl = W.plan(c, doc)
        ids = [s["id"] for s in pl["setups"]]
        self.assertEqual(ids, ["S-blank", "S-bottom"])
        b = pl["setups"][1]
        self.assertIn("REGISTRATION", b["setup"])
        self.assertIn("END FOR END", b["setup"])
        self.assertTrue(all(p["eff"]["file"].endswith("_b.npy") for p in b["programs"]))
        self.assertTrue(all(p["file"].startswith(pl["date"]) and "Side B" in p["file"] for p in b["programs"]))
        again = c.mfg_lay(doc, tris=T.reshape(-1).tolist())    # laid again (the design changed): the ops are not doubled
        self.assertEqual(again["ops_added"], [])

    def test_a_depth_limit_limits_and_lets_a_short_bit_in(self):
        from cozy.vector import cam_ops as CO
        from cozy.vector import workspace as W
        c, doc = self.c, "Deep Dome"
        c.mfg_setup(doc, w="4", h="4", t="2", x=2, y=3, holddown="vacudogs")
        xs = np.linspace(0, 4, 41)
        X, Y = np.meshgrid(xs, xs)
        Z = -1.6 + 1.5 * np.sqrt(np.clip(1 - ((X - 2) ** 2 + (Y - 2) ** 2) / 2.2 ** 2, 0, 1))   # 1.6 deep at the corners
        tr = []
        for i in range(40):
            for j in range(40):
                q = [(X[i, j], Y[i, j], Z[i, j]), (X[i, j + 1], Y[i, j + 1], Z[i, j + 1]), (X[i + 1, j + 1], Y[i + 1, j + 1], Z[i + 1, j + 1]),
                     (X[i + 1, j], Y[i + 1, j], Z[i + 1, j])]
                for k in (0, 1, 2, 0, 2, 3):
                    tr += list(q[k])
        c.mfg_model(doc, tris=tr)
        with self.assertRaises(ValueError) as e:                # T7 (1/4 ball) reaches 1.125
            c.mfg_op(doc, "parallel", [], label="Finish", params=dict(tool=7))
        self.assertIn("past the 1.125 in T7 can reach", str(e.exception))
        c.mfg_op(doc, "parallel", [], label="Finish", params=dict(tool=7, depth=1.0, stepover=0.1))
        pl = W.plan(c, doc)
        p = pl["setups"][0]["programs"][0]
        self.assertEqual(p["eff"]["depth_limit"], 1.0)
        segs, spec = W.build(p, pl["setups"][0])
        low = min(float(np.asarray(s["pts"])[:, 2].min()) for s in segs)
        self.assertGreaterEqual(low, -1.0 - 1e-6)                  # the limit really limits
        self.assertLess(low, -0.95)                                # and it goes down to it


class TwoSides(unittest.TestCase):
    """the capsule carved from both sides meets itself at the parting line"""

    @classmethod
    def setUpClass(cls):
        cls.eng, cls.d = temp_engine()
        cls.c = Cozy("Joe", cls.eng)

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.d)

    def test_a_then_b_equals_the_part(self):
        from cozy.vector import program as PG
        from cozy.vector import workspace as W
        c, doc = self.c, "Capsule"
        T, _ = posed(capsule_tris(), deg_z=-20.0, deg_x=25.0)
        c.mfg_setup(doc, w="3.5", h="6", t="1.0", x=2, y=2, holddown="screws")
        r = c.mfg_lay(doc, tris=T.reshape(-1).tolist(), res=0.01)
        lay = r["model"]["lay"]
        self.assertAlmostEqual(lay["parting"], 0.5, places=2)
        self.assertLess(lay["clip_left_max"], 0.02)               # a capsule's widest outline is at its axis: nothing out of reach
        pl = W.plan(c, doc)
        tmp = tempfile.mkdtemp(prefix="two_sided_")
        files = {}
        try:
            for s in pl["setups"]:
                files[s["id"]] = []
                for p in s["programs"]:
                    segs, _ = W.build(p, s)
                    f = os.path.join(tmp, p["file"])
                    PG.write(f, segs, "TEST", p["label"], p["label"], p["tool"], "blank", s["zero"], s["setup"], "1 run")
                    files[s["id"]].append(f)
            st = c.store.recipe(doc)["stock"]
            rect = (st["x"], st["y"], st["x"] + st["w"], st["y"] + st["h"])
            Tb = np.load(c.store.p(doc, *lay["part"].split("/")))
            fa, top_w, bot_w = TS.simulate(files["S-blank"], files["S-bottom"], rect, st["t"], 0.01)
            out, maps = TS.compare(Tb, rect, st["t"], top_w, bot_w, 0.01, lay["parting"], lay["overlap"], lay["moat"], lay["sprues"], fa)
        finally:
            cleanup(tmp)
        self.assertLessEqual(out["max_gouge_top"], TS.FINISH_TOL, out)
        self.assertLessEqual(out["max_gouge_bottom"], TS.FINISH_TOL, out)
        self.assertTrue(out["moat_cut_through"], out)
        self.assertGreater(out["sprue_thickness_median"], 0.3, out)  # the sprues stand (3/8 thick)
        # the parting line: no ridge - the stock there (distance from the wood to the part) no more than the finish leaves elsewhere
        self.assertLessEqual(out["parting_line"]["max_gouge"], TS.FINISH_TOL, out)
        pl = out["parting_line"]
        # what a heightmap can hold at a vertical wall: one grid cell + the drop-cutter's 0.6 cell of safety (+ the check's sampling)
        grid = 0.01 + 0.006 + 2 * out["stock_left"]["sample_error"] + 0.001
        self.assertLessEqual(pl["max_left"], grid, out)
        self.assertLessEqual(pl["p99_left"], grid, out)
        self.assertLessEqual(out["stock_left"]["p99"], 0.01, out)
        self.assertEqual(out["undercut_cells"], 0, out)

if __name__ == "__main__":
    unittest.main()


class OverlapCap(unittest.TestCase):
    """#192: the default overlap for a 1/2 in ball (0.30 in) must pass the cap; past 1/2 in still refuses"""

    def test_half_inch_ball_default_passes_and_too_much_refuses(self):
        from cozy.vector import two_sided as TS
        tris = box_tris(1.5, 4, 1).reshape(-1)
        Tb, M, info = TS.lay(tris, 5.5, 8, 1.25)
        TS.heightmaps(Tb, 5.5, 8, 1.25, res=0.05, overlap=0.2999)
        with self.assertRaises(ValueError):
            TS.heightmaps(Tb, 5.5, 8, 1.25, res=0.05, overlap=0.51)


class MirroredSideB(unittest.TestCase):
    """10-24 (lower_back_rail): the Two-Sided Check stamps side B where it really cut"""

    def test_side_b_is_simulated_where_it_cut_not_resampled(self):
        """lower_back_rail (10-24): on a blank 581.25 cells wide, side B's wood resampled at the mirrored x blended a wall with the
        moat beside it - a 0.7 in 'gouge' along a whole edge where the bit only touched the wall"""
        import trimesh
        from cozy.vector import sim
        w, h, t, x0, y0, res = 5.8125, 3.0, 2.0, 2.0, 2.0, 0.01
        rect = (x0, y0, x0 + w, y0 + h)
        tmp = tempfile.mkdtemp(prefix="two_sided_b_")
        try:
            for shift in (0.0, 0.004, 0.006):
                m = trimesh.creation.box(extents=(1.5, 2.0, 1.6))
                m.apply_translation((w / 2 + shift, h / 2, -1.0))
                xc = (rect[0] + rect[2]) - (x0 + w / 2 + shift + 0.75) - 0.25        # T1's edge on the part's wall, seen from side B
                nc = os.path.join(tmp, "b.nc")
                with open(nc, "w") as f:
                    f.write("T1 M6\nG0 X%.4f Y%.4f Z0.5\nG1 Z-1.2\nG1 Y%.4f\nG0 Z0.5\n" % (xc, y0 + 0.2, y0 + h - 0.2))
                fa, top_w, bot_w = TS.simulate([], [nc], rect, t, res)
                out, _ = TS.compare(m.triangles, rect, t, top_w, bot_w, res, 1.0, 0.3, 0.75, [], fa)
                self.assertLessEqual(out["max_gouge_bottom"], TS.FINISH_TOL, (shift, out))
                # and a real one is still seen: the same pass 0.05 into the part
                with open(nc, "w") as f:
                    f.write("T1 M6\nG0 X%.4f Y%.4f Z0.5\nG1 Z-1.2\nG1 Y%.4f\nG0 Z0.5\n" % (xc + 0.05, y0 + 0.2, y0 + h - 0.2))
                fa, top_w, bot_w = TS.simulate([], [nc], rect, t, res)
                out, _ = TS.compare(m.triangles, rect, t, top_w, bot_w, res, 1.0, 0.3, 0.75, [], fa)
                self.assertGreater(out["max_gouge_bottom"], 0.5, (shift, out))
        finally:
            cleanup(tmp)
