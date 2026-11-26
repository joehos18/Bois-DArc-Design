"""TASK_017 (11-23-2026): the two gaps TASK_015 left, and TT121's live failure.

  nest        nest_new(machine="Tango") makes a nested sheet job Tango's: every sheet's program is "Tango - ... .ngc", passes the
              Redline gate, our own audit and CozyCheck GREEN, and Publish writes Machine: TANGO first in READ FIRST. No machine (or
              "Cash") leaves a Cash nest's recipe exactly as before; a machine nobody has is refused before anything is saved
  deep rough  a relief past 7/8 in deep on a small blank (< 144 sq in) is never roughed by T2 (1 in flute): T3 (2 in flute) to 1 in,
              T1 past 1 in (3 in flute) - a 10 x 10 x 2 walnut bowl 1-1/4 in deep generates GREEN out of the box
  TT121       a smooth 16 x 13 x 1-3/4 walnut saddle seat 1 in deep: T1 roughs every valley, so the auto-added T3 rest rough has nothing
              to cut - it is SKIPPED (green, no program, said why) and the finish runs from the rough's wood; every program GREEN, and
              Publish ships the rough + finish only, saying the rest rough was not needed"""
import json
import os
import unittest

import numpy as np

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.post import redline as RL
from cozy.vector import workspace as W

DATE = "11-23-2026"


def progs(c, name):
    return [q for s in c.vector_tree(name)["setups"] for q in s["programs"]]


def generate_all(c, name):
    r = c.wait(c.vector_generate(name), 3600)
    assert r["status"] == "done", (name, r.get("error"))
    return r


def seat(d, name, depth, gw, gh, ra, rb, res=0.1):
    """a smooth elliptical dish (radii ra x rb, `depth` deep at its centre) in a gw x gh heightmap, a flat rim round it"""
    nx, ny = int(round(gw / res)) + 1, int(round(gh / res)) + 1
    yy, xx = np.mgrid[0:ny, 0:nx] * res
    rho2 = ((xx - gw / 2.0) / ra) ** 2 + ((yy - gh / 2.0) / rb) ** 2
    z = (-depth * np.clip(1.0 - rho2, 0.0, 1.0)).astype(np.float32)
    path = os.path.join(d, name + ".npy")
    np.save(path, z)
    with open(os.path.splitext(path)[0] + ".json", "w", encoding="utf-8") as f:
        json.dump({"absolute": True, "res_in": res}, f)
    return path


