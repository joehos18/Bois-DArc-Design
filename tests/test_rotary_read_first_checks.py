"""CARD RF (rotary, 11-17-2026) - RED first: the published READ FIRST says what the rotary checks really did on the job.

Found by the independent check of R1 to R4 (verify-cards-rotary-1117, CHECK 4 and FIX 5): R1 wrote ONE fixed sentence for a rotary job,
"NOT checked on a rotary job: wood left uncut, bit load, plunge depth, table turns made with the bit low ..." - true with R1 alone,
untrue the moment R2 and R3 are in: on the block job published with all four, the check had measured the load (0.1151 of 0.125),
counted the plunges and tested 45 + 148 + 102 + 153 turns, and the sheet said none of it was checked. Without R1 the flat sentence said
"CozyCheck (... bit load, plunges ...)" under "Every program passed" - plunges PASSED, where they were only warned of.

What these tests ask: the READ FIRST's sentence is built from what each program's check RECORDED it did, so it
  * names the bit load as measured, with the figures the check reported, when it was measured - and never says "NOT checked: bit load";
  * says plunges were WARNED of, not refused, with their count, when the check warned of any - never that plunges passed;
  * gives the table turns tested and that none went through wood;
  * and for a program whose record says nothing of a check (one checked by an older engine), names that check under NOT checked.
Through Generate and Publish (CALL 70) on a block job and a round job made here; the figures are read from each program's own check
report (own_rotary/cozycheck_report.json in its run folder), not from the code that writes the words."""
import glob
import json
import os
import re
import unittest

import numpy as np

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.vector import readfirst as RF
from cozy.vector import workspace as W


def rod(n=72, L=3.0, r=0.8, dy=0.15, dz=-0.1):
    th = np.linspace(0, 2 * np.pi, n, endpoint=False)
    P = lambda x, t: (x, dy + r * np.sin(t), dz + r * np.cos(t))
    tris = []
    for i in range(n):
        a, b = th[i], th[(i + 1) % n]
        tris += [*P(0, a), *P(L, a), *P(L, b), *P(0, a), *P(L, b), *P(0, b)]
    return tris


def reports(c, doc):
    """each program's own check report (what run_rotary wrote), by program id"""
    st = W.load_state(c, doc)
    out = {}
    for pid, rec in st.items():
        f = os.path.join(rec["folder"], "own_rotary", "cozycheck_report.json")
        out[pid] = json.load(open(f, encoding="utf-8"))["programs"][-1]
    return out


def checked_paragraph(rf):
    return next(ln for ln in rf.splitlines() if "Every program passed" in ln)


class ReadFirstSaysWhatWasChecked(unittest.TestCase):
    def test_a_published_block_job_says_what_its_checks_did(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new_rotary("Block", 3.5, 4.0, date="11-17-2026")
            c.cam_rotary_projection("Block", tris=rod(), strategy="rotary3d", blank="block")
            c.mfg_set("Block", "op1", "deep_rough_tool", 0)
            W.generate_all(c, "Block", log=lambda *a: None)
            t = W.tree(c, "Block")
            self.assertTrue(t["all_green"], [(q["id"], q["status"]) for s in t["setups"] for q in s["programs"]])
            dest = os.path.join(d, "pub - REVIEW ONLY, NOT FOR MACHINE", "NC")
            W.publish(c, "Block", dest)
            rf = open(os.path.join(os.path.dirname(dest), "READ FIRST.md"), encoding="utf-8").read()
            para = checked_paragraph(rf)
            low = para.lower()
            rep = reports(c, "Block")
            nots = low.split("not checked", 1)[1] if "not checked" in low else ""
            # bit load: measured on every program -> said, with the figure the check reported for each bit
            self.assertTrue(all(r.get("max_load_in2") is not None for r in rep.values()))
            self.assertNotIn("bit load", nots, f"the READ FIRST says the bit load was NOT checked - the check measured it: {para}")
            for r in rep.values():
                self.assertIn(f"T{r['tool']} {r['max_load_in2']:.4f}", para, f"the bit load the check measured for T{r['tool']} is not said: {para}")
            # plunges: warned of -> said as warned, never inside what passed
            n = sum(r.get("deep_plunges") or 0 for r in rep.values())
            passed = para.split("**Warned of", 1)[0] if "**Warned of" in para else para.split("**NOT checked", 1)[0]
            if n:
                self.assertNotIn("plunge", passed.lower(), f"plunges are among what PASSED, but {n} were only warned of: {para}")
                self.assertRegex(para, rf"\b{n} plunge", f"the READ FIRST does not say {n} plunges were warned of: {para}")
                self.assertIn("warned", low)
            self.assertNotIn("plunge depth", nots, f"the READ FIRST says plunge depth was NOT checked - the check measured it: {para}")
            # table turns: tested -> the count, none through wood
            turns = sum(r.get("table_turns") or 0 for r in rep.values())
            self.assertGreater(turns, 0)
            self.assertNotIn("table turns", nots, f"the READ FIRST says the table turns were NOT tested - the check tested them: {para}")
            self.assertRegex(para, rf"\b{turns}\b", f"the READ FIRST does not give the {turns} table turns the check tested: {para}")
            # still NOT checked: what no check does
            for w in ("wood left uncut", "collet", "chuck and tailstock", "machine travel"):
                self.assertIn(w, nots, f"'{w}' is not under NOT checked: {para}")
        finally:
            cleanup(d)

    def test_a_program_whose_record_says_nothing_of_a_check_is_named_under_not_checked(self):
        """(a program checked by an older engine records nothing of load, plunges or turns: the sheet must not claim them for it)"""
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new_rotary("Round", 3.0, 6.0, date="11-17-2026")
            c.cam_rotary_projection("Round", tris=rod(L=4.0, dy=0.0, dz=0.0), strategy="rotary3d")
            c.mfg_set("Round", "op1", "deep_rough_tool", 0)
            tree = c.vector_tree("Round")
            state = {p["id"]: dict(masso_min=1.0, audit=dict(gouge_in=0.0, uncut_pct=None)) for s in tree["setups"] for p in s["programs"]}
            out = os.path.join(d, "sheets")
            os.makedirs(out)
            RF.write(c, "Round", tree, state, out)
            para = checked_paragraph(open(os.path.join(out, "READ FIRST.md"), encoding="utf-8").read())
            nots = para.lower().split("not checked", 1)[1]
            for w in ("bit load", "plunge", "table turns"):
                self.assertIn(w, nots, f"no record says {w} was checked, and the sheet does not name it under NOT checked: {para}")
            self.assertNotIn("measured", para.lower().split("not checked", 1)[0])
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
