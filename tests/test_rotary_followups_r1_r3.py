"""CARD R1/R3 follow-ups (rotary, 11-17-2026) - RED first.

Found by the independent check of R1 to R4 (verify-cards-rotary-1117, CHECK 3 and FIXES 7, 8):
  * R1: a block job's program header still says "(SETUP: rotary: blank in the 80 mm chuck, tailstock on the right ...)" - the chuck is
    3-5/32 across and the leg's block 3-13/32 x 4-51/64; the engine has no data on how a block is held. The header must say it is the
    block, and that how it is held is not in the data (the READ FIRST's "Held:" line too). A round job keeps its words.
  * R3: a table turn that also moves X or Z a hair (0.001 in) was read as a cut and passed - the bit swung a block's corner 0.114 in
    into its side and nothing was said. A move that turns the table while moving X and Z by less than the bit's radius (and by far less
    than the arc it turns through) is tested as a turn as well as cut. A move that travels further is a cut and stays one (a twist).
  * R3: a rapid table turn (G0 A..) through wood was reported as "0.0049 in deep" - the first place over 0.003 - where the corner reaches
    0.114: it must report the deepest place of that turn."""
import os
import re
import unittest

import numpy as np

from common import cleanup, temp_engine
from cozy.cam import cozycheck_m4 as CC4
from cozy.core.api import Cozy
from cozy.vector import readfirst as RF
from cozy.vector import workspace as W

HEAD = ["G90 G94 G17", "G20", "G28 G91 Z0.", "G90", "T1 M6", "S18000 M3", "G4 P2000", "G54"]
TAIL = ["M5", "G28 G91 Z0.", "G90", "M30"]
SQUARE = dict(rect=[2.0, 2.0], axis=[1.0, 1.0], up_deg=90.0)      # faces 1.0 from the line, corners 1.414


def nc(d, name, body):
    f = os.path.join(d, name + ".nc")
    with open(f, "w", encoding="ascii", newline="\n") as fh:
        fh.write("\n".join([f"(FOLLOW-UP TEST - {name})"] + HEAD + body + TAIL) + "\n")
    return f


def check(d, f):
    return CC4.run_rotary(dict(name="fu", out=os.path.join(d, "out-" + os.path.basename(f)[:-3]),
                               rotary=dict(dia=3.0, x0=0.0, x1=6.0, res_x=0.02, res_a=1.0, core_r=0.1, section=SQUARE),
                               programs=[dict(file=f)]))["programs"][0]


def low_turn(move):
    """the bit at X 2, its tip 1.30 from the line (under the block's corners, over its faces), then `move` - a quarter turn"""
    return ["G0 Z2.5000", "G93 G1 A0.0000 F1200.0", "G94", "G0 X2.0000", "G0 Z1.3000", move, "G94", "G0 Z2.5000"]


def line_of(f, text):
    with open(f) as fh:
        return next(n for n, s in enumerate(fh.read().splitlines(), 1) if s.strip() == text)


def rod(n=72, L=3.0, r=0.8, dy=0.15, dz=-0.1):
    th = np.linspace(0, 2 * np.pi, n, endpoint=False)
    P = lambda x, t: (x, dy + r * np.sin(t), dz + r * np.cos(t))
    tris = []
    for i in range(n):
        a, b = th[i], th[(i + 1) % n]
        tris += [*P(0, a), *P(L, a), *P(L, b), *P(0, a), *P(L, b), *P(0, b)]
    return tris


def header(path):
    out = []
    with open(path, encoding="ascii") as fh:
        for ln in fh.read().splitlines():
            if not ln.startswith("("):
                break
            out.append(ln)
    return out


