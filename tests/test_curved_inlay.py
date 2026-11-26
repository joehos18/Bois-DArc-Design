"""Cozy CAD's CURVED V-INLAY (Joe 10-20, cozy/vector/curved_inlay.py + cozy/curved_inlay_api.py): the surface sources, the geometry
(pocket walls through the outline ON the curve, the plug on the conjugate surface), the numerical proof that the plug's walls lie on the
pocket's walls within the glue gap at points along the curve, the order of the three setups with their Why lines, the refusals, and one
whole job generated through the workspace: every program own-audited (never above the kept surface, never below the floor) and
CozyCheck-clean."""
import math
import os
import tempfile
import unittest

import numpy as np

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.vector import curved_inlay as CI
from cozy.vector import workspace as W

DATE = "10-20-2026"
DIAMOND = [[2.5, 2.0], [3.0, 1.625], [3.5, 2.0], [3.0, 2.375]]          # 1 x 3/4 diamond, blank coordinates
ARROW = [[2.2, 2.7], [3.2, 2.7], [3.2, 2.45], [3.85, 3.0], [3.2, 3.55], [3.2, 3.3], [2.2, 3.3]]   # convex + concave corners


def _job(c, doc, shape="barrel", pts=DIAMOND, rise=0.1875, w=6.0, h=4.0, **op):
    c.vector_new(doc, w, h, 0.75, date=DATE)
    c.curved_surface(doc, shape, x=0.75, y=0.75, w=w - 1.5, h=h - 1.5, rise=rise, plug_t=0.5)
    c.vector_add_shape(doc, "vectors", id="d", vectors=[dict(closed=True, pts=pts)])
    return c.vector_add_op(doc, "inlay", ["d"], label="Inlay", curved=True, **op)["op"]


