"""CARD R2 (rotary, 11-17-2026) - RED first: the rotary check looks at bit load, and reports straight plunges, as the flat check does.

Found on Joe's Queen Anne R3 leg (independent check, verify-r3-leg-1117, CHECK 4): the Detail Finish (T7, the 1/4 in ball) drops
17/32 in almost straight down into solid wood at 200 in/min and then cuts a post mortise the full width of the bit, 25/32 in deep and
1-1/16 in long, in ONE pass (lines 85084 to 85088) - about 0.18 sq in of wood where the flat check's limit for this bit is 0.0625
(a 1/4 x 1/4 slot). The program passed "own audit + CozyCheck": CozyCheck M4's rotary run (run_rotary) checks Masso words, rapids
into wood, the core and the gouge - no bit load, no plunge depth.

What these tests ask of run_rotary, with the flat check's own per-bit limits (cozycheck_m4.LOAD_LIMIT / PECK_MAX, which are Joe's
cozycheck.py numbers, + cozy.vector.bits for the bits it does not know):
  * BIT LOAD: a cutting pass that takes a bigger cross-section of wood than the bit's limit FAILS the program, and the failure names
    the line, the place and the figure. One limit is not the flat one: T1, the 1/2 in rough bit, may take 0.125 sq in on the rotary -
    its full width 1/4 in deep, the shop's proven rotary rough level (the T1B cabriole, 10-17) and Joe's 10-13 allowance in the flat
    check itself ("T1 1/4 deep along the grain"); the flat 0.12 would refuse every rough the engine makes;
  * STRAIGHT PLUNGES deeper into wood than the bit's plunge limit are measured and REPORTED in the program's warnings, with line and
    depth. They are not a failure in this card: the engine's own rotary rough plunges 0.3 to 0.5 in at a block's corners on every
    job, and an existing engine test (tests/test_rotary3d.py) asserts that such a rough passes the rotary check;
  * a light finish pass, an ordinary rough pass and the shop's 1/4 in rough level still PASS (passes before and after: no crying wolf).
The programs are small made-up ones written by the engine's own rotary writer, plus the leg's own six lines. Nothing here changes
how a program is generated."""
import os
import re
import unittest

import numpy as np

from common import cleanup, temp_engine
from cozy.cam import cozycheck_m4 as CC4
from cozy.vector import rotary as RW

R, LEN = 1.5, 6.0                                                # a round 3 in blank, 6 long
HEAD = ["G90 G94 G17", "G20", "G28 G91 Z0.", "G90", "T7 M6", "S18000 M3", "G4 P2000", "G54"]
TAIL = ["M5", "G28 G91 Z0.", "G90", "M30"]


def program(d, name, tool, passes, feed=200.0, plunge=30.0):
    """one pass per list of (x, depth below the blank surface) points, all at A0, written by the engine's rotary writer"""
    segs = [dict(pts=np.array([(x, 0.0, -dep) for x, dep in pts], float), feed=feed, plunge=plunge) for pts in passes]
    f = os.path.join(d, name + ".nc")
    RW.write(f, segs, "R2 TEST", name, name, tool, R, LEN)
    return f


def by_hand(d, name, body):
    f = os.path.join(d, name + ".nc")
    with open(f, "w", encoding="ascii", newline="\n") as fh:
        fh.write("\n".join([f"(R2 TEST - {name})"] + HEAD + body + TAIL) + "\n")
    return f


def check(d, f, dia=2 * R, x1=LEN):
    rep = CC4.run_rotary(dict(name="r2", out=os.path.join(d, "out-" + os.path.basename(f)[:-3]),
                              rotary=dict(dia=dia, x0=0.0, x1=x1, res_x=0.02, res_a=1.0, core_r=0.25), programs=[dict(file=f)]))
    return rep["programs"][0]


def line_of(f, text):
    return next(n for n, s in enumerate(open(f).read().splitlines(), 1) if s.strip() == text)


