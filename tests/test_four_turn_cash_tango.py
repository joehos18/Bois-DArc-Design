"""TASK_014: the 4-Sided Turn (cozy/vector/four_turn.py) - a sculpted leg carved from a 3 x 3 x 10 in pine blank, its faces at A 0 / 90 /
180 / 270, 1 in of full square stock left on both ends - posted for Cash (.nc, the default) AND Tango (Tango - *.ngc), end to end:

  * every A turn that could meet the square (near an end block, or a quarter turn or more) stands over the corners' swing
    3 x sqrt(2) / 2 = 2.1213 in + a margin; every quarter turn or more goes to the full safe height;
  * Tango's programs pass redline.check_file (G54, no G81 / G43, A inside 720 deg, G4 P in seconds) and are the SAME cut as Cash's,
    motion line for motion line;
  * both go green through our own audit + CozyCheck;
  * Cash is the job it always was: no "machine" in the recipe, plain ".nc" names, the Masso's words; the rotary writer uses the job's
    own post for every A step, and a round blank's program is not touched by the square rule."""
import math
import os
import re
import unittest

import numpy as np

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.post import redline
from cozy.post.masso import MassoPost, program_name
from cozy.vector import four_turn as FT
from cozy.vector import rotary as RW
from cozy.vector import workspace as W

DATE = "11-23-2026"
SIDE, LENGTH = 3.0, 10.0
CORNER = SIDE * math.sqrt(2.0) / 2.0                           # 2.1213 in
OP = dict(rest_tool=0, deep_rough_tool=0, deep_tool=0)        # (the finish at its default 0.06 stepover)   # T1 rough (rounds the square) + T7 finish: a compact job


def leg(x, u):
    """a sculpted leg face: a taper from 0.15 to 0.40 deep along the carving, a bead near the top, the face's edges eased (deeper
    toward the corners) - every face alike"""
    t = np.clip((x - 1.0) / 8.0, 0.0, 1.0)
    return 0.15 + 0.25 * t + 0.12 * np.exp(-((t - 0.3) / 0.06) ** 2) + 0.35 * (2.0 * np.abs(u) / SIDE) ** 4


def code(path):
    with open(path, encoding="ascii") as f:
        return [re.sub(r"\([^)]*\)", "", ln).strip().upper() for ln in f.read().splitlines()]


def motion(path):
    """the cut itself: every G0 / G1 / G93 / G94 line (no header comments, spindle, dwell, offset or trailer words)"""
    return [ln for ln in code(path) if re.match(r"^(G0|G1|G93|G94)", ln)]


def make(machine):
    eng, d = temp_engine()
    c = Cozy("Joe", eng)
    out = FT.new_job(c, "Leg", SIDE, LENGTH, leg, machine=machine, date=DATE, **OP)
    r = c.wait(c.vector_generate("Leg"), 3600)
    t = c.vector_tree("Leg")
    progs = [q for s in t["setups"] for q in s["programs"]]
    return eng, d, c, out, r, t, progs


# ------------------------------------------------------------------------------------------------ fast: the geometry and the writer
class Development(unittest.TestCase):
    def test_the_four_faces_make_the_leg_and_the_end_blocks_stay_square(self):
        Z, info = FT.development(SIDE, LENGTH, leg)
        R = RW.square_dia(SIDE) / 2.0
        self.assertEqual(info["dia"], 4.25)                     # 3 in square -> 4-1/4 swing (S x sqrt 2 up to 1/64)
        self.assertAlmostEqual(info["corner_r"], 2.1213, places=4)
        self.assertEqual(info["faces_deg"], [0, 90, 180, 270])
        res = info["res"]
        ends = int(round(1.0 / res))
        self.assertTrue(np.all(Z[:, :ends] == 0.0) and np.all(Z[:, -ends:] == 0.0))    # 1 in uncut on both ends
        ny = Z.shape[0]
        j = int(round(5.0 / res))                                # mid-leg: X 5
        x = j * res
        for k, a in enumerate((0, 90, 180, 270)):
            row = int(round(((-math.radians(a)) % (2 * math.pi)) * R / info["y_step"])) % (ny - 1)
            want = SIDE / 2.0 - float(leg(np.array(x), np.array(0.0)))     # each face's centre: S/2 less its depth there
            self.assertAlmostEqual(float(Z[row, j]) + R, want, places=3, msg=f"face A{a}")
        self.assertLess(float(Z.min()), 0.0)
        self.assertGreater(info["core_r"], 0.25)

    def test_a_face_that_reaches_the_core_or_a_blank_too_short_is_refused(self):
        with self.assertRaises(ValueError):
            FT.development(SIDE, LENGTH, lambda x, u: np.full(np.broadcast(x, u).shape, 1.4))
        with self.assertRaises(ValueError):
            FT.development(SIDE, 2.0, leg)                       # nothing left between two 1 in end blocks
        with self.assertRaises(ValueError):
            FT.development(SIDE, LENGTH, [leg, leg, leg])        # four faces, not three


