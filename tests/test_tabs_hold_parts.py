"""T1b (11-17-2026), on top of T1 and T2: closely nested parts, the least tab height, on-the-line cuts, and a few words.

THE RULES these tests are written from:
  * PARTS, NOT TABS, FOR NESTED PARTS. When two parts are cut closer than a bit's width apart, one part's cut runs beside the other's
    tabs: it takes their wood, or leaves it as wood joining part to part. Such a tab is not counted against the part ("shared"). A
    cut-out then PASSES when every part keeps its own tabs (those asked on its ring, less the shared ones) AND every part is joined to
    the waste by wood that holds - directly, or through another part by wood between them. It FAILS when any part is joined to the
    waste by no wood that holds: that part comes loose. A part far from every other part is judged as T1 judged it: every tab asked
    must hold (so a single part with one short tab still fails).
    Why: a part held by its own tabs, or by wood to a neighbour that is itself held, does not move on the last pass; "every tab typed
    holds" fails nested jobs (the Drawer Bins) whose parts are all held.
  * THE LEAST TAB HEIGHT is 3/64 in (TAB_MIN_HEIGHT). The engine cuts 0.035 in below the blank's typed bottom because a blank is not
    always the thickness typed; a tab no taller than that allowance may not be there at all in the wood. 3/64 is the first shop
    fraction over 0.035. (T1's own tests keep a tab 0.05 in tall holding; 3/64 is under that.)
  * ON THE LINE: a through cut on the line with tabs typed gets no tabs from the engine (they are placed only on an outside cut-out),
    so the piece inside the line comes loose. It is judged like an outside cut of that inside piece, and fails with words that say why.
    A cut on the line that does not go through, an open line, and a cut with 0 tabs are not judged.
  * Through workspace.build: stock to leave and a separate last pass are judged on the program the workspace writes.
  * T2: "give back to the helper" in the manufacture window (mfg_set with no value) turns tab_width_is_wood OFF, also when the op was
    ADDED with it on.
  * Words: a single tab longer than its path is not told to type a still longer one; a cut that does not go through does not say
    "N of N hold".
Every claim of wood is also measured by tests/test_tabs_hold.py's own reader and grid (no audit code); joins between parts and the
waste by this file's own grid at JOIN_CELL."""
import math
import os
import re
import tempfile
import unittest

import numpy as np
from scipy import ndimage
from shapely import contains_xy
from shapely.geometry import Polygon, box

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.vector import bits as B
from cozy.vector import program as PG
from cozy.vector import sim
from cozy.vector import workspace as W
from test_tabs_hold import CELL, TOL, cut, m_lifts, m_neck, m_pieces, m_thickness

JOIN_CELL = 0.006
MIN_WOOD, MIN_HEIGHT = 0.0625, 3 / 64
RO = " REVIEW ONLY NOT FOR MACHINE"
KEY = "tab_width_is_wood"


def m_joined(nc, dia, T, parts, bounds, cell=JOIN_CELL):
    """my own grid over the blank: for each part, is it joined to the waste (the wood at the blank's edge) by wood that HOLDS - at
    least MIN_HEIGHT tall, and wide enough everywhere for a pin MIN_WOOD across to pass (the bottleneck rule of m_neck: width =
    2 x distance-to-the-cut - one cell)? Wood: 4-connected cells. Returns [bool per part]."""
    x0, y0, x1, y1 = bounds
    cx, cy, half = (x0 + x1) / 2, (y0 + y1) / 2, max(x1 - x0, y1 - y0) / 2
    xs, ys, th = m_thickness(nc, dia, T, cx, cy, half, cell)
    dist = ndimage.distance_transform_edt(th >= MIN_HEIGHT - 1e-6) * cell
    lab, _ = ndimage.label(dist > (MIN_WOOD + cell) / 2 - 1e-9)
    edge = set(np.unique(np.r_[lab[0, :], lab[-1, :], lab[:, 0], lab[:, -1]])) - {0}
    X, Y = np.meshgrid(xs, ys)
    out = []
    for P in parts:
        inside = contains_xy(P.buffer(-0.1), X, Y)
        out.append(bool(set(np.unique(lab[inside])) & edge))
    return out


