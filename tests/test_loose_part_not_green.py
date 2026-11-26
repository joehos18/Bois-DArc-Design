"""T1e (11-18-2026), on top of T1d: a part cut free with nothing holding it never goes green.

THE CAUSE: the own audit judged hold only when tabs were asked for. An OUTSIDE profile that goes through with NO tabs was never asked
whether the part comes loose - and the helper decides "cut-out" (the bit, 4 tabs) from the depth TYPED. An outside cut typed 0.7 deep
with a -0.06 depth offset goes through a 3/4 in board with no tabs, and was green.
THE RULES (no program changes - which bit and which tabs a job gets is Joe's call):
  * The own audit asks sim.goes_through of the lowest pass of every OUTSIDE profile. One that goes through with NO tabs and nothing
    named that holds the part FAILS: "this cut goes through the 3/4 in board with no tabs: the part will come loose - add tabs or cut
    it 0.02 short". Red; Publish publishes nothing.
  * A hold-down that holds a PART: a screw whose centre is inside the part, or a VacuDog whose seal is wholly under it. Clamps and mag
    locks hold the blank, not a part cut out of it.
  * Not through, inside (a window: the waste falls), or with tabs: not this rule.
  * The tabs Why line agrees with the audit: it says when a depth offset takes an untabbed cut through, or lifts a tabbed one off."""
import os
import shutil
import tempfile
import unittest

from shapely.geometry import box

from cozy.vector import sim
from test_tabs_hold import cut
from test_tabs_hold_more import Jobs

WORDS = "this cut goes through the 3/4 in board with no tabs: the part will come loose - add tabs or cut it 0.02 short"


def loose(a):
    return [x for x in a["fails"] if "come loose - add tabs or cut it 0.02 short" in x]


class OutsideCuts(Jobs):
    def job(self, *plates, **op):
        doc = self.name("Plate")
        self.c.vector_new(doc, 12, 8, 0.75, date="11-18-2026")
        self.c.vector_add_shape(doc, "vectors", id="v", vectors=[dict(closed=True, pts=p) for p in plates or ([[2, 2], [6, 2], [6, 5], [2, 5]],)])
        self.c.vector_add_op(doc, "profile", ["v"], label="Cut", **op)
        return doc

    def test_a_depth_offset_that_takes_an_untabbed_cut_through_fails_in_plain_words(self):
        doc = self.job(depth=0.7, z_offset=-0.06)
        f, spec, p, s, a = self.written(doc)
        self.assertEqual(p["eff"]["tabs"], 0)                               # the job is as it was: no tabs, its own bit
        self.assertFalse(a["pass_"])
        self.assertEqual(len(loose(a)), 1, a["fails"])
        self.assertIn(WORDS, loose(a)[0])
        why = self.progs(doc)["Cut"]["why"]["tabs"]
        self.assertIn("goes through", why)
        self.assertIn("the own audit fails it", why)

    def test_tabs_typed_0_on_a_through_cut_out_fails(self):
        f, spec, p, s, a = self.written(self.job(tabs=0))
        self.assertEqual(len(loose(a)), 1, a["fails"])
        self.assertIn(WORDS, loose(a)[0])
        self.assertIn("goes through", self.progs(self.job(tabs=0))["Cut"]["why"]["tabs"])

    def test_two_parts_with_no_tabs_are_counted(self):
        doc = self.job([[1, 1], [4, 1], [4, 4], [1, 4]], [[6, 1], [9, 1], [9, 4], [6, 4]], tabs=0)
        f, spec, p, s, a = self.written(doc)
        self.assertEqual(len(loose(a)), 1, a["fails"])
        self.assertIn("2 of the 2 parts", loose(a)[0])

    def test_a_screw_into_the_part_holds_it(self):
        doc = self.job(tabs=0)
        self.c.vector_holddown(doc, "screws", points=[[4, 3.5]])               # blank coordinates: inside the plate
        f, spec, p, s, a = self.written(doc)
        self.assertFalse(loose(a), a["fails"])
        doc = self.job(tabs=0)
        self.c.vector_holddown(doc, "screws", points=[[0.5, 0.5], [11.5, 7.5]])  # in the waste only: the part is not held
        f, spec, p, s, a = self.written(doc)
        self.assertEqual(len(loose(a)), 1, a["fails"])

    def test_what_is_not_this_rule(self):
        for what, kw in (("not through: the offset leaves 0.01", dict(depth=0.7, z_offset=-0.04)),
                         ("part depth", dict(depth=0.5)),
                         ("the shop's cut-out with its tabs", dict()),
                         ("a window: the waste falls", dict(side="inside", tabs=0)),
                         ("tabs on a cut the offset lifts off", dict(z_offset=0.1))):
            with self.subTest(what):
                f, spec, p, s, a = self.written(self.job(**kw))
                self.assertFalse(loose(a), a["fails"])
                self.assertTrue(a["pass_"], a["fails"])

    def test_the_offset_that_lifts_a_tabbed_cut_is_said(self):
        why = self.progs(self.job(z_offset=0.1))["Cut"]["why"]["tabs"]
        self.assertIn("does not go through", why)

    def test_red_and_nothing_published(self):
        doc = self.job(depth=0.7, z_offset=-0.06)
        r = self.c.wait(self.c.vector_generate(doc), 1800)
        progs = self.progs(doc)
        self.assertEqual(progs["Cut"]["light"], "red", progs["Cut"]["status"])
        self.assertIn("come loose", progs["Cut"]["status"])
        dest = tempfile.mkdtemp(prefix="t1e_pub_", dir=self.d)
        with self.assertRaises(RuntimeError):
            self.c.vector_publish(doc, os.path.join(dest, "NC"))
        self.assertEqual([x for _, _, fs in os.walk(dest) for x in fs], [])


class HoldDowns(unittest.TestCase):
    """the audit's own rule on a cut with no tabs, through, and keep-outs as a setup carries them (G54 coordinates)"""
    def audit(self, keepouts):
        tmp = tempfile.mkdtemp(prefix="t1e_")
        self.addCleanup(shutil.rmtree, tmp, True)
        f, spec = cut(box(2, 2, 6, 5), 5, 0, 0.375, 0.125, tmp=tmp)
        spec["keepouts"] = keepouts
        return sim.audit(f, spec)

    def test_which_hold_down_holds_the_part(self):
        for what, keep, held in (
                ("nothing", [], False),
                ("a screw into the part", [dict(type="circle", name="screw 1", x=4.0, y=3.5, r=0.25, floor=0.0)], True),
                ("a screw in the waste", [dict(type="circle", name="screw 1", x=1.0, y=1.0, r=0.25, floor=0.0)], False),
                ("a VacuDog wholly under the part", [dict(type="rect", name="VacuDog 1", rect=[2.75, 2.25, 5.25, 4.75], floor=-0.75)], True),
                ("a VacuDog half under it", [dict(type="rect", name="VacuDog 1", rect=[4.5, 2.25, 7.0, 4.75], floor=-0.75)], False),
                ("a clamp", [dict(type="circle", name="clamp 1", x=4.0, y=3.5, r=0.75, floor=0.0)], False),
                ("a mag lock", [dict(type="rect", name="mag lock 1", rect=[3.0, 3.0, 4.0, 4.0], floor=-0.75)], False)):
            with self.subTest(what):
                a = self.audit(keep)
                self.assertEqual(not loose(a), held, a["fails"])


if __name__ == "__main__":
    unittest.main()
