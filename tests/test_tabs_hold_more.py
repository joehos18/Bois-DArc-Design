"""T1c (11-17-2026), on top of T1b: the causes left after T1b.

THE RULES:
  * A tabbed cut-out made green under an OLDER tab check is checked again: after the check's version moves on, its light is yellow
    (STALE) until it is generated again. A program with no tabs keeps its light.
  * Parts drawn closer together than the bit are cut round as ONE ring: they come off the machine as one piece, joined by
    full-thickness wood. A through cut-out like that FAILS, saying so plainly - never "4 of 4 hold".
  * A part inside another part's hole: the cut round the hole gets no tabs, so the waste in the hole is cut free all round and the
    part tabbed to it comes loose with it. It FAILS, and says that - not that its tabs "leave no wood" (they leave wood, to loose waste).
  * Words: "1 of the 2 lies"; giving back tab_width_is_wood on an op that was never on says nothing was cleared; 0.374 against 3/8 is
    not "LESS than typed"; on the line and not through, the Why line does not say the audit fails it.
Wood and joins are measured by test_tabs_hold.py's and test_tabs_hold_parts.py's own grids (no audit code)."""
import os
import re
import tempfile
import unittest
from unittest import mock

import numpy as np
from shapely.geometry import box

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.vector import program as PG
from cozy.vector import sim
from cozy.vector import workspace as W
from test_tabs_hold import m_lifts, m_neck, m_thickness
from test_tabs_hold_parts import m_joined

RO = " REVIEW ONLY NOT FOR MACHINE"


class Jobs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng, cls.d = temp_engine()
        cls.c = Cozy("Rowan", cls.eng)
        cls.n = 0

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.d)

    def name(self, what):
        type(self).n += 1
        return f"{what} {type(self).n}{RO}"

    def written(self, doc, label=None):
        from cozy.m3_api import _planner
        for s in _planner(self.c, doc)(self.c, doc)["setups"]:
            for p in s["programs"]:
                if p["kind"] == "profile" and (label is None or p["label"] == label):
                    segs, spec = W.build(p, s)
                    f = os.path.join(tempfile.mkdtemp(prefix="t1c_", dir=self.d), "p.nc")
                    PG.write(f, segs, "TEST", "t1c", "t1c", p["tool"], "a", "d", "s", "1")
                    a = sim.audit(f, spec)
                    a.pop("field", None)
                    return f, spec, p, s, a
        self.fail(f"no profile program in {doc}")

    def progs(self, doc):
        return {q["label"]: q for st in self.c.vector_tree(doc)["setups"] for q in st["programs"]}


class ReCheckedAfterTheVersionMoves(Jobs):
    def test_a_tabbed_cut_out_made_green_under_an_older_check_goes_stale(self):
        """generated (green) while the check's version reads as T1's and as T1b's; with today's version the cut-out is yellow STALE,
        the pocket with no tabs stays green; generating again makes the cut-out green"""
        for older in ("tabs-hold-1", "tabs-hold-2"):
            with self.subTest(older=older):
                doc = self.name("Older")
                self.c.vector_new(doc, 8, 6, 0.75, date="11-17-2026")
                self.c.vector_add_shape(doc, "rect", id="b", x0=1, y0=1, x1=5, y1=4)
                self.c.vector_add_op(doc, "pocket", ["b"], depth=0.125, label="Pocket")
                self.c.vector_add_op(doc, "profile", ["b"], label="Cut-out")
                self.assertNotEqual(W.TABS_CHECK_VERSION, older)
                with mock.patch.object(W, "TABS_CHECK_VERSION", older):
                    r = self.c.wait(self.c.vector_generate(doc), 1800)
                    self.assertEqual(r["status"], "done", r.get("error"))
                    self.assertEqual({k: q["light"] for k, q in self.progs(doc).items()}, {"Pocket": "green", "Cut-out": "green"})
                q = self.progs(doc)
                self.assertEqual(q["Pocket"]["light"], "green")
                self.assertEqual(q["Cut-out"]["light"], "yellow")
                self.assertIn("STALE", q["Cut-out"]["status"])
                with self.assertRaisesRegex(RuntimeError, "not every program is green"):
                    self.c.vector_publish(doc, os.path.join(self.d, f"pub-{older}", "NC"))
                r = self.c.wait(self.c.vector_generate(doc), 1800)
                self.assertEqual(r["status"], "done", r.get("error"))
                self.assertEqual(self.progs(doc)["Cut-out"]["light"], "green")


