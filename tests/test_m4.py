"""M4: two-sided flip + rotary simulation (cozy/cam/cozycheck_m4.py, a COPY of CozyCheck - the original is never edited), and a small
two-sided job through the vector workspace (side B starts from side A's wood, turned over)."""
import json
import os
import tempfile
import unittest

import numpy as np

from common import cleanup, temp_engine
from cozy.cam import cozycheck_m4 as CC
from cozy.core.api import Cozy

HEAD = "G90 G94 G17\nG20\nG28 G91 Z0.\nG90\nT7 M6\nS18000 M3\nG4 P2000\nG54\n"


def prog(d, name, body):
    p = os.path.join(d, name)
    with open(p, "w") as f:
        f.write(HEAD + body + "G0 Z3.\nM5\nG28 G91 Z0.\nG90\nM30\n")
    return p


class Original(unittest.TestCase):
    def test_the_original_is_untouched(self):
        import hashlib
        h = hashlib.sha256(open(r"/path/to/workspace\Claude\cozycheck\cozycheck.py", "rb").read()).hexdigest()[:16]
        self.assertEqual(h, "c0d7f71d5120bd0d")

    def test_a_rotary_check_can_start_from_the_wood_an_earlier_program_left(self):
        """10-22 L13b: each program re-simulated every one before it from the raw blank; starting from the saved wood is the same"""
        from cozy.vector import rotary as RW
        d = tempfile.mkdtemp()
        R = 1.0
        f1, f2 = os.path.join(d, "a.nc"), os.path.join(d, "b.nc")
        RW.write(f1, [dict(pts=np.array([[1.0, 0.0, -0.1], [3.0, 0.0, -0.1]]), feed=100, plunge=20)], "T", "A", "a", 1, R, 4.0)
        RW.write(f2, [dict(pts=np.array([[2.0, 0.5, -0.2], [3.5, 0.5, -0.2]]), feed=100, plunge=20)], "T", "B", "b", 1, R, 4.0)
        ro = dict(dia=2.0, x0=0.0, x1=4.0, res_x=0.02, res_a=2.0, core_r=0.25)
        CC.run_rotary(dict(name="both", out=os.path.join(d, "both"), rotary=ro, programs=[dict(file=f1), dict(file=f2)]))
        CC.run_rotary(dict(name="a", out=os.path.join(d, "a"), rotary=ro, programs=[dict(file=f1)]))
        CC.run_rotary(dict(name="b", out=os.path.join(d, "b"), rotary=dict(ro, initial=os.path.join(d, "a", "rotary_wood.npz")),
                           programs=[dict(file=f2)]))
        both = np.load(os.path.join(d, "both", "rotary_wood.npz"))["R"]
        chained = np.load(os.path.join(d, "b", "rotary_wood.npz"))["R"]
        self.assertLess(float(np.abs(both - chained).max()), 1e-6)
        self.assertLess(float(both.min()), 0.95)                                        # (both programs did cut)

    def test_every_proven_vector_bit_is_in_the_catalog(self):
        f, r = CC.tool_shape(29)                                                        # 10-22 L13: the turned finish on T29 failed here
        self.assertAlmostEqual(r, 0.25)
        self.assertAlmostEqual(float(f(np.array([0.25]))[0]), 0.25)                     # a ball: its edge is r above the tip
        self.assertEqual(CC.LOAD_LIMIT.get(29), 0.125)
        with self.assertRaises(ValueError):
            CC.tool_shape(57)                                                           # no proven geometry: still refused


