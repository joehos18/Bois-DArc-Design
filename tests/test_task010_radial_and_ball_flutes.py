"""TASK_010 (11-23-2026), Cash.

1. cam3d radial: the hub the spokes leave is a small spiral, but its ridges were modelled as spokes (~0 apart there), so the spiral's
   real ridges were counted as wood left (3.36 % uncut on a 6 x 6 dome on the Area51 torture run; 2.33 % at a 0.15 stepover here, all
   within 0.8 in of the centre). The hub's ridges are now the spiral's, the hub closes with a ring at r0, and one pass round the clip
   takes the slanted spoke ends' triangles at a straight / cornered boundary. Own audit GREEN, <= 1 % uncut, on a rectangle and a circle.
2. indexed: a ball nose (T7 1/4 ball - the classic round-bottom column flute, T29 1/2 ball, T8 tapered ball) is taken; the audit's
   design follows its round floor on the cylinder. A flat end mill's design is the one it always was.
3. (tests/test_rotary_header_lines_all.py: the twist header's MACHINE: Cash line.)"""
import math
import unittest

import numpy as np
from shapely.geometry import Point, box

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.vector import bits as B
from cozy.vector import cam3d as C3
from cozy.vector import cam_rotary_more as RM
from cozy.vector import workspace as W
from test_cam_checklist_d import circle, dome_tris, rect


class RadialEdgesAndHub(unittest.TestCase):
    """the strategy alone, on a heightmap"""

    @classmethod
    def setUpClass(cls):
        res = 0.01
        cls.x0 = cls.y0 = 0.0
        n = 601
        X, Y = np.meshgrid(np.arange(n) * res, np.arange(n) * res)
        cls.Z = np.minimum(0.0, -0.25 + 0.2 * np.sqrt(np.clip(1 - (np.hypot(X - 2.4, Y - 3.0) / 2.1) ** 2, 0, 1)))
        cls.res = res

    def test_a_pass_runs_round_the_boundarys_edge(self):
        bnd = box(0.5, 0.5, 5.5, 5.5)
        segs, info = C3.radial(self.Z, self.x0, self.y0, self.res, bnd, 7, 0.15, 300, 40)
        clip = C3._clip(bnd, 7, self.res)
        on_edge = [s for s in segs if len(s["pts"]) > 4
                   and np.all([clip.exterior.distance(Point(p[0], p[1])) < 0.02 for p in np.asarray(s["pts"])[:, :2]])]
        self.assertTrue(on_edge, "no pass along the boundary's edge (the spokes' slanted ends leave triangles there)")

    def test_the_hubs_ridges_are_the_spirals(self):
        """inside the hub the passes are rings `stepover` apart: on a slope there the ridge model must say so (it said ~0)"""
        bnd = box(0.5, 0.5, 5.5, 5.5)
        so = 0.15
        _, info = C3.radial(self.Z, self.x0, self.y0, self.res, bnd, 7, so, 300, 40)
        c = C3._centre(bnd)
        X, Y = C3.grid_xy(self.Z, self.x0, self.y0, self.res)
        rho = np.hypot(X - c[0], Y - c[1])
        R = max(math.hypot(px - c[0], py - c[1]) for px, py in np.asarray(C3._clip(bnd, 7, self.res).envelope.exterior.coords))
        r0 = so * 0.25 * max(8, int(math.ceil(2 * math.pi * R / so))) / (2 * math.pi)
        hub = (rho < r0 * 0.9) & (rho > 0.2)
        self.assertGreater(float(info["ridges"][hub].max()), 0.005, "the hub's spiral ridges are not modelled")


class RadialOwnAuditGreen(unittest.TestCase):
    """the real pipeline: a 6 x 6 dome, finished radial at a 0.15 stepover with T7 (2.33 % uncut before TASK_010)"""

    def gen(self, doc, geo):
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.mfg_setup(doc, w="6", h="6", t="1", x=2, y=3, holddown="vacudogs")
            c.mfg_model(doc, tris=dome_tris(6, 6, n=18, base=-0.25, rise=0.2))
            c.mfg_geometry(doc, "edge", [geo])
            c.mfg_op(doc, "radial", ["edge"], label="Radial", params=dict(stepover=0.15))
            return W.generate(c, doc, "op1/main", log=lambda m: None)
        finally:
            cleanup(d)

    def check(self, r):
        self.assertTrue(r["pass_"], r["fails"])
        a = r["audit"]
        self.assertLessEqual(a["uncut_pct"], 1.0, "radial leaves wood")
        self.assertFalse([f for f in r["fails"] if "GOUGE" in f])
        self.assertLessEqual(a["gouge_in"], 0.001, "radial rides below the model")

    def test_on_a_rectangle(self):
        self.check(self.gen("T010 Radial Rect", rect(0.5, 0.5, 5.5, 5.5)))

    def test_on_a_circle(self):
        self.check(self.gen("T010 Radial Circle", circle(3.0, 3.0, 2.6)))


