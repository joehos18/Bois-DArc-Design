"""CARD R2d-2 (rotary, 11-18-2026) - RED first: EVERY header comment line of EVERY rotary program at or under 100 characters.

Rowan's rulings on R2d (for Joe): the round job's own SETUP line (116 characters, left long in R2d because FU's test pinned it) wraps like
the others, FU's test amended with this card; and the twist writer's header (cozy/vector/spiral.py: its SETUP line 162 characters) the
same rule. Code lines unchanged: the twist program is compared line for line with the one the unchanged engine (bb7c9f29) writes
(tests/data/rotary_twist_made_by_bb7c9f29/, made by that engine's own spiral.plan / spiral.write with the arguments the spiral test uses)."""
import os
import unittest

import numpy as np

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.vector import spiral as SP
from cozy.vector import workspace as W

TWIST = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "rotary_twist_made_by_bb7c9f29",
                     "twist-t2right REVIEW ONLY, NOT FOR MACHINE.nc")


def lines(path):
    with open(path, encoding="ascii") as fh:
        return fh.read().splitlines()


def header(path):
    out = []
    for ln in lines(path):
        if not ln.startswith("("):
            break
        out.append(ln)
    return out


def rod(n=72, L=4.0, r=0.8):
    th = np.linspace(0, 2 * np.pi, n, endpoint=False)
    P = lambda x, t: (x, r * np.sin(t), r * np.cos(t))
    tris = []
    for i in range(n):
        a, b = th[i], th[(i + 1) % n]
        tris += [*P(0, a), *P(L, a), *P(L, b), *P(0, a), *P(L, b), *P(0, b)]
    return tris


class EveryRotaryHeaderLine(unittest.TestCase):
    def test_a_round_jobs_header_lines_are_100_or_less(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new_rotary("Round", 3.0, 6.0, date="11-17-2026")
            c.cam_rotary_projection("Round", tris=rod(), strategy="rotary3d")
            c.mfg_set("Round", "op1", "deep_rough_tool", 0)
            f = W.generate(c, "Round", "op1/rough", log=lambda *a: None)["file"]
            long_ = [ln for ln in header(f) if len(ln) > 100]
            self.assertEqual(long_, [], f"a round job's header has comment lines over 100 characters: {[len(x) for x in long_]}")
            text = " ".join(x.strip("()").strip() for x in header(f))
            self.assertIn("SETUP: rotary: blank in the 80 mm chuck, tailstock on the right, zero X on the chuck-end face, Z on the centreline", text)
        finally:
            cleanup(d)

    def test_a_twist_programs_header_lines_are_100_or_less_and_its_code_is_the_same(self):
        _, d = temp_engine()
        try:
            passes, _ = SP.plan(1.0, 5.0, 2, 2.0, "right", 0.5, 0.2, 7, profile=None, r0=1.0)
            f = os.path.join(d, "t2right.nc")
            SP.write(f, passes, "T", "Twist", "t", 7, 1.0, 6.0, 150, 20)
            long_ = [ln for ln in header(f) if len(ln) > 100]
            self.assertEqual(long_, [], f"a twist program's header has comment lines over 100 characters: {[len(x) for x in long_]}")
            code = lambda p: [ln for ln in lines(p) if not ln.startswith("(")]
            self.assertEqual(code(f), code(TWIST), "the twist program's code is not the unchanged engine's")
            # TASK_006 named the machine on every program (CLAUDE.md: name Cash / Tango on every CNC file): the twist header now carries
            # the MACHINE line the bb7c9f29 engine did not write. It must be there, once, naming Cash (.nc, Masso) - and with it set aside
            # every other header word is still the unchanged engine's (only line breaks may differ)
            machine = [ln for ln in header(f) if ln.startswith("(MACHINE:")]
            self.assertEqual(machine, ["(MACHINE: Cash - OneFinity Gen 1, Masso G3 - .nc program, NOT for Tango)"],
                             "the twist header must name Cash once")
            self.assertEqual([ln for ln in header(TWIST) if ln.startswith("(MACHINE:")], [], "the golden is the pre-TASK_006 engine's")
            words = lambda hdr: " ".join(x.strip("()").strip() for x in hdr)
            self.assertEqual(words([ln for ln in header(f) if ln not in machine]), words(header(TWIST)),
                             "the twist header's words changed, not only its line breaks (beyond the MACHINE line)")
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
