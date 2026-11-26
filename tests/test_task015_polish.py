"""TASK_015 (11-23-2026): the polish TASK_013 left.

  fractions   a rotary job's setup line, READ FIRST and CUT LIST give the blank in shop fractions - "4 in square (5-43/64 in swing)
              x 18 in", "3 in diameter x 6 in" - never a decimal; the program header (WORK AREA) keeps its decimals
  nest        a nested job's READ FIRST opens with the same Machine: CASH / Machine: TANGO banner as vector_publish
  mfg_lay     machine="Tango" makes the laid two-sided job a Tango job (Tango - ... .ngc programs); no machine leaves a Cash job's
              recipe exactly as before; a machine nobody has is refused
  rest rough  a 1 in deep relief roughed by the 1/2 flat is rest-roughed by T3 (2 in flute), not T2 (1 in flute, TT121 RED) - and
              that program generates GREEN"""
import json
import os
import re
import unittest

import numpy as np

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.nest import job as NJ
from cozy.vector import readfirst as RF
from cozy.vector import workspace as W

DATE = "11-23-2026"
DECIMAL = re.compile(r"\d\.\d")


def box_tris(sx, sy, sz):
    """a closed box, 12 triangles, flat x y z list (inches)"""
    v = np.array([[x, y, z] for x in (0, sx) for y in (0, sy) for z in (0, sz)], float)
    f = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1), (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4),
         (1, 5, 7), (1, 7, 3)]
    return v[np.array(f)].reshape(-1).tolist()


def sheets(c, name, d):
    tree = c.vector_tree(name)
    state = {p["id"]: dict(masso_min=1.0, audit=dict(gouge_in=0.0, uncut_pct=None)) for s in tree["setups"] for p in s["programs"]}
    out = os.path.join(d, "sheets-" + name)
    os.makedirs(out)
    RF.write(c, name, tree, state, out)
    return (open(os.path.join(out, "READ FIRST.md"), encoding="utf-8").read(),
            open(os.path.join(out, "CUT LIST.md"), encoding="utf-8").read(), tree)


