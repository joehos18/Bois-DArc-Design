"""Phase 2 (R4): after Rough/Finish, a tapered-ball relief pass cuts at depth in one pass
instead of stepping down 0.4 * dia (25 z-layers for T9 1/16 tapered ball).
When no rough ran (shallow relief, needs_rough=False), stepped safety is preserved."""
import unittest
import numpy as np
from shapely.geometry import box as sbox

from cozy.vector import bits as B
from cozy.vector import relief_cam as RC


class TestR4TaperedBallSinglePass(unittest.TestCase):
    def _plaque(self):
        # 2x2 in relief, 0.35 in deep dome
        res = 0.02
        xs = np.arange(0.0, 2.0 + res, res)
        ys = np.arange(0.0, 2.0 + res, res)
        X, Y = np.meshgrid(xs, ys)
        r = np.hypot(X - 1.0, Y - 1.0)
        Z = np.clip(-0.35 + 0.30 * np.cos(np.minimum(r / 0.8, 1.0) * (np.pi / 2.0)), -0.35, -0.05)
        bnd = sbox(0.0, 0.0, 2.0, 2.0)
        return Z, 0.0, 0.0, res, bnd

    def test_single_pass_has_dramatically_fewer_segments_than_stepped(self):
        Z, x0, y0, res, bnd = self._plaque()
        tool = 9  # 1/16 tapered ball
        self.assertEqual(B.bit(tool)["shape"], "tapered_ball")
        top = RC.after(Z, x0, y0, res, bnd, 2, 0.02)  # roughed with T2 1/4 flat
        stepped, _ = RC.finish(Z, x0, y0, res, bnd, tool, 0.0, 0.05, 90.0, 15.0,
                               top=top, step=0.4 * B.bit(tool)["dia"], cross=False, rest=0.004)
        single, _ = RC.finish(Z, x0, y0, res, bnd, tool, 0.0, 0.05, 90.0, 15.0,
                              top=top, step=None, cross=False, rest=0.004)
        self.assertGreater(len(single), 0, "single-pass finish must still emit cutting segments")
        self.assertLess(len(single), len(stepped),
                        f"single-pass ({len(single)}) should emit fewer segments than 0.4*dia stepped ({len(stepped)})")


if __name__ == "__main__":
    unittest.main()
