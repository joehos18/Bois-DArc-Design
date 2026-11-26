"""CARD R4 (rotary, 11-17-2026) - second RED, beside tests/test_rotary3d_empty_program.py (the first helper's, unchanged): when an
optional Rotary 3D program has nothing to cut it is SKIPPED and SAID, and nothing else about the job changes.

On Joe's Queen Anne R3 leg the window's defaults plan a Deep Rough (T47, the long 1/2 in flat) after the Rough (T1, 1/2 in flat, 3 in
flute). The leg goes 2.981 in below the blank and T1 reaches 3 in, so T47 has nothing to cut; Generate stopped there ("the op made no
toolpath") and the Rest Rough and both finishes were never reached until somebody set deep_rough_tool to 0 by hand.

What these tests ask for:
  * the tree does not list the Deep Rough, and every program's Why line for it says in plain words that it was skipped and why;
  * the READ FIRST carries the same words;
  * at the defaults the job is the SAME job as with the Deep Rough switched off by hand: the same programs, each made from the same
    inputs (the tree's inputs_hash) - so no program that is generated today changes;
  * a part deeper than the rough bit reaches still gets its Deep Rough planned (this one passes before and after)."""
import os
import unittest

import numpy as np

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.vector import readfirst as RF


def spindle_tris(n=72, L=4.0, r=0.8, flat=0.6):
    th = np.linspace(0, 2 * np.pi, n, endpoint=False)
    P = lambda x, t: (x, r * np.sin(t), min(r * np.cos(t), flat))
    tris = []
    for i in range(n):
        a, b = th[i], th[(i + 1) % n]
        tris += [*P(0, a), *P(L, a), *P(L, b), *P(0, a), *P(L, b), *P(0, b)]
    return tris


def progs(c, doc):
    return [q for s in c.vector_tree(doc)["setups"] for q in s["programs"]]


class EmptyProgramIsSkippedAndSaid(unittest.TestCase):
    def test_the_tree_says_the_deep_rough_was_skipped_and_why(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new_rotary("Spindle", 3.0, 6.0, date="11-17-2026")
            c.cam_rotary_projection("Spindle", tris=spindle_tris(), strategy="rotary3d")
            ps = progs(c, "Spindle")
            self.assertNotIn("op1/deeprough", [q["id"] for q in ps], "a Deep Rough with nothing to cut is still in the tree")
            self.assertEqual([q["id"] for q in ps], ["op1/rough", "op1/rest", "op1/deep", "op1/main"])
            for q in ps:
                why = q["why"]["deep_rough_tool"]
                self.assertIn("skipped", why.lower(), f"{q['id']}: the tree does not say the Deep Rough was skipped: {why}")
                self.assertIn("nothing to cut", why.lower(), f"{q['id']}: the tree does not say why: {why}")
                self.assertTrue("T47" in why and "T1" in why, f"{q['id']}: the Why line does not name the two bits: {why}")
        finally:
            cleanup(d)

    def test_the_read_first_says_it_too(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new_rotary("Spindle", 3.0, 6.0, date="11-17-2026")
            c.cam_rotary_projection("Spindle", tris=spindle_tris(), strategy="rotary3d")
            tree = c.vector_tree("Spindle")
            state = {p["id"]: dict(masso_min=1.0, audit=dict(gouge_in=0.0, uncut_pct=None)) for s in tree["setups"] for p in s["programs"]}
            out = os.path.join(d, "sheets")
            os.makedirs(out)
            try:
                RF.write(c, "Spindle", tree, state, out)       # (its job-time line builds every program that is not green yet)
            except ValueError as e:
                self.fail(f"the READ FIRST cannot be written at the defaults: {e}")
            rf = open(os.path.join(out, "READ FIRST.md"), encoding="utf-8").read().lower()
            self.assertNotIn("deep rough.nc", rf, "READ FIRST lists a Deep Rough program that has nothing to cut")
            self.assertTrue("skipped" in rf and "nothing to cut" in rf, "READ FIRST does not say the Deep Rough was skipped and why")
        finally:
            cleanup(d)

    def test_the_job_at_the_defaults_is_the_job_with_the_deep_rough_switched_off_by_hand(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new_rotary("Spindle", 3.0, 6.0, date="11-17-2026")
            c.cam_rotary_projection("Spindle", tris=spindle_tris(), strategy="rotary3d")
            auto = {q["id"]: (q["file"], q["tool"], q["inputs_hash"]) for q in progs(c, "Spindle")}
            c.mfg_set("Spindle", "op1", "deep_rough_tool", 0)
            hand = {q["id"]: (q["file"], q["tool"], q["inputs_hash"]) for q in progs(c, "Spindle")}
            self.assertEqual(auto, hand, "at the defaults the programs are not the ones made with the Deep Rough switched off by hand "
                                         "(the only way the job runs today)")
        finally:
            cleanup(d)

    def test_a_part_deeper_than_the_rough_bit_reaches_keeps_its_deep_rough(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new_rotary("Deep", 8.0, 6.0, date="11-17-2026")                       # 4 in to the axis; the part 0.5: 3.5 in deep, T1 reaches 3
            c.cam_rotary_projection("Deep", tris=spindle_tris(r=0.5, flat=0.5), strategy="rotary3d")
            ps = progs(c, "Deep")
            self.assertIn("op1/deeprough", [q["id"] for q in ps], "a part T1 cannot reach to the bottom of lost its Deep Rough")
            self.assertNotIn("skipped", ps[0]["why"]["deep_rough_tool"].lower())
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
