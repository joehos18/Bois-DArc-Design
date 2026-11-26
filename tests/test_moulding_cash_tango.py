"""TASK_018 / TT119: an ogee moulding on a straight open rail, typed as depths (every height at or above the top), went RED in 0.2 s on
Tango - and on Cash too: the ball dropped onto a profile lying wholly above the board cut air on every pass, and the op failed with
"made no toolpath". A profile whose heights are all >= 0 is read as depths into the wood (the reading is noted on the op), so the same
ogee posts green on BOTH machines:

  * Cash: the plain ".nc" name, own audit + CozyCheck GREEN;
  * Tango: "Tango - *.ngc", own audit + CozyCheck GREEN, redline.check_file clean, the same cut as Cash motion line for motion line;
  * typed with negative heights (the documented way) it is the identical program; a profile that never leaves the top is refused
    at once with a plain reason."""
import re
import unittest

import numpy as np

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.post import redline
from cozy.vector import workspace as W

DATE = "11-23-2026"
RAIL = [[2.0, 2.0], [16.0, 2.0]]
OGEE = [[0.0, 0.0], [0.4, 0.25], [0.8, 0.375], [1.2, 0.125], [1.5, 0.0]]     # TT119, exactly as the suite typed it


def code(path):
    with open(path, encoding="ascii") as f:
        return [re.sub(r"\([^)]*\)", "", ln).strip().upper() for ln in f.read().splitlines()]


def motion(path):
    return [ln for ln in code(path) if re.match(r"^(G0|G1)", ln)]


def make(machine, profile=OGEE):
    eng, d = temp_engine()
    c = Cozy("Joe", eng)
    c.vector_new("Ogee", 18, 6, "1", machine=machine, date=DATE)
    c.vector_add_shape("Ogee", "vectors", id="rail", vectors=[dict(closed=False, pts=RAIL)])
    c.vector_add_op("Ogee", "moulding", ["rail"], tool=7, profile=profile, label="Ogee")
    r = c.wait(c.vector_generate("Ogee"), 600)
    progs = [q for s in c.vector_tree("Ogee")["setups"] for q in s["programs"]]
    st = W.load_state(c, "Ogee")
    return dict(c=c, d=d, r=r, progs=progs, recs=[(q, st[q["id"]]) for q in progs])


class OgeeCashTango(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cash = make(None)
        cls.tango = make("Tango")

    @classmethod
    def tearDownClass(cls):
        for job in (cls.cash, cls.tango):
            cleanup(job["d"])

    def test_both_machines_go_green(self):
        for job in (self.cash, self.tango):
            self.assertEqual(job["r"]["status"], "done", job["r"].get("error"))
            self.assertEqual([q["id"] for q in job["progs"]], ["op1/main"])
            for q, rec in job["recs"]:
                self.assertTrue(rec["pass"] and not rec["fails"], (q["id"], rec.get("fails")))
                self.assertTrue(rec["audit"]["pass_"], q["id"])
                self.assertTrue(rec["cozycheck"]["pass_"], q["id"])

    def test_the_depths_are_read_into_the_wood(self):
        c = self.cash["c"]
        p = W.plan(c, "Ogee")["setups"][0]["programs"][0]
        self.assertEqual(p["eff"]["profile"], [[0.0, 0.0], [0.4, -0.25], [0.8, -0.375], [1.2, -0.125], [1.5, 0.0]])
        self.assertIn("depths into the wood", p["why"]["profile"])
        _q, rec = self.cash["recs"][0]
        zs = [float(z) for ln in code(rec["file"]) for z in re.findall(r"\bZ(-?[\d.]+)", ln)]
        self.assertLess(min(zs), -0.3)                          # the 1/4 ball reaches near the 3/8 deep belly ...
        self.assertGreater(min(zs), -0.375 - 1e-3)              # ... and never below it

    def test_cash_posts_a_plain_nc(self):
        day = W.plan(self.cash["c"], "Ogee")["date"]
        for q, rec in self.cash["recs"]:
            self.assertEqual(q["file"], f"{day} Ogee Ogee.nc")
            self.assertTrue(rec["file"].endswith(".nc"))

    def test_tango_passes_the_redline_gate(self):
        c = self.tango["c"]
        self.assertEqual(c.store.recipe("Ogee")["machine"], redline.TANGO_ID)
        mach = c.shop.machine(redline.TANGO_ID)
        day = W.plan(c, "Ogee")["date"]
        for q, rec in self.tango["recs"]:
            self.assertTrue(q["file"].startswith(f"Tango - {day} Ogee ") and q["file"].endswith(".ngc"), q["file"])
            self.assertEqual(redline.check_file(rec["file"], mach), [], q["file"])
            lines = code(rec["file"])
            self.assertIn("G54", lines)
            self.assertFalse(any(re.search(r"\bG(73|76|8[1-9]|43)\b|\bH\d", ln) for ln in lines), q["file"])

    def test_tango_cuts_exactly_what_cash_cuts(self):
        (_qc, rc), (_qt, rt) = self.cash["recs"][0], self.tango["recs"][0]
        self.assertEqual(motion(rc["file"]), motion(rt["file"]))


class OgeeProfileReading(unittest.TestCase):
    def test_negative_heights_make_the_same_program(self):
        neg = [[u, -h] for u, h in OGEE]
        a, b = make(None), make(None, neg)
        try:
            self.assertEqual(b["r"]["status"], "done", b["r"].get("error"))
            self.assertNotIn("profile", W.plan(b["c"], "Ogee")["setups"][0]["programs"][0]["why"])
            self.assertEqual(motion(a["recs"][0][1]["file"]), motion(b["recs"][0][1]["file"]))
        finally:
            cleanup(a["d"])
            cleanup(b["d"])

    def test_a_profile_flat_at_the_top_is_refused_plainly(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.vector_new("Flat", 18, 6, "1", date=DATE)
            c.vector_add_shape("Flat", "vectors", id="rail", vectors=[dict(closed=False, pts=RAIL)])
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Flat", "moulding", ["rail"], tool=7, profile=[[0, 0], [1.5, 0]])
            self.assertIn("never goes below the top", str(cm.exception))
        finally:
            cleanup(d)

    def test_a_mixed_profile_is_left_as_typed(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.vector_new("Mixed", 18, 6, "1", date=DATE)
            c.vector_add_shape("Mixed", "vectors", id="rail", vectors=[dict(closed=False, pts=RAIL)])
            c.vector_add_op("Mixed", "moulding", ["rail"], tool=7, profile="0, 0; 1/4, 1/16; 1/2, -1/8; 3/4, 0")
            p = W.plan(c, "Mixed")["setups"][0]["programs"][0]
            self.assertEqual(p["eff"]["profile"], [[0.0, 0.0], [0.25, 0.0625], [0.5, -0.125], [0.75, 0.0]])
            self.assertNotIn("profile", p["why"])
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
