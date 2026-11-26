"""Rotary 3D (cozy/vector/rotary3d.py, 10-22 L13b): the bit dropped radially onto a part round the axis at every A."""
import math
import unittest

import numpy as np

from cozy.cam import cozycheck_m4 as CC4
from cozy.vector import rotary3d as R3


def dev(fn, R, L=6.0, res=0.03):
    """a development (rows round the turn incl. the repeated last row, cols along X) of radius fn(stock angle, x)"""
    nx = int(round(L / res)) + 1
    circ = math.pi * 2 * R
    ny = int(round(circ / res)) + 1
    ys = np.arange(ny) * (circ / (ny - 1))
    s = (-ys / R) % (2 * math.pi)
    xs = np.arange(nx) * res
    r = fn(s[:, None], xs[None, :])
    return np.minimum(r - R, 0.0), circ / (ny - 1), res


class Rotary3D(unittest.TestCase):
    def test_a_round_part_is_dropped_on_exactly(self):
        R = 2.0
        Z, dy, res = dev(lambda s, x: np.full(np.broadcast(s, x).shape, 1.2), R)
        rg = R3.ring(Z, R)
        rows = np.arange(0, rg.shape[0], 37)
        for tool in (1, 7):                                                             # a flat and a ball: both sit on 1.2
            tip = R3.drop(rg, rows, dy, R, res, tool)
            self.assertLess(float(np.abs(tip - 1.2).max()), 1e-3)

    def test_the_tip_never_goes_inside_an_off_centre_rod(self):
        R, off, a = 2.0, 0.5, 0.8                                                       # a rod of radius 0.8, its centre 0.5 off the axis

        def rad(s, x):                                                                  # its outer radius along the ray at stock angle s
            c = off * np.cos(s)                                                         # (the centre sits at stock angle 0)
            return c + np.sqrt(a * a - (off * np.sin(s)) ** 2) + 0 * x
        Z, dy, res = dev(rad, R)
        rg = R3.ring(Z, R)
        rows = np.arange(rg.shape[0])
        tip = R3.drop(rg, rows, dy, R, res, 7)
        self.assertGreaterEqual(float((tip - rg).min()), -1e-9)                         # on or above the surface under the bit ...
        # ... and the ball never inside the rod: its centre (tip + ball r) stays a ball radius off the rod everywhere
        s = (-rows * dy / R) % (2 * math.pi)
        cy, cz = (tip[:, 0] + 0.125) * np.sin(s), (tip[:, 0] + 0.125) * np.cos(s)
        d = np.hypot(cy - 0.0, cz - off)
        self.assertGreaterEqual(float(d.min()), a + 0.125 - 0.004)

    def test_a_block_typed_as_a_fraction_stays_that_size(self):
        """a square or a rect the shop types (1-1/2, 3/4) is a length. The angle of the block stays degrees."""
        n = 360
        square = R3.blank_radius(n, 2.0, dict(square="1-1/2", axis=["3/4", "3/4"], up_deg=90.0))
        square_n = R3.blank_radius(n, 2.0, dict(square=1.5, axis=[0.75, 0.75], up_deg=90.0))
        self.assertAlmostEqual(float(square[0]), 0.75, places=6)
        self.assertLess(float(np.abs(square - square_n).max()), 1e-9)
        rect = R3.blank_radius(n, 2.0, dict(rect=["1-1/2", "3/4"], axis=["3/4", "3/8"], up_deg=90.0))
        rect_n = R3.blank_radius(n, 2.0, dict(rect=[1.5, 0.75], axis=[0.75, 0.375], up_deg=90.0))
        self.assertLess(float(np.abs(rect - rect_n).max()), 1e-9)

    def test_the_block_matches_cozycheck(self):
        sec = dict(rect=[5.0, 3.0], axis=[3.5, 1.0], up_deg=90.0)
        n = 360
        mine = R3.blank_radius(n, 3.0, sec)
        w = CC4.RotaryWood(8.0, 0.0, 1.0, 0.5, 1.0, section=sec)
        theirs = w.R[:, w.xs.searchsorted(0.5)]                                         # M4: stock angle a = 0, 1, ... deg
        s_deg = np.round(np.degrees((-np.arange(n) * 2 * math.pi / n) % (2 * math.pi))).astype(int) % 360
        self.assertLess(float(np.abs(mine - theirs[s_deg]).max()), 1e-9)

    def test_the_rest_rough_only_takes_what_the_half_inch_left(self):
        R = 2.0
        # a 1.0 radius spindle with a 0.3 wide, 0.4 deep groove round it at x 3: the 1/2 end mill cannot get down into it
        Z, dy, res = dev(lambda s, x: np.where(np.abs(x - 3.0) < 0.15, 0.6, 1.0) + 0 * s, R)
        rg = R3.ring(Z, R)
        rough, _ = R3.rough(rg, dy, R, res, 1, 0.125, 0.02, 150, 30)
        rest, _ = R3.rough(rg, dy, R, res, 2, 0.125, 0.02, 100, 15, after=1, finish_tool=7)
        self.assertTrue(rough and rest)
        xs = np.concatenate([g["pts"][:, 0] for g in rest])
        self.assertTrue(((xs > 2.6) & (xs < 3.4)).all())                                # only in and round the groove
        zr = min(float(g["pts"][:, 2].min()) for g in rough)
        zs = min(float(g["pts"][:, 2].min()) for g in rest)
        self.assertLess(zs, zr - 0.1)                                                   # deeper than the 1/2 could go

    def test_a_bit_is_never_sent_past_its_reach_under_an_overhang(self):
        R = 3.0
        # a 0.4 radius neck with a 2.8 radius collar 0.3 beside it: the neck is 2.4 below the collar within the nut's footprint
        Z, dy, res = dev(lambda s, x: np.where((x > 2.0) & (x < 2.6), 2.8, 0.4) + 0 * s, R)
        rg = R3.ring(Z, R)
        segs, info = R3.finish(rg, dy, R, res, 7, 0.08, 200, 30)
        self.assertGreater(info["short_pct"], 0)                                        # some of the neck is left for a longer bit
        at = []                                                                         # each pass's tip at x 2.9 (0.3 from the collar)
        for g in segs:
            p = g["pts"][np.argsort(g["pts"][:, 0])]
            if p[0, 0] <= 2.9 <= p[-1, 0]:
                at.append(float(np.interp(2.9, p[:, 0], p[:, 2])))
        self.assertTrue(at)
        self.assertGreaterEqual(min(at) + R, 2.8 - 1.125 - 1e-6)                        # T7's flute below the collar, no deeper


    def test_the_long_amanas_reach_their_stick_out(self):
        """Joe 10-22: the 7 in + 6 in Amanas and the extender - the bit's stick-out limits, never the machine"""
        self.assertAlmostEqual(R3.reach(29, "nut"), 4.75)                               # 46493: its measured 4.75 stick-out, not its 1 in flute
        self.assertAlmostEqual(R3.reach(47, "extender"), 7.0 - R3.GRIP + 1.375)         # 46596 in the extender
        self.assertAlmostEqual(R3.reach(7, "nut"), 1.125)                               # no length on record: its flute
        with self.assertRaisesRegex(ValueError, "1/2|0.5"):
            R3.reach(7, "extender")                                                     # a 1/4 shank does not fit the 1/2 bore
        R = 4.0
        # the overhang test again, 2.4 deep beside the collar: the 6 in ball reaches it all, and says how far to set it
        Z, dy, res = dev(lambda s, x: np.where((x > 2.0) & (x < 2.6), 3.6, 1.2) + 0 * s, R)
        segs, info = R3.finish(R3.ring(Z, R), dy, R, res, 29, 0.1, 150, 20, holder="auto")
        self.assertEqual(info["short_pct"], 0.0)
        self.assertEqual(info["holder"], "nut")                                         # 2.4 + 0.1 < 5.25: no extender needed
        self.assertIn("stick out at least", info["note"])


    def test_the_check_reads_a_block_and_a_steep_wall_fairly(self):
        """10-22 L13b: the cabriole Rough read "GOUGE 3.3 in" - the block's ends against the round, and walls along the radius against
        slipped sample grids. Here the OLD reading still shows its false gouge, and the fair one shows none, on the same simulated wood."""
        import os
        import tempfile
        from cozy.vector import rotary as RW
        from cozy.vector import workspace as W
        R, L, res = 2.15, 5.0, 0.03                                                     # a 3 x 3 block round its middle swings 4.24
        sec = dict(rect=[3.0, 3.0], axis=[1.5, 1.5], up_deg=90.0)
        # a 0.6 neck with a 1.2 collar between x 2 and 2.6: walls straight along the radius; the part from x 1 to 4
        Z, dy, _ = dev(lambda s, x: np.where((x > 1.0) & (x < 4.0), np.where((x > 2.0) & (x < 2.6), 1.2, 0.6), R) + 0 * s, R, L=L, res=res)
        rg = R3.ring(Z, R)
        segs, _ = R3.rough(rg, dy, R, res, 1, 0.25, 0.02, 150, 30, section=sec)
        d = tempfile.mkdtemp()
        f = os.path.join(d, "rough.nc")
        RW.write(f, segs, "T", "Rough", "t", 1, R, L)
        ro = dict(dia=2 * R, length=L, section=sec)
        rot = dict(dia=2 * R, x0=0.0, x1=L, res_x=0.02, res_a=1.0, core_r=0.25, section=sec)
        wood = CC4.RotaryWood(2 * R, 0.0, L, 0.02, 1.0)
        old = dict(r=RW.design_radius(Z, 0.0, 0.0, res, R, wood.xs, wood.angs), xs=wood.xs, angs=wood.angs)   # the reading before 046f560
        fair = W.rotary_design(dict(target=(Z, 0.0, 0.0, res), design_cells="lowest"), ro, R)
        g_old = CC4.run_rotary(dict(name="old", out=os.path.join(d, "old"), rotary=rot, design=old, tol=0.006, programs=[dict(file=f)]))
        g_fair = CC4.run_rotary(dict(name="fair", out=os.path.join(d, "fair"), rotary=rot, design=fair, tol=0.006, programs=[dict(file=f)]))
        self.assertGreater(g_old["design_gouge_in"], 0.5)                              # the false alarm, reproduced
        self.assertLessEqual(g_fair["design_gouge_in"], 0.006)                         # the same wood, read fairly: no gouge
        self.assertTrue(g_fair["pass_all"])


    def test_no_rapid_lands_in_wood_a_neighbouring_pass_left(self):
        """10-22 L13b: 7 rapids 0.016 into wood on the real cabriole - a flat stops at the part's highest point in ITS footprint and
        leaves wood that high, and the approach only looked at the rows beside it. Five thin radial fins in a big block (pass rows a few
        degrees apart, the footprint spanning several): the old code rapids 0.018 into wood here, as on the leg. The rough and then the
        ball finish must never."""
        import os
        import tempfile
        from cozy.vector import rotary as RW
        R, L, res = 4.25, 4.0, 0.03
        sec = dict(rect=[6.0, 6.0], axis=[3.0, 3.0], up_deg=90.0)
        fins = lambda s, x: np.where((x > 1.0) & (x < 3.0), np.where(np.abs(((s * 5 / (2 * np.pi)) % 1) - 0.5) < 0.075, 2.2, 1.0), R) + 0 * x
        Z, dy, _ = dev(fins, R, L=L, res=res)
        rg = R3.ring(Z, R)
        d = tempfile.mkdtemp()
        f1, f2 = os.path.join(d, "rough.nc"), os.path.join(d, "finish.nc")
        RW.write(f1, R3.rough(rg, dy, R, res, 1, 0.25, 0.02, 150, 30, section=sec)[0], "T", "Rough", "t", 1, R, L)
        RW.write(f2, R3.finish(rg, dy, R, res, 29, 0.08, 150, 20, before=1)[0], "T", "Finish", "t", 29, R, L)
        rot = dict(dia=2 * R, x0=0.0, x1=L, res_x=0.02, res_a=1.0, core_r=0.25, section=sec)
        rep = CC4.run_rotary(dict(name="chain", out=os.path.join(d, "c"), rotary=rot, programs=[dict(file=f1), dict(file=f2)]))
        fails = [x for p in rep["programs"] for x in p["fails"]]
        self.assertFalse([x for x in fails if "RAPID" in x], fails)


if __name__ == "__main__":
    unittest.main()
