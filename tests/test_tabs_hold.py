"""T1 (11-17-2026, the R4 bull relief plaque): a cut-out's tabs must HOLD the part, and the engine's own audit must say what wood they
really leave.

The fault: the engine's "tab width" is the length of PATH the bit is lifted over (toolpaths._ring_passes), not the wood left. A round
bit of diameter D lifted over a length L leaves L - D of wood at the centre line of the cut. The plaque's cut-out - 12 tabs typed 1/4
in wide, the 1/2 in bit T1 - leaves less than nothing at every tab: the 18 x 12 panel comes loose on the last passes, and neither the
own audit nor CozyCheck noticed. Two helpers measured it independently (R4 report step 4; VERIFY check 1).

THE RULE these tests are written from (not from one sample):
  * the own audit of a cut-out with tabs works out, from the WRITTEN program and for the bit that cuts it, each tab's wood: its width
    at the narrowest (on a straight run: the lift's length less the bit's diameter, never below zero; on a corner or an arc: the
    straight distance between the two cuts, which is less) and its height above the blank's bottom;
  * a tab HOLDS when it leaves at least 1/16 in of wood across the cut and has some height. If fewer tabs hold than were asked for, the
    program FAILS its own audit, and that failure reaches the tree (red), Generate and the publish gate like every other audit failure;
  * a tab that holds but leaves less than the width typed PASSES, and its message says the wood really left and what to type (the
    wood wanted plus the bit's diameter) - so nobody thinks a 3/8 tab leaves 3/8;
  * no program file changes: this card is a check.
Why "holds" is 1/16 in and not "the width typed": with today's meaning of tab width NO tab can leave the width typed (L - D < L), so
that rule would turn every cut-out in the shop red, the default one included (T5 1/4 in bit, 3/8 in tab: 1/8 in of wood). Joe decides.

Every width in these tests is also measured by this file's own reader and its own grid of square cells (CELL = 0.004 in), which
share no code with the audit. What the grid cannot see: anything narrower than a cell. The audit and the grid must agree on a width
within TOL = 0.012 in (3 cells); the largest difference seen when this was written was 0.009 in."""
import math
import os
import re
import tempfile
import unittest

import numpy as np
from scipy import ndimage
from shapely import contains_xy
from shapely.geometry import Point, Polygon, box

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.vector import bits as B
from cozy.vector import program as PG
from cozy.vector import sim
from cozy.vector import toolpaths as TP
from cozy.vector import workspace as W

CELL = 0.004            # my grid's cell, inches
TOL = 0.012             # how close the audit and my grid must agree on a width (3 cells)
MIN_WOOD = 0.0625       # the least wood a tab may leave and still be said to hold
_PIECES = {}


# ---------------------------------------------------------------------------------------------- my own measure (no audit code)
def m_read(nc):
    """[(g, x, y, z)] - G0 / G1, absolute inches"""
    out, mode, pos = [], None, [None, None, None]
    for raw in open(nc, encoding="ascii").read().splitlines():
        code = re.sub(r"\([^)]*\)", "", raw).strip().upper()
        if not code or code.startswith(("G28", "G4", "G90", "G20", "G54", "S", "M", "T")):
            continue
        g = re.findall(r"\bG0?([0-3])\b", code)
        if g:
            mode = int(g[-1])
        c = dict(re.findall(r"([XYZ])(-?\d*\.?\d+)", code))
        if not c:
            continue
        assert mode in (0, 1), raw
        pos = [float(c[k]) if k in c else pos[i] for i, k in enumerate("XYZ")]
        out.append((mode, pos[0], pos[1], pos[2]))
    return out


def m_pieces(nc):
    """every feed move with a known start: (x0, y0, z0, x1, y1, z1)"""
    if nc not in _PIECES:
        out, prev = [], None
        for g, x, y, z in m_read(nc):
            here = None if None in (x, y, z) else (x, y, z)
            if g == 1 and prev is not None and here is not None:
                out.append(prev + here)
            prev = here
        _PIECES[nc] = out
    return _PIECES[nc]


def m_lifts(nc, T):
    """the LIFTS of a cut-out: the stretches of its path that no pass ever travels at or below the blank's bottom (while the program
    does go through elsewhere), in the order the program first reaches them: [dict(mid, start, end, length, chord, z)].
    length is along the path, chord straight from one end to the other, z the lowest pass over it."""
    zt = -float(T) + 1e-6
    deep, high, first = set(), {}, {}
    for n, (x0, y0, z0, x1, y1, z1) in enumerate(m_pieces(nc)):
        if math.hypot(x1 - x0, y1 - y0) <= 1e-9:
            continue
        k = tuple(sorted(((round(x0, 4), round(y0, 4)), (round(x1, 4), round(y1, 4)))))
        if z0 <= zt and z1 <= zt:
            deep.add(k)
        else:
            high[k] = min(high.get(k, 9.0), z0, z1)
            first.setdefault(k, n)
    never = [k for k in high if k not in deep]
    if not deep or not never:
        return []
    tiny = CELL                                                # (a stretch shorter than a cell is not a lift: the 4-decimal text of a
                                                               #  program can put the same point 0.0001 apart on two passes)
    at = {}
    for k in never:
        for p in k:
            at.setdefault(p, []).append(k)
    out, seen = [], set()
    for k0 in sorted(never, key=first.get):
        if k0 in seen:
            continue
        comp, todo = [], [k0]
        while todo:                                            # the pieces joined end to end with this one
            k = todo.pop()
            if k in seen:
                continue
            seen.add(k)
            comp.append(k)
            todo += [q for p in k for q in at[p] if q not in seen]
        ends = [p for k in comp for p in k if sum(1 for q in at[p] if q in comp) == 1]
        assert len(ends) == 2, "a lift that is not one open stretch"
        chain, here, used = [ends[0]], ends[0], set()
        while len(used) < len(comp):
            k = next(q for q in at[here] if q in comp and q not in used)
            used.add(k)
            here = k[1] if k[0] == here else k[0]
            chain.append(here)
        seg = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(chain, chain[1:])]
        L, acc, mid = sum(seg), 0.0, chain[0]
        for (a, b), d in zip(zip(chain, chain[1:]), seg):      # the point half way along the lift
            if acc + d >= L / 2:
                t = (L / 2 - acc) / d
                mid = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
                break
            acc += d
        s, e = chain[0], chain[-1]
        if L < tiny:
            continue
        out.append(dict(mid=mid, start=s, end=e, length=L, chord=math.hypot(e[0] - s[0], e[1] - s[1]), z=min(high[k] for k in comp)))
    return out


