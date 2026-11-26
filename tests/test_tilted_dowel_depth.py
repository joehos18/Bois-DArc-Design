"""L27 (Esme 11-03 ruling 1b): a THROUGH dowel with no depth is refused with the checks' own words, the same as the Rust port
(cozy-curved tilted_leaf), not a bare KeyError 'depth'."""
import unittest

from common import cleanup, temp_engine
from cozy.core.api import Cozy

MSG = "part: no way to cut this joint on the leaf passes the checks - missing or nonfinite depth"


class DowelDepth(unittest.TestCase):
    def test_through_dowel_without_depth_is_refused_in_words(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rusty", eng)
            with self.assertRaises(ValueError) as cm:
                c.tilted_leaf_solve(12, 4, 0.75, kind="dowel", dia=0.25, through=True)
            self.assertEqual(str(cm.exception), MSG)
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