def m_bridge(nc, dia, T, A, B_, at, half=0.6, cell=CELL):
    """my own grid: the narrowest wood joining part A to part B near `at` (0 when none), as test_tabs_hold.m_neck does to the waste"""
    xs, ys, th = m_thickness(nc, dia, T, at[0], at[1], half, cell)
    X, Y = np.meshgrid(xs, ys)
    wood = th > 0.002
    ma, mb = contains_xy(A.buffer(-0.03), X, Y) & wood, contains_xy(B_.buffer(-0.03), X, Y) & wood
    dist = ndimage.distance_transform_edt(wood) * cell

    def linked(t):
        lab, _ = ndimage.label(dist > t)
        return bool(np.intersect1d(lab[ma & (dist > t)], lab[mb & (dist > t)]).size)
    if not linked(0.0):
        return 0.0
    lo, hi = 0.0, half
    for _ in range(14):
        m = (lo + hi) / 2
        lo, hi = (m, hi) if linked(m) else (lo, m)
    return max(0.0, 2 * lo - cell)


class Jobs(unittest.TestCase):
    """real jobs through the Cozy API; each program written as workspace._generate writes it (workspace.build + program.write)"""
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
                    f = os.path.join(tempfile.mkdtemp(prefix="t1b_", dir=self.d), "p.nc")
                    PG.write(f, segs, "TEST", "t1b", "t1b", p["tool"], "a", "d", "s", "1")
                    a = sim.audit(f, spec)
                    a.pop("field", None)
                    return f, spec, p, s, a
        self.fail(f"no profile program {label} in {doc}")

    def pair(self, gap, tool, width, tabs, t=0.75, **op):
        """two 3 x 3 plates side by side, `gap` apart, cut out by one profile op"""
        doc = self.name(f"Pair {gap:g}")
        self.c.vector_new(doc, 12, 6, t, date="11-17-2026")
        self.c.vector_add_shape(doc, "vectors", id="two", vectors=[dict(closed=True, pts=[[1, 1], [4, 1], [4, 4], [1, 4]]),
                                                                  dict(closed=True, pts=[[4 + gap, 1], [7 + gap, 1], [7 + gap, 4], [4 + gap, 4]])])
        self.c.vector_add_op(doc, "profile", ["two"], tool=tool, tabs=tabs, tab_width=width, **op)
        A, B_ = box(3, 3, 6, 6), box(6 + gap, 3, 9 + gap, 6)          # (the blank sits at 2, 2 on the bed)
        return doc, A, B_

    def tabs(self, a):
        self.assertIn("tabs", a, "the own audit says nothing about the tabs")
        return a["tabs"]

    def parts(self, a):
        """the verdict by PARTS (T1b): how many parts, tabs shared with a neighbour's cut, parts loose or short, wood between parts"""
        t = self.tabs(a)
        for k in ("parts", "shared", "loose_parts", "short_parts", "between_parts"):
            self.assertIn(k, t, "the tab verdict does not judge the parts, only the tabs")
        return t


