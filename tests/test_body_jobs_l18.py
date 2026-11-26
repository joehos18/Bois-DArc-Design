"""Review L18 (Rowan 10-29): a part whose blank is past the bed is refused with the bed message - the one error Send lists
as that part's block instead of stopping every part's CAM - and nothing is saved or locked for it."""
import unittest

from common import cleanup, temp_engine
from cozy.cam import body_jobs as BJ
from cozy.core.api import Cozy


class BedPerPart(unittest.TestCase):
    def test_a_blank_past_the_bed_is_the_one_refusal_that_blocks_a_single_part(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            top = dict(doc="Bench Top", kind="flat", blank=[49.74, 15.0, 1.5], material="pine", part="top", note="", objects=[], ops=[])
            with self.assertRaises(ValueError) as e:
                BJ._materialize(c, top, "key", "10-29-2026", lambda *_: None)
            self.assertTrue(BJ.bed_refused(e.exception), str(e.exception))
            self.assertIn("tile_plan", str(e.exception))
            self.assertFalse(c.store.exists("Bench Top"), "nothing saved for the refused part")
            self.assertFalse(BJ.bed_refused(ValueError("missing number w")), "other errors still stop the run")
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