class Flip(unittest.TestCase):
    def test_side_b_starts_with_side_a_through_cuts_as_air(self):
        d = tempfile.mkdtemp()
        z = np.zeros((50, 100), np.float32)
        z[10:20, 10:20] = -0.8                                   # a through-cut near the LEFT end (T = 0.75)
        z[30:40, 50:60] = -0.3                                   # a pocket (not through)
        np.savez(os.path.join(d, "w.npz"), z=z, x0=0.0, y0=0.0, res=0.1)
        ini = CC.flip_initial(os.path.join(d, "w.npz"), (0.0, 0.0, 9.9, 4.9), 0.75)
        B = ini["z"]
        xs = ini["x0"] + np.arange(B.shape[1]) * ini["res"]
        j = int(np.argmin(np.abs(xs - (9.9 - 1.5))))              # x 1.5 on side A = x 8.4 on side B (turned left-right)
        self.assertAlmostEqual(float(B[15, j]), -0.75, 6)
        j2 = int(np.argmin(np.abs(xs - (9.9 - 5.5))))
        self.assertEqual(float(B[35, j2]), 0.0)                   # side A's pocket is on the other face: side B's top is whole


class Rotary(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def test_cut_along_x_at_two_angles(self):
        p = prog(self.d, "r.nc", "G0 X1. A0. Z1.5\nG1 Z0.8 F40.\nG1 X3. F100.\nG0 Z1.5\nG93 G1 A90. F1200.\nG94\nG1 Z0.8 F40.\nG1 X1. F100.\nG0 Z1.5\n")
        rep = CC.run_rotary(dict(name="t", out=os.path.join(self.d, "o"), rotary=dict(dia=2.0, x0=0.0, x1=4.0, res_x=0.02, res_a=1.0, core_r=0.25),
                                 programs=[dict(file=p)]))
        self.assertTrue(rep["pass_all"], rep["programs"][0]["fails"])
        w = np.load(os.path.join(self.d, "o", "rotary_wood.npz"))
        R, xs, angs = w["R"], w["xs"], w["angs"]
        j = int(np.argmin(np.abs(xs - 2.0)))
        self.assertAlmostEqual(float(R[0, j]), 0.8, 2)            # stock angle 0 was up for the first pass
        cut_rows = np.nonzero(R[:, j] < 0.81)[0]
        self.assertTrue(any(abs(a - 270) < 2 for a in angs[cut_rows]))   # the second pass, after A turned 90
        self.assertAlmostEqual(float(R[180, j]), 1.0, 6)          # the bottom never cut
        self.assertGreater(rep["programs"][0]["programmed_min"], 0.04)   # the G93 step counted as 1/1200 min, the cuts by feed

    def test_rapid_into_wood_and_core(self):
        p = prog(self.d, "c.nc", "G0 X0.5 A0. Z0.6\nG0 X3.5\nG1 Z0.1 F40.\nG0 Z1.5\n")
        rep = CC.run_rotary(dict(name="t", out=os.path.join(self.d, "o2"), rotary=dict(dia=2.0, x0=0.0, x1=4.0, res_x=0.02, res_a=2.0, core_r=0.25),
                                 programs=[dict(file=p)]))
        f = " ".join(rep["programs"][0]["fails"])
        self.assertIn("RAPID", f)
        self.assertIn("core radius", f)

    def test_a_block_section_typed_as_a_fraction_stays_that_size(self):
        """the check reads the same block the shop types. A 1-1/2 square is 1-1/2. The angle stays degrees."""
        typed = CC.RotaryWood(0.0, 0.0, 1.0, 0.1, 1.0, section=dict(square="1-1/2", axis=["3/4", "3/4"], up_deg=90.0))
        num = CC.RotaryWood(0.0, 0.0, 1.0, 0.1, 1.0, section=dict(square=1.5, axis=[0.75, 0.75], up_deg=90.0))
        j = int(np.argmin(np.abs(typed.xs - 0.5)))
        self.assertAlmostEqual(float(typed.R[0, j]), 0.75, places=6)
        self.assertLess(float(np.abs(typed.R - num.R).max()), 1e-9)
        rect = CC.RotaryWood(0.0, 0.0, 1.0, 0.1, 1.0, section=dict(rect=["1-1/2", "3/4"], axis=["3/4", "3/8"], up_deg=90.0))
        rect_n = CC.RotaryWood(0.0, 0.0, 1.0, 0.1, 1.0, section=dict(rect=[1.5, 0.75], axis=[0.75, 0.375], up_deg=90.0))
        self.assertLess(float(np.abs(rect.R - rect_n.R).max()), 1e-9)

    def test_square_blank_section(self):
        w = CC.RotaryWood(0.0, 0.0, 1.0, 0.1, 1.0, section=dict(square=4.0, axis=[1.75, 1.75], up_deg=45.0))
        j = int(np.argmin(np.abs(w.xs - 0.5)))
        self.assertAlmostEqual(float(w.R[0, j]), np.hypot(2.25, 2.25), 6)   # the knee corner (opposite the axis corner) points up at A 0
        self.assertAlmostEqual(float(w.R[180, j]), np.hypot(1.75, 1.75), 6)


class TwoSidedJob(unittest.TestCase):
    def test_relief_on_both_faces_goes_green(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            T = 0.75
            nx, ny = 301, 201
            X, Y = np.meshgrid(np.arange(nx) * 0.01, np.arange(ny) * 0.01)
            r = np.hypot(X - 1.5, Y - 1.0)
            dome = np.where(r < 0.8, -0.25 + 0.2 * np.sqrt(np.clip(1 - (r / 0.8) ** 2, 0, 1)), -(T / 2 + 0.05))
            for nm in ("a", "b"):
                np.save(os.path.join(d, nm + ".npy"), dome.astype(np.float32))
                json.dump(dict(res_in=0.01, origin_in=[0, 0], absolute=True), open(os.path.join(d, nm + ".json"), "w"))
            c.vector_new("TS", 3.0, 2.0, T, date="10-18-2026")
            c.vector_add_op("TS", "relief", [], label="A", file=os.path.join(d, "a.npy"), x=0.0, y=0.0, tool=7, rough_tool=2, stepover=0.05)
            c.vector_add_op("TS", "relief", [], label="B", file=os.path.join(d, "b.npy"), x=0.0, y=0.0, tool=7, rough_tool=2, stepover=0.05,
                            face="bottom")
            t = c.vector_tree("TS")
            self.assertEqual([s["id"] for s in t["setups"]], ["S-blank", "S-bottom"])
            r_ = c.wait(c.vector_generate("TS"), 1800)
            self.assertEqual(r_["status"], "done", r_.get("error"))
            t = c.vector_tree("TS")
            self.assertTrue(t["all_green"], [(q["id"], q["status"]) for s in t["setups"] for q in s["programs"]])
        finally:
            cleanup(d)


class ReliefFinishWalls(unittest.TestCase):
    """10-18 (Lady's Chair rail): a ball rolling off a vertical wall must go level then straight down (a diagonal cut the corner 0.135),
    and where the earlier bit left a deep cove the ball steps down in layers no deeper than `step`"""

    def setUp(self):
        from cozy.vector import geom as G
        self.res = 0.01
        X, Y = np.meshgrid(np.arange(201) * self.res, np.arange(151) * self.res)
        self.Z = np.where((np.abs(X - 1.0) < 0.4) & (np.abs(Y - 0.75) < 0.3), -0.1, -0.9)     # a mesa with vertical walls
        self.bnd = G.Polygon([(0, 0), (2, 0), (2, 1.5), (0, 1.5)])

    def _cut(self, segs, tool=29):
        from cozy.vector import sim
        f = sim.Field((-0.5, -0.5, 2.5, 2.0), self.res, top=0.0)
        for s in segs:
            f.stamp_path(np.asarray(s["pts"]), tool)
        return f

    def test_no_corner_cut_at_a_wall(self):
        from cozy.vector import relief_cam as RC
        from scipy import ndimage
        segs, _ = RC.finish(self.Z, 0.0, 0.0, self.res, self.bnd, 29, 90.0, 0.05, 100, 30)
        f = self._cut(segs)
        T = ndimage.map_coordinates(self.Z, [(np.asarray(f.ys)[:, None] + 0 * f.xs[None, :]) / self.res,
                                             (0 * f.ys[:, None] + np.asarray(f.xs)[None, :]) / self.res], order=0, mode="nearest")
        inside = (f.xs[None, :] >= 0.02) & (f.xs[None, :] <= 1.98) & (f.ys[:, None] >= 0.02) & (f.ys[:, None] <= 1.48)
        self.assertLess(float(max(0.0, -(f.S - T)[inside].min())), 0.015)

    def test_layers_never_deeper_than_the_step(self):
        from cozy.vector import relief_cam as RC
        segs, _ = RC.finish(self.Z, 0.0, 0.0, self.res, self.bnd, 29, 90.0, 0.05, 100, 30, top=np.zeros_like(self.Z), step=0.2)
        self.assertGreater(len(segs), 30)
        from cozy.vector import sim
        f = sim.Field((-0.5, -0.5, 2.5, 2.0), self.res, top=0.0)
        worst = 0.0
        for s in segs:                                               # per row: -0.2, -0.4, ... then the finish: each plunge one step at most
            P = np.asarray(s["pts"])
            worst = max(worst, f.top_under(P[0, 0], P[0, 1], 29) - P[0, 2])
            f.stamp_path(P, 29)
        self.assertLess(worst, 0.2 + 0.02)


class RotaryWrapJob(unittest.TestCase):
    def test_a_wrapped_relief_goes_green(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            r = c.vector_new_rotary("Dowel", 2.0, 4.0, date="10-18-2026")
            L, C = r["development"]
            res = 0.02
            X, Y = np.meshgrid(np.arange(int(L / res) + 1) * res, np.arange(int(C / res) + 1) * res)
            band = (X > 1.0) & (X < 3.0)
            diamonds = np.abs(((X - 2.0) / 0.5) % 2 - 1) + np.abs(((Y / (C / 8)) % 2) - 1) < 0.6      # raised diamonds inside the band
            Z = np.where(band, np.where(diamonds, -0.03, -0.12), 0.0)
            np.save(os.path.join(d, "h.npy"), Z.astype(np.float32))
            json.dump(dict(res_in=res, origin_in=[0, 0], absolute=True), open(os.path.join(d, "h.json"), "w"))
            c.vector_add_op("Dowel", "relief", [], label="Band", file=os.path.join(d, "h.npy"), x=0.0, y=0.0, tool=7, rough_tool=2, stepover=0.05)
            t = c.vector_tree("Dowel")
            self.assertEqual(t["setups"][0]["id"], "S-rotary")
            self.assertEqual(t["setups"][0]["programs"][-1]["settings"]["angle"], 0.0)
            r_ = c.wait(c.vector_generate("Dowel"), 1800)
            self.assertEqual(r_["status"], "done", r_.get("error"))
            t = c.vector_tree("Dowel")
            self.assertTrue(t["all_green"], [(q["id"], q["status"]) for s in t["setups"] for q in s["programs"]])
            f = [q for s in t["setups"] for q in s["programs"]][-1]
            txt = open(eng.store.p("Dowel", "cam", "vector", "state.json")).read()
            self.assertIn("own_rotary", txt)
            prog = json.loads(txt)[f["id"]]["file"]
            body = open(prog).read()
            self.assertIn("G93 G1 A", body)                                      # A turns between rows in inverse time
            self.assertFalse(any(ln.startswith("G1") and "X" in ln and "A" in ln for ln in body.splitlines()))   # never X and A in one feed move
        finally:
            cleanup(d)

    def test_only_rows_along_x_wrap(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new_rotary("D2", 2.0, 4.0)
            c.vector_add_shape("D2", "rect", id="r", x0=1, y0=1, x1=2, y1=2)
            with self.assertRaises(ValueError):
                c.vector_add_op("D2", "pocket", ["r"], depth=0.1)
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