class RotaryTextInFractions(unittest.TestCase):
    def test_square_blank_reads_in_fractions(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new_rotary("Sq", 4.0, 18.0, blank="square")
            c.vector_add_op("Sq", "twist", [], label="Barley", x0=2.0, x1=12.0, starts=2, pitch=4.0, width="1/2", depth="1/8", tool=7)
            s = W.plan(c, "Sq")["setups"][0]
            self.assertIn("SQUARE blank 4 in square (5-43/64 in swing) x 18 in long", s["setup"])
            self.assertFalse(DECIMAL.search(s["setup"]), "the setup line has a decimal: " + s["setup"])
            rf, cl, _ = sheets(c, "Sq", d)
            blank = [ln for ln in rf.splitlines() if ln.startswith("- **Blank:**")]
            self.assertEqual(len(blank), 1, rf)
            self.assertIn("4 in square (5-43/64 in swing) x 18 in", blank[0])
            self.assertFalse(DECIMAL.search(blank[0]), blank[0])
            self.assertNotIn("ROUND", blank[0])
            row = [ln for ln in cl.splitlines() if ln.startswith("| Blank |")]
            self.assertEqual(len(row), 1, cl)
            self.assertIn("5-43/64 in swing", row[0])
            self.assertFalse(DECIMAL.search(row[0]), row[0])
        finally:
            cleanup(d)

    def test_round_blank_reads_in_fractions_and_the_header_keeps_decimals(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new_rotary("Round", "3-1/4", 6.0)
            c.vector_add_op("Round", "twist", [], label="Barley", x0=1.0, x1=4.0, starts=2, pitch=4.0, width="1/2", depth="1/8", tool=7)
            s = W.plan(c, "Round")["setups"][0]
            self.assertIn("round blank 3-1/4 in dia x 6 in long", s["setup"])
            self.assertFalse(DECIMAL.search(s["setup"]), s["setup"])
            rf, cl, _ = sheets(c, "Round", d)
            blank = [ln for ln in rf.splitlines() if ln.startswith("- **Blank:**")][0]
            self.assertIn("3-1/4 in diameter x 6 in long", blank)
            self.assertFalse(DECIMAL.search(blank), blank)
            from cozy.vector import rotary as RW
            self.assertEqual(RW.area(3.25 / 2, 6.0), "rotary blank 3.250 dia x 6.000 (Revolution, chuck LEFT)")   # G-code comment: as was
        finally:
            cleanup(d)


class NestReadFirstNamesTheMachine(unittest.TestCase):
    def _nest(self, c, d, name, machine=None):
        c.nest_new(name, "pine", 0.75, date=DATE)
        c.nest_parts_from(name, "rect", name="rail", w="3-1/2", l="8-1/2", qty=2)
        c.nest_boards(name, boards=[dict(name="A", w="11-1/4", l=30)])
        c.nest_run(name)
        if machine:
            r = c.store.recipe(name)
            r["machine"] = machine
            c.store.save_recipe(name, r)
        tree = c.vector_tree(name)
        state = {p["id"]: dict(masso_min=1.0) for s in tree["setups"] for p in s["programs"]}
        out = os.path.join(d, "rf-" + name)
        os.makedirs(out)
        NJ.readfirst(c, name, tree, state, out)
        return open(os.path.join(out, "READ FIRST.md"), encoding="utf-8").read().splitlines()

    def test_cash_banner_first(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            L = self._nest(c, d, "NestCash")
            self.assertIn("(Cash, Bois D'Arc Design nested job", L[0])
            self.assertTrue(L[2].startswith("**Machine: CASH**"), L[2])
            self.assertIn("Do NOT load these on Tango", L[2])
            self.assertEqual(L[2], RF.machine_line({}))                    # the very words vector_publish prints
        finally:
            cleanup(d)

    def test_tango_banner_first(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            from cozy.post import redline as RL
            L = self._nest(c, d, "NestTango", machine=RL.TANGO_ID)
            self.assertIn("(Tango, Bois D'Arc Design nested job", L[0])
            self.assertTrue(L[2].startswith("**Machine: TANGO**"), L[2])
            self.assertIn("Do NOT load these on Cash", L[2])
        finally:
            cleanup(d)


class MfgLayTakesTheMachine(unittest.TestCase):
    def test_tango_lay_cash_default_and_a_bad_machine(self):
        from cozy.post import redline as RL
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.mfg_setup("LayCash", w=5.5, h=8, t=1.25, holddown="screws")
            r = c.mfg_lay("LayCash", tris=box_tris(1.5, 4, 1), ops=True)
            self.assertNotIn("machine", r)
            self.assertNotIn("machine", c.store.recipe("LayCash"))           # Cash: the recipe every Cash job has
            cash = [q["file"] for s in c.vector_tree("LayCash")["setups"] for q in s["programs"]]
            self.assertTrue(cash and all(f.endswith(".nc") and not f.startswith("Tango") for f in cash), cash)

            c.mfg_setup("LayTango", w=5.5, h=8, t=1.25, holddown="screws")
            r = c.mfg_lay("LayTango", tris=box_tris(1.5, 4, 1), ops=True, machine="Tango")
            self.assertEqual(r["machine"], RL.TANGO_ID)
            self.assertEqual(c.store.recipe("LayTango")["machine"], RL.TANGO_ID)
            tango = [q["file"] for s in c.vector_tree("LayTango")["setups"] for q in s["programs"]]
            self.assertEqual(len(tango), len(cash))
            self.assertTrue(all(f.startswith("Tango - ") and f.endswith(".ngc") for f in tango), tango)

            r = c.mfg_lay("LayTango", tris=box_tris(1.5, 4, 1), ops=False, machine="Cash")   # named back to Cash: the key goes
            self.assertNotIn("machine", c.store.recipe("LayTango"))

            c.mfg_setup("LayBad", w=5.5, h=8, t=1.25, holddown="screws")
            with self.assertRaises(ValueError):
                c.mfg_lay("LayBad", tris=box_tris(1.5, 4, 1), ops=False, machine="Bravo")
            self.assertNotIn("model", c.store.recipe("LayBad"))               # refused before any work
        finally:
            cleanup(d)

    def test_a_tango_lay_program_passes_the_redline_gate(self):
        from cozy.post import redline as RL
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.mfg_setup("LayGate", w=5.5, h=8, t=1.25, holddown="screws")
            c.mfg_lay("LayGate", tris=box_tris(1.5, 4, 1), ops=True, machine="Tango")
            prog = next(q for s in c.vector_tree("LayGate")["setups"] for q in s["programs"] if q["label"] == "Side A Rough")
            out = c.vector_generate("LayGate", prog["id"])
            q = next(q for s in c.vector_tree("LayGate")["setups"] for q in s["programs"] if q["id"] == prog["id"])
            self.assertEqual(q["light"], "green", out)
            path = W.load_state(c, "LayGate")[prog["id"]]["file"]
            self.assertTrue(os.path.basename(path).startswith("Tango - ") and path.endswith(".ngc"), path)
            self.assertEqual(RL.check_file(path, c.shop.machine(RL.TANGO_ID)), [], path)
        finally:
            cleanup(d)


class DeepReliefRestRoughsWithT3(unittest.TestCase):
    def _relief(self, c, d, name, depth):
        res, n = 0.1, 40                                                 # a 4 x 4 in dished seat, rim at the top
        yy, xx = np.mgrid[0:n, 0:n]
        rr = np.hypot(xx - (n - 1) / 2.0, yy - (n - 1) / 2.0) / ((n - 1) / 2.0)
        z = (-depth * np.clip(1.0 - rr ** 2, 0.0, 1.0)).astype(np.float32)
        path = os.path.join(d, name + ".npy")
        np.save(path, z)
        with open(os.path.splitext(path)[0] + ".json", "w", encoding="utf-8") as f:
            json.dump({"absolute": True, "res_in": res}, f)
        c.vector_new(name, 12, 12, "1-3/4", material="walnut", date=DATE)        # 144 sq in: the 1/2 flat T1 roughs
        c.vector_add_op(name, "relief", [], file=path, x=4, y=4, label="Seat")
        return [q for s in W.plan(c, name)["setups"] for q in s["programs"]]

    def test_one_inch_deep_picks_t3_and_generates_green(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            progs = self._relief(c, d, "Saddle", 1.0)
            eff = progs[0]["eff"]
            self.assertEqual(eff["rough_tool"], 1)
            self.assertEqual(eff["rest_rough_tool"], 3, eff)                 # not T2 (1 in flute) - TT121
            rr = next(q for q in progs if q["id"].endswith("/rest_rough"))
            self.assertEqual(rr["tool"], 3)
            for pid in [q["id"] for q in progs][:[q["id"] for q in progs].index(rr["id"]) + 1]:   # one piece at a time: rough first
                out = c.vector_generate("Saddle", pid)
                q = next(q for s in c.vector_tree("Saddle")["setups"] for q in s["programs"] if q["id"] == pid)
                self.assertEqual(q["light"], "green", (pid, out))
        finally:
            cleanup(d)

    def test_shallow_relief_keeps_t2(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            progs = self._relief(c, d, "Shallow", 0.75)
            self.assertEqual(progs[0]["eff"]["rest_rough_tool"], 2)
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