def m_thickness(nc, dia, T, cx, cy, half, cell=CELL):
    """(xs, ys, wood thickness) on a square window: under each cell centre, the lowest pass that comes within the bit's radius of it"""
    r = dia / 2.0
    n = int(round(2 * half / cell)) + 1
    xs, ys = cx - half + cell * np.arange(n), cy - half + cell * np.arange(n)
    top = np.zeros((n, n))
    for x0, y0, z0, x1, y1, z1 in m_pieces(nc):
        if min(z0, z1) >= 0:
            continue
        j0, j1 = int(np.searchsorted(xs, min(x0, x1) - r)), int(np.searchsorted(xs, max(x0, x1) + r, side="right"))
        i0, i1 = int(np.searchsorted(ys, min(y0, y1) - r)), int(np.searchsorted(ys, max(y0, y1) + r, side="right"))
        if j1 <= j0 or i1 <= i0:
            continue
        X, Y = np.meshgrid(xs[j0:j1], ys[i0:i1])
        dx, dy = x1 - x0, y1 - y0
        L2 = dx * dx + dy * dy
        t = np.clip(((X - x0) * dx + (Y - y0) * dy) / L2, 0.0, 1.0) if L2 > 1e-18 else np.zeros(X.shape)
        hit = np.hypot(X - (x0 + t * dx), Y - (y0 + t * dy)) <= r
        sub = top[i0:i1, j0:j1]
        sub[hit] = np.minimum(sub[hit], (z0 + t * (z1 - z0))[hit])
    return xs, ys, np.maximum(0.0, top + float(T))


def m_neck(nc, dia, T, part, at, half=None, cell=CELL, kerf_out=None):
    """the one tab at `at` (a point on the cut's centre line): (joined to the waste?, narrowest wood, wood height at `at`).
    WOOD = cells with more than 0.002 in left. The part and the waste are joined when wood cells link them (4-connected). The
    narrowest width: twice the largest distance-to-the-cut that still links them (bisection), less one cell.
    kerf_out: how far the kerf's outer wall is from the part (default: the bit's diameter)."""
    half = half or (dia + 0.45)
    xs, ys, th = m_thickness(nc, dia, T, at[0], at[1], half, cell)
    X, Y = np.meshgrid(xs, ys)
    wood = th > 0.002
    inside = contains_xy(part.buffer(-0.03), X, Y) & wood
    outside = ~contains_xy(part.buffer((kerf_out if kerf_out is not None else dia) + 0.03), X, Y) & wood
    assert inside.any() and outside.any(), "my window shows no part or no waste"
    dist = ndimage.distance_transform_edt(wood) * cell

    def linked(t):
        lab, _ = ndimage.label(dist > t)
        return bool(np.intersect1d(lab[inside & (dist > t)], lab[outside & (dist > t)]).size)

    i, j = int(round((at[1] - ys[0]) / cell)), int(round((at[0] - xs[0]) / cell))
    if not linked(0.0):
        return False, 0.0, float(th[i, j])
    lo, hi = 0.0, half
    for _ in range(14):
        m = (lo + hi) / 2
        lo, hi = (m, hi) if linked(m) else (lo, m)
    return True, max(0.0, 2 * lo - cell), float(th[i, j])


# ---------------------------------------------------------------------------------------------- the engine's own generator and post
def cut(part, tool, count, width, height, T=0.75, depth=None, step=0.17, ramp=1.0, name="cut", tmp=None):
    """a cut-out made the way the workspace makes it (workspace.build's own tab line, toolpaths.profile, program.write); returns
    (the written .nc, the audit spec as workspace.build hands it over - with the tabs as typed)"""
    depth = round(T + 0.035, 4) if depth is None else depth
    tabs = dict(count=count, width=width, height=height + max(0.0, depth - T)) if count else None
    segs = TP.profile(part, None, "outside", tool, depth, step, 100, 20, "climb", tabs, ramp or None)
    f = os.path.join(tmp or tempfile.mkdtemp(prefix="tabs_"), name + ".nc")
    PG.write(f, segs, "TEST", name, name, tool, "a", "d", "s", "1")
    x0, y0, x1, y1 = part.bounds
    spec = dict(kind="profile", stock=(x0 - 1.0, y0 - 1.0, x1 + 1.0, y1 + 1.0, T), tool=tool, region=part, side="outside", depth=depth)
    if count:
        spec["tabs"] = dict(count=count, width=width, height=height)
    return f, spec


def tab_fails(a):
    return [x for x in a["fails"] if "TABS" in x.upper()]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="tabs_")

    def tearDown(self):
        cleanup(self.tmp)

    def audit(self, f, spec):
        a = sim.audit(f, spec)
        a.pop("field", None)
        return a

    def tabs(self, a, why=""):
        self.assertIn("tabs", a, "the own audit of a cut-out with tabs says nothing about its tabs " + why)
        return a["tabs"]

    def nearest(self, each, at):
        self.assertTrue(each, f"the audit found no tab at all (looking for one near {at})")
        return min(each, key=lambda b: math.hypot(b["at"][0] - at[0], b["at"][1] - at[1]))


