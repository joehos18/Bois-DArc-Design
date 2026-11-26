"""T1d (11-18-2026), on top of T1c: one source for "goes through", and the two rules T1c left untested.

THE CAUSE (4): the Why line of a cut ON the line decided "goes through" from the depth TYPED, while the own audit decides it from the
program written - where a depth offset (z_offset) has moved every pass. A 0.7 in cut with a -0.06 offset goes through (the audit
fails it: the inside piece comes loose) while its Why line said "this cut does not go through, so nothing comes loose"; a through cut
lifted +0.1 does not go through while its Why line said the audit fails it.
THE RULES:
  * ONE through-cut decision: the bit's tip at or below the blank's bottom (sim.goes_through). The audit asks it of every move it
    reads; the Why line asks it of the lowest pass the program will have - the depth with the depth offset taken in, the way the
    offset is applied to the passes.
  * (5) A cut round parts closer than the bit that does NOT go through is not refused as "not cut apart" - with tabs placed on it
    (typed on a part-depth cut, or a through cut lifted by a depth offset).
  * (5) A tab within 0.004 in of what was typed reads "as typed"; one 0.008 in short reads LESS - on its width and on its height.
Wood is measured by test_tabs_hold.py's grid (no audit code)."""
import os
import unittest

from shapely.geometry import box

from cozy.vector import sim
from test_tabs_hold import cut, m_read
from test_tabs_hold_more import Jobs

ON_FAILS = "the own audit fails it"
ON_NOT = "this cut does not go through, so nothing comes loose"


class OneSourceForThrough(Jobs):
    # (depth typed, depth offset, goes through?) in a 3/4 in blank; the through floor is 0.785 (0.035 into the spoilboard)
    CASES = ((None, None, True), ("1/4", None, False), (0.7, -0.06, True), (0.7, -0.05, True), (0.7, -0.04, False),
             (None, 0.1, False), (None, 0.03, True), (0.75, None, True))

    def on_line(self, depth, off):
        doc = self.name("Line")
        self.c.vector_new(doc, 8, 6, 0.75, date="11-18-2026")
        self.c.vector_add_shape(doc, "rect", id="b", x0=2, y0=2, x1=6, y1=4)
        kw = dict(side="on", tool=5, tabs=4, label="Line")
        if depth is not None:
            kw["depth"] = depth
        if off is not None:
            kw["z_offset"] = off
        self.c.vector_add_op(doc, "profile", ["b"], **kw)
        return doc

    def test_the_why_line_and_the_audit_read_the_same_through_cut(self):
        for depth, off, through in self.CASES:
            with self.subTest(depth=depth, z_offset=off):
                doc = self.on_line(depth, off)
                why = self.progs(doc)["Line"]["why"]["tabs"]
                f, spec, p, s, a = self.written(doc)
                lowest = min(z for g, x, y, z in m_read(f) if g == 1 and z is not None)
                self.assertEqual(lowest <= -0.75 + 1e-6, through, lowest)               # my reading: the program goes through, or not
                self.assertEqual(a["tabs"]["cut_through"], through)                     # the audit reads it so
                self.assertEqual(ON_FAILS in why, through, why)                         # and the Why line says the same
                self.assertEqual(ON_NOT in why, not through, why)
                self.assertEqual(a["pass_"], not through, a["fails"])
                self.assertIs(sim.goes_through(lowest, 0.75), through)                  # one rule, asked of the lowest pass

    def test_the_decision_is_one_rule(self):
        for z, want in ((-0.75, True), (-0.7499995, True), (-0.7499, False), (-0.785, True), (-0.25, False)):
            with self.subTest(z=z):
                self.assertIs(sim.goes_through(z, 0.75), want)


class CloseButNotThrough(Jobs):
    def pair(self, gap, **op):
        doc = self.name(f"Close shallow {gap:g}")
        self.c.vector_new(doc, 12, 6, 0.75, date="11-18-2026")
        self.c.vector_add_shape(doc, "vectors", id="two", vectors=[dict(closed=True, pts=[[1, 1], [4, 1], [4, 4], [1, 4]]),
                                                                  dict(closed=True, pts=[[4 + gap, 1], [7 + gap, 1], [7 + gap, 4], [4 + gap, 4]])])
        self.c.vector_add_op(doc, "profile", ["two"], tool=5, **op)
        return doc

    def test_parts_closer_than_the_bit_cut_part_depth_with_tabs_are_not_refused(self):
        for gap, op in ((0.20, dict(depth="1/4", tabs=4)), (0.24, dict(depth="1/2", tabs=4)), (0.20, dict(z_offset=0.1))):
            with self.subTest(gap=gap, **op):
                f, spec, p, s, a = self.written(self.pair(gap, **op))
                self.assertTrue(spec.get("tabs"), "the check must run: tabs are placed")
                t = a["tabs"]
                self.assertFalse(t["cut_through"])
                self.assertEqual(t["parts_on_one_ring"], 0)
                self.assertFalse([x for x in a["fails"] if "PARTS NOT CUT APART" in x or "TABS" in x], a["fails"])

    def test_the_same_parts_cut_through_are_still_refused(self):
        f, spec, p, s, a = self.written(self.pair(0.20))
        self.assertTrue([x for x in a["fails"] if "PARTS NOT CUT APART" in x])


class AsTypedTolerance(unittest.TestCase):
    """a 4 x 3 plate, 4 tabs of 3/8 in WOOD typed (tab_width_is_wood), the 1/4 in bit: the lift is made short by a few thousandths"""
    def run_one(self, short_w=0.0, short_h=0.0):
        W_, H_, dia = 0.375, 0.125, 0.25
        f, spec = cut(box(2, 2, 6, 5), 5, 4, W_ + dia - short_w, H_ - short_h)
        spec["tabs"] = dict(count=4, width=W_, height=H_, width_is="wood")
        return sim.audit(f, spec)["tabs"]

    def test_within_the_tolerance_reads_as_typed(self):
        for sw, sh in ((0.002, 0.0), (0.0, 0.002), (0.003, 0.003)):
            with self.subTest(short_width=sw, short_height=sh):
                t = self.run_one(sw, sh)
                self.assertFalse(t["less_than_typed"], t["message"])
                self.assertIn("as typed", t["message"])
                self.assertNotIn("LESS than typed", t["message"])

    def test_past_the_tolerance_reads_less(self):
        for sw, sh in ((0.008, 0.0), (0.0, 0.008), (0.03, 0.0)):
            with self.subTest(short_width=sw, short_height=sh):
                t = self.run_one(sw, sh)
                self.assertTrue(t["less_than_typed"], t["message"])
                self.assertIn("LESS than typed (3/8 in wide x 1/8 in tall)", t["message"])

    def test_the_tolerance_is_four_thousandths(self):
        self.assertEqual(sim.LESS_TOL, 0.004)


if __name__ == "__main__":
    unittest.main()