class HeldIsNotInTheData(unittest.TestCase):
    def test_a_block_jobs_header_and_read_first_do_not_put_the_block_in_the_80mm_chuck(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new_rotary("Block", 3.5, 4.0, date="11-17-2026")
            c.cam_rotary_projection("Block", tris=rod(), strategy="rotary3d", blank="block")
            c.mfg_set("Block", "op1", "deep_rough_tool", 0)
            r = W.generate(c, "Block", "op1/rough", log=lambda *a: None)
            setup = [ln for ln in header(r["file"]) if ln.startswith("(SETUP:")]
            self.assertEqual(len(setup), 1, header(r["file"]))
            self.assertNotIn("80 mm chuck", setup[0], f"a block job's header puts the block in the 80 mm chuck: {setup[0]}")
            self.assertIn("BLOCK", setup[0].upper())
            self.assertIn("not in the data", setup[0].lower(), f"the header does not say how the block is held is not in the data: {setup[0]}")
            tree = c.vector_tree("Block")
            state = {p["id"]: dict(masso_min=1.0, audit=dict(gouge_in=0.0, uncut_pct=None)) for s in tree["setups"] for p in s["programs"]}
            out = os.path.join(d, "sheets")
            os.makedirs(out)
            RF.write(c, "Block", tree, state, out)
            held = [ln for ln in open(os.path.join(out, "READ FIRST.md"), encoding="utf-8").read().splitlines() if "**Held:**" in ln]
            self.assertEqual(len(held), 1)
            self.assertIn("not in the data", held[0].lower(), f"the READ FIRST says how the block is held as if it were known: {held[0]}")
        finally:
            cleanup(d)

    def test_a_round_jobs_header_keeps_its_chuck(self):
        """(passes before and after FU). Amended by R2d-2 on Rowan's ruling (11-18): the SETUP line (116 characters) now goes on at most
        100 a line like every other header line, so the words are checked joined - the SETUP line and its "(  ...)" lines after it - and
        "80 mm chuck" stays whole on the SETUP line itself."""
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new_rotary("Round", 3.0, 6.0, date="11-17-2026")
            c.cam_rotary_projection("Round", tris=rod(L=4.0, dy=0.0, dz=0.0), strategy="rotary3d")
            c.mfg_set("Round", "op1", "deep_rough_tool", 0)
            r = W.generate(c, "Round", "op1/rough", log=lambda *a: None)
            head = header(r["file"])
            i = next(n for n, ln in enumerate(head) if ln.startswith("(SETUP:"))
            setup = [head[i]]
            for ln in head[i + 1:]:
                if not ln.startswith("(  "):
                    break
                setup.append(ln)
            self.assertEqual(" ".join(x.strip("()").strip() for x in setup),
                             "SETUP: rotary: blank in the 80 mm chuck, tailstock on the right, zero X on the chuck-end face, Z on the centreline")
            self.assertIn("80 mm chuck", setup[0])
            self.assertEqual([len(x) for x in setup if len(x) > 100], [], setup)
        finally:
            cleanup(d)


class TurnsWithAHairOfTravel(unittest.TestCase):
    def test_a_turn_that_also_moves_x_or_z_a_hair_is_tested_as_a_turn(self):
        _, d = temp_engine()
        try:
            for name, move in (("x", "G93 G1 X2.0010 A90.0000 F1200.0"), ("z", "G93 G1 Z1.3010 A90.0000 F1200.0")):
                f = nc(d, "hair-" + name, low_turn(move))
                p = check(d, f)
                hit = [x for x in p["fails"] if "TURN" in x.upper()]
                self.assertTrue(hit, f"a quarter turn that also moves {name.upper()} 0.001 swings the block's corner about 0.11 in into the bit's "
                                     f"side and the check says nothing of a turn: {p['fails']}")
                self.assertIn(f"line {line_of(f, move)}", hit[0])
                dep = [float(v) for v in re.findall(r"(\d\.\d+) in \(", hit[0])]
                self.assertTrue(any(0.09 < v < 0.13 for v in dep), hit[0])
        finally:
            cleanup(d)

    def test_a_move_that_travels_while_the_table_turns_is_still_a_cut(self):
        """(passes before and after) the bit at 1.30 turned 90 degrees while it travels 1 in along X: a twist cut, not a table turn"""
        _, d = temp_engine()
        try:
            p = check(d, nc(d, "twist", low_turn("G93 G1 X3.0000 A90.0000 F60.0")))
            self.assertFalse([x for x in p["fails"] if "TABLE TURN" in x.upper()], p["fails"])
        finally:
            cleanup(d)

    def test_a_rapid_turn_through_wood_reports_its_deepest_place(self):
        _, d = temp_engine()
        try:
            f = nc(d, "g0turn", ["G0 Z2.5000", "G93 G1 A0.0000 F1200.0", "G94", "G0 X2.0000", "G0 Z1.3000", "G0 A90.0000", "G0 Z2.5000"])
            p = check(d, f)
            hit = [x for x in p["fails"] if "RAPID" in x.upper() and f"line {line_of(f, 'G0 A90.0000')}" in x]
            self.assertTrue(hit, p["fails"])
            dep = [float(v) for v in re.findall(r"(\d\.\d+) in deep", hit[0])]
            self.assertTrue(dep and 0.09 < max(dep) < 0.13, f"the rapid turn swings the corner about 0.11 in into the bit; the report says: {hit[0]}")
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