# ---------------------------------------------------------------------------------------------- the rule, on straight runs
class StraightRuns(Base):
    SQ = box(2.0, 2.0, 6.0, 5.0)

    def test_wood_left_is_the_lift_less_the_bit_for_every_bit_and_every_lift(self):
        """1/8, 1/4 and 1/2 in bits; lifts shorter than the bit, equal to it, and longer by 1/32, 1/16, 1/8 and 3/8"""
        # T4 is a 1/8 bit with a 1/2 flute: its collet nut stands 1/4 above the flute, so it cuts through 1/2 stock, not 3/4
        # (3/4 + 0.035 would put the nut 0.035 into the wood - the audit is right to fail that, so the run uses wood it can cut)
        for tool, h, T in ((4, 0.1, 0.5), (5, 0.125, 0.75), (1, 0.125, 0.75)):
            D = B.bit(tool)["dia"]
            for lift in (D - 0.0625, D, D + 0.03125, D + 0.0625, D + 0.125, D + 0.375):
                with self.subTest(tool=tool, lift=lift):
                    want = max(0.0, lift - D)
                    f, spec = cut(self.SQ, tool, 4, lift, h, T=T, name=f"T{tool}_{lift:g}", tmp=self.tmp)
                    lf = m_lifts(f, T)
                    self.assertEqual(len(lf), 4)
                    for L in lf:                               # my reader: four straight lifts of that length; my grid: L - D
                        self.assertAlmostEqual(L["length"], lift, places=3)
                        self.assertAlmostEqual(L["chord"], L["length"], places=6)
                        joined, w, hh = m_neck(f, D, T, self.SQ, L["mid"])
                        self.assertEqual(joined, want > CELL, (L, w))
                        self.assertAlmostEqual(w, want, delta=TOL)
                    a = self.audit(f, spec)
                    t = self.tabs(a)
                    self.assertEqual(t["asked"]["count"], 4)
                    self.assertEqual(t["found"], 4 if want > 0 else 0, t["each"])
                    for L in lf if want > 0 else []:           # the audit: the same, exactly, for each tab
                        b = self.nearest(t["each"], L["mid"])
                        self.assertAlmostEqual(b["wood_in"], want, delta=0.001)
                        self.assertAlmostEqual(b["height_in"], h, delta=0.001)
                    holds = want >= MIN_WOOD - 1e-9
                    self.assertEqual(t["hold"], 4 if holds else 0)
                    self.assertEqual(t["pass_"], holds)
                    self.assertEqual(bool(tab_fails(a)), not holds, a["fails"])
                    if holds:
                        self.assertTrue(a["pass_"], a["fails"])
                    else:
                        self.assertFalse(a["pass_"])

    def test_the_bull_plaque_cut_out_fails_for_its_tabs(self):
        """R4's own numbers: 18 x 12 panel, 22 x 16 x 1 blank, T1 1/2 in, 12 tabs 1/4 wide 0.15 tall, 1.02 deep, 0.25 per pass"""
        panel = box(2.0, 2.0, 20.0, 14.0)
        f, spec = cut(panel, 1, 12, 0.25, 0.15, T=1.0, depth=1.02, step=0.25, ramp=0.0,
                      name="Bull relief plaque REVIEW ONLY, NOT FOR MACHINE Cut-out", tmp=self.tmp)
        lf = m_lifts(f, 1.0)
        self.assertEqual(len(lf), 12)
        for L in lf:
            self.assertAlmostEqual(L["length"], 0.25, places=3)
            self.assertAlmostEqual(L["z"], -0.85, places=4)
        for L in lf[:1] + lf[5:6] + lf[-1:]:                   # my grid: the first, a middle and the last tab join nothing
            self.assertEqual(m_neck(f, 0.5, 1.0, panel, L["mid"])[:2], (False, 0.0))
        a = self.audit(f, spec)
        self.assertFalse(a["pass_"], "0 of 12 tabs hold the 18 x 12 panel and the own audit PASSES")
        t = self.tabs(a)
        self.assertEqual((t["hold"], t["asked"]["count"], t["found"]), (0, 12, 0))
        msg = tab_fails(a)
        self.assertEqual(len(msg), 1, a["fails"])
        for words in ("Bull relief plaque REVIEW ONLY, NOT FOR MACHINE Cut-out.nc",     # which program
                      "0 of 12 tabs hold",                                             # how many hold out of how many
                      "NO wood is left across the cut",                                # the wood left
                      "1/2 in bit T1",                                                 # the bit that did it
                      "type a tab width of 3/4 in",                                    # what to type
                      "the wood wanted plus the bit's diameter"):
            self.assertIn(words, msg[0])

    def test_a_quarter_inch_bit_lifted_over_three_eighths_passes_and_says_one_eighth(self):
        """the shop's default cut-out (T5, 4 tabs 3/8 wide 1/8 tall): 3/8 - 1/4 = 1/8 in of wood. It holds; the message must say 1/8"""
        f, spec = cut(self.SQ, 5, 4, 0.375, 0.125, name="default", tmp=self.tmp)
        for L in m_lifts(f, 0.75):
            joined, w, hh = m_neck(f, 0.25, 0.75, self.SQ, L["mid"])
            self.assertTrue(joined)
            self.assertAlmostEqual(w, 0.125, delta=TOL)
            self.assertAlmostEqual(hh, 0.125, delta=0.001)
        a = self.audit(f, spec)
        self.assertTrue(a["pass_"], a["fails"])
        t = self.tabs(a)
        self.assertEqual((t["hold"], t["asked"]["count"]), (4, 4))
        self.assertEqual([b["wood_in"] for b in t["each"]], [0.125] * 4)
        self.assertTrue(t["less_than_typed"])
        for words in ("4 of 4 hold", "wood left across the cut 1/8 in", "1/8 in tall", "LESS than typed (3/8 in wide",
                      "1/4 in bit T5", "type a tab width of 5/8 in", "the wood wanted plus the bit's diameter"):
            self.assertIn(words, t["message"])

    def test_every_tab_is_measured_the_first_and_the_last_too_with_the_ramp_running_through_the_first(self):
        """a 1-1/2 in square: the first tab's centre is 0.85 in along the path, inside the 1 in ramp the pass starts with"""
        part = box(3.0, 3.0, 4.5, 4.5)
        ring = part.buffer(0.125, quad_segs=32).exterior.length
        self.assertLess(ring / 8, 1.0)                         # (k + 0.5) L / n, k = 0, n = 4: the first tab is inside the ramp
        f, spec = cut(part, 5, 4, 0.5, 0.125, ramp=1.0, name="ramp", tmp=self.tmp)
        lf = m_lifts(f, 0.75)
        self.assertEqual(len(lf), 4)
        a = self.audit(f, spec)
        t = self.tabs(a)
        self.assertEqual(len(t["each"]), 4)
        for k, L in enumerate(lf):                             # in program order: lf[0] is the first tab, lf[-1] the last
            joined, w, hh = m_neck(f, 0.25, 0.75, part, L["mid"])
            self.assertTrue(joined, k)
            b = self.nearest(t["each"], L["mid"])
            self.assertAlmostEqual(b["wood_in"], w, delta=TOL, msg=f"tab {k}")
            self.assertAlmostEqual(b["height_in"], hh, delta=0.002, msg=f"tab {k}")
            self.assertAlmostEqual(b["height_in"], 0.125, delta=0.001, msg=f"tab {k}")
        self.assertEqual(len({tuple(b["at"]) for b in t["each"]}), 4)
        self.assertEqual(t["hold"], 4)

    def test_tab_height_above_and_below_the_last_pass_depth(self):
        """passes at -0.17 -0.34 -0.51 -0.68 -0.785 in 3/4 stock. A tab 0.05 tall tops out at -0.70, BELOW the pass before the last
        (only the last pass lifts); 0.125 tall at -0.625 (two passes lift); 0.30 tall at -0.45 (three). The wood's height is the tab's"""
        for h, lifted in ((0.05, 1), (0.125, 2), (0.30, 3)):
            with self.subTest(height=h):
                f, spec = cut(self.SQ, 5, 4, 0.5, h, name=f"h{h:g}", tmp=self.tmp)
                top = -0.75 + h
                over = {round(z1, 4) for x0, y0, z0, x1, y1, z1 in m_pieces(f) if abs(z0 - top) < 1e-4 and abs(z1 - top) < 1e-4}
                self.assertEqual(over, {round(top, 4)})
                self.assertEqual(sum(1 for z in TP.levels(0.785, 0.17) if z < top - 1e-9), lifted)
                a = self.audit(f, spec)
                t = self.tabs(a)
                for L in m_lifts(f, 0.75):
                    joined, w, hh = m_neck(f, 0.25, 0.75, self.SQ, L["mid"])
                    self.assertAlmostEqual(hh, h, delta=0.001)
                    b = self.nearest(t["each"], L["mid"])
                    self.assertAlmostEqual(b["height_in"], h, delta=0.001)
                    self.assertAlmostEqual(b["wood_in"], 0.25, delta=0.001)
                self.assertEqual(t["hold"], 4)
                self.assertFalse(tab_fails(a))

    def test_a_tab_taller_than_the_blank_is_passed_over_in_the_air_and_holds(self):
        """1/4 in stock, a tab typed 0.30 tall: the bit crosses it above the blank's top. The wood there is the whole 1/4 in"""
        f, spec = cut(self.SQ, 5, 4, 0.5, 0.30, T=0.25, depth=0.285, step=0.125, name="tall", tmp=self.tmp)
        lf = m_lifts(f, 0.25)
        self.assertEqual(len(lf), 4)
        self.assertGreater(min(L["z"] for L in lf), 0.0)        # my reader: every lift is above Z0
        a = self.audit(f, spec)
        t = self.tabs(a)
        for L in lf:
            joined, w, hh = m_neck(f, 0.25, 0.25, self.SQ, L["mid"])
            self.assertTrue(joined)
            self.assertAlmostEqual(hh, 0.25, delta=0.001)
            b = self.nearest(t["each"], L["mid"])
            self.assertAlmostEqual(b["wood_in"], 0.25, delta=0.001)
            self.assertAlmostEqual(b["height_in"], 0.25, delta=0.001)
        self.assertEqual((t["hold"], t["asked"]["count"]), (4, 4))
        self.assertFalse(tab_fails(a), a["fails"])

    def test_a_tab_with_no_height_holds_nothing(self):
        """tab height 0: the "tab" tops out at the blank's bottom face - no wood at all, whatever its width"""
        f, spec = cut(self.SQ, 5, 4, 0.75, 0.0, name="h0", tmp=self.tmp)
        self.assertEqual(m_lifts(f, 0.75), [])                 # my reader: nothing stays above the bottom
        a = self.audit(f, spec)
        t = self.tabs(a)
        self.assertEqual((t["hold"], t["asked"]["count"]), (0, 4))
        self.assertTrue(tab_fails(a))
        self.assertFalse(a["pass_"])

    def test_two_parts_in_one_program_are_both_counted(self):
        """two plates cut out by one program: 4 tabs on each ring = 8 asked, 8 found"""
        both = box(2.0, 2.0, 4.0, 4.0).union(box(5.5, 2.0, 7.5, 4.0))
        f, spec = cut(both, 5, 4, 0.375, 0.125, name="two", tmp=self.tmp)
        self.assertEqual(len(m_lifts(f, 0.75)), 8)
        t = self.tabs(self.audit(f, spec))
        self.assertEqual((t["hold"], t["asked"]["count"], t["found"]), (8, 8, 8))
        f, spec = cut(both, 5, 4, 0.25, 0.125, name="two_bad", tmp=self.tmp)
        a = self.audit(f, spec)
        t = self.tabs(a)
        self.assertEqual((t["hold"], t["asked"]["count"]), (0, 8))
        self.assertIn("0 of 8 tabs hold", tab_fails(a)[0])