class BallNoseIndexedFlutes(unittest.TestCase):
    def test_a_flat_bits_design_is_unchanged(self):
        """T2: the target is exactly the pre-TASK_010 _carve's"""
        segs, (Z, _, _, res) = RM.indexed([[0.5, 22.5, 0.125]], [[1.5, 8.5, 45, 0.125]], 2, 1.5, 10.0, 0.125, 100, 15)
        circ = 2 * math.pi * 1.5
        ny, nx = Z.shape
        X, Y = np.meshgrid(np.arange(nx) * res, np.arange(ny) * res)
        Z0 = np.zeros_like(Z)
        RM._carve(Z0, X - 0.5, RM._wrap(Y - math.radians(22.5) * 1.5, circ), 1.5, 0.125, 0.125)
        RM._carve(Z0, np.maximum(np.maximum(1.5 - X, X - 8.5), 0.0), RM._wrap(Y - math.radians(45) * 1.5, circ), 1.5, 0.125, 0.125)
        np.testing.assert_array_equal(Z, Z0)

    def test_a_balls_design_is_its_round_floor(self):
        R, dep, r = 1.5, 0.125, 0.125
        _, (Z, _, _, res) = RM.indexed([], [[1.5, 8.5, 0, dep]], 7, R, 10.0, 0.0625, 90, 25)
        col = Z[:, int(round(5.0 / res))]
        self.assertAlmostEqual(float(col[0]), -dep, delta=0.0011, msg="the flute's bottom is the tip's depth")
        k = int(round(0.06 / res))                                   # 0.06 in round the cylinder off the flute's centre
        rp, hc = R - dep, R - dep + r
        ang = (k * res - RM._EDGE) / R                              # (the design's edge is read _EDGE wide, like the flat bit's)
        want = hc * math.cos(ang) - math.sqrt(r * r - (hc * math.sin(ang)) ** 2) - R          # the ball's floor on that ray
        self.assertAlmostEqual(float(col[k]), want, delta=0.0015)
        k2 = int(round(0.10 / res))                                  # 0.10 in off: well up the ball's side
        self.assertGreater(float(col[k2]), -dep + 0.015, "round bottom: off the axis the floor stands higher than the tip")
        self.assertTrue(np.all(np.diff(col[:k2 + 1]) >= -1e-9), "the floor rises steadily out from the flute's centre")
        _, (Zf, _, _, _) = RM.indexed([], [[1.5, 8.5, 0, dep]], 2, R, 10.0, 0.125, 100, 15)
        self.assertLess(float(Zf[k2, int(round(5.0 / res))]), float(col[k2]) - 0.01, "a flat bit's floor is flat, the ball's is round")

    def test_a_v_bit_is_still_refused(self):
        v = next(n for n in B.BITS if B.bit(n)["shape"] == "v")
        with self.assertRaisesRegex(ValueError, "flat end mill or a ball nose"):
            RM.indexed([], [[1.0, 2.0, 0, 0.1]], v, 1.5, 4.0, 0.0625, 90, 25)

    def test_a_classical_eight_flute_column_with_t7_generates_green(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            doc = "T010 Fluted Column"
            c.mfg_setup(doc, rotary=dict(dia="3", length="10"))
            slots = "; ".join(f"1-1/2, 8-1/2, {a}, 1/8" for a in range(0, 360, 45))
            c.mfg_op(doc, "indexed", [], label="Flutes", params=dict(slots=slots, tool=7))
            s = W.plan(c, doc)["setups"][0]
            p = next(q for q in s["programs"] if q["kind"] == "indexed")
            self.assertEqual(p["tool"], 7)
            self.assertLessEqual(p["eff"]["depth_per_pass"], 0.0625, "a 1/4 ball slots no more than 1/16 a pass")
            self.assertLessEqual(p["eff"]["feed"], 100.0)
            r = W.generate(c, doc, p["id"], log=lambda m: None)
            self.assertTrue(r["pass_"], r["fails"])
            self.assertLessEqual(r["audit"]["gouge_in"], 0.002)
            self.assertEqual(r["audit"]["checks"]["table_turns"], 7, "A turns only between the 8 flutes")
        finally:
            cleanup(d)


class TaperedBallRotaryLoad(unittest.TestCase):
    """TASK_012: T8 (1/8 tapered ball, R1/16, 3.58 deg) read 0.0538 sq in on a 1/32 in pass on a 3 in column: the bit's region was closed
    at a fixed top (the wood's radius + 2 in) its own cone rose past (2.26 in up at the 0.2 in measuring width), the polygon crossed
    itself and shapely's area of it was nonsense. Now the region is closed above its own floor."""

    def setUp(self):
        from cozy.cam import cozycheck_m4 as M
        self.M = M
        self.wood = M.RotaryWood(3.0, 0.0, 10.0)
        self.sec = M.RotarySection(self.wood, dict(dia=3.0))

    def seg(self, r, h):
        """the circular segment a ball of radius r takes h deep (h <= r) - the wood really in its way, near enough on a 3 in column"""
        return r * r * math.acos((r - h) / r) - (r - h) * math.sqrt(2 * r * h - h * h)

    def test_t8_section_is_the_wood_in_its_way(self):
        f, rm = self.M.tool_shape(8)
        a, _ = self.sec.sections([(5.0, 0.0, 1.5 - 1 / 32)], f, rm)
        self.assertAlmostEqual(float(a[0]), self.seg(1 / 16, 1 / 32), delta=0.0003, msg="1/32 in deep: the ball's segment, not 0.054")
        a, _ = self.sec.sections([(5.0, 0.0, 1.5 - 1 / 8)], f, rm)
        self.assertLess(float(a[0]), 0.02, "1/8 in deep: still under T8's 0.02 limit")
        self.assertGreater(float(a[0]), math.pi / 2 / 256 + 0.0625 * 0.125 * 0.9, "the half ball + the cone's strip above it")

    def test_balls_unchanged(self):
        for t, want in ((7, 0.00342), (29, 0.00475)):
            f, rm = self.M.tool_shape(t)
            a, _ = self.sec.sections([(5.0, 0.0, 1.5 - 1 / 32)], f, rm)
            self.assertAlmostEqual(float(a[0]), want, delta=0.00002)

    def _pass(self, depth):
        f, rm = self.M.tool_shape(8)
        L = self.M.RotaryLoad(self.sec, self.wood, 8, f, rm)
        z = 1.5 - depth
        L.feed(-0.4, 0.0, 1.6, -0.4, 0.0, z, 1)          # down in the air past the blank's end
        L.feed(-0.4, 0.0, z, 6.0, 0.0, z, 2)             # one pass along X, `depth` into the round
        L.close()
        return L

    def test_an_excessive_t8_pass_is_still_red(self):
        L = self._pass(0.25)
        self.assertTrue(any("OVERLOADED" in x for x in L.fails()), L.fails())
        self.assertGreater(L.max, 0.02)

    def test_a_t8_pass_inside_its_limit_is_green(self):
        L = self._pass(0.125)
        self.assertEqual(L.fails(), [])

    def test_an_eight_flute_column_with_t8_generates_green(self):
        """3 in column, 8 T8 indexed flutes 1/8 in deep: own audit AND CozyCheck (W.generate's pass_)"""
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            doc = "T012 T8 Fluted Column"
            c.mfg_setup(doc, rotary=dict(dia="3", length="10"))
            slots = "; ".join(f"1-1/2, 8-1/2, {a}, 1/8" for a in range(0, 360, 45))
            c.mfg_op(doc, "indexed", [], label="Flutes", params=dict(slots=slots, tool=8))
            p = next(q for q in W.plan(c, doc)["setups"][0]["programs"] if q["kind"] == "indexed")
            self.assertEqual(p["tool"], 8)
            r = W.generate(c, doc, p["id"], log=lambda m: None)
            self.assertTrue(r["pass_"], r["fails"])
            self.assertFalse([x for x in r["fails"] if "OVERLOADED" in x])
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