class NestedParts(Jobs):
    def test_closely_nested_parts_that_each_stay_joined_to_the_waste_pass(self):
        """two plates 3/4 in apart, the 1/2 in bit, 4 tabs 3/4 wide each: the tab of each that faces the other is taken by the other's
        cut (shared); 3 tabs of 1/4 in hold each plate. My grid: both plates joined to the waste"""
        doc, A, B_ = self.pair(0.75, 1, 0.75, 4)
        f, spec, p, s, a = self.written(doc)
        self.assertEqual(m_joined(f, 0.5, 0.75, [A, B_], (2, 2, 14, 8)), [True, True])
        t = self.parts(a)
        self.assertTrue(a["pass_"], a["fails"])
        self.assertEqual((t["parts"], t["shared"], t["loose_parts"], t["hold"], t["asked"]["count"]), (2, 2, 0, 6, 8))
        for b in t["each"]:
            self.assertAlmostEqual(b["wood_in"], 0.25, delta=0.001)
        self.assertIn("6 of 8 hold", t["message"])
        self.assertIn("2 of the 8 lie where the next part's cut runs within a bit's width of them", t["message"])
        self.assertIn("every part is still joined to the waste", t["message"])

    def test_wood_between_parts_counts_and_is_measured(self):
        """two plates 0.45 in apart, the 1/4 in bit, 4 tabs 1/2 wide: wood is left joining plate to plate. The audit lists it, and
        its width is my grid's"""
        doc, A, B_ = self.pair(0.45, 5, 0.5, 4)
        f, spec, p, s, a = self.written(doc)
        t = self.parts(a)
        self.assertTrue(a["pass_"], a["fails"])
        self.assertEqual(len(t["between_parts"]), 1)
        b = t["between_parts"][0]
        self.assertEqual(sorted(b["parts"]), [0, 1])
        mine = m_bridge(f, 0.25, 0.75, A, B_, b["at"])
        self.assertGreater(mine, MIN_WOOD)
        self.assertAlmostEqual(b["wood_in"], mine, delta=TOL)
        self.assertIn("1 piece of wood also joins part to part", t["message"])

    def test_a_nested_part_that_really_is_cut_loose_fails(self):
        """the same pair 3/4 in apart, ONE tab 3/4 wide each: the left plate's only tab lands where the right plate's cut runs, and
        that cut leaves it under 1/16 in. My grid: the left plate is joined to nothing that holds. The audit fails it as a loose part"""
        doc, A, B_ = self.pair(0.75, 1, 0.75, 1)
        f, spec, p, s, a = self.written(doc)
        self.assertEqual(m_joined(f, 0.5, 0.75, [A, B_], (2, 2, 14, 8)), [False, True])
        t = self.parts(a)
        self.assertFalse(a["pass_"])
        self.assertEqual(t["loose_parts"], 1)
        msg = [x for x in a["fails"] if "TABS DO NOT HOLD" in x]
        self.assertEqual(len(msg), 1)
        self.assertIn("1 of the 2 parts is joined to the waste by no wood that holds, not even through another part", msg[0])

    def test_nested_parts_with_no_wood_at_all_fail(self):
        """the pair 3/4 in apart with the 1/2 in bit and 3/8 tabs: nothing is left anywhere; both plates come loose"""
        doc, A, B_ = self.pair(0.75, 1, 0.375, 4)
        f, spec, p, s, a = self.written(doc)
        self.assertEqual(m_joined(f, 0.5, 0.75, [A, B_], (2, 2, 14, 8)), [False, False])
        t = self.parts(a)
        self.assertFalse(a["pass_"])
        self.assertEqual((t["hold"], t["loose_parts"]), (0, 2))
        self.assertIn("0 of 8 tabs hold the parts", t["fail"])
        self.assertIn("the parts come loose on the last passes", t["fail"])

    def test_a_part_far_from_the_others_still_needs_every_tab(self):
        """an L and a square 2 in away, 6 default tabs on each: one of the L's lands in its inside corner and leaves under 1/16 in.
        Nothing is shared, so that short tab still fails the program, as T1 does for one part"""
        doc = self.name("L and square")
        self.c.vector_new(doc, 16, 8, 0.75, date="11-17-2026")
        L = [[2, 2], [6, 2], [6, 3.5], [3.5, 3.5], [3.5, 6], [2, 6]]
        self.c.vector_add_shape(doc, "vectors", id="parts", vectors=[dict(closed=True, pts=L),
                                                                    dict(closed=True, pts=[[8, 2], [11, 2], [11, 5], [8, 5]])])
        self.c.vector_add_op(doc, "profile", ["parts"], tabs=6)
        f, spec, p, s, a = self.written(doc)
        t = self.parts(a)
        self.assertEqual((t["parts"], t["shared"], t["loose_parts"]), (2, 0, 0))
        self.assertFalse(a["pass_"])
        self.assertEqual(t["short_parts"], 1)
        weak = min(t["each"], key=lambda b: b["wood_in"])
        self.assertLess(weak["wood_in"], MIN_WOOD)
        L_ = Polygon([(x + 2, y + 2) for x, y in L])
        lift = min(m_lifts(f, 0.75), key=lambda q: math.hypot(q["mid"][0] - weak["at"][0], q["mid"][1] - weak["at"][1]))
        joined, w, hh = m_neck(f, 0.25, 0.75, L_, lift["mid"])
        self.assertLess(w, MIN_WOOD)                                       # my grid: that tab is under 1/16 in too
        self.assertAlmostEqual(weak["wood_in"], w, delta=TOL)
        self.assertIn("11 of 12 tabs hold the parts", t["fail"])

    def test_the_drawer_bins_with_tab_width_is_wood_on_are_held(self):
        """the Drawer Bins add-in (3 bins 3/4 in apart, the 1/2 in bit, 1-1/2 in stock). Switch off: no wood, every bin loose. Switch
        on: 8 tabs of 3/8 hold, 4 are shared, wood joins two bins, and every bin is joined to the waste - by my grid too"""
        jobs = self.c.drawer_bins(self.name("Shop Bins"), 2, 2, "1x1:2, 2x1:1", date="11-17-2026")["jobs"]
        top = [j for j in jobs if j.endswith("Bins")][0]
        f, spec, p, s, a = self.written(top, "Cutout")
        self.assertEqual(p["tool"], 1)
        bins = W.G.polys(spec["region"])
        self.assertEqual(len(bins), 3)
        x0, y0, x1, y1 = s["stock"][:4]
        T = float(s["stock"][4])
        self.assertEqual(m_joined(f, 0.5, T, bins, (x0, y0, x1, y1)), [False, False, False])
        t = self.parts(a)
        self.assertFalse(a["pass_"])
        self.assertEqual((t["hold"], t["loose_parts"]), (0, 3))
        self.c.vector_set(top, p["op"], KEY, True)
        f, spec, p, s, a = self.written(top, "Cutout")
        self.assertEqual(m_joined(f, 0.5, T, bins, (x0, y0, x1, y1)), [True, True, True])
        t = self.parts(a)
        self.assertTrue(a["pass_"], a["fails"])
        self.assertEqual((t["parts"], t["hold"], t["asked"]["count"], t["shared"], t["loose_parts"]), (3, 8, 12, 4, 0))
        for b in t["each"]:
            self.assertAlmostEqual(b["wood_in"], 0.375, delta=0.002)
        self.assertEqual(len(t["between_parts"]), 1)
        b = t["between_parts"][0]
        A, C = sorted(bins, key=lambda P: P.distance(W.G.Point(*b["at"])))[:2]          # the two bins either side of it
        self.assertAlmostEqual(b["wood_in"], m_bridge(f, 0.5, T, A, C, b["at"]), delta=TOL)