# ---------------------------------------------------------------------------------------------- no tabs, short paths
class NoTabsAndShortPaths(Base):
    SQ = box(2.0, 2.0, 6.0, 5.0)

    def test_zero_tabs_through_with_no_hold_down_fails(self):
        """(T1f, Rowan's ruling 11-18-2026: replaces T1's test_zero_tabs_is_not_judged - a held card's test superseded by the ordered
        rule, not loosened) a cut-out that goes through with no tabs asked for and NO hold-down handed over comes loose: it fails. Hold-
        downs not handed over are no hold-down (unknown is not a hold); a screw into the part, handed over, holds it"""
        f, spec = cut(self.SQ, 5, 0, 0.375, 0.125, name="none", tmp=self.tmp)
        self.assertNotIn("tabs", spec)
        self.assertNotIn("keepouts", spec)                           # nothing said about hold-downs
        a = self.audit(f, spec)
        self.assertFalse(a["pass_"])
        loose = [x for x in a["fails"] if "the part will come loose" in x]
        self.assertEqual(len(loose), 1, a["fails"])
        self.assertNotIn("tabs", a)                                   # no tab check: there are no tabs to judge
        spec["tabs"] = dict(count=0, width=0.375, height=0.125)   # and a count of 0 handed over is the same
        a = self.audit(f, spec)
        self.assertEqual(len([x for x in a["fails"] if "the part will come loose" in x]), 1, a["fails"])
        spec["keepouts"] = [dict(type="circle", name="screw 1", x=4.0, y=3.5, r=0.25, floor=0.0)]
        a = self.audit(f, spec)
        self.assertTrue(a["pass_"], a["fails"])

    def test_a_profile_that_does_not_go_through_is_not_failed_for_its_tabs(self):
        """tabs typed on a 1/4 in deep profile in 3/4 stock: nothing is cut free, so no tab can fail"""
        f, spec = cut(self.SQ, 5, 4, 0.25, 0.125, T=0.75, depth=0.25, step=0.125, name="shallow", tmp=self.tmp)
        a = self.audit(f, spec)
        self.assertFalse(tab_fails(a), a["fails"])
        t = self.tabs(a)
        self.assertFalse(t["cut_through"])
        self.assertIn("NOT cut free", t["message"])

    def test_a_path_so_short_the_tabs_overlap_never_cuts_through_and_says_so(self):
        """a 1/2 in square, 4 tabs 3/4 wide on a 2.79 in path: the lifts run into each other, the last passes never come down"""
        part = box(3.0, 3.0, 3.5, 3.5)
        self.assertLess(part.buffer(0.125, quad_segs=32).exterior.length / 4, 0.75)
        f, spec = cut(part, 5, 4, 0.75, 0.125, name="overlap", tmp=self.tmp)
        self.assertEqual(m_lifts(f, 0.75), [])
        self.assertGreater(min(min(p[2], p[5]) for p in m_pieces(f)), -0.75)      # my reader: nothing reaches the bottom
        a = self.audit(f, spec)
        self.assertFalse(a["pass_"], "a through cut-out whose tabs run together (NOT cut free) must be refused")
        self.assertTrue(tab_fails(a), a["fails"])
        t = self.tabs(a)
        self.assertFalse(t["cut_through"])
        self.assertFalse(t["pass_"])
        self.assertEqual((t["hold"], t["asked"]["count"]), (4, 4))
        self.assertIn("the cut does not go through the blank", t["message"])
        self.assertIn("NOT cut free", t["message"])
        thin = 0.75 + min(min(p[2], p[5]) for p in m_pieces(f))                   # my reader: the lowest the bit ever goes
        self.assertIn(f"a skin {thin:.3f} in tall at its thinnest", t["message"])

    def test_tabs_nearly_touching_on_a_short_path_are_each_measured(self):
        """the same square, tabs 0.60 wide: four short slots through, four tabs round the corners. My grid joins each to the waste"""
        part = box(3.0, 3.0, 3.5, 3.5)
        f, spec = cut(part, 5, 4, 0.60, 0.125, name="near", tmp=self.tmp)
        lf = m_lifts(f, 0.75)
        self.assertEqual(len(lf), 4)
        a = self.audit(f, spec)
        t = self.tabs(a)
        self.assertEqual((t["hold"], t["asked"]["count"], t["found"]), (4, 4, 4))
        self.assertFalse(tab_fails(a))
        self.assertTrue(t["cut_through"])
        for L in lf:
            self.assertTrue(m_neck(f, 0.25, 0.75, part, L["mid"], half=0.5)[0])

    def test_one_long_tab_round_most_of_a_small_part_is_not_called_cut_loose(self):
        """one tab 2.6 in long on the 2.79 in path: a slot shorter than the bit goes through, everything else is tab. The two ends of
        that slot are close together across OPEN CUT - that is not the tab's width"""
        part = box(3.0, 3.0, 3.5, 3.5)
        f, spec = cut(part, 5, 1, 2.6, 0.125, name="one", tmp=self.tmp)
        lf = m_lifts(f, 0.75)
        self.assertEqual(len(lf), 1)
        self.assertLess(lf[0]["chord"], 0.25)                  # my reader: the lift's two ends are less than a bit apart
        a = self.audit(f, spec)
        t = self.tabs(a)
        self.assertEqual((t["hold"], t["asked"]["count"], t["found"]), (1, 1, 1))
        self.assertFalse(tab_fails(a), a["fails"])
        self.assertGreater(t["each"][0]["wood_in"], 1.0)


