"""T91 - the relief job's FINISH tool must be a real choice.

The cam setup path (cozy/cam/relief_nc.make_part_programs) used to hardcode T7 (1/4 ball)
for the F program. This test proves the chosen finish tool (T8 tapered ball) is carried into
the F program: title, TOOL line, and the drop-cutter tip depths match T8, not T7.

RED before the patch: make_part_programs has no finish_tool argument (TypeError).
GREEN after: F program names T8 and its tip path rides the T8 profile.

Test-only lock in a Dory lane copy. Nothing applied to a shared repo.
"""
import os
import re
import tempfile
import unittest

import numpy as np
from shapely.geometry import box as sbox

from cozy.cam import relief_nc as rn

RES = 0.02
N = 120


def valley():
    """a smooth valley 0.30 in wide, 0.30 deep, along Y - T7 and T8 differ measurably at the floor"""
    yy, xx = np.mgrid[0:N, 0:N] * RES
    u = (xx - 1.2) / 0.10
    z = -0.30 * np.clip(1.0 - u * u, 0.0, 1.0)
    return z.astype(np.float64)


def min_g1_z(path, xmin, xmax, ymin, ymax):
    """lowest G1 Z among points inside the part; program coords are local + MARGIN"""
    lo = None
    x = y = 0.0
    with open(path) as f:
        for line in f:
            if not line.startswith("G1"):
                continue
            mx = re.search(r"X(-?\d+(?:\.\d+)?)", line)
            my = re.search(r"Y(-?\d+(?:\.\d+)?)", line)
            mz = re.search(r"Z(-?\d+(?:\.\d+)?)", line)
            if mx: x = float(mx.group(1))
            if my: y = float(my.group(1))
            if not mz:
                continue
            z = float(mz.group(1))
            if xmin <= x <= xmax and ymin <= y <= ymax:
                lo = z if lo is None else min(lo, z)
    return lo


class ReliefFinishToolChoice(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="t91_")
        self.z = valley()
        w = (N - 1) * RES
        self.w = w
        self.part = rn.Part("valley", self.z, w, w, 0.30, res=RES, outline=sbox(0, 0, w, w))
        S, inside, _xs, _ys = self.part.grid(0.01)
        self.drop7 = float(rn.drop(S, 7, 0.01)[inside].min())
        self.drop8 = float(rn.drop(S, 8, 0.01)[inside].min())

    def tearDown(self):
        import shutil
        shutil.rmtree(self.d, ignore_errors=True)

    def _run(self, finish_tool):
        paths, rep = rn.make_part_programs(
            self.part, "T91-", "T91 VALLEY", "1 test", "test fixture",
            carve_floor=None, out_dir=self.d, detail=False, cut_out=False,
            finish_tool=finish_tool)
        f = [p for p in paths if os.path.basename(p).endswith("-F.nc")][0]
        return f, rep

    def test_finish_tool_8_is_carried_into_the_F_program(self):
        # the fixture must make T7 and T8 differ at the floor
        self.assertGreater(self.drop7 - self.drop8, 0.03,
                           "fixture must make T7/T8 differ (T7 %.4f, T8 %.4f)" % (self.drop7, self.drop8))
        f, rep = self._run(8)
        head = " ".join(open(f).read().splitlines()[:8])
        self.assertIn("FINISH T8", head, "F program title must name T8, got: %s" % head)
        self.assertIn("TOOL T8", head, "F program TOOL line must name T8, got: %s" % head)
        self.assertEqual(rep.get("finish_tool"), 8, "info must report the chosen finish tool")
        tip = min_g1_z(f, rn.MARGIN, rn.MARGIN + self.w, rn.MARGIN, rn.MARGIN + self.w)
        self.assertLess(abs(tip - self.drop8), 0.02,
                        "T8 tip %.4f must match the T8 drop-cutter depth %.4f" % (tip, self.drop8))
        self.assertGreater(abs(tip - self.drop7), 0.03,
                           "T8 tip %.4f must NOT sit at the T7 depth %.4f" % (tip, self.drop7))

    def test_default_finish_is_still_t7(self):
        f, rep = self._run(7)
        head = " ".join(open(f).read().splitlines()[:8])
        self.assertIn("FINISH T7", head)
        self.assertIn("TOOL T7", head)
        self.assertEqual(rep.get("finish_tool"), 7)


if __name__ == "__main__":
    unittest.main(verbosity=2)
