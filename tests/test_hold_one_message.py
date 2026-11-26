"""T1g-2 (11-18-2026, Rowan's order): one decision (sim.loose_parts), ONE message.

THE CAUSE: T1g said the same decision twice when tabs were claimed - judge_tabs' "TABS DO NOT HOLD ..." and, beside it, "PART CUT
LOOSE ..." - and T1's tests (exactly one tab failure, nothing else) went red.
THE RULES:
  * Tabs claimed and not holding: exactly ONE failure line - judge_tabs', whose verdict comes from loose_parts; for one part it says
    "the part will come loose on the last passes" (T1b's plural, "the parts come loose on the last passes", is unchanged).
  * No tabs claimed and the part not held: exactly ONE failure line - "PART CUT LOOSE ... the part will come loose ..."."""
import shutil
import tempfile
import unittest

from shapely.geometry import box

from cozy.vector import sim
from test_tabs_hold import cut

SQ = box(2, 2, 6, 5)


class OneMessage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="t1g2_")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def audit(self, count, lift, height, claims):
        f, spec = cut(SQ, 5, count, lift, height, tmp=self.tmp)
        spec.pop("tabs", None)
        if claims:
            spec["tabs"] = dict(count=claims, width=lift if count else 0.375, height=0.125)
        return sim.audit(f, spec)

    def test_claimed_tabs_that_do_not_hold_give_exactly_one_failure_line(self):
        for what, count, lift, height in (("none in the program", 0, 0.375, 0.125), ("too thin", 4, 0.28, 0.125),
                                          ("too short", 4, 0.375, 0.03), ("no wood at all", 4, 0.25, 0.125)):
            with self.subTest(what):
                a = self.audit(count, lift, height, claims=4)
                self.assertFalse(a["pass_"])
                self.assertEqual(len(a["fails"]), 1, a["fails"])
                self.assertIn("TABS DO NOT HOLD", a["fails"][0])
                self.assertIn("the part will come loose on the last passes", a["fails"][0])
                self.assertNotIn("PART CUT LOOSE", a["fails"][0])

    def test_no_tabs_claimed_and_not_held_gives_exactly_one_failure_line(self):
        a = self.audit(0, 0.375, 0.125, claims=None)
        self.assertEqual(len(a["fails"]), 1, a["fails"])
        self.assertIn("PART CUT LOOSE", a["fails"][0])
        self.assertIn("the part will come loose", a["fails"][0])


if __name__ == "__main__":
    unittest.main()