class LeastHeight(Jobs):
    def test_a_tab_must_stand_three_64ths_tall(self):
        """heights 0.040 and 0.046 fail, 3/64 (0.0469) and 0.050 hold - the wood is wide enough every time (1/4 in). My grid reads
        the same height"""
        for h, holds in ((0.040, False), (0.046, False), (MIN_HEIGHT, True), (0.050, True)):
            with self.subTest(height=h):
                doc = self.name("Height")
                self.c.vector_new(doc, 8, 6, 0.75, date="11-17-2026")
                self.c.vector_add_shape(doc, "rect", id="b", x0=1, y0=1, x1=5, y1=4)
                self.c.vector_add_op(doc, "profile", ["b"], tab_width=0.5, tab_height=h, ramp=0)
                f, spec, p, s, a = self.written(doc)
                lf = m_lifts(f, 0.75)
                self.assertEqual(len(lf), 4)
                for L in lf:
                    joined, w, hh = m_neck(f, 0.25, 0.75, box(3, 3, 7, 6), L["mid"])
                    self.assertTrue(joined)
                    self.assertAlmostEqual(w, 0.25, delta=TOL)
                    self.assertAlmostEqual(hh, h, delta=0.0006)           # (the program writes Z to 4 places)
                t = self.tabs(a)
                self.assertEqual(a["pass_"], holds, a["fails"])
                self.assertEqual(t["hold"], 4 if holds else 0)
                if not holds:
                    self.assertIn(f"the lowest stands only {h:.3f} in tall, and a tab must stand at least 3/64 in", t["fail"])
                    self.assertNotIn("NO wood is left", t["fail"])

    def test_the_least_height_is_said_and_kept(self):
        self.assertAlmostEqual(getattr(sim, "TAB_MIN_HEIGHT", 0.0), 3 / 64, places=9, msg="there is no least tab height")
        f, spec = cut(box(2, 2, 6, 5), 5, 4, 0.5, 0.125)
        self.assertEqual(sim.audit(f, spec)["tabs"].get("min_height_in"), 3 / 64)


