"""Twists (cozy/vector/spiral.py, 10-22 night): barley / rope / multi-start, X+A+Z together in G93, checked by CozyCheck M4."""
import os
import re
import tempfile
import unittest

import numpy as np

from cozy.cam import cozycheck_m4 as CC4
from cozy.vector import spiral as SP


class Twist(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def _cut(self, profile=None, r0=1.0, starts=2, pitch=2.0, hand="right", width=0.5, depth=0.2, tool=7):
        passes, info = SP.plan(1.0, 5.0, starts, pitch, hand, width, depth, tool, profile=profile, r0=r0)
        f = os.path.join(self.d, f"t{starts}{hand}.nc")
        w = SP.write(f, passes, "T", "Twist", "t", tool, 1.0 if profile is None else max(p[1] for p in profile), 6.0, 150, 20)
        return f, w, info

    def test_a_twist_cuts_its_grooves_and_nothing_more(self):
        f, w, info = self._cut()
        wood = CC4.RotaryWood(2.0, 0.0, 6.0, 0.02, 1.0)
        des = SP.design(1.0, 5.0, 2, 2.0, "right", 0.5, 0.2, wood.xs, wood.angs, r0=1.0, blank_r=1.0)
        rep = CC4.run_rotary(dict(name="twist", out=os.path.join(self.d, "c"), rotary=dict(dia=2.0, x0=0.0, x1=6.0, res_x=0.02, res_a=1.0,
                                  core_r=0.25), design=dict(r=des, xs=wood.xs, angs=wood.angs), tol=0.006, programs=[dict(file=f)]))
        fails = [x for p in rep["programs"] for x in p["fails"]]
        self.assertTrue(rep["pass_all"], fails)
        self.assertLessEqual(rep["design_gouge_in"], 0.006)
        cut = np.load(os.path.join(self.d, "c", "rotary_wood.npz"))["R"]
        self.assertLess(float(cut[:, (wood.xs > 2.5) & (wood.xs < 3.5)].min()), 1.0 - 0.15)   # the grooves are really there, ~0.2 deep

    def test_every_g93_line_has_its_feed_and_a_never_winds_up(self):
        f, w, info = self._cut(starts=3, hand="left")
        g93 = False
        for ln in open(f):
            s = ln.strip()
            if s == "G93":
                g93 = True
            elif s == "G94":
                g93 = False
            elif g93 and s.startswith("G1"):
                self.assertRegex(s, r"F[\d.]+")                                    # inverse time: F on every move
        a = [float(m) for m in re.findall(r"A(-?[\d.]+)", open(f).read())]
        self.assertLess(max(abs(x) for x in a), 360.0 * (4.0 / 2.0) + 360.0)    # one pass's turns + one, not thousands of degrees
        self.assertEqual(info["hand"], -1)

    def test_the_groove_eases_in_and_out(self):
        passes, _ = SP.plan(1.0, 5.0, 1, 2.0, "right", 0.5, 0.2, 7, r0=1.0)
        X, Rt = next((p[3], p[5]) for p in passes if p[2] == 0.0 and p[1] == 0.2)       # the centre pass at full depth
        self.assertAlmostEqual(float(Rt[0]), 1.0, 6)                             # on the surface at the ends: no plunge into wood
        self.assertAlmostEqual(float(Rt[-1]), 1.0, 6)
        self.assertLess(float(Rt[len(Rt) // 2]), 1.0 - 0.15)

    def test_refuses_what_it_cannot_cut(self):
        with self.assertRaisesRegex(ValueError, "narrower"):
            SP.plan(1.0, 5.0, 2, 2.0, "right", 0.2, 0.1, 7, r0=1.0)               # a 1/4 ball in a 0.2 groove
        with self.assertRaisesRegex(ValueError, "core"):
            SP.plan(1.0, 5.0, 2, 2.0, "right", 0.5, 0.9, 7, r0=1.0)               # down to radius 0.1


class Flutes(unittest.TestCase):
    def test_flutes_follow_a_tapered_leg_at_a_constant_depth(self):
        """Legacy's flutes keep a constant depth on a cylinder and call variable depth 'advanced'; ours follow the turned profile"""
        d = tempfile.mkdtemp()
        prof = [[1.0, 1.0], [5.0, 0.7]]                                                  # a leg tapering 2 in -> 1.4 in
        passes, info = SP.plan(1.0, 5.0, 6, 0, "right", 0.3, 0.1, 7, profile=prof, outside_r=1.0)     # a 1.0 shoulder past each end
        f = os.path.join(d, "fl.nc")
        SP.write(f, passes, "T", "Flutes", "t", 7, 1.0, 6.0, 150, 20)
        wood = CC4.RotaryWood(2.0, 0.0, 6.0, 0.02, 1.0)
        base = np.where((wood.xs >= 1.0) & (wood.xs <= 5.0), np.interp(wood.xs, [1.0, 5.0], [1.0, 0.7]), 1.0)
        wood.R = np.where(wood.R > 0, np.broadcast_to(base[None, :], wood.R.shape), 0.0)          # already turned to the taper
        np.savez_compressed(os.path.join(d, "turned.npz"), R=wood.R.astype(np.float32), xs=wood.xs, angs=wood.angs)
        # read fairly (the lowest surface inside each check cell - as CC's twist check does): the cell on the collar's face is half flute
        des = SP.design(1.0, 5.0, 6, 0, "right", 0.3, 0.1, wood.xs, wood.angs, profile=prof, blank_r=base[None, :], cell=(0.02, 1.0))
        rep = CC4.run_rotary(dict(name="fl", out=os.path.join(d, "c"), rotary=dict(dia=2.0, x0=0.0, x1=6.0, res_x=0.02, res_a=1.0, core_r=0.25,
                                  initial=os.path.join(d, "turned.npz")), design=dict(r=des, xs=wood.xs, angs=wood.angs), tol=0.006,
                                  programs=[dict(file=f)]))
        self.assertTrue(rep["pass_all"], [x for p in rep["programs"] for x in p["fails"]])
        cut = np.load(os.path.join(d, "c", "rotary_wood.npz"))["R"]
        for x, r in ((2.0, 1.0 - 0.3 * 0.25), (4.0, 1.0 - 0.3 * 0.75)):                 # 0.1 deep below the taper at both ends of it
            j = int(np.argmin(np.abs(wood.xs - x)))
            self.assertAlmostEqual(float(r - cut[:, j].min()), 0.1, delta=0.01)
        k, lv, u, X, A, Rt = next(p for p in passes if p[2] == 0.0 and p[1] == 0.1)
        self.assertLess(float(np.ptp(A)), 1e-9)                                           # the centre pass holds its A
        self.assertAlmostEqual(float(Rt[0]), 1.0, 6)                                      # teardrop ends: on the surface at the stop


class TwistJob(unittest.TestCase):
    def test_turn_it_round_then_twist_it_all_green(self):
        """the way Joe uses it: a rotary job, a Turned Profile, then a Twist on it - every program passes both checks"""
        from common import cleanup, temp_engine
        from cozy.core.api import Cozy
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new_rotary("TW", 2.5, 8.0, date="10-23-2026")
            c.vector_add_op("TW", "turned", [], label="Round", profile=[[0.5, 1.0], [7.5, 1.0]])
            c.vector_add_op("TW", "twist", [], label="Twist", x0=1.5, x1=6.5, starts=2, pitch=2.0, hand="right", width=0.5, depth=0.2,
                            r0=1.0)
            res = c.wait(c.vector_generate("TW"), 3600)
            t = c.vector_tree("TW")
            bad = [(q["label"], q["status"]) for s in t["setups"] for q in s["programs"] if q["light"] != "green"]
            self.assertTrue(t["all_green"], (res, bad))
            f = next(q["file"] for s in t["setups"] for q in s["programs"] if q["label"].endswith("Twist"))
            self.assertIn("Twist", f)
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
