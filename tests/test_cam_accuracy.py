"""Plan 7g: the Fusion-vs-Cozy comparison harness - arcs followed, tool shapes from the header, differences found."""
import math
import os
import tempfile
import unittest

from common import cleanup

from cozy.cam import accuracy as acc

HEAD = "(T14 D=0.25 CR=0. - ZMIN=-0.2 - FLAT END MILL)\nG90 G94 G17\nG20\nT14 M6\nS18000 M3\nG54\n"
STOCK = dict(rect=[0, 0, 4, 4], top=0.0, bottom=-0.75)


def write(d, name, body):
    p = os.path.join(d, name)
    open(p, "w").write(HEAD + body + "M5\nM30\n")
    return p


class Harness(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="cozy_acc_")

    def tearDown(self):
        cleanup(self.d)

    def test_an_arc_equals_its_chords(self):
        arc = write(self.d, "arc.nc", "G0 X3. Y2. Z0.1\nG1 Z-0.2 F30.\nG2 X3. Y2. I-1. J0. F60.\nG0 Z0.5\n")
        n = 720
        pts = "".join(f"X{2 + math.cos(-2 * math.pi * k / n):.6f} Y{2 + math.sin(-2 * math.pi * k / n):.6f}\n" for k in range(1, n + 1))
        chords = write(self.d, "chords.nc", "G0 X3. Y2. Z0.1\nG1 Z-0.2 F30.\nG1 " + pts.replace("\nX", "\nG1 X") + "G0 Z0.5\n")
        c = acc.compare(arc, chords, STOCK, res=0.002)
        self.assertLessEqual(c["max_dev"], 0.0005)                 # same groove (a rim cell may differ by a sliver)
        _, _, S, inside = acc.simulate(arc, STOCK, 0.005)
        self.assertAlmostEqual(float(S[inside].min()), -0.2, 6)   # the groove bottom

    def test_a_program_matches_itself_and_a_deeper_one_is_caught(self):
        a = write(self.d, "a.nc", "G0 X0.5 Y1. Z0.1\nG1 Z-0.1 F30.\nG1 X3.5 F60.\nG0 Z0.5\n")
        b = write(self.d, "b.nc", "G0 X0.5 Y1. Z0.1\nG1 Z-0.103 F30.\nG1 X3.5 F60.\nG0 Z0.5\n")
        same = acc.compare(a, a, STOCK, res=0.002)
        self.assertEqual((same["max_dev"], same["ours_deeper"], same["ours_left"]), (0.0, 0, 0))
        self.assertTrue(same["pass"])
        c = acc.compare(a, b, STOCK, res=0.002)
        self.assertAlmostEqual(c["max_dev"], 0.003, 5)
        self.assertGreater(c["ours_deeper"], 0)
        self.assertFalse(c["pass"])

    def test_tool_shapes_from_a_fusion_header(self):
        p = write(self.d, "t.nc", "")
        open(p, "a").write("(T4 D=0.25 CR=0.125 - ZMIN=-0.2 - BALL END MILL)\n(T5 D=0.1174 CR=0.0625 TAPER=3.6DEG - ZMIN=-0.2 - TAPERED MILL)\n")
        t = acc.header_tools(p)
        self.assertAlmostEqual(float(t[4].height(0.125)), 0.125, 9)          # ball: the rim is one radius up
        self.assertAlmostEqual(float(t[14].height(0.1)), 0.0, 9)             # flat bottom
        self.assertTrue(math.isinf(float(t[14].height(0.2))))
        self.assertLess(float(t[5].height(0.0)), 1e-12)                      # tapered ball: tip at 0, rising
        self.assertGreater(float(t[5].height(0.1)), float(t[5].height(0.06)))


if __name__ == "__main__":
    unittest.main()