class Writer(unittest.TestCase):
    """rotary.body: the job's post writes every A step; a square blank's quarter turns go to the full safe height"""

    def segs(self, R):
        """three passes along X: at A 0, A 10, then A 200 (a 190 deg turn), each with a clear map 0.1 under the blank (over the passes)"""
        return [dict(pts=[[1.0, math.radians(a) * R, -0.3], [3.0, math.radians(a) * R, -0.3]], feed=100.0, plunge=20.0,
                     clear=(np.full(600, R - 0.1), 0.02)) for a in (0, 10, 200)]

    def test_quarter_turns_on_a_square_blank_go_to_the_safe_height(self):
        R = RW.square_dia(SIDE) / 2.0
        safe = R + RW.SAFE_ABOVE
        sq = RW.body(self.segs(R), R, safe, square=True)
        rd = RW.body(self.segs(R), R, safe)
        open_ = lambda L: [float(L[i - 1][4:]) for i, ln in enumerate(L) if ln.startswith("G93")]     # Z just before each A step
        self.assertEqual(open_(sq)[0], round(safe, 4))          # the first turn: the full safe height
        self.assertEqual(open_(sq)[2], round(safe, 4))          # the 190 deg turn: the full safe height on a square
        self.assertLess(open_(rd)[2], safe)                     # a round blank keeps its lower clear height (unchanged)
        self.assertLess(open_(sq)[1], safe)                     # a 10 deg step still uses the clear height

    def test_the_post_writes_the_a_step_and_a_round_blank_is_unchanged(self):
        R = 2.0
        segs = self.segs(R)
        base = RW.body(segs, R, R + 0.75)
        self.assertEqual(base, RW.body(segs, R, R + 0.75, post=MassoPost))
        self.assertEqual(base, RW.body(segs, R, R + 0.75, post=redline.post_for("Tango")))

    def test_corner_report_catches_a_turn_under_the_corners(self):
        import tempfile
        d = tempfile.mkdtemp()
        try:
            f = os.path.join(d, "bad.nc")
            with open(f, "w", encoding="ascii") as fh:
                fh.write("G90\nG20\nG0 Z2.9\nG93 G1 A0. F100\nG94\nG0 X0.5\nG0 Z2.0\nG93 G1 A90. F100\nG94\nG0 Z2.9\nM30\n")
            bad, low = FT.corner_report(f, SIDE, LENGTH)
            self.assertEqual(len(bad), 1)
            self.assertEqual(bad[0]["a_to"], 90.0)
            self.assertLess(low, 0.0)
        finally:
            cleanup(d)


