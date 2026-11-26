"""The ONE Fusion-comparison simulator (cozy.cam.accuracy, merged from R2's harness + M3's refsim): Fusion-style programs (header tool
table, N numbers, G2/G3 with I/J, helical Z), exact stamping of a ball, several programs in order, sections + time, design numbers."""
import math
import os
import tempfile
import unittest

import numpy as np

import common  # noqa: F401
from cozy.cam import accuracy as A
from cozy.vector import refsim

PROG = """(CH99)
(T4 D=0.25 CR=0.125 - ZMIN=-0.1 - BALL END MILL)
(T5 D=0.1174 CR=0.0625 TAPER=3.6DEG - ZMIN=-0.1 - TAPERED MILL)
N10 G90 G94 G17
N20 G20
(TEST - RING T4)
N35 T4 M6
N45 S18000 M3
N55 G54
N65 G0 X3. Y2.
N70 Z0.1
N80 G1 Z-0.1 F30.
N85 G3 X3. Y2. I-1. J0. F60.
N90 G0 Z0.5
(TEST - HELIX T5)
N95 T5 M6
N100 G0 X1. Y4.
N105 G1 Z0. F30.
N110 G2 X1. Y4. Z-0.05 I0.5 J0. F40.
N115 G0 Z0.5
N120 M30
"""
STOCK = dict(rect=[0, 0, 5, 6], top=0.0, bottom=-0.75)


class OneSimulator(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        self.p = os.path.join(d, "t.nc")
        with open(self.p, "w") as f:
            f.write(PROG)

    def test_ring_helix_exact_ball(self):
        X, Y, S, inside = A.simulate(self.p, STOCK, 0.01, pad=0.0)

        def at(x, y):
            return float(S[int(round(y / 0.01)), int(round(x / 0.01))])
        self.assertAlmostEqual(at(1.0, 2.0), -0.1, 4)                            # on the ring (centre 2,2 r 1): the ball bottom
        self.assertAlmostEqual(at(2.0, 3.0), -0.1, 4)
        self.assertAlmostEqual(at(2.0, 2.0), 0.0, 6)                             # the ring's middle is untouched
        self.assertAlmostEqual(at(1.0 + 0.1, 2.0), -0.1 + 0.125 - math.sqrt(0.125 ** 2 - 0.1 ** 2), 4)   # the ball's wall, exact
        self.assertAlmostEqual(at(1.5, 4.5), -0.05 * 0.25, 2)                    # the helix is a quarter of the way down at 90 deg (CW)

    def test_sections_time_and_programs_in_order(self):
        secs = A.section_minutes(self.p)
        self.assertIn("RING T4", secs)
        self.assertIn("HELIX T5", secs)
        self.assertGreater(secs["RING T4"], 2 * math.pi / 60 * 0.9)              # 6.28 in at 60 ipm: about 0.1 min
        S1, xs, ys = refsim.cut([self.p], STOCK["rect"], 0.01)
        S2, _, _ = refsim.cut([self.p, self.p], STOCK["rect"], 0.01)
        self.assertTrue(np.allclose(S1, S2))                                     # cutting the same program twice changes nothing

    def test_design_numbers(self):
        T = lambda X, Y: np.zeros_like(X)                                         # noqa: E731  (a flat design at the top)
        c = A.compare(self.p, self.p, STOCK, res=0.01, tol=0.002, target=T)
        self.assertEqual(c["max_dev"], 0.0)
        self.assertAlmostEqual(c["design_ours_gouge"], 0.1, 3)                   # the ring cut 0.1 below a flat design
        self.assertEqual(c["design_ours_gouge"], c["design_fusion_gouge"])

    def test_v_bit_from_the_vector_table(self):
        t = A.catalog_tool(25)                                                   # CozyCheck does not know the V-bit
        self.assertAlmostEqual(float(t.height(0.1)), 0.1, 9)                     # 90 deg: height = radius


if __name__ == "__main__":
    unittest.main()