class OnTheLine(Jobs):
    def job(self, **op):
        doc = self.name("On the line")
        self.c.vector_new(doc, 8, 6, 0.75, date="11-17-2026")
        self.c.vector_add_shape(doc, "rect", id="b", x0=2, y0=2, x1=6, y1=4)
        self.c.vector_add_op(doc, "profile", ["b"], side="on", tool=5, **op)
        return doc

    def test_a_through_cut_on_the_line_with_tabs_typed_fails_and_says_why(self):
        doc = self.job(tabs=4)
        f, spec, p, s, a = self.written(doc)
        self.assertEqual(m_lifts(f, 0.75), [])                             # my reader: the engine placed no tab
        inner = box(4.125, 4.125, 7.875, 5.875)                           # the piece inside the line (blank at 2, 2)
        self.assertEqual(m_joined(f, 0.25, 0.75, [inner], (2, 2, 10, 8)), [False])
        self.assertIn("ON THE LINE the engine places NO tabs", p["why"]["tabs"])
        t = self.tabs(a)
        self.assertFalse(a["pass_"])
        self.assertEqual((t["hold"], t["asked"]["count"]), (0, 4))
        msg = [x for x in a["fails"] if "TABS DO NOT HOLD" in x]
        self.assertEqual(len(msg), 1)
        for words in ("0 of 4 tabs hold the part", "ON THE LINE the engine places NO tabs - only an outside cut-out gets them",
                      "make it an outside cut-out, or set tabs to 0"):
            self.assertIn(words, msg[0])

    def test_on_the_line_not_through_no_tabs_or_an_open_line_is_not_failed_for_tabs(self):
        for kw in (dict(tabs=4, depth="1/4"), dict(tabs=0)):
            with self.subTest(**kw):
                f, spec, p, s, a = self.written(self.job(**kw))
                self.assertFalse([x for x in a["fails"] if "TABS" in x], a["fails"])
        doc = self.name("Open line")
        self.c.vector_new(doc, 8, 6, 0.75, date="11-17-2026")
        self.c.vector_add_shape(doc, "vectors", id="ln", vectors=[dict(closed=False, pts=[[1, 3], [6, 3]])])
        self.c.vector_add_op(doc, "profile", ["ln"], side="on", tool=4, depth=0.3, tabs=4)
        f, spec, p, s, a = self.written(doc)
        self.assertNotIn("tabs", a)
        self.assertTrue(a["pass_"], a["fails"])


class StockToLeaveThroughTheWorkspace(Jobs):
    ELL = [[2, 2], [6, 2], [6, 3.5], [3.5, 3.5], [3.5, 6], [2, 6]]

    def job(self, pts, **op):
        doc = self.name("Leave")
        self.c.vector_new(doc, 10, 9, 0.75, date="11-17-2026")
        self.c.vector_add_shape(doc, "vectors", id="p", vectors=[dict(closed=True, pts=pts)])
        self.c.vector_add_op(doc, "profile", ["p"], **op)
        return doc

    def test_stock_to_leave_and_a_last_pass_are_judged_on_the_program_the_workspace_writes(self):
        """workspace.build takes the stock-to-leave route (cam2d_more.profile_plus): two rings. The audit judges the region the
        part keeps (grown by the stock to leave) and the wood both rings leave, as my grid measures it"""
        for pts, op, holds in ((self.ELL, dict(allowance=0.02, last_pass=0.05, tabs=4), False),
                               (self.ELL, dict(allowance=0.02, last_pass=0.05, tabs=4, tab_width=0.5), True),
                               ([[2, 2], [6, 2], [6, 5], [2, 5]], dict(allowance=0.02, last_pass=0.02), True)):
            with self.subTest(op=op, corners=len(pts)):
                doc = self.job(pts, **op)
                f, spec, p, s, a = self.written(doc)
                self.assertAlmostEqual(p["eff"]["allowance"], 0.02)
                self.assertGreater(spec["region"].area, Polygon(pts).area)            # the region the part keeps: grown by 0.02
                lf = m_lifts(f, 0.75)
                self.assertEqual(len(lf), 8)                                        # 4 lifts on each of the two rings
                t = self.tabs(a)
                self.assertEqual(t["asked"]["count"], 4)
                self.assertEqual(a["pass_"], holds, a["fails"])
                part = W.G.offset(Polygon(pts), 0.02).buffer(0)
                from shapely import affinity
                part = affinity.translate(part, 2, 2)                             # (the blank sits at 2, 2)
                mine = []
                for L in lf:
                    joined, w, hh = m_neck(f, 0.25, 0.75, part, L["mid"], half=0.7, kerf_out=0.25 + op["last_pass"])
                    mine.append(w if joined else 0.0)
                    if joined and w > 0.02:
                        b = min(t["each"], key=lambda q: math.hypot(q["at"][0] - L["mid"][0], q["at"][1] - L["mid"][1]))
                        self.assertAlmostEqual(b["wood_in"], w, delta=TOL)
                self.assertEqual(min(mine) >= MIN_WOOD, holds, mine)              # my grid agrees with the verdict expected


