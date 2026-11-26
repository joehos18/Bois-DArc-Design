"""TASK_016: the Rotary 3D finish never rapids into wood at a wider stepover, and neither program plunges down the end blocks' shoulders.

Found in TASK_014 on the 4-Sided Turn (cozy/vector/four_turn.py) 3 x 3 x 10 in pine leg, 1 in square end blocks:
  * the finish at a 0.08 in stepover (the default is 0.06) RAPIDED 0.0162 in INTO WOOD (line 13431, own audit + CozyCheck M4): with no
    Deep Finish before it, the finish was never told what the 1/2 flat rough left (only the Deep Finish got `before`), so its come-down
    height read only its own tip + 0.1;
  * the rough plunged straight down at every pass start - X 1.26 / 8.74, the shoulders - 19 plunges past T1's 0.3 limit; the finish dived
    down the shoulder wall mid-pass (X 1.10 -> 1.12, 0.68 in in 0.02 of X) - 53 past T7's 0.2.
Now: the main finish gets the rough as `before`; a coarse band's footprint reaches its nearest filled rows; the rough comes in down a
ramp along its own pass (rotary3d._ramp_in); a finish pass only ever climbs a wall (rotary3d._wall_pieces)."""
import math
import os
import re
import tempfile
import unittest

import numpy as np

from common import cleanup, temp_engine
from cozy.cam import cozycheck_m4 as CC4
from cozy.core.api import Cozy
from cozy.vector import four_turn as FT
from cozy.vector import rotary as RW
from cozy.vector import rotary3d as R3
from cozy.vector import workspace as W

DATE = "11-23-2026"
SIDE, LENGTH = 3.0, 10.0


def leg(x, u):
    """TASK_014's sculpted leg face (tests/test_four_turn_cash_tango.py): a taper, a bead, the face's edges eased"""
    t = np.clip((x - 1.0) / 8.0, 0.0, 1.0)
    return 0.15 + 0.25 * t + 0.12 * np.exp(-((t - 0.3) / 0.06) ** 2) + 0.35 * (2.0 * np.abs(u) / SIDE) ** 4


def steep_drops(path, deg=60.0, more=0.2):
    """feed moves that go DOWN steeper than `deg` by more than `more` in (what CozyCheck M4 reads as a plunge), from a written program"""
    out, x, z, a = [], None, None, None
    with open(path, encoding="ascii") as f:
        for n, raw in enumerate(f, 1):
            ln = re.sub(r"\([^)]*\)", "", raw).strip().upper()
            w = {k: float(v) for k, v in re.findall(r"([XZA])(-?\d*\.?\d+)", ln)}
            if ln.startswith("G1") and "A" not in w and x is not None and z is not None:
                nx_, nz = w.get("X", x), w.get("Z", z)
                if z - nz > more and math.degrees(math.atan2(z - nz, abs(nx_ - x))) > deg and abs(nx_ - x) > 1e-9:
                    out.append((n, round(z - nz, 4)))
            x, z = w.get("X", x), w.get("Z", z)
    return out