class Surfaces(unittest.TestCase):
    def test_domes_peak_at_z0_and_fall_by_the_rise(self):
        for shape in ("sphere", "barrel", "barrel_y", "saddle"):
            hs, region = CI.dome(1, 1, 6, 4, 0.25, shape)
            self.assertAlmostEqual(float(hs.Z.max()), 0.0, 6, shape)
            self.assertLessEqual(float(hs.Z.max()), 1e-12)
            self.assertTrue(region.is_valid and region.area > 1, shape)
        hs, region = CI.dome(1, 1, 6, 4, 0.25, "sphere")
        self.assertAlmostEqual(float(hs(np.array([4.0]), np.array([1.0]))[0]), -0.25, 3)    # the circle's edge (radius 2) drops the rise
        self.assertAlmostEqual(region.area, math.pi * 4, 1)
        hs, _ = CI.dome(1, 1, 6, 4, 0.25, "barrel")
        self.assertAlmostEqual(float(hs(np.array([2.0]), np.array([1.0]))[0]), -0.25, 3)    # along X: the curve is across Y
        self.assertAlmostEqual(float(hs(np.array([6.5]), np.array([3.0]))[0]), 0.0, 4)
        with self.assertRaises(ValueError):
            CI.dome(1, 1, 6, 4, 0.0, "sphere")

    def test_a_part_face_becomes_its_height_grid(self):
        # a barrel face as triangles (z from the blank top): the grid must give the same heights back
        hs0, _ = CI.dome(0.5, 0.5, 4, 3, 0.2, "barrel", res=0.1)
        X = hs0.x0 + np.arange(hs0.Z.shape[1]) * hs0.res
        Y = hs0.y0 + np.arange(hs0.Z.shape[0]) * hs0.res
        tris = []
        for i in range(len(Y) - 1):
            for j in range(len(X) - 1):
                a, b, c_, d = ((X[j], Y[i], hs0.Z[i, j]), (X[j + 1], Y[i], hs0.Z[i, j + 1]), (X[j + 1], Y[i + 1], hs0.Z[i + 1, j + 1]),
                               (X[j], Y[i + 1], hs0.Z[i + 1, j]))
                tris += [*a, *b, *c_, *a, *c_, *d]
        hs, outline = CI.from_mesh(tris, res=0.02)
        P = np.random.default_rng(1).uniform([0.6, 0.6], [4.4, 3.4], (200, 2))
        self.assertLess(float(np.abs(hs(P[:, 0], P[:, 1]) - hs0(P[:, 0], P[:, 1])).max()), 0.002)
        self.assertAlmostEqual(outline.area, 12.0, 1)
        with self.assertRaises(ValueError):                                 # a face standing above the blank
            CI.from_mesh([0, 0, 0.1, 1, 0, 0.1, 0, 1, 0.1])

    def test_a_relief_heightmap_is_a_surface(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new("H", 6, 4, 0.75, date=DATE)
            yy, xx = np.mgrid[0:101, 0:151] * 0.03                         # a 4.5 x 3 in turned-panel bump, 0.2 deep
            z = 0.2 * np.exp(-(((xx - 2.25) / 1.6) ** 2 + ((yy - 1.5) / 1.1) ** 2))
            f = os.path.join(d, "panel.npy")
            np.save(f, z)
            with open(os.path.join(d, "panel.json"), "w") as fh:
                fh.write('{"res_in": 0.03}')
            r = c.curved_surface("H", "relief", file=f, x=0.75, y=0.5, depth=0.2)
            self.assertAlmostEqual(r["curved"]["range"], 0.2, 2)
            self.assertEqual(r["bbox"], [0.75, 0.5, 5.25, 3.5])
            self.assertTrue(os.path.exists(r["picture"]))
            st = c.curved_state("H")
            self.assertEqual(st["curved"]["kind"], "relief")
            self.assertTrue(st["curved"]["machine"])
        finally:
            cleanup(d)

    def test_conjugate_turns_the_curve_over(self):
        hs, _ = CI.dome(0.75, 0.75, 4.5, 2.5, 0.1875, "barrel")
        L = dict(A=8.0, B=-1.0, x0=3.0, y0=3.0, w=1.5, h=1.2)
        Sv, smin, (x0, y0, res) = CI.conjugate(hs, L, None)
        P = smin - Sv
        self.assertLessEqual(float(P.max()), 1e-12)                         # the plug blank's top: Z0 at its highest point
        self.assertAlmostEqual(float(P.max()), 0.0, 9)
        # P(xp, yp) + S(A - xp, yp + B) is the same constant everywhere: the plug lies on the curve after turning over
        X, Y = np.meshgrid(x0 + np.arange(Sv.shape[1]) * res, y0 + np.arange(Sv.shape[0]) * res)
        tot = P + hs(L["A"] - X, Y + L["B"])
        self.assertLess(float(np.ptp(tot)), 1e-9)


class Geometry(unittest.TestCase):
    """the numerical proof: both halves cut (from their toolpaths) into fine fields, the plug turned over and pressed in until it touches,
    then the AIR between pocket wall and plug wall at points every 0.08 in along the outline, at six levels from the curve to the plug's face"""

    def _proof(self, shape, pts, rise, gap, h=4.0):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            oid = _job(c, "P", shape, pts, rise, h=h, glue_gap=gap)
            pr = CI.proof_from_segs(c, "P", oid)
            return pr
        finally:
            cleanup(d)

    def test_walls_match_on_a_barrel(self):
        pr = self._proof("barrel", DIAMOND, 0.1875, 0.02)
        self.assertGreater(pr["samples"], 60)
        self.assertLessEqual(pr["wall_gap_max_in"], 0.02, "the plug's walls lie on the pocket's walls within the glue gap")
        self.assertGreaterEqual(pr["wall_gap_min_in"], -0.004, "no wall pushes into the other")
        self.assertLess(abs(pr["seat_error_in"]), 0.005, "it seats where the geometry says (the walls carry it, not the floor)")

    def test_walls_match_on_a_sphere_with_inside_corners(self):
        pr = self._proof("sphere", ARROW, 0.15, 0.02, h=6.0)
        self.assertGreater(pr["samples"], 40)
        self.assertLessEqual(pr["wall_gap_max_in"], 0.02)
        self.assertGreaterEqual(pr["wall_gap_min_in"], -0.004)
        self.assertLess(abs(pr["seat_error_in"]), 0.006)

    def test_toolpaths_never_above_the_kept_surface_or_below_the_floor(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            oid = _job(c, "T", "barrel", DIAMOND, 0.1875)
            pl = W.plan(c, "T")
            progs = {q["id"]: (s, q) for s in pl["setups"] for q in s["programs"]}
            for pid in (f"{oid}/flat", f"{oid}/main", f"{oid}/plug_flat", f"{oid}/plug_v"):
                s_, q = progs[pid]
                segs, spec = CI.build(q, s_)
                half = CI._halves_for(q, s_)
                P = np.vstack([sg["pts"] for sg in segs])
                surf = half.surf(P[:, 0], P[:, 1])
                self.assertGreaterEqual(float((P[:, 2] - (surf - half.depth)).min()), -0.0002, f"{pid}: below the floor")
                deep = half.deepest(P[:, 0], P[:, 1])
                self.assertGreaterEqual(float((P[:, 2] - deep).min()), -0.0006, f"{pid}: a tip below the deepest allowed")
                self.assertLessEqual(float(P[:, 2].max()), 0.0, f"{pid}: Z0 is the top of every half")
        finally:
            cleanup(d)


class Plan(unittest.TestCase):
    def test_three_setups_in_order_with_why_lines(self):
        eng, d = temp_engine()
        old = os.environ.get("COZY_JOB_DATE")
        os.environ["COZY_JOB_DATE"] = DATE
        try:
            c = Cozy("Rowan", eng)
            r = c.curved_fit_test("Fit", date=DATE)
            self.assertEqual([s["id"] for s in c.vector_tree("Fit")["setups"]], ["S-blank", "S-plug", "S-glueup"])
            self.assertEqual(len(r["ops"]), 3)
            self.assertEqual([o["glue_gap"] for o in r["ops"]], [0.01, 0.02, 0.03])
            t = c.vector_tree("Fit")
            ids = [[q["id"] for q in s["programs"]] for s in t["setups"]]
            self.assertEqual(ids[0][:2], ["op1/surface_rough", "op1/surface"], "the curve first")
            self.assertEqual(ids[0][2:], ["op1/flat", "op1/main", "op2/flat", "op2/main", "op3/flat", "op3/main"])
            self.assertEqual(ids[1][:2], ["op1/plug_shape_rough", "op1/plug_shape"], "the plug blank's conjugate top first")
            self.assertEqual(ids[1][-3:], ["op3/plug_flat", "op3/plug_v", "op3/plug_cut"])
            self.assertEqual(ids[2], ["op1/flatten", "op1/resurface_rough", "op1/resurface"], "glue-up: backs flattened, then re-surfaced")
            for s in t["setups"]:
                for q in s["programs"]:
                    self.assertIn("order", q["why"], q["id"])
                    self.assertTrue(q["file"].startswith(DATE + " Fit "), q["file"])
            g = t["setups"][2]
            self.assertIn("GLUE-UP", g["setup"])
            self.assertIn("FLAT", g["setup"])
            self.assertIn("grain", t["setups"][1]["programs"][2]["why"])
            for s in t["setups"]:                                       # every program inside its own blank
                x0, y0, x1, y1, T = s["stock"]
                self.assertGreater(x1 - x0, 1)
            st = c.curved_state("Fit")
            self.assertEqual(len(st["ops"]), 3)
            self.assertEqual(st["curved"]["kind"], "barrel")
        finally:
            if old is None:
                os.environ.pop("COZY_JOB_DATE", None)
            else:
                os.environ["COZY_JOB_DATE"] = old
            cleanup(d)

    def test_three_glue_gaps_typed_as_fractions_stay_those_sizes(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            r = c.curved_fit_test("Gaps", gaps=["1/64", "1/32", "1/16"], date=DATE)
            self.assertEqual(r["ops"][0]["glue_gap"], 0.015625)
            self.assertEqual(r["ops"][1]["glue_gap"], 0.03125)
            self.assertEqual(r["ops"][2]["glue_gap"], 0.0625)
        finally:
            cleanup(d)

    def test_refusals(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new("R", 6, 4, 0.75, date=DATE)
            c.vector_add_shape("R", "vectors", id="d", vectors=[dict(closed=True, pts=DIAMOND)])
            with self.assertRaises(ValueError):                         # no surface yet
                c.vector_add_op("R", "inlay", ["d"], curved=True)
            with self.assertRaises(ValueError):
                c.curved_surface("R", "cone")
            with self.assertRaises(ValueError):                         # deeper than the blank allows
                c.curved_surface("R", "sphere", x=0.5, y=0.5, w=5, h=3, rise=0.6)
            c.curved_surface("R", "sphere", x=0.5, y=0.5, w=5, h=3, rise=1.2 / 4)
            with self.assertRaises(ValueError):                         # start >= pocket: the face would land on the floor
                c.vector_add_op("R", "inlay", ["d"], curved=True, start_depth=0.08, female_depth=0.08)
            with self.assertRaises(ValueError):                         # past T25's known cone
                c.vector_add_op("R", "inlay", ["d"], curved=True, start_depth=0.06, female_depth=0.12, glue_gap=0.01)
            c.curved_surface("R", "barrel", x=0.5, y=1.5, w=5, h=1.0, rise=0.45)
            with self.assertRaises(ValueError):                         # steeper than the V-bit's side
                c.vector_add_op("R", "inlay", ["d"], curved=True)
            c.curved_surface("R", "barrel", x=3.5, y=0.5, w=2, h=3, rise=0.1)
            c.vector_add_op("R", "inlay", ["d"], curved=True, label="Off")
            with self.assertRaises(ValueError):                         # the design is not on the curved area
                c.vector_tree("R")
        finally:
            cleanup(d)

    def test_a_probed_board_is_followed_not_machined(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new("Q", 6, 4, 0.75, date=DATE)
            f = os.path.join(d, "probe.xyz")
            with open(f, "w") as fh:                                  # a board cupped 0.04 across, probed in G54 (blank at 2, 2)
                for x in np.linspace(2, 8, 7):
                    for y in np.linspace(2, 6, 5):
                        fh.write(f"{x:.3f} {y:.3f} {-0.04 * ((y - 4) / 2) ** 2:.4f}\n")
            r = c.curved_surface("Q", "probe", file=f)
            self.assertFalse(r["curved"]["machine"])
            c.vector_add_shape("Q", "vectors", id="d", vectors=[dict(closed=True, pts=DIAMOND)])
            c.vector_add_op("Q", "inlay", ["d"], curved=True)
            ids = [q["id"] for q in c.vector_tree("Q")["setups"][0]["programs"]]
            self.assertNotIn("op1/surface", ids, "nothing machines a board that is already curved")
            self.assertEqual(ids[0], "op1/flat")
        finally:
            cleanup(d)


class Generated(unittest.TestCase):
    def test_whole_job_goes_green_and_the_written_programs_seat(self):
        """one curved inlay through the workspace: 13 programs, own audit + CozyCheck each, one piece at a time; then the seat proof
        from the WRITTEN programs (the simulated wood of the board after setup 1 and of the plug after setup 2)"""
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            # the glue gap STATED, as after the fit-test coupon: T49 (334c984) releases no curved inlay on the engine's stand-in. The
            # same 0.02 the engine would use, so the programs are the ones this test always proved
            oid = _job(c, "G", "barrel", DIAMOND, 0.1875, glue_gap=0.02)
            r = c.wait(c.vector_generate("G"), 7200)
            self.assertEqual(r["status"], "done", r.get("error"))
            t = c.vector_tree("G")
            bad = [(q["id"], q["status"]) for s in t["setups"] for q in s["programs"] if q["light"] != "green"]
            self.assertFalse(bad, bad)
            st = W.load_state(c, "G")
            for s in t["setups"]:
                for q in s["programs"]:
                    rec = st[q["id"]]
                    self.assertTrue(rec["cozycheck"]["pass_"], q["id"])
                    if q["kind"] == "inlay" and "flatten" not in q["id"]:
                        self.assertLessEqual(rec["audit"]["stats"]["removed_outside_in"], 0.003, q["id"])
                        self.assertLessEqual(rec["audit"]["stats"]["below_floor_in"], 0.003, q["id"])
            pv = c.curved_inlay_preview("G", source="programs", out_dir=tempfile.mkdtemp())
            self.assertEqual(pv["source"], "programs")
            self.assertTrue(pv["pass_"], pv["verdict"])
            self.assertLessEqual(pv["wall_gap_max_in"], 0.02)
            self.assertTrue(all(os.path.exists(p) for p in pv["pictures"].values()))
            out = tempfile.mkdtemp()
            man = c.vector_publish("G", os.path.join(out, "G"))
            self.assertEqual(len(man.get("files") or man.get("programs") or []), sum(len(s["programs"]) for s in t["setups"]))
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