# ------------------------------------------------------------------------------------------------ end to end: Cash, then Tango
class FourTurnEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cash = make(None)
        cls.tango = make("Tango")

    @classmethod
    def tearDownClass(cls):
        for job in (cls.cash, cls.tango):
            cleanup(job[1])

    def files(self, job):
        c, progs = job[2], job[6]
        st = W.load_state(c, "Leg")
        return [(q, st[q["id"]]) for q in progs]

    def test_both_machines_go_green(self):
        for job in (self.cash, self.tango):
            r, t, progs = job[4], job[5], job[6]
            self.assertEqual(r["status"], "done", r.get("error"))
            self.assertEqual([q["id"] for q in progs], ["op1/rough", "op1/main"])
            self.assertTrue(t["all_green"], [(q["id"], q["status"]) for q in progs])
            for q, rec in self.files(job):
                self.assertTrue(rec["pass"] and not rec["fails"], (q["id"], rec.get("fails")))
                self.assertTrue(rec["audit"]["pass_"], q["id"])
                self.assertTrue(rec["cozycheck"]["pass_"], q["id"])

    def test_every_a_turn_clears_the_square_corners(self):
        safe = RW.square_dia(SIDE) / 2.0 + RW.SAFE_ABOVE
        for job in (self.cash, self.tango):
            for q, rec in self.files(job):
                turns = FT.a_turns(rec["file"])
                self.assertGreater(len(turns), 4, q["id"])
                self.assertGreaterEqual(turns[0]["z"], safe - 1e-4)                  # the first turn: the full safe height
                bad, low = FT.corner_report(rec["file"], SIDE, LENGTH)
                self.assertEqual(bad, [], q["file"])
                self.assertGreaterEqual(low, FT.MARGIN, q["file"])                   # 2.1213 + at least 0.1 in
                for t in turns:
                    if t["a_from"] is None or abs(t["a_to"] - t["a_from"]) >= 90.0 - 1e-6:
                        self.assertGreaterEqual(t["z"], safe - 1e-4, (q["file"], t))  # a quarter turn or more: the full safe height
                if q["id"] == "op1/rough":                    # the rough rounds the square: every one of its turns over the corners
                    self.assertGreaterEqual(min(t["z"] for t in turns), CORNER + FT.MARGIN, q["file"])

    def test_tango_programs_pass_the_redline_gate(self):
        c = self.tango[2]
        self.assertEqual(c.store.recipe("Leg")["machine"], redline.TANGO_ID)
        mach = c.shop.machine(redline.TANGO_ID)
        day = W.plan(c, "Leg")["date"]                           # the date the programs are generated on (it read 11-23, the day
        for q, rec in self.files(self.tango):                    # the test was written, and failed on every day after)
            self.assertTrue(q["file"].startswith(f"Tango - {day} Leg ") and q["file"].endswith(".ngc"), q["file"])
            self.assertEqual(redline.check_file(rec["file"], mach), [], q["file"])
            lines = code(rec["file"])
            self.assertIn("G54", lines)
            self.assertIn("G4 P2.", lines)
            self.assertEqual(lines[-2:], ["G53 G0 Z0.", "M30"])
            self.assertFalse(any(re.search(r"\bG(73|76|8[1-9]|43)\b|\bH\d", ln) for ln in lines), q["file"])
            self.assertFalse(any(ln.startswith("G28") for ln in lines), q["file"])
            a = [abs(float(x)) for ln in lines for x in re.findall(r"\bA(-?[\d.]+)", ln)]
            self.assertTrue(a and max(a) <= 720.0, max(a or [0]))
            self.assertTrue({0.0, 90.0, 180.0, 270.0} <= {round(v % 360.0, 3) for v in a} or max(a) >= 270.0, q["file"])

    def test_tango_cuts_exactly_what_cash_cuts(self):
        cash, tango = self.files(self.cash), self.files(self.tango)
        for (qc, rc), (qt, rt) in zip(cash, tango):
            self.assertEqual(qc["id"], qt["id"])
            self.assertEqual(motion(rc["file"]), motion(rt["file"]), qc["id"])

    def test_cash_is_the_job_it_always_was(self):
        c = self.cash[2]
        self.assertNotIn("machine", c.store.recipe("Leg"))
        self.assertEqual(W.machine_of(c, "Leg"), c.shop.machine())
        pl = W.plan(c, "Leg")
        for (q, rec), p in zip(self.files(self.cash), pl["setups"][0]["programs"]):
            self.assertEqual(q["file"], program_name(f"Leg {p['label']}", pl["date"]))
            self.assertTrue(q["file"].endswith(".nc") and not q["file"].startswith(("Cash - ", "Tango - ")), q["file"])
            lines = code(rec["file"])
            self.assertIn("G28", " ".join(lines))
            self.assertFalse(any("G53" in x for x in lines))
            self.assertTrue(any(x.startswith("G93 G1 A") for x in lines))


if __name__ == "__main__":
    unittest.main()
