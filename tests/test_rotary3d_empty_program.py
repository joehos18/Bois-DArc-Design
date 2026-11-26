"""RED (proposal, R3 rung 11-17-2026): a Rotary 3D job left at the helper's OWN defaults must not be stopped by a program that has
nothing to cut.

Found on Joe's Queen Anne R3 leg (17-1/4 in, the rotary): with every default (rough T1, deep rough T47, rest T2, deep finish T29,
detail T7) Generate writes the Rough, then stops at the Deep Rough with "op1/deeprough: the op made no toolpath" - T1's 3 in flute
already reaches everything, so T47 has no wood to take - and "one piece at a time" then blocks the Rest Rough, the Deep Finish and the
Detail Finish. The job only goes on after somebody sets deep_rough_tool to 0 by hand (the 11-12 run did; Lauren 11-17 run B did; the
R3 helper 11-17 did). The window user is told nothing about that.

What this test asks for (how is the engine owner's call, not this test's): every program the plan lists for a rotary3d op at the
helper's defaults can be built - so an optional program with nothing to cut is either not planned (the Turned Profile already does
that for its rest rough: "no rest rough: T2 would take only ...") or is passed over with a plain note, never a red light that blocks
the programs after it.

Today: FAILS on the deep rough alone ("op1/deeprough (T47): op1/deeprough: the op made no toolpath"); the rough, the rest rough and
both finishes of this spindle build. No engine file is changed by this test."""
import math
import unittest

import numpy as np

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.vector import workspace as W


def spindle_tris(n=72, L=4.0):
    """a 1.6 spindle with a key flat (the shape tests/test_cam_checklist_d.py test_13 projects), along X"""
    th = np.linspace(0, 2 * np.pi, n, endpoint=False)
    P = lambda x, t: (x, 0.8 * np.sin(t), min(0.8 * np.cos(t), 0.6))
    tris = []
    for i in range(n):
        a, b = th[i], th[(i + 1) % n]
        tris += [*P(0, a), *P(L, a), *P(L, b), *P(0, a), *P(L, b), *P(0, b)]
    return tris


class Rotary3dOptionalProgramWithNothingToCut(unittest.TestCase):
    def test_every_program_planned_at_the_helpers_defaults_can_be_built(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new_rotary("Spindle", 3.0, 6.0, date="11-17-2026")
            r = c.cam_rotary_projection("Spindle", tris=spindle_tris(), strategy="rotary3d")
            self.assertEqual(r["op"], "op1")
            s = W.plan(c, "Spindle")["setups"][0]
            self.assertIn("op1/rough", [p["id"] for p in s["programs"]])
            stopped = []
            for p in s["programs"]:
                try:
                    segs, _ = W.build(p, s)
                    self.assertTrue(len(segs) > 0, p["id"])
                except ValueError as e:
                    stopped.append(f"{p['id']} (T{p['tool']}): {e}")
            self.assertEqual(stopped, [], "programs the plan lists at the helper's defaults that cannot be built - each one turns the "
                                          "job red and blocks every program after it: " + "; ".join(stopped))
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