class PartsOnOneRing(Jobs):
    def pair(self, gap, tool=5, **op):
        doc = self.name(f"Close {gap:g}")
        self.c.vector_new(doc, 12, 6, 0.75, date="11-17-2026")
        self.c.vector_add_shape(doc, "vectors", id="two", vectors=[dict(closed=True, pts=[[1, 1], [4, 1], [4, 4], [1, 4]]),
                                                                  dict(closed=True, pts=[[4 + gap, 1], [7 + gap, 1], [7 + gap, 4], [4 + gap, 4]])])
        self.c.vector_add_op(doc, "profile", ["two"], tool=tool, **op)
        return doc, box(3, 3, 6, 6), box(6 + gap, 3, 9 + gap, 6)

    def test_parts_drawn_closer_than_the_bit_fail_as_one_piece(self):
        """two plates 0.20 and 0.24 in apart, the 1/4 in bit: the bit cannot pass between them. My grid: full-thickness wood stands
        between them along the gap, and both come off as one piece (joined to each other). The audit FAILS and says why"""
        for gap in (0.20, 0.24):
            with self.subTest(gap=gap):
                doc, A, B_ = self.pair(gap)
                f, spec, p, s, a = self.written(doc)
                xs, ys, th = m_thickness(f, 0.25, 0.75, 6 + gap / 2, 4.5, 0.6)
                mid = th[len(ys) // 2, len(xs) // 2]
                self.assertAlmostEqual(mid, 0.75, places=6)               # the whole blank's thickness between the two parts
                t = a["tabs"]
                self.assertFalse(a["pass_"])
                self.assertEqual(t["parts_on_one_ring"], 2)
                msg = [x for x in a["fails"] if "PARTS NOT CUT APART" in x]
                self.assertEqual(len(msg), 1, a["fails"])
                for words in ("2 parts are drawn closer together than the 1/4 in bit T5", "cut round as ONE piece",
                              "joined by full-thickness wood", "Move them at least the bit's width apart"):
                    self.assertIn(words, msg[0])
                self.assertNotIn("4 of 4 hold", msg[0])

    def test_parts_the_bit_can_pass_between_are_not_called_one_piece(self):
        for gap in (0.30, 1.0):
            with self.subTest(gap=gap):
                doc, A, B_ = self.pair(gap)
                f, spec, p, s, a = self.written(doc)
                self.assertEqual(a["tabs"]["parts_on_one_ring"], 0)
                self.assertFalse([x for x in a["fails"] if "PARTS NOT CUT APART" in x])

    def test_one_piece_that_does_not_go_through_is_not_failed(self):
        doc, A, B_ = self.pair(0.20, depth="1/4")
        f, spec, p, s, a = self.written(doc)
        self.assertFalse([x for x in a["fails"] if "PARTS NOT CUT APART" in x or "TABS" in x], a["fails"])


class APartInsideAHole(Jobs):
    def frame(self, tabs=4):
        """an 8 x 6 frame with a 6 x 4 hole, and a 3 x 1.5 plate in the middle of the hole, cut out by ONE outside profile"""
        doc = self.name("Frame")
        self.c.vector_new(doc, 12, 10, 0.75, date="11-17-2026")
        self.c.vector_add_shape(doc, "vectors", id="all", vectors=[
            dict(closed=True, pts=[[1, 1], [9, 1], [9, 7], [1, 7]]),
            dict(closed=True, pts=[[2, 2], [8, 2], [8, 6], [2, 6]]),
            dict(closed=True, pts=[[3.5, 3.25], [6.5, 3.25], [6.5, 4.75], [3.5, 4.75]])])
        self.c.vector_add_op(doc, "profile", ["all"], tabs=tabs)
        return doc, box(3, 3, 11, 9).difference(box(4, 4, 10, 8)), box(5.5, 5.25, 8.5, 6.75)

    def test_the_part_in_the_hole_comes_loose_with_the_waste_and_the_words_say_so(self):
        doc, frame, inner = self.frame()
        f, spec, p, s, a = self.written(doc)
        self.assertEqual(m_joined(f, 0.25, 0.75, [frame, inner], s["stock"][:4]), [True, False])
        t = a["tabs"]
        self.assertFalse(a["pass_"])
        self.assertEqual((t["loose_parts"], t["in_a_hole"]), (1, 1))
        lifts = [L for L in m_lifts(f, 0.75) if inner.buffer(0.2).contains(W.G.Point(*L["mid"]))]
        self.assertEqual(len(lifts), 4)                                   # the inner plate's own 4 tabs are there
        for L in lifts:
            joined, w, hh = m_neck(f, 0.25, 0.75, inner, L["mid"], half=0.6)
            self.assertTrue(joined)                                       # to the waste beside it - which is itself loose
            self.assertGreater(w, 0.1)
        msg = t["fail"]
        for words in ("1 part inside a hole of another part comes loose", "the cut round the hole gets no tabs",
                      "the waste in the hole is cut free all round", "its tabs hold it only to that loose waste"):
            self.assertIn(words, msg)
        self.assertNotIn("leave no wood", msg)
        self.assertNotIn("leaves no wood", msg)

    def test_the_frame_alone_still_holds(self):
        doc = self.name("Frame alone")
        self.c.vector_new(doc, 12, 10, 0.75, date="11-17-2026")
        self.c.vector_add_shape(doc, "vectors", id="all", vectors=[
            dict(closed=True, pts=[[1, 1], [9, 1], [9, 7], [1, 7]]), dict(closed=True, pts=[[2, 2], [8, 2], [8, 6], [2, 6]])])
        self.c.vector_add_op(doc, "profile", ["all"])
        f, spec, p, s, a = self.written(doc)
        self.assertTrue(a["pass_"], a["fails"])
        self.assertEqual(a["tabs"]["in_a_hole"], 0)


class Words(Jobs):
    def test_one_shared_tab_lies(self):
        doc = self.name("Pair one tab")
        self.c.vector_new(doc, 12, 6, 0.75, date="11-17-2026")
        self.c.vector_add_shape(doc, "vectors", id="two", vectors=[dict(closed=True, pts=[[1, 1], [4, 1], [4, 4], [1, 4]]),
                                                                  dict(closed=True, pts=[[4.75, 1], [7.75, 1], [7.75, 4], [4.75, 4]])])
        self.c.vector_add_op(doc, "profile", ["two"], tool=1, tabs=1, tab_width=0.75)
        f, spec, p, s, a = self.written(doc)
        self.assertEqual(a["tabs"]["shared"], 1)
        self.assertIn("1 of the 2 lies where the next part's cut runs within a bit's width of it", a["tabs"]["message"])
        self.assertNotIn("1 of the 2 lie ", a["tabs"]["message"])

    def test_giving_back_a_switch_that_was_never_on_clears_nothing(self):
        for added in ("false", False, "off", None):
            with self.subTest(added=added):
                doc = self.name("Give back off")
                self.c.vector_new(doc, 8, 7, 0.75, date="11-17-2026")
                self.c.vector_add_shape(doc, "rect", id="b", x0=2, y0=2, x1=5, y1=5)
                self.c.vector_add_op(doc, "profile", ["b"], **({} if added is None else {"tab_width_is_wood": added}))
                self.assertFalse(self.c.mfg_set(doc, "op1", "tab_width_is_wood", "")["cleared"])
        doc = self.name("Give back on")                          # and one that was on still says it was cleared
        self.c.vector_new(doc, 8, 7, 0.75, date="11-17-2026")
        self.c.vector_add_shape(doc, "rect", id="b", x0=2, y0=2, x1=5, y1=5)
        self.c.vector_add_op(doc, "profile", ["b"], tab_width_is_wood=True)
        self.assertTrue(self.c.mfg_set(doc, "op1", "tab_width_is_wood", "")["cleared"])

    def test_a_few_thousandths_short_is_not_less_than_typed(self):
        """the Drawer Bins with the switch on: tabs of 0.3737 to 0.375 against 3/8 typed - the same tab to a woodworker"""
        jobs = self.c.drawer_bins(self.name("Bins"), 2, 2, "1x1:2, 2x1:1", date="11-17-2026")["jobs"]
        top = [j for j in jobs if j.endswith("Bins")][0]
        f, spec, p, s, a = self.written(top, "Cutout")
        self.c.vector_set(top, p["op"], "tab_width_is_wood", True)
        f, spec, p, s, a = self.written(top, "Cutout")
        t = a["tabs"]
        self.assertTrue(a["pass_"], a["fails"])
        self.assertGreater(min(b["wood_in"] for b in t["each"]), 0.375 - sim.LESS_TOL)
        self.assertFalse(t["less_than_typed"])
        self.assertNotIn("LESS than typed", t["message"])
        self.assertIn("as typed", t["message"])

    def test_a_real_shortfall_is_still_less_than_typed(self):
        from test_tabs_hold import cut
        f, spec = cut(box(2, 2, 6, 5), 5, 4, 0.375, 0.125)
        self.assertIn("LESS than typed (3/8 in wide", sim.audit(f, spec)["tabs"]["message"])

    def test_on_the_line_not_through_the_why_line_does_not_say_it_fails(self):
        doc = self.name("Line shallow")
        self.c.vector_new(doc, 8, 6, 0.75, date="11-17-2026")
        self.c.vector_add_shape(doc, "rect", id="b", x0=2, y0=2, x1=6, y1=4)
        self.c.vector_add_op(doc, "profile", ["b"], side="on", tool=5, tabs=4, depth="1/4", label="Shallow")
        self.c.vector_add_op(doc, "profile", ["b"], side="on", tool=5, tabs=4, label="Through")
        q = self.progs(doc)
        self.assertNotIn("fails it", q["Shallow"]["why"]["tabs"])
        self.assertIn("this cut does not go through, so nothing comes loose", q["Shallow"]["why"]["tabs"])
        self.assertIn("the own audit fails it", q["Through"]["why"]["tabs"])
        f, spec, p, s, a = self.written(doc, "Shallow")
        self.assertTrue(a["pass_"], a["fails"])

    def test_one_tab_on_a_short_path_reads_plainly(self):
        doc = self.name("One long tab")
        self.c.vector_new(doc, 6, 6, 0.75, date="11-17-2026")
        self.c.vector_add_shape(doc, "rect", id="b", x0=2, y0=2, x1=2.5, y1=2.5)
        self.c.vector_add_op(doc, "profile", ["b"], tabs=1, tab_width=2.6)
        f, spec, p, s, a = self.written(doc)
        msg = a["tabs"]["message"]
        self.assertIn("more than the whole 2.785 in path round the part: type fewer tabs", msg)
        self.assertNotIn("each of the 1 tab", msg)
        self.assertNotIn("a tab on a corner or a curve leaves less", msg)


if __name__ == "__main__":
    unittest.main()