# ------------------------------------------------------------------------------------------------------------ nest on Tango
class NestNewTakesTheMachine(unittest.TestCase):
    def _nest(self, c, name, machine=None):
        out = c.nest_new(name, "pine", 0.75, date=DATE, **({"machine": machine} if machine else {}))
        c.nest_parts_from(name, "rect", name="rail", w="3-1/2", l="8-1/2", qty=2)
        c.nest_boards(name, boards=[dict(name="A", w="5-1/2", l=30), dict(name="B", w="5-1/2", l=30)])   # one rail per board (dog holes)
        c.nest_run(name)
        return out

    def test_cash_default_and_a_bad_machine(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            out = self._nest(c, "NCash")
            self.assertNotIn("machine", out)
            self.assertNotIn("machine", c.store.recipe("NCash"))            # Cash: the recipe every nest had before
            files = [q["file"] for q in progs(c, "NCash")]
            self.assertEqual(len(files), 2, files)
            self.assertTrue(all(f.endswith(".nc") and not f.startswith("Tango") for f in files), files)
            self._nest(c, "NCash2", machine="Cash")
            self.assertNotIn("machine", c.store.recipe("NCash2"))
            with self.assertRaises(ValueError):
                c.nest_new("NBad", "pine", 0.75, date=DATE, machine="Bravo")
            self.assertFalse(c.store.exists("NBad"))                          # refused before anything was saved
        finally:
            cleanup(d)

    def test_tango_two_sheet_nest_generates_green_and_publishes_for_tango(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            out = self._nest(c, "NTango", machine="Tango")
            self.assertEqual(out["machine"], RL.TANGO_ID)
            self.assertEqual(c.store.recipe("NTango")["machine"], RL.TANGO_ID)
            res = c.nest_result("NTango")
            ps = progs(c, "NTango")
            self.assertEqual(len(ps), 2, (res, ps))                           # two sheets, a program each
            self.assertTrue(all(q["file"].startswith("Tango - ") and q["file"].endswith(".ngc") for q in ps), [q["file"] for q in ps])
            generate_all(c, "NTango")
            ps = progs(c, "NTango")
            self.assertTrue(all(q["light"] == "green" for q in ps), [(q["id"], q["status"]) for q in ps])
            st = W.load_state(c, "NTango")
            mach = c.shop.machine(RL.TANGO_ID)
            for q in ps:
                rec = st[q["id"]]
                self.assertTrue(rec["audit"].get("pass_", rec["pass"]), rec["audit"])
                self.assertIs(rec["cozycheck"]["pass_"], True, rec["cozycheck"])
                self.assertEqual(rec["fails"], [])
                self.assertEqual(RL.check_file(rec["file"], mach), [], rec["file"])
            dest = os.path.join(d, "pub", "NC")
            man = c.vector_publish("NTango", dest)
            self.assertEqual(man["machine"], "Tango")
            shipped = sorted(os.listdir(dest))
            self.assertEqual(shipped, sorted(q["file"] for q in ps))
            with open(os.path.join(os.path.dirname(dest), "READ FIRST.md"), encoding="utf-8") as f:
                L = f.read().splitlines()
            self.assertIn("(Tango, Bois D'Arc Design nested job", L[0])
            self.assertTrue(L[2].startswith("**Machine: TANGO**"), L[2])
            self.assertIn("Do NOT load these on Cash", L[2])
            self.assertFalse(any("Masso estimate" in ln for ln in L), "a Tango nest's READ FIRST quotes a Masso estimate")
        finally:
            cleanup(d)


# ------------------------------------------------------------------------------------------------------------ small blank, deep relief
class SmallBlankDeepReliefRough(unittest.TestCase):
    def _job(self, c, d, name, depth, w=10, h=10, t=2):
        c.vector_new(name, w, h, t, material="walnut", date=DATE)
        c.vector_add_op(name, "relief", [], file=seat(d, name, depth, 8, 8, 3.5, 3.5), x=1, y=1, label="Bowl")
        return [q for s in W.plan(c, name)["setups"] for q in s["programs"]]

    def test_picks_by_depth_never_t2_past_seven_eighths(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            self.assertEqual(self._job(c, d, "Shallow", 0.75)[0]["eff"]["rough_tool"], 2)       # to 7/8 in: T2, as before
            e = self._job(c, d, "Mid", 0.95)[0]["eff"]
            self.assertEqual(e["rough_tool"], 3, e)                                               # 7/8 .. 1 in: T3, not T2
            self.assertIn("T3, not T2", W.plan(c, "Mid")["setups"][0]["programs"][0]["why"]["rough_tool"])
            e = self._job(c, d, "Deep", 1.25)[0]["eff"]
            # past 1 in: T1 (3 in flute); the 1/2 in long-reach ball T29 finishes past T7's 1-1/8 in, so no 1/4 in rest rough is added
            self.assertEqual((e["rough_tool"], e["tool"], e["rest_rough_tool"]), (1, 29, None), e)
        finally:
            cleanup(d)

    def test_ten_inch_bowl_one_and_a_quarter_deep_generates_green(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            ps = self._job(c, d, "Bowl", 1.25)
            tools = [q["tool"] for q in ps]
            self.assertNotIn(2, tools, tools)
            self.assertEqual(ps[0]["tool"], 1)
            generate_all(c, "Bowl")
            ps = progs(c, "Bowl")
            self.assertTrue(all(q["light"] == "green" for q in ps), [(q["id"], q["status"]) for q in ps])
            st = W.load_state(c, "Bowl")
            for q in ps:
                rec = st[q["id"]]
                self.assertEqual(rec["fails"], [], q["id"])
                if not rec.get("skipped"):
                    self.assertIs(rec["cozycheck"]["pass_"], True, (q["id"], rec["cozycheck"]))
                    self.assertTrue(os.path.exists(rec["file"]), q["id"])
        finally:
            cleanup(d)


# ------------------------------------------------------------------------------------------------------------ TT121
class SmoothSeatSkipsAnEmptyRestRough(unittest.TestCase):
    def test_tt121_every_program_green_and_publish_says_the_skip(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new("TT121", 16, 13, "1-3/4", material="walnut", date=DATE)
            c.vector_add_op("TT121", "relief", [], file=seat(d, "seat", 1.0, 15, 12, 6.5, 5.0), x="1/2", y="1/2", label="Seat")
            ps = progs(c, "TT121")
            self.assertEqual([q["id"] for q in ps], ["op1/rough", "op1/rest_rough", "op1/main"])
            self.assertEqual([q["tool"] for q in ps[:2]], [1, 3])
            generate_all(c, "TT121")
            ps = progs(c, "TT121")
            self.assertTrue(all(q["light"] == "green" for q in ps), [(q["id"], q["status"]) for q in ps])
            rr = ps[1]
            self.assertIn("SKIPPED", rr["status"])
            self.assertIn("rest rough not needed", rr["status"])
            st = W.load_state(c, "TT121")
            self.assertIsNone(st["op1/rest_rough"]["file"])
            self.assertIn("T1 rough already cleared all valleys", st["op1/rest_rough"]["skipped"])
            for pid in ("op1/rough", "op1/main"):
                rec = st[pid]
                self.assertEqual(rec["fails"], [], pid)
                self.assertIs(rec["cozycheck"]["pass_"], True, (pid, rec["cozycheck"]))
                self.assertTrue(os.path.exists(rec["file"]), pid)
            dest = os.path.join(d, "pub", "NC")
            c.vector_publish("TT121", dest)
            shipped = sorted(os.listdir(dest))
            self.assertEqual(shipped, sorted([ps[0]["file"], ps[2]["file"]]))       # the rest rough ships nothing
            with open(os.path.join(os.path.dirname(dest), "READ FIRST.md"), encoding="utf-8") as f:
                rf = f.read()
            self.assertIn("rest rough not needed", rf)
            self.assertNotIn(ps[1]["file"], rf)
        finally:
            cleanup(d)

    def test_a_rest_rough_with_work_still_cuts(self):
        """the TASK_015 dish (4 in across, 1 in deep) has valleys T1 cannot fit: its rest rough is a real program"""
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new("Dish", 12, 12, "1-3/4", material="walnut", date=DATE)
            c.vector_add_op("Dish", "relief", [], file=seat(d, "dish", 1.0, 3.9, 3.9, 1.95, 1.95), x=4, y=4, label="Seat")
            s = W.plan(c, "Dish")["setups"][0]
            rr = next(q for q in s["programs"] if q["part"] == "rest_rough")
            segs, _ = W.build(rr, s)
            self.assertTrue(segs)
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