class RotaryBitLoad(unittest.TestCase):
    def refused_for_load(self, p, f, limit, lo, hi, deep_line, what):
        self.assertFalse(p["pass_"], what)
        text = " | ".join(p["fails"])
        self.assertIn(limit, text, "the failure does not give the bit's limit")
        self.assertTrue(lo < (p.get("max_load_in2") or 0.0) < hi, f"the measured section is not between {lo} and {hi} sq in: {p.get('max_load_in2')}")
        self.assertIn(f"{p['max_load_in2']:.4f}".rstrip("0"), text, "the failure does not give the measured figure")
        named = [int(n) for n in re.findall(r"line (\d+)", text)]
        self.assertIn(line_of(f, deep_line), named, f"the failure does not name the line of the deepest cut ({deep_line}): {text}")
        self.assertRegex(text, r"X ?\d+\.\d+", "the failure does not say where along the blank")
        return text

    def test_a_full_width_slot_three_times_the_limit_is_refused(self):
        """T7 (limit 0.0625 sq in) eased down a ramp - so no plunge is in question - to 3/4 in deep, then 2 in along at that depth: the
        full 1/4 in width x 3/4 in = about 0.18 sq in"""
        _, d = temp_engine()
        try:
            f = program(d, "slot", 7, [[(1.0, 0.0), (2.0, 0.75), (4.0, 0.75)]])
            text = self.refused_for_load(check(d, f), f, "0.0625", 0.15, 0.21, "G1 X4.0000",
                                         "the rotary check PASSED a 1/4 in ball cutting its full width 3/4 in deep in one pass "
                                         "(about 0.18 sq in; the flat check's limit for T7 is 0.0625)")
            self.assertIn("T7", text)
        finally:
            cleanup(d)

    def test_the_half_inch_rough_bit_over_its_rotary_limit_is_refused(self):
        """T1 eased down to 0.32 in deep, its full 1/2 in width: 0.16 sq in, over the 0.125 it may take on the rotary"""
        _, d = temp_engine()
        try:
            f = program(d, "rough-deep", 1, [[(1.0, 0.0), (2.0, 0.32), (4.0, 0.32)]], feed=150.0)
            text = self.refused_for_load(check(d, f), f, "0.125", 0.14, 0.17, "G1 X4.0000",
                                         "the rotary check PASSED a 1/2 in bit cutting its full width 0.32 in deep (0.16 sq in)")
            self.assertIn("T1", text)
        finally:
            cleanup(d)

    def test_the_legs_mortise_slot_is_refused(self):
        """the Detail Finish's own lines 85084 to 85089 (T7, A269.8167, F200), on wood standing 1.697 in from the centreline as the Deep
        Finish left it there"""
        _, d = temp_engine()
        try:
            f = by_hand(d, "leg-lines", ["G0 Z2.7902", "G93 G1 A269.8167 F1200.0", "G94", "G0 X7.1400", "G0 Z1.7500", "G1 Z1.6450 F30",
                                         "G1 X7.1200 Z1.1165 F200", "G1 X7.0800 Z1.1161", "G1 X7.0600 Z0.9225", "G1 X6.0000", "G0 Z2.7902"])
            p = check(d, f, dia=2 * 1.697, x1=9.0)
            self.assertFalse(p["pass_"], "the rotary check PASSED the leg's mortise slot: the 1/4 in ball, full width, 25/32 in deep in one pass")
            text = " | ".join(p["fails"])
            self.assertTrue(0.12 < (p.get("max_load_in2") or 0.0) < 0.22, f"the measured section is not about 0.18 sq in: {p.get('max_load_in2')}")
            slot = {line_of(f, s) for s in ("G1 X7.1200 Z1.1165 F200", "G1 X7.0800 Z1.1161", "G1 X7.0600 Z0.9225", "G1 X6.0000")}
            named = {int(n) for n in re.findall(r"line (\d+)", text)}
            self.assertTrue(named & slot, f"the failure names none of the slot's lines {sorted(slot)}: {text}")
        finally:
            cleanup(d)

    def test_a_deep_straight_plunge_is_reported_with_its_line_and_depth(self):
        """T7 (deepest straight plunge 0.20 in) pushed 1/2 in straight down into the blank and lifted out: no pass, so no bit load"""
        _, d = temp_engine()
        try:
            f = by_hand(d, "plunge", ["G0 Z2.2500", "G93 G1 A0.0000 F1200.0", "G94", "G0 X1.0000", "G0 Z1.6500", "G1 Z1.0000 F30", "G0 Z2.2500"])
            p = check(d, f)
            hit = [x for x in (p.get("warnings") or []) + p["fails"] if "plunge" in x.lower()]
            self.assertTrue(hit, f"a 1/4 in ball plunged 1/2 in straight down into wood (limit 0.20) and the report says nothing of it: "
                                 f"fails {p['fails']} warnings {p.get('warnings')}")
            self.assertIn(f"line {line_of(f, 'G1 Z1.0000 F30')}", hit[0], "the report does not name the plunge's line")
            dep = [float(v) for v in re.findall(r"(\d\.\d+) in", hit[0])]
            self.assertTrue(any(0.45 < v < 0.55 for v in dep), f"the report does not give the plunge's depth (about 0.5 in): {hit[0]}")
            self.assertEqual(p.get("deep_plunges"), 1)
        finally:
            cleanup(d)

    def test_a_light_finish_pass_and_the_shops_rough_levels_still_pass(self):
        _, d = temp_engine()
        try:
            fin = check(d, program(d, "skin", 7, [[(1.0, 0.03), (4.0, 0.03)]]))                  # 1/4 x 0.03: plunge 0.03
            self.assertTrue(fin["pass_"], f"a 0.03 in finish skin was refused: {fin['fails']}")
            rough = check(d, program(d, "rough", 1, [[(1.0, 0.2), (4.0, 0.2)]], feed=150.0))     # 1/2 x 0.2 = 0.10 sq in, plunge 0.2 (0.30)
            self.assertTrue(rough["pass_"], f"a 1/2 in bit 0.2 in deep was refused: {rough['fails']}")
            level = check(d, program(d, "level", 1, [[(1.0, 0.25), (4.0, 0.25)]], feed=150.0))   # the proven rotary rough: 1/4 a level, full width
            self.assertTrue(level["pass_"], f"the shop's own rotary rough level (T1, 1/4 in, full width) was refused: {level['fails']}")
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