# ---------------------------------------------------------------------------------------------- arcs and corners
class ArcsAndCorners(Base):
    def check_each(self, f, spec, part, D, T=0.75, kerf_out=None, half=None):
        """every lift my reader finds: the audit's width for it against my grid's; returns [(lift, the audit's tab, my width)]"""
        a = self.audit(f, spec)
        t = self.tabs(a)
        out = []
        for L in m_lifts(f, T):
            joined, w, hh = m_neck(f, D, T, part, L["mid"], half=half or max(D + 0.45, L["length"] / 2 + D + 0.2), kerf_out=kerf_out)
            if joined:
                b = self.nearest(t["each"], L["mid"])
                self.assertAlmostEqual(b["wood_in"], w, delta=TOL, msg=str(L))
            else:
                self.assertFalse([b for b in t["each"] if math.hypot(b["at"][0] - L["mid"][0], b["at"][1] - L["mid"][1]) < L["length"] / 2
                                  and b["wood_in"] > TOL], L)
                b = None
            out.append((L, b, w if joined else 0.0))
        return a, t, out

    def test_tabs_on_an_arc_leave_less_than_the_lift_less_the_bit(self):
        """round parts: the lift is measured along the arc, the wood between the two cuts straight across - the chord less the bit"""
        for rad, tool, lift in ((1.5, 5, 0.375), (0.3, 5, 0.375), (0.5, 1, 0.6), (0.5, 1, 0.75)):
            with self.subTest(radius=rad, tool=tool, lift=lift):
                D = B.bit(tool)["dia"]
                part = Point(4.0, 4.0).buffer(rad, quad_segs=64)
                f, spec = cut(part, tool, 4, lift, 0.125, name=f"round{rad:g}_{tool}_{lift:g}", tmp=self.tmp)
                R = rad + D / 2
                chord = 2 * R * math.sin(lift / (2 * R))
                a, t, each = self.check_each(f, spec, part, D)
                self.assertEqual(len(each), 4)
                for L, b, w in each:
                    self.assertAlmostEqual(L["chord"], chord, delta=0.002)
                    self.assertAlmostEqual(b["wood_in"], chord - D, delta=0.002)
                    self.assertLessEqual(b["wood_in"], lift - D + 1e-6)
                self.assertEqual(t["hold"], 4 if chord - D >= MIN_WOOD else 0)
                self.assertEqual(bool(tab_fails(a)), chord - D < MIN_WOOD)


    def test_a_tab_round_an_outside_corner_leaves_the_chord_less_the_bit(self):
        """a 3 x 2 plate: with 1, 5 or 7 tabs one lands on a corner, where the path turns round the part. The lift is still 1/2 in
        along the path, but its two ends are closer together than that"""
        part = box(2.0, 2.0, 5.0, 4.0)
        for tool, n, lift in ((5, 1, 0.5), (5, 5, 0.5), (5, 7, 0.5), (1, 2, 0.9)):
            with self.subTest(tool=tool, tabs=n):
                D = B.bit(tool)["dia"]
                f, spec = cut(part, tool, n, lift, 0.125, name=f"corner_{tool}_{n}", tmp=self.tmp)
                a, t, each = self.check_each(f, spec, part, D)
                self.assertEqual(len(each), n)
                bent = [(L, b, w) for L, b, w in each if L["length"] - L["chord"] > 0.01]
                self.assertTrue(bent, "no tab landed on a corner: the test's shape is wrong")
                for L, b, w in bent:
                    self.assertAlmostEqual(L["length"], lift, places=3)
                    self.assertAlmostEqual(b["wood_in"], L["chord"] - D, delta=0.002)
                    self.assertLess(b["wood_in"], lift - D - 0.05)   # the lift less the bit would say too much
                for L, b, w in each:
                    if L not in [q[0] for q in bent]:
                        self.assertAlmostEqual(b["wood_in"], lift - D, delta=0.001)
                self.assertEqual(t["hold"], n)
                self.assertIn("a tab on a corner or a curve leaves less than one on a straight run", t["message"])

    ELL = Polygon([(2, 2), (6, 2), (6, 3.5), (3.5, 3.5), (3.5, 6), (2, 6)])

    def test_a_default_tab_in_an_inside_corner_is_too_thin_and_fails(self):
        """an L-shaped part, the shop default tab (T5, 3/8 wide) with 3 tabs: one lands in the inside corner of the L, where the two
        cuts close in on it across the corner: 3/64 in of wood. The other two leave 1/8. 2 of 3 hold: a failure"""
        f, spec = cut(self.ELL, 5, 3, 0.375, 0.125, name="ell3", tmp=self.tmp)
        a, t, each = self.check_each(f, spec, self.ELL, 0.25)
        self.assertEqual(len(each), 3)
        inner = [(L, b, w) for L, b, w in each if math.hypot(L["mid"][0] - 3.625, L["mid"][1] - 3.625) < 0.2]
        self.assertEqual(len(inner), 1, "no tab landed in the inside corner: the test's shape is wrong")
        L, b, w = inner[0]
        self.assertAlmostEqual(L["length"], 0.375, places=3)
        self.assertAlmostEqual(b["wood_in"], L["chord"] - 0.25, delta=0.002)
        self.assertLess(b["wood_in"], MIN_WOOD)
        self.assertLess(w, MIN_WOOD)                            # my grid: joined, but by less than 1/16
        self.assertEqual((t["hold"], t["asked"]["count"], t["found"]), (2, 3, 3))
        msg = tab_fails(a)
        self.assertEqual(len(msg), 1)
        for words in ("2 of 3 tabs hold", f"the weakest leaves {b['wood_in']:.3f} in of wood", "a tab must leave at least 1/16 in",
                      "a tab on a corner or a curve leaves less than one on a straight run"):
            self.assertIn(words, msg[0])
        self.assertNotIn("comes loose", msg[0])                 # two tabs still hold it

    def test_a_wider_tab_in_the_same_inside_corner_holds(self):
        f, spec = cut(self.ELL, 5, 3, 0.5, 0.125, name="ell3wide", tmp=self.tmp)
        a, t, each = self.check_each(f, spec, self.ELL, 0.25)
        inner = [(L, b, w) for L, b, w in each if math.hypot(L["mid"][0] - 3.625, L["mid"][1] - 3.625) < 0.2]
        self.assertEqual(len(inner), 1)
        self.assertGreaterEqual(inner[0][1]["wood_in"], MIN_WOOD)
        self.assertLess(inner[0][1]["wood_in"], 0.25 - 0.05)    # still well under the 1/4 a straight run gets
        self.assertEqual((t["hold"], t["asked"]["count"]), (3, 3))
        self.assertFalse(tab_fails(a))

    def two_rings(self, last_pass, count, width):
        """the L cut out with stock to leave 0.02 and a separate last pass: cam2d_more.profile_plus, as workspace.build calls it"""
        from cozy.vector import cam2d_more as C2
        eff = dict(side="outside", allowance=0.02, last_pass=last_pass, tool=5, depth=0.785, depth_per_pass=0.17, feed=100, plunge=20,
                   direction="climb", ramp=1.0)
        segs, final = C2.profile_plus(self.ELL, [], eff, dict(count=count, width=width, height=0.125 + 0.035))
        f = os.path.join(self.tmp, f"two_rings_{last_pass:g}_{count}.nc")
        PG.write(f, segs, "TEST", "two_rings", "two_rings", 5, "a", "d", "s", "1")
        spec = dict(kind="profile", stock=(1.0, 1.0, 7.0, 7.0, 0.75), tool=5, region=final, side="outside", depth=0.785,
                    tabs=dict(count=count, width=width, height=0.125))
        return (f, final) + self.check_each(f, spec, final, 0.25, kerf_out=0.25 + last_pass)

    def test_stock_to_leave_and_a_last_pass_the_wood_left_is_what_both_rings_leave(self):
        """a profile with stock to leave and a separate last pass cuts TWO rings a little apart, each with its own lifts, placed by
        each ring's own length - on an L they do not line up. The wood left is what both leave: measured from the written program"""
        f, final, a, t, each = self.two_rings(0.05, 6, 0.5)
        self.assertEqual(len(each), 12)                         # my reader: 6 lifts on each ring
        self.assertEqual((t["found"], t["asked"]["count"], t["hold"]), (6, 6, 6))     # the audit: 6 pieces of wood
        self.assertLessEqual(max(b["wood_in"] for b in t["each"]), 0.25 + 1e-6)       # never more than one ring alone leaves (1/2 - 1/4)
        self.assertLess(min(b["wood_in"] for b in t["each"]), 0.25 - 0.05)            # and less where the lifts do not line up
        self.assertFalse(tab_fails(a))

    def test_stock_to_leave_and_a_last_pass_can_cut_a_default_tab_away(self):
        """the same L with the shop default tab (3/8 wide) and a 0.05 last pass: by either ring alone every tab would leave about
        1/8 in; together one is left about 0.005 in wide. 3 of 4 hold: a failure the lift less the bit would never show"""
        f, final, a, t, each = self.two_rings(0.05, 4, 0.375)
        self.assertEqual(len(each), 8)
        self.assertEqual((t["found"], t["asked"]["count"], t["hold"]), (4, 4, 3))
        thin = min(b["wood_in"] for b in t["each"])
        self.assertLess(thin, 0.012)
        self.assertLess(min(w for L, b, w in each), 0.012)      # my grid: the same tab is under 3 cells wide
        self.assertIn("3 of 4 tabs hold", tab_fails(a)[0])
        self.assertIn("a tab must leave at least 1/16 in", tab_fails(a)[0])