class GiveBackInTheWindow(Jobs):
    def lift(self, doc):
        f, spec, p, s, a = self.written(doc)
        return round(m_lifts(f, 0.75)[0]["length"], 3), p["eff"].get(KEY)

    def test_given_back_turns_the_switch_off_when_the_op_was_added_with_it_on(self):
        for give_back in (None, "", " "):
            with self.subTest(value=give_back):
                doc = self.name("Give back")
                self.c.vector_new(doc, 8, 7, 0.75, date="11-17-2026")
                self.c.vector_add_shape(doc, "rect", id="b", x0=2, y0=2, x1=5, y1=5)
                self.c.vector_add_op(doc, "profile", ["b"], **{KEY: True})
                self.assertEqual(self.lift(doc), (0.625, True))
                r = self.c.mfg_set(doc, "op1", KEY, give_back)
                self.assertTrue(r["cleared"], r)
                self.assertEqual(self.lift(doc), (0.375, None))
                rec = self.c.store.recipe(doc)
                self.assertNotIn(KEY, rec["ops"][0])
                self.assertNotIn(KEY, rec.get("cam", {}).get("overrides", {}).get("op1", {}))

    def test_given_back_after_a_choice_on_an_op_added_on(self):
        doc = self.name("Give back twice")
        self.c.vector_new(doc, 8, 7, 0.75, date="11-17-2026")
        self.c.vector_add_shape(doc, "rect", id="b", x0=2, y0=2, x1=5, y1=5)
        self.c.vector_add_op(doc, "profile", ["b"], **{KEY: "yes"})
        self.c.vector_set(doc, "op1", KEY, True)
        self.assertTrue(self.c.mfg_set(doc, "op1", KEY, "")["cleared"])
        self.assertEqual(self.lift(doc), (0.375, None))

    def test_given_back_on_an_op_never_switched_on_clears_nothing(self):
        doc = self.name("Give back nothing")
        self.c.vector_new(doc, 8, 7, 0.75, date="11-17-2026")
        self.c.vector_add_shape(doc, "rect", id="b", x0=2, y0=2, x1=5, y1=5)
        self.c.vector_add_op(doc, "profile", ["b"])
        self.assertFalse(self.c.mfg_set(doc, "op1", KEY, None)["cleared"])
        self.assertEqual(self.lift(doc), (0.375, None))


