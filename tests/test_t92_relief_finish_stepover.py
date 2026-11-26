"""T92 - the relief FINISH stepover must depend on the finish tool.

T91 made the relief F program's finish tool a real choice (T7 1/4 ball default, T8/T9
tapered ball selectable). But the F program kept a hardcoded stepover of 0.05 in for every
tool, so a tapered-ball (T8) finish on the bull plaque left uncut 3.13% and the audit's
`pass` was FALSE (T91 summary.json). A tapered ball has a much smaller tip; it needs a finer
stepover. This test locks the rule: T7 stays 0.05 in, T8/T9 use 0.025 in (the value the D
detail pass already uses).

RED before the patch: make_part_programs reports no finish_stepover and the T8 F title
still says "stepover 0.05" (KeyError / wrong stepover).
GREEN after: T7 -> 0.05, T8 -> 0.025, and the T8 finish has more rows than the T7 finish.

Test-only lock in a Dory lane copy. Nothing applied to a shared repo.
"""
import os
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


class ReliefFinishStepover(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="t92_")
        self.z = valley()
        w = (N - 1) * RES
        self.w = w
        self.part = rn.Part("valley", self.z, w, w, 0.30, res=RES, outline=sbox(0, 0, w, w))

    def tearDown(self):
        import shutil
        shutil.rmtree(self.d, ignore_errors=True)

    def _run(self, finish_tool):
        paths, rep = rn.make_part_programs(
            self.part, "T92-", "T92 VALLEY", "1 test", "test fixture",
            carve_floor=None, out_dir=self.d, detail=False, cut_out=False,
            finish_tool=finish_tool)
        f = [p for p in paths if os.path.basename(p).endswith("-F.nc")][0]
        return f, rep

    def test_t7_finish_stepover_is_0_05(self):
        f, rep = self._run(7)
        head = " ".join(open(f).read().splitlines()[:8])
        self.assertEqual(rep.get("finish_stepover"), 0.05, "T7 finish stepover must be 0.05")
        self.assertIn("stepover 0.05", head, "T7 F title must state 0.05, got: %s" % head)

    def test_t8_finish_stepover_is_finer_than_t7(self):
        f7, rep7 = self._run(7)
        f8, rep8 = self._run(8)
        head8 = " ".join(open(f8).read().splitlines()[:8])
        self.assertEqual(rep8.get("finish_stepover"), 0.025,
                         "T8 finish stepover must be 0.025, got %r" % rep8.get("finish_stepover"))
        self.assertIn("stepover 0.025", head8, "T8 F title must state 0.025, got: %s" % head8)
        # a finer stepover crosses the part in more raster rows
        self.assertGreater(rep8.get("finish_rows", 0), rep7.get("finish_rows", 0),
                           "a 0.025 stepover must make more finish rows than 0.05 "
                           "(T7 %s, T8 %s)" % (rep7.get("finish_rows"), rep8.get("finish_rows")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