# ---------------------------------------------------------------------------------------------- the workspace: spec, tree, publish
class InTheWorkspace(unittest.TestCase):
    """the failure travels like every other own-audit failure: Generate's result, the tree's red light and status, the publish gate;
    a cut-out that holds says the wood really left in the tree and on the READ FIRST sheet"""
    @classmethod
    def setUpClass(cls):
        cls.eng, cls.d = temp_engine()
        cls.c = Cozy("Rowan", cls.eng)

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.d)

    def job(self, name, t, tool=None, **kw):
        c = self.c
        c.vector_new(name, 8, 6, t, date="11-17-2026")
        c.vector_add_shape(name, "rect", id="plate", x0=2, y0=2, x1=6, y1=4)
        c.vector_add_op(name, "profile", ["plate"], label="Cut-out", **(dict(tool=tool) if tool else {}), **kw)
        return name

    def progs(self, name):
        return [q for s in self.c.vector_tree(name)["setups"] for q in s["programs"]]

    def test_1_the_audit_is_handed_the_tabs_as_typed(self):
        name = self.job("Spec REVIEW ONLY NOT FOR MACHINE", 0.75, tabs=6, tab_width="5/16", tab_height="3/16")
        s = W.plan(self.c, name)["setups"][0]
        segs, spec = W.build(s["programs"][0], s)
        self.assertEqual(spec.get("tabs"), dict(count=6, width=0.3125, height=0.1875),
                         "workspace.build does not hand the cut-out's tabs to the own audit")
        name = self.job("Spec none REVIEW ONLY NOT FOR MACHINE", 0.75, tabs=0)
        s = W.plan(self.c, name)["setups"][0]
        self.assertNotIn("tabs", W.build(s["programs"][0], s)[1])

    def test_2_the_why_line_says_what_the_tab_width_leaves_before_anything_is_generated(self):
        name = self.job("Why REVIEW ONLY NOT FOR MACHINE", 0.75)
        why = self.progs(name)[0]["why"]["tabs"]
        self.assertIn("4 tabs 3/8 in wide x 1/8 in of wood hold the part", why)        # woodworking fractions in why line
        self.assertIn("0.25 in bit T5 leaves 0.125 in of wood across the cut", why)       # and what that width really leaves
        self.c.vector_set(name, "op1", "tab_width", "1/4")                                # Joe's choice counts
        self.assertIn("0.25 in bit T5 leaves 0 in of wood across the cut", self.progs(name)[0]["why"]["tabs"])
        self.c.vector_set(name, "op1", "tab_width", "3/4")
        self.c.vector_set(name, "op1", "tool", 1)                                         # and so does the bit
        self.assertIn("0.5 in bit T1 leaves 0.25 in of wood across the cut", self.progs(name)[0]["why"]["tabs"])

    def test_3_a_cut_out_whose_tabs_leave_no_wood_goes_red_and_cannot_be_published(self):
        """the plaque's cut-out in small: a 1/2 in bit, 4 tabs 1/4 wide, 1 in stock. Everything else about it is in order"""
        name = self.job("Loose REVIEW ONLY NOT FOR MACHINE", 1, tool=1, tabs=4, tab_width="1/4", tab_height=0.15)
        r = self.c.wait(self.c.vector_generate(name), 900)
        self.assertEqual(r["status"], "done", r.get("error"))
        res = r["result"][0] if isinstance(r["result"], list) else r["result"]
        self.assertFalse(res["pass_"], "Generate PASSED a cut-out with 0 of 4 tabs holding")
        mine = [x for x in res["fails"] if "TABS DO NOT HOLD" in x]
        self.assertEqual(len(mine), 1, res["fails"])
        self.assertTrue(mine[0].startswith("own audit: TABS DO NOT HOLD"), mine[0])
        self.assertIn("0 of 4 tabs hold", mine[0])
        self.assertIn("type a tab width of 3/4 in", mine[0])
        self.assertEqual([x for x in res["fails"] if x not in mine], [], "the job fails for something else as well")
        q = self.progs(name)[0]
        self.assertEqual(q["light"], "red")
        self.assertIn("TABS DO NOT HOLD", q["status"])
        self.assertIn(q["file"], q["status"])
        self.assertEqual(q["audit"]["tabs"]["hold"], 0)
        self.assertFalse(self.c.vector_tree(name)["all_green"])
        with self.assertRaisesRegex(RuntimeError, "not every program is green"):
            self.c.vector_publish(name, os.path.join(self.d, "out-loose", "NC"))
        self.assertFalse(os.path.exists(os.path.join(self.d, "out-loose")))

    def test_4_a_cut_out_whose_tabs_hold_is_green_and_says_the_wood_left_in_the_tree_and_on_the_sheet(self):
        """the shop default: T5 1/4 in, 4 tabs 3/8 wide: green, and nobody is left thinking a 3/8 tab leaves 3/8"""
        name = self.job("Held REVIEW ONLY NOT FOR MACHINE", 0.75)
        r = self.c.wait(self.c.vector_generate(name), 900)
        self.assertEqual(r["status"], "done", r.get("error"))
        q = self.progs(name)[0]
        self.assertEqual(q["light"], "green", q["status"])
        self.assertTrue(q["status"].startswith("PASS (own audit + CozyCheck)"), q["status"])
        for words in ("TABS: 4 of 4 hold", "wood left across the cut 1/8 in", "LESS than typed (3/8 in wide", "type a tab width of 5/8 in"):
            self.assertIn(words, q["status"])
        self.assertEqual(q["audit"]["tabs"]["each"][0]["wood_in"], 0.125)
        man = self.c.vector_publish(name, os.path.join(self.d, "out-held", "NC"))
        self.assertEqual(len(man["programs"]), 1)
        sheet = open(os.path.join(self.d, "out-held", "READ FIRST.md"), encoding="utf-8").read()
        self.assertIn("TABS: 4 of 4 hold - wood left across the cut 1/8 in", sheet)
        self.assertIn("type a tab width of 5/8 in", sheet)

    def test_5_a_cut_out_made_green_before_this_check_is_not_green_any_more(self):
        """a tabbed cut-out's record from before the card must not stay green (and publishable) unchecked: its inputs hash changes,
        so the tree shows it yellow until it is generated - and checked - again. Programs without tabs keep their hash"""
        name = self.job("Before REVIEW ONLY NOT FOR MACHINE", 0.75)
        s = W.plan(self.c, name)["setups"][0]
        p = s["programs"][0]

        def before(p):                                         # the inputs hash exactly as bb7c9f29 computed it for a profile
            eff = {k: v for k, v in p["eff"].items() if not (k == "face" and v == "top")}
            return W._h([W.GEN_VERSION, s["date"], s["job"], s["stock"], s["keepouts"], p["id"], p["file"], p["tool"], eff, p["geo"], p["prov"]])
        self.assertNotEqual(W._inputs_hash(s, p), before(p), "a tabbed cut-out made green before the tab check would stay green")
        bare = dict(p, eff=dict(p["eff"], tabs=0))
        self.assertEqual(W._inputs_hash(s, bare), before(bare))
        pocket = dict(p, kind="pocket")
        self.assertEqual(W._inputs_hash(s, pocket), before(pocket))


if __name__ == "__main__":
    unittest.main()