class Words(Jobs):
    def test_a_single_tab_longer_than_its_path_is_not_told_to_type_a_longer_one(self):
        """one tab 2.6 in on a 1/2 in square: the path round it is 2.785 in. No tab width longer than that is advised"""
        doc = self.name("One long tab")
        self.c.vector_new(doc, 6, 6, 0.75, date="11-17-2026")
        self.c.vector_add_shape(doc, "rect", id="b", x0=2, y0=2, x1=2.5, y1=2.5)
        self.c.vector_add_op(doc, "profile", ["b"], tabs=1, tab_width=2.6)
        f, spec, p, s, a = self.written(doc)
        path = box(4, 4, 4.5, 4.5).buffer(0.125, quad_segs=32).exterior.length
        msg = self.tabs(a)["message"]
        self.assertTrue(a["pass_"], a["fails"])
        for v in re.findall(r"type a tab width of ([\d./-]+) in", msg):
            from cozy.units import parse
            self.assertLessEqual(parse(v), path, msg)
        self.assertIn("type fewer tabs", msg)
        self.assertIn(f"{path:.3f} in path", msg)

    def test_the_default_advice_is_unchanged_where_the_tab_fits(self):
        f, spec = cut(box(2, 2, 6, 5), 5, 4, 0.375, 0.125)
        self.assertIn("type a tab width of 5/8 in (the wood wanted plus the bit's diameter)", sim.audit(f, spec)["tabs"]["message"])

    def test_a_cut_that_does_not_go_through_does_not_count_tabs_holding(self):
        for depth, step in ((0.25, 0.125), (None, 0.17)):
            with self.subTest(depth=depth):
                part = box(3, 3, 3.5, 3.5) if depth is None else box(2, 2, 6, 5)
                f, spec = cut(part, 5, 4, 0.75 if depth is None else 0.375, 0.125, depth=depth, step=step)
                t = sim.audit(f, spec)["tabs"]
                self.assertFalse(t["cut_through"] and depth is not None)
                self.assertIn("NOT cut free", t["message"])
                self.assertIsNone(re.search(r"\d+ of \d+ hold", t["message"]), t["message"])


class ThroughGenerateAndPublish(Jobs):
    """CALL 70: the verdict travels through the real Generate (own audit + CozyCheck), the tree and Publish"""
    def test_1_nested_parts_held_go_green_and_publish(self):
        doc, A, B_ = self.pair(0.75, 1, 0.75, 4, t=1)
        r = self.c.wait(self.c.vector_generate(doc), 1800)
        self.assertEqual(r["status"], "done", r.get("error"))
        q = [x for st in self.c.vector_tree(doc)["setups"] for x in st["programs"]][0]
        self.assertEqual(q["light"], "green", q["status"])
        self.assertIn("every part is still joined to the waste", q["status"])
        out = os.path.join(self.d, "pub-nested", "NC")
        self.assertEqual(len(self.c.vector_publish(doc, out)["programs"]), 1)

    def test_2_a_loose_nested_part_goes_red_and_is_not_published(self):
        doc, A, B_ = self.pair(0.75, 1, 0.75, 1, t=1)
        r = self.c.wait(self.c.vector_generate(doc), 1800)
        self.assertEqual(r["status"], "done", r.get("error"))
        q = [x for st in self.c.vector_tree(doc)["setups"] for x in st["programs"]][0]
        self.assertEqual(q["light"], "red")
        self.assertIn("1 of the 2 parts is joined to the waste by no wood that holds", q["status"])
        with self.assertRaisesRegex(RuntimeError, "not every program is green"):
            self.c.vector_publish(doc, os.path.join(self.d, "pub-loose", "NC"))
        self.assertFalse(os.path.exists(os.path.join(self.d, "pub-loose")))

    def test_3_on_the_line_with_tabs_goes_red_and_is_not_published(self):
        doc = self.name("Line through")
        self.c.vector_new(doc, 8, 6, 0.75, date="11-17-2026")
        self.c.vector_add_shape(doc, "rect", id="b", x0=2, y0=2, x1=6, y1=4)
        self.c.vector_add_op(doc, "profile", ["b"], side="on", tool=5, tabs=4)
        r = self.c.wait(self.c.vector_generate(doc), 1800)
        self.assertEqual(r["status"], "done", r.get("error"))
        q = [x for st in self.c.vector_tree(doc)["setups"] for x in st["programs"]][0]
        self.assertEqual(q["light"], "red")
        self.assertIn("ON THE LINE the engine places NO tabs", q["status"])
        with self.assertRaisesRegex(RuntimeError, "not every program is green"):
            self.c.vector_publish(doc, os.path.join(self.d, "pub-line", "NC"))


if __name__ == "__main__":
    unittest.main()
