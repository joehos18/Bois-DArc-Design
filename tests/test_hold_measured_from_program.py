"""T1g (11-18-2026, Rowan's order): whether a part is HELD is judged from what the written program does - in both directions - in ONE
place in sim.audit; nothing trusts a spec's tab count.

THE CAUSE: T1f took "no tabs" from the spec. tests/test_m3_vector.py's test_profile_outside_climb_tabs writes a cut-out WITH 4 tabs and
hands the audit a bare spec: it failed "the part will come loose" while the program's tabs held the part.
THE RULES (a cut that goes through: goes_through of its lowest pass):
  1. The spec names no tabs, the program leaves holding tabs (measured as T1 measures them: at least TAB_MIN_WOOD across the cut and
     TAB_MIN_HEIGHT tall): held - it passes.
  2. The spec CLAIMS tabs, the program leaves none, or tabs too thin or too short to hold by T1's own measure: it fails "the part will
     come loose".
  3. No holding tabs in the program and no hold-down handed over: it fails; a screw into the part, or a VacuDog wholly under it, holds
     it.
  4. The edge: tabs just past T1's holding limit hold; just short of it, they do not.
Wood is cut by test_tabs_hold.py's own writer (the workspace's own tab line, toolpaths.profile, program.write)."""
import shutil
import tempfile
import unittest

from shapely.geometry import box

from cozy.vector import sim
from test_tabs_hold import cut

SQ = box(2, 2, 6, 5)                       # a 4 x 3 plate; the 1/4 in bit T5 leaves (lift - 1/4) of wood on a straight run
DIA = 0.25
LOOSE = "the part will come loose"
SCREW = [dict(type="circle", name="screw 1", x=4.0, y=3.5, r=0.25, floor=0.0)]
VACUDOG = [dict(type="rect", name="VacuDog 1", rect=[2.75, 2.25, 5.25, 4.75], floor=-0.75)]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="t1g_")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def run_cut(self, count, wood, height, claims=None, keepouts=None):
        """a through cut-out written with `count` tabs leaving `wood` across the cut and standing `height` tall; the spec claims
        `claims` tabs (None: it names none)"""
        f, spec = cut(SQ, 5, count, wood + DIA, height, tmp=self.tmp)
        spec.pop("tabs", None)
        if claims:
            spec["tabs"] = dict(count=claims, width=0.375, height=0.125)
        if keepouts is not None:
            spec["keepouts"] = keepouts
        return sim.audit(f, spec)

    def loose(self, a):
        return [x for x in a["fails"] if LOOSE in x]


class TheProgramIsJudged(Base):
    def test_1_spec_names_no_tabs_the_program_holds_it(self):
        a = self.run_cut(4, 0.125, 0.125)
        self.assertTrue(a["pass_"], a["fails"])
        self.assertEqual(self.loose(a), [])

    def test_2_spec_claims_tabs_the_program_leaves_none(self):
        a = self.run_cut(0, 0.125, 0.125, claims=4)
        self.assertFalse(a["pass_"])
        self.assertEqual(len(self.loose(a)), 1, a["fails"])

    def test_2_spec_claims_tabs_the_programs_tabs_are_too_thin_or_too_short(self):
        for what, wood, height in (("too thin", 0.03, 0.125), ("too short", 0.125, 0.03)):
            with self.subTest(what):
                a = self.run_cut(4, wood, height, claims=4)
                self.assertFalse(a["pass_"])
                self.assertEqual(len(self.loose(a)), 1, a["fails"])

    def test_3_no_tabs_and_no_hold_down_fails_a_hold_down_holds_it(self):
        for what, keep, held in (("nothing handed over", None, False), ("an empty list", [], False),
                                 ("a screw into the part", SCREW, True), ("a VacuDog wholly under it", VACUDOG, True)):
            with self.subTest(what):
                a = self.run_cut(0, 0.125, 0.125, keepouts=keep)
                self.assertEqual(not self.loose(a), held, a["fails"])
                self.assertEqual(a["pass_"], held, a["fails"])

    def test_3_the_spec_says_no_tabs_and_the_program_has_none_whatever_it_claims_about_hold_downs_names(self):
        a = self.run_cut(0, 0.125, 0.125, keepouts=[dict(type="circle", name="clamp 1", x=4.0, y=3.5, r=0.75, floor=0.0)])
        self.assertEqual(len(self.loose(a)), 1, a["fails"])


class TheEdge(Base):
    """T1's holding limit: TAB_MIN_WOOD across the cut and TAB_MIN_HEIGHT tall"""
    def test_wood_just_past_the_limit_holds_just_short_does_not(self):
        for wood, held in ((sim.TAB_MIN_WOOD + 0.005, True), (sim.TAB_MIN_WOOD - 0.01, False)):
            with self.subTest(wood=wood):
                a = self.run_cut(4, wood, 0.125)
                self.assertEqual(not self.loose(a), held, a["fails"])

    def test_height_just_past_the_limit_holds_just_short_does_not(self):
        for height, held in ((sim.TAB_MIN_HEIGHT + 0.005, True), (sim.TAB_MIN_HEIGHT - 0.01, False)):
            with self.subTest(height=height):
                a = self.run_cut(4, 0.125, height)
                self.assertEqual(not self.loose(a), held, a["fails"])


if __name__ == "__main__":
    unittest.main()