# ------------------------------------------------------------------------------------------------ fast: the two new helpers
class Helpers(unittest.TestCase):
    def test_a_ramp_comes_in_along_the_pass_and_never_below_it(self):
        P = np.array([[1.0, 0.0, -0.6], [5.0, 0.0, -0.6], [8.0, 0.0, -0.4]])
        Q = R3._ramp_in(P, -0.2)                                # 0.4 of wood over the start
        self.assertTrue(np.allclose(Q[-len(P):], P))            # the pass itself, untouched, after the ramp
        self.assertAlmostEqual(Q[0, 2], -0.2)                   # the ramp starts at the wood's top ...
        self.assertAlmostEqual(Q[0, 0], 1.0 + 0.4 / math.tan(math.radians(R3.RAMP_DEG)), places=6)   # ... RAMP_DEG along the pass
        r = Q[:len(Q) - len(P) + 1]
        self.assertTrue(np.all(np.diff(r[:, 0]) < 0))           # back toward the start, then the pass runs forward over it
        ang = np.degrees(np.arctan2(-np.diff(r[:, 2]), np.abs(np.diff(r[:, 0]))))
        self.assertLessEqual(float(ang.max()), R3.RAMP_DEG + 1e-6)
        self.assertTrue(np.array_equal(R3._ramp_in(P, -0.58), P))                     # air over the start: no ramp
        short = np.array([[1.0, 0.0, -0.6], [1.2, 0.0, -0.6]])
        self.assertTrue(np.array_equal(R3._ramp_in(short, 0.0), short))               # too short for a ramp: as it was
        rev = R3._ramp_in(P[::-1], -0.2)                                              # a pass cut toward -X: its ramp lies along
        self.assertLess(rev[0, 0], 8.0)                                               # its own line, on the side it is about to cut
        self.assertTrue(np.allclose(rev[-len(P):], P[::-1]))

    def test_a_ramp_rides_up_over_a_rise_in_the_pass(self):
        P = np.array([[0.0, 0.0, -1.0], [0.3, 0.0, -1.0], [0.4, 0.0, -0.3], [3.0, 0.0, -0.3]])
        Q = R3._ramp_in(P, -0.2)
        o = np.argsort(P[:, 0])
        self.assertTrue(np.all(Q[:, 2] >= np.interp(Q[:, 0], P[o, 0], P[o, 2]) - 1e-9))   # never under the pass's own floor

    def test_a_finish_pass_only_climbs_its_walls(self):
        # a valley between two shoulders (the 4-Sided Turn's leg between its end blocks): split in the valley, cut outward
        P = np.array([[1.0, 0.0, 0.0], [1.1, 0.0, -0.06], [1.12, 0.0, -0.74], [4.5, 0.0, -0.7], [8.88, 0.0, -0.86], [8.9, 0.0, -0.07],
                      [9.0, 0.0, 0.0]])
        for rev in (False, True):
            pcs = R3._wall_pieces(P, rev)
            self.assertEqual(len(pcs), 2)
            self.assertEqual(pcs[0][0, 0], pcs[1][0, 0])         # both start in the valley
            self.assertTrue(2.0 < pcs[0][0, 0] < 8.0)
            for pc in pcs:                                       # no step of either piece drops down a wall
                dx, dz = np.abs(np.diff(pc[:, 0])), np.diff(pc[:, 2])
                self.assertFalse(np.any((dz < -R3.WALL_MIN) & (-dz > dx)), pc)
            got = {tuple(q) for q in np.vstack(pcs).tolist()}
            self.assertEqual(got, {tuple(q) for q in P.tolist()})   # every point of the pass is still cut, nothing added
        # a wall of one hand: the whole pass climbs it; no wall: the alternating direction as before
        one = P[2:]
        self.assertEqual(len(R3._wall_pieces(one, True)), 1)
        self.assertEqual(R3._wall_pieces(one, True)[0][0, 0], one[0, 0])
        flat = np.array([[1.0, 0.0, -0.5], [9.0, 0.0, -0.4]])
        self.assertTrue(np.array_equal(R3._wall_pieces(flat, True)[0], flat[::-1]))
        self.assertTrue(np.array_equal(R3._wall_pieces(flat, False)[0], flat))


