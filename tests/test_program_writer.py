"""The Masso program writer (cozy/vector/program.py): a coordinate change under 5e-5 is not written - and must not be forgotten either
(10-19: many tiny steps on a long gentle slope were all dropped, so a 0.03 in slope came out flat)."""
import re
import unittest

import numpy as np

import common  # noqa: F401  (puts the engine on the path)
from cozy.vector import program as PG


class Writer(unittest.TestCase):
    def test_tiny_steps_add_up_instead_of_vanishing(self):
        P = np.c_[np.linspace(0, 10, 1001), np.zeros(1001), -np.arange(1001) * 3e-5]   # each step 3e-5: under the write threshold
        lines = PG.body([dict(pts=P, feed=100, plunge=30)])
        zs = [float(m.group(1)) for ln in lines if ln.startswith("G1") for m in [re.search(r"Z(-?\d+\.\d+)", ln)] if m]
        self.assertAlmostEqual(zs[-1], -0.03, 4)
        self.assertGreater(len(zs), 10)                                   # written about every second step, not once at the end


if __name__ == "__main__":
    unittest.main()
