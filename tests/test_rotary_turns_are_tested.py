"""CARD R3 (rotary, 11-17-2026) - RED first: a table turn is tested against the wood standing at that moment, like a rapid.

Found on Joe's Queen Anne R3 leg (independent check, verify-r3-leg-1117, CHECK 1 b): the engine writes every table turn as a feed
move in inverse time ("G93 G1 A101.1813 F1200.0", then "G94"), and in the Rough and the Rest Rough the turns are made with the bit as
low as 1.33 in from the centreline. CozyCheck M4's rotary run (run_rotary) tests only G0 moves as rapids and cuts every G1 move into
the wood - so a turn that swept the bit through standing wood would be counted as a cut and never reported. (On the stated block an
independent replay found none of the leg's 2,269 turns in wood; with a round blank loaded, 86 of them were, up to 1-3/4 in deep.)

What these tests ask of run_rotary:
  * a table turn (A changes, X and Z still) written as a G1 feed move that sweeps the bit through standing wood FAILS the program,
    and the failure names the turn's line and how deep the wood was over the bit;
  * the same turn written as a rapid (G0 A...) fails too - it is tested all the way round, not only where it starts and stops;
  * a turn made above the wood, or low over wood that has been cut away, still passes (this one passes before and after).
A turn through wood is still taken off the simulated wood afterwards (the spinning bit would cut it), so nothing else in the report
moves. Small made-up programs; nothing here changes how a program is generated."""
import os
import re
import unittest

from common import cleanup, temp_engine
from cozy.cam import cozycheck_m4 as CC4

HEAD = ["(R3 TEST)", "G90 G94 G17", "G20", "G28 G91 Z0.", "G90", "T1 M6", "S15000 M3", "G4 P2000", "G54", "G0 Z2.2500"]
TAIL = ["G0 Z2.2500", "M5", "G28 G91 Z0.", "G90", "M30"]
SQUARE = dict(square=2.0, axis=[1.0, 1.0], up_deg=90.0)        # a 2 x 2 block on its middle: faces 1.0 from the axis, corners 1.414


def check(d, name, body, section=None):
    f = os.path.join(d, name + ".nc")
    with open(f, "w", encoding="ascii", newline="\n") as fh:
        fh.write("\n".join(HEAD + body + TAIL) + "\n")
    rep = CC4.run_rotary(dict(name=name, out=os.path.join(d, "out-" + name),
                              rotary=dict(dia=3.0, x0=0.0, x1=6.0, res_x=0.02, res_a=1.0, core_r=0.25, section=section), programs=[dict(file=f)]))
    return rep["programs"][0], {s: n for n, s in enumerate(open(f).read().splitlines(), 1)}


class RotaryTurnsAreTested(unittest.TestCase):
    def turn_fail(self, p, line, lo, hi, what):
        self.assertFalse(p["pass_"], what)
        hit = [x for x in p["fails"] if "turn" in x.lower()]
        self.assertTrue(hit, f"no failure speaks of the table turn: {p['fails']}")
        self.assertIn(f"line {line}", hit[0], f"the failure does not name the turn's line ({line}): {hit[0]}")
        deep = [float(v) for v in re.findall(r"(\d\.\d+) in", hit[0])]
        self.assertTrue(any(lo < v < hi for v in deep), f"the failure does not say how deep the wood was over the bit ({lo} to {hi} in): {hit[0]}")

    def test_a_turn_made_down_in_a_slot_is_refused(self):
        """round 3 in blank: T1 cuts a slot 0.3 in deep and 1 in long at A0, then the table turns a quarter turn with the bit still
        down in it - the 1/2 in bit is dragged sideways through 0.3 in of standing wood"""
        _, d = temp_engine()
        try:
            p, ln = check(d, "slot-turn", ["G93 G1 A0.0000 F1200.0", "G94", "G0 X2.0000", "G0 Z1.6500", "G1 Z1.2000 F30", "G1 X3.0000 F100",
                                           "G93 G1 A90.0000 F240.0", "G94"])
            self.turn_fail(p, ln["G93 G1 A90.0000 F240.0"], 0.25, 0.35,
                           "the rotary check PASSED a table turn made with the bit 0.3 in down in standing wood (it counted the turn as a cut)")
        finally:
            cleanup(d)

    def test_a_low_turn_over_a_blocks_corner_is_refused_and_a_high_one_passes(self):
        """a 2 x 2 block: with the bit at 1.30 from the axis a face (1.0) is clear but the corner (1.414) comes round into it; at
        1.50 the corner passes under"""
        _, d = temp_engine()
        try:
            low, ln = check(d, "corner-low", ["G93 G1 A0.0000 F1200.0", "G94", "G0 X3.0000", "G0 Z1.3000", "G93 G1 A90.0000 F240.0", "G94"], SQUARE)
            self.turn_fail(low, ln["G93 G1 A90.0000 F240.0"], 0.08, 0.13,
                           "the rotary check PASSED a table turn that swings a block's corner 0.11 in into the bit")
            high, _ = check(d, "corner-high", ["G93 G1 A0.0000 F1200.0", "G94", "G0 X3.0000", "G0 Z1.5000", "G93 G1 A90.0000 F240.0", "G94"], SQUARE)
            self.assertTrue(high["pass_"], f"a turn made above the block's corner was refused: {high['fails']}")
        finally:
            cleanup(d)

    def test_a_rapid_turn_is_tested_all_the_way_round(self):
        """the same low quarter turn written G0 A90: clear where it starts (a face up) and where it stops (the next face up), the
        corner in between"""
        _, d = temp_engine()
        try:
            p, ln = check(d, "corner-rapid", ["G93 G1 A0.0000 F1200.0", "G94", "G0 X3.0000", "G0 Z1.3000", "G0 A90.0000"], SQUARE)
            self.assertFalse(p["pass_"], "the rotary check PASSED a rapid table turn that swings a block's corner 0.11 in into the bit "
                                         "(it looked only where the turn starts and stops)")
            text = " | ".join(p["fails"])
            self.assertIn(f"line {ln['G0 A90.0000']}", text, f"the failure does not name the turn's line: {text}")
        finally:
            cleanup(d)

    def test_turns_in_the_air_and_over_wood_already_cut_away_still_pass(self):
        _, d = temp_engine()
        try:
            air, _ = check(d, "air", ["G93 G1 A0.0000 F1200.0", "G94", "G0 X2.0000", "G0 Z1.6500", "G93 G1 A180.0000 F120.0", "G94"])
            self.assertTrue(air["pass_"], f"a turn above the blank was refused: {air['fails']}")
            # the block's corners are turned off first (a pass along X at each corner, 0.2 in below it), then the low turn is clear
            body = ["G93 G1 A0.0000 F1200.0", "G94"]
            for a in (45, 135, 225, 315):
                body += ["G0 Z2.2500", f"G93 G1 A{a}.0000 F240.0", "G94", "G0 X2.5000", "G0 Z1.5000", "G1 Z1.2140 F30", "G1 X3.5000 F100"]
            body += ["G0 Z2.2500", "G93 G1 A0.0000 F240.0", "G94", "G0 X3.0000", "G0 Z1.3000", "G93 G1 A360.0000 F60.0", "G94"]
            cut, _ = check(d, "corners-off", body, SQUARE)
            self.assertTrue(cut["pass_"], f"a low turn over corners that were cut away first was refused: {cut['fails']}")
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