# ------------------------------------------------------------------------------------------------ the 4-Sided Turn leg, checked
def direct(stepover, d):
    """the leg's rough + finish straight from rotary3d (the op's settings: T1 3/16 a level, 0.02 allowance; T7 finish with the rough as
    `before`), written square and checked by CozyCheck M4's rotary simulation against the design, as the workspace does"""
    Z, info = FT.development(SIDE, LENGTH, leg)
    res, dia = 0.02, info["dia"]
    R = dia / 2.0
    dy = math.pi * dia / (Z.shape[0] - 1)
    rg = R3.ring(Z, R)
    f1, f2 = os.path.join(d, "rough.nc"), os.path.join(d, "finish.nc")
    RW.write(f1, R3.rough(rg, dy, R, res, 1, 0.1875, 0.02, 150, 30)[0], "T", "Rough", "t", 1, R, LENGTH, swing=info["corner_r"], square=SIDE)
    RW.write(f2, R3.finish(rg, dy, R, res, 7, stepover, 200, 30, before=1, allowance=0.02)[0], "T", "Finish", "t", 7, R, LENGTH,
             swing=info["corner_r"], square=SIDE)
    rot = dict(dia=dia, x0=0.0, x1=LENGTH, res_x=0.02, res_a=1.0, core_r=0.25, section=None)
    design = W.rotary_design(dict(target=(Z, 0.0, 0.0, res), design_cells="lowest"), dict(dia=dia, length=LENGTH, square=SIDE), R)
    return (f1, f2), CC4.run_rotary(dict(name="t016", out=os.path.join(d, "c"), rotary=rot, design=design, tol=0.006,
                                         programs=[dict(file=f1), dict(file=f2)]))


class WiderStepoverDirect(unittest.TestCase):
    def test_a_0_10_stepover_finish_is_green_with_no_rapid_and_no_shoulder_plunge(self):
        d = tempfile.mkdtemp()
        try:
            files, rep = direct(0.10, d)
            for p in rep["programs"]:
                self.assertTrue(p["pass_"], p["fails"])
                self.assertFalse([x for x in p["fails"] if "RAPID" in x])
                self.assertEqual(p.get("deep_plunges"), 0, p.get("warnings"))
            self.assertTrue(rep["pass_all"])
            for f in files:
                self.assertEqual(steep_drops(f), [], f)
        finally:
            cleanup(d)


class FourTurnAt008(unittest.TestCase):
    """the TASK_014 job itself through the op (own audit + CozyCheck, the workspace's own path), at the 0.08 stepover that failed"""

    @classmethod
    def setUpClass(cls):
        cls.eng, cls.d = temp_engine()
        c = cls.c = Cozy("Joe", cls.eng)
        FT.new_job(c, "Leg", SIDE, LENGTH, leg, date=DATE, rest_tool=0, deep_rough_tool=0, deep_tool=0, stepover=0.08)
        cls.r = c.wait(c.vector_generate("Leg"), 3600)
        cls.t = c.vector_tree("Leg")
        st = W.load_state(c, "Leg")
        cls.progs = [(q, st[q["id"]]) for s in cls.t["setups"] for q in s["programs"]]

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.d)

    def test_green_with_zero_rapids_into_wood(self):
        self.assertEqual(self.r["status"], "done", self.r.get("error"))
        self.assertEqual([q["id"] for q, _ in self.progs], ["op1/rough", "op1/main"])
        self.assertTrue(self.t["all_green"], [(q["id"], rec.get("fails")) for q, rec in self.progs])
        for q, rec in self.progs:
            self.assertTrue(rec["pass"] and not rec["fails"], (q["id"], rec["fails"]))
            self.assertTrue(rec["audit"]["pass_"], q["id"])
            self.assertTrue(rec["cozycheck"]["pass_"], q["id"])
            self.assertFalse([x for x in rec["fails"] if "RAPID" in x], q["id"])

    def test_no_shoulder_plunge_warnings(self):
        for q, rec in self.progs:                                # TASK_014: rough 19, finish 51-53 - now none
            self.assertEqual(rec["audit"]["checks"]["deep_plunges"], 0, (q["id"], rec["audit"].get("warnings")))
            self.assertFalse([w for w in rec["audit"].get("warnings") or [] if "plunge" in w], q["id"])
            self.assertEqual(steep_drops(rec["file"]), [], q["id"])

    def test_every_a_turn_still_clears_the_square_corners(self):
        for q, rec in self.progs:
            bad, low = FT.corner_report(rec["file"], SIDE, LENGTH)
            self.assertEqual(bad, [], q["id"])
            self.assertGreaterEqual(low, FT.MARGIN, q["id"])


if __name__ == "__main__":
    unittest.main()
