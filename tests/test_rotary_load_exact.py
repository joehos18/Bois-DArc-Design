"""CARD R2b (rotary, 11-17-2026) - RED first: the rotary bit-load and plunge check measures the wood the bit really meets, judges a cut AT
its limit as allowed, sees plunges written in steps, nearly straight or while the table turns, and says what it found where a person
reads it.

Found by the independent check of card R2 (verify-cards-rotary-1117, CHECK 3 and 4, "seven things" 2 to 5):
  * the load kept ONE radius per ray and read the thin ridge two passes left standing as a full column: the engine's own Rough of a
    1.6 in spindle in a 3 in round blank read 0.1435 sq in where the pass takes 0.126 (exact geometry);
  * "load > limit": the 1/2 in bit full width exactly 1/4 in deep on a FLAT face is 0.125 sq in - the cut the 0.125 limit was set to
    allow - and was refused (the first test of it was on a round blank, where the curve makes it 0.1215);
  * a plunge written as three steps with no lift, with 0.001 in of X travel, or while the table turns 2 degrees, was not seen;
  * the plunge warnings reached no published sheet: the tree said "PASS (own audit + CozyCheck)" and READ FIRST said plunges passed.

What these tests ask, from the rules (the flat check's load and plunge rule, cozycheck_m4 LOAD_LIMIT / PECK_MAX):
  * LOAD = the cross-section of the wood standing in the bit's way, in the plane square to X: proven against answers worked out here
    without the engine (formulas for a flat face; for a ridge and an off-centre block's corner, every cell of a 0.0005 in grid);
  * a cut AT a bit's limit passes, a cut over it is refused - at the default T1 limit of 0.125 AND at Joe's flat 0.12 (a job's own
    "load_limit", as the flat check's per-job override): the limit is Joe's to choose, the comparison must be right at either;
  * a PLUNGE is a move down with no travel or steeper than a stated angle, added up over moves with no travel between, Z down while
    only the table turns included; its warning gives the line, the depth, and how much wood it meets against the same plunge into
    solid wood (a plunge half off the end of the blank is about half, one into solid wood all of it);
  * a peck that lifts back out before going deeper is two plunges, each judged on its own (passes before and after);
  * through Generate AND Publish (rule CALL 70), on a round job and a block job made here: the round job's Rough is judged on the true
    figure (not 0.14), and every warning a program carries is in the tree's status line and in the published READ FIRST's table."""
import math
import os
import re
import unittest

import numpy as np

from common import cleanup, temp_engine
from cozy.cam import cozycheck_m4 as CC4
from cozy.core.api import Cozy
from cozy.vector import workspace as W

HEAD = ["G90 G94 G17", "G20", "G28 G91 Z0.", "G90", "T{t} M6", "S18000 M3", "G4 P2000", "G54"]
TAIL = ["M5", "G28 G91 Z0.", "G90", "M30"]
ROUND = dict(dia=3.0)                                                        # a round 3 in blank (radius 1.5)
BLOCK = dict(dia=3.0, section=dict(rect=[2.0, 2.0], axis=[1.0, 1.0], up_deg=90.0))     # a 2 x 2 block round its middle: its faces 1.0 from
                                                                                        # the line, the face up at A0 level (RotaryWood)
OFF = dict(dia=4.0, section=dict(rect=[2.0, 2.4], axis=[0.8, 1.1], up_deg=90.0))     # a block NOT round its middle


def nc(d, name, tool, body):
    f = os.path.join(d, name + ".nc")
    with open(f, "w", encoding="ascii", newline="\n") as fh:
        fh.write("\n".join([f"(R2b TEST - {name})"] + [h.format(t=tool) for h in HEAD] + body + TAIL) + "\n")
    return f


def at(a, z=2.5):
    return [f"G0 Z{z:.4f}", f"G93 G1 A{a:.4f} F1200.0", "G94"]


def along(a, tip, x0=-0.5, x1=4.0, up=2.5):
    """a pass at table angle a, tip `tip` from the turning line, fed in from beyond the blank's chuck end (no plunge into wood)"""
    return at(a, up) + [f"G0 X{x0:.4f}", f"G0 Z{tip:.4f}", f"G1 X{x1:.4f} F150", f"G0 Z{up:.4f}"]


def check(d, f, blank, limit=None, x1=6.0):
    job = dict(name="r2b", out=os.path.join(d, "out-" + os.path.basename(f)[:-3]),
               rotary=dict(dia=blank["dia"], x0=0.0, x1=x1, res_x=0.02, res_a=1.0, core_r=0.1, section=blank.get("section")),
               programs=[dict(file=f)])
    if limit is not None:
        job["load_limit"] = {1: limit}
    return CC4.run_rotary(job)["programs"][0]


def line_of(f, text):
    with open(f) as fh:
        return next(n for n, s in enumerate(fh.read().splitlines(), 1) if s.strip() == text)


# ------------------------------------------------------------------------------------------------ answers worked out without the engine
def stock_xy(blank):
    """is (X, Y) in the stock's own frame inside the raw blank? (RotaryWood: stock angle th at radius r = (r cos th, r sin th); a block's
    stock angle th looks along up_deg + th in its u / v frame, measured from the corner u = v = 0)"""
    sec = blank.get("section")
    if not sec:
        return lambda X, Y: X * X + Y * Y <= (blank["dia"] / 2.0) ** 2
    (sw, sh), (au, av), up = sec["rect"], sec["axis"], math.radians(sec["up_deg"])
    def inside(X, Y):
        u = X * math.cos(up) - Y * math.sin(up) + au
        v = X * math.sin(up) + Y * math.cos(up) + av
        return (u >= 0) & (u <= sw) & (v >= 0) & (v <= sh)
    return inside


def grid_section(blank, cuts, a, tip, half=0.25, res=0.0005):
    """the wood a flat bit of radius `half` meets at table angle a with its tip `tip` from the line, after flat cuts [(a_i, tip_i, half_i)]
    - counted cell by cell (0.0005 in) in the bit's frame: h = r cos(th + A), y = r sin(th + A)"""
    top = 3.0
    y, h = np.meshgrid(np.arange(-half + res / 2, half, res), np.arange(tip + res / 2, top, res))
    t = math.radians(a)
    X, Y = h * math.cos(t) + y * math.sin(t), -h * math.sin(t) + y * math.cos(t)       # back to the stock's frame
    wood = stock_xy(blank)(X, Y)
    for ai, ti, hi in cuts:
        s = math.radians(ai)
        hh, yy = X * math.cos(s) - Y * math.sin(s), X * math.sin(s) + Y * math.cos(s)
        wood &= ~((np.abs(yy) <= hi) & (hh >= ti))
    return float(wood.sum()) * res * res


class LoadIsTheWoodTheBitMeets(unittest.TestCase):
    def test_a_flat_face_full_width_at_known_depths_and_the_limit_at_both_values(self):
        """T1 along the block's flat face (1.0 from the line, level at A0), full width d deep: the section is 0.5 x d exactly. A cut AT
        the limit passes and a cut over it is refused, at the default 0.125 and at Joe's flat 0.12."""
        _, d = temp_engine()
        try:
            for dep in (0.20, 0.24, 0.25, 0.26):
                f = nc(d, f"face{dep:.2f}", 1, along(0.0, 1.0 - dep))
                for limit in (None, 0.12):
                    p = check(d, f, BLOCK, limit)
                    lim = 0.125 if limit is None else limit
                    self.assertAlmostEqual(p.get("max_load_in2") or 0.0, 0.5 * dep, delta=0.0001,
                                           msg=f"T1 full width {dep} deep on a flat face: the section is {0.5 * dep:.4f} sq in, the check read {p.get('max_load_in2')}")
                    allowed = 0.5 * dep <= lim + 1e-9
                    self.assertEqual(p["pass_"], allowed,
                                     f"T1 full width {dep} deep on a flat face = {0.5 * dep:.4f} sq in, limit {lim}: it must be "
                                     f"{'ALLOWED (a cut at the limit is the cut the limit allows)' if allowed else 'REFUSED'} - {p['fails']}")
                    if not allowed:
                        self.assertIn(str(lim), " ".join(p["fails"]), "the refusal does not give the limit it was judged by")
        finally:
            cleanup(d)

    def test_the_quarter_bits_at_their_limit_and_the_ball_by_its_formula(self):
        """T2 (1/4 flat, limit 0.0625) full width 1/4 deep = 0.0625: allowed. T7 (1/4 ball): the section is 0.25 d less the two corners
        the ball does not reach, 2 R^2 (1 - pi / 4) with R = 1/8."""
        _, d = temp_engine()
        try:
            p = check(d, nc(d, "t2", 2, along(0.0, 0.75)), BLOCK)
            self.assertAlmostEqual(p.get("max_load_in2") or 0.0, 0.0625, delta=0.0001)
            self.assertTrue(p["pass_"], f"T2 full width 1/4 deep (0.0625, its limit) was refused: {p['fails']}")
            for dep in (0.2, 0.3):
                p = check(d, nc(d, f"t7-{dep}", 7, along(0.0, 1.0 - dep)), BLOCK)
                known = 0.25 * dep - 2 * 0.125 ** 2 * (1 - math.pi / 4)
                self.assertAlmostEqual(p.get("max_load_in2") or 0.0, known, delta=0.0001, msg=f"T7 {dep} deep: known {known:.5f}")
                self.assertEqual(p["pass_"], known <= 0.0625 + 1e-9, p["fails"])
        finally:
            cleanup(d)

    def test_a_thin_ridge_left_between_two_passes_is_not_read_as_a_full_column(self):
        """the round Rough's case: two passes 1/4 in down at A +-11.45 (their rows touch at the floor and leave a thin ridge standing to
        the blank's surface between them), then the pass 1/2 in down at A0 between them. The wood it meets, counted cell by cell."""
        _, d = temp_engine()
        try:
            body = along(11.45, 1.25) + along(348.55, 1.25) + along(0.0, 1.0)
            f = nc(d, "ridge", 1, body)
            known = grid_section(ROUND, [(11.45, 1.25, 0.25), (-11.45, 1.25, 0.25)], 0.0, 1.0)
            for limit in (None, 0.12):
                p = check(d, f, ROUND, limit)
                self.assertAlmostEqual(p.get("max_load_in2") or 0.0, known, delta=0.0005,
                                       msg=f"the pass between two rows meets {known:.4f} sq in (counted cell by cell); the check read "
                                           f"{p.get('max_load_in2')} - a thin ridge read as a full column?")
                lim = 0.125 if limit is None else limit
                self.assertEqual(p["pass_"], known <= lim + 0.0001, f"limit {lim}: {p['fails']}")
        finally:
            cleanup(d)

    def test_a_cut_across_an_off_centre_blocks_corner_is_its_exact_section(self):
        """a block NOT round its middle, the bit at A 30 with its tip 1.0 from the line: it meets a corner of the block - counted cell by
        cell. (Turned the wrong way round, or read about the block's middle, the figure is a different one.)"""
        _, d = temp_engine()
        try:
            for a in (30.0, 200.0):
                p = check(d, nc(d, f"corner{a:g}", 1, along(a, 1.0)), OFF, limit=1.0)
                known = grid_section(OFF, [], a, 1.0)
                self.assertGreater(known, 0.01)
                self.assertAlmostEqual(p.get("max_load_in2") or 0.0, known, delta=0.0005, msg=f"A{a:g}: known {known:.4f}")
        finally:
            cleanup(d)


class PlungesAreSeenAndSaidFairly(unittest.TestCase):
    def plunge_warning(self, p):
        hit = [x for x in (p.get("warnings") or []) + p["fails"] if "plunge" in x.lower()]
        return hit[0] if hit else None

    def depth_in(self, text):
        return [float(v) for v in re.findall(r"(\d\.\d+) in \(", text)]

    def test_a_plunge_written_in_three_steps_is_one_plunge(self):
        _, d = temp_engine()
        try:
            f = nc(d, "steps", 2, at(0.0) + ["G0 X1.0000", "G0 Z1.6000", "G1 Z1.3333 F30", "G1 Z1.1667", "G1 Z1.0000", "G0 Z2.5000"])
            p = check(d, f, ROUND)
            w = self.plunge_warning(p)
            self.assertTrue(w, "T2 plunged 1/2 in into wood in three steps of 0.17 with no lift between (limit 1/4) and the report says nothing")
            self.assertEqual(p.get("deep_plunges"), 1, "three steps with no travel between are ONE plunge")
            self.assertTrue(any(0.45 < v < 0.55 for v in self.depth_in(w)), w)
            self.assertIn(f"line {line_of(f, 'G1 Z1.0000')}", w)
        finally:
            cleanup(d)

    def test_a_plunge_with_a_hair_of_travel_or_while_the_table_turns_is_a_plunge(self):
        _, d = temp_engine()
        try:
            for name, body, ln in (("hair", ["G0 X1.0000", "G0 Z1.6000", "G1 X1.0010 Z1.0500 F30", "G0 Z2.5000"], "G1 X1.0010 Z1.0500 F30"),
                                   ("turning", ["G0 X1.0000", "G0 Z1.6000", "G93 G1 A2.0000 Z1.0000 F60.0", "G94", "G0 Z2.5000"],
                                    "G93 G1 A2.0000 Z1.0000 F60.0")):
                f = nc(d, name, 2, at(0.0) + body)
                p = check(d, f, ROUND)
                w = self.plunge_warning(p)
                self.assertTrue(w, f"{name}: T2 went about 1/2 in down into wood almost straight ({ln}) and the report says nothing: "
                                   f"{p['fails']} {p.get('warnings')}")
                self.assertIn(f"line {line_of(f, ln)}", w)
                self.assertTrue(any(0.40 < v < 0.55 for v in self.depth_in(w)), w)
        finally:
            cleanup(d)

    def test_the_warning_says_how_much_of_the_bit_meets_wood(self):
        """T1 1/2 in straight down into solid wood: all of what such a plunge takes. Half off the blank's end: about half."""
        _, d = temp_engine()
        try:
            for name, x, lo, hi in (("solid", 2.0, 90, 105), ("half", 0.0, 40, 62)):
                p = check(d, nc(d, name, 1, at(0.0) + [f"G0 X{x:.4f}", "G0 Z1.6000", "G1 Z0.5000 F30", "G0 Z2.5000"]), BLOCK)
                w = self.plunge_warning(p)
                self.assertTrue(w, f"{name}: T1 1/2 in straight down (limit 0.3) - no warning")
                pct = [float(v) for v in re.findall(r"(\d+(?:\.\d+)?) ?%", w)]
                self.assertTrue(pct and lo <= pct[0] <= hi, f"{name}: the warning must say how much of the bit meets wood ({lo} to {hi} %): {w}")
                self.assertRegex(w, r"\d\.\d+ cu in", "the warning does not give the wood the plunge meets")
        finally:
            cleanup(d)

    def test_a_peck_that_lifts_out_before_going_deeper_is_two_plunges(self):
        """(passes before and after) T1 1/4 in down, back up to where it began, 1/4 in more: each peck meets 1/4 in of wood (limit 0.3)"""
        _, d = temp_engine()
        try:
            p = check(d, nc(d, "peck", 1, at(0.0) + ["G0 X2.0000", "G0 Z1.6000", "G1 Z1.2500 F30", "G1 Z1.6000", "G1 Z1.0000", "G0 Z2.5000"]), ROUND)
            self.assertIsNone(self.plunge_warning(p), p.get("warnings"))
            self.assertEqual(p.get("deep_plunges"), 0)
        finally:
            cleanup(d)


# ------------------------------------------------------------------------------------------------ Generate + Publish (CALL 70)
def spindle(n=72, L=4.0, flat_z=0.55, flat_y=-0.45):
    """the cards' own part (tests/test_rotary_blank_truth.py): a 1.6 spindle with two flats"""
    th = np.linspace(0, 2 * np.pi, n, endpoint=False)
    P = lambda x, t: (x, max(0.8 * np.sin(t), flat_y), min(0.8 * np.cos(t), flat_z))
    tris = []
    for i in range(n):
        a, b = th[i], th[(i + 1) % n]
        tris += [*P(0, a), *P(L, a), *P(L, b), *P(0, a), *P(L, b), *P(0, b)]
    return tris


def rod(n=72, L=3.0, r=0.8, dy=0.15, dz=-0.1):
    """a plain 1.6 rod off the design's axis both ways: its block is not centred on the turning line"""
    th = np.linspace(0, 2 * np.pi, n, endpoint=False)
    P = lambda x, t: (x, dy + r * np.sin(t), dz + r * np.cos(t))
    tris = []
    for i in range(n):
        a, b = th[i], th[(i + 1) % n]
        tris += [*P(0, a), *P(L, a), *P(L, b), *P(0, a), *P(L, b), *P(0, b)]
    return tris


class ThroughGenerateAndPublish(unittest.TestCase):
    def make(self, c, name, dia, length, tris, block):
        c.vector_new_rotary(name, dia, length, date="11-17-2026")
        c.cam_rotary_projection(name, tris=tris, strategy="rotary3d", **(dict(blank="block") if block else {}))
        c.mfg_set(name, "op1", "deep_rough_tool", 0)
        W.generate_all(c, name, log=lambda *a: None)
        return {q["id"]: q for s in W.tree(c, name)["setups"] for q in s["programs"]}

    def test_the_round_jobs_rough_is_judged_on_the_wood_it_really_meets(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            t = self.make(c, "Round", 3.0, 6.0, spindle(), False)
            rough = W.load_state(c, "Round")["op1/rough"]
            got = (rough.get("audit") or {}).get("max_load_in2")
            self.assertIsNotNone(got, "the Rough's record does not keep its bit load")
            self.assertLess(got, 0.127, f"the engine's own round Rough read {got} sq in: no pass of it meets more than about 0.126 (exact "
                                        f"geometry) - the thin ridge between two rows read as a full column")
            if t["op1/rough"]["light"] != "green":
                self.assertIn("OVERLOADED", t["op1/rough"]["status"])
                with self.assertRaises(RuntimeError):
                    W.publish(c, "Round", os.path.join(d, "pub", "NC"))
        finally:
            cleanup(d)

    def test_every_warning_reaches_the_tree_and_the_published_read_first(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            t = self.make(c, "Block", 3.5, 4.0, rod(), True)
            st = W.load_state(c, "Block")
            self.assertTrue(all(q["light"] == "green" for q in t.values()), {k: q["status"] for k, q in t.items()})
            warned = {k: (st[k].get("audit") or {}).get("warnings") or [] for k in t}
            self.assertTrue(any(warned.values()), "no program of the block job carries a warning - nothing to follow to the sheets")
            dest = os.path.join(d, "pub - REVIEW ONLY, NOT FOR MACHINE", "NC")
            W.publish(c, "Block", dest)
            rf = open(os.path.join(os.path.dirname(dest), "READ FIRST.md"), encoding="utf-8").read()
            rows = {k: next((ln for ln in rf.splitlines() if ln.startswith("|") and t[k]["file"] in ln), "") for k in t}
            for k, ws in warned.items():
                n = len(ws)
                if not n:
                    self.assertNotIn("WARNING", rows[k].upper())
                    continue
                self.assertRegex(t[k]["status"], rf"^PASS with {n} warning", f"{k}: the tree's status line hides its warning(s): {t[k]['status']}")
                for w in ws:
                    key = re.search(r"line \d+", w).group(0)
                    self.assertIn(key, t[k]["status"], f"{k}: the tree's status line does not carry the warning {w[:80]}")
                    self.assertIn(key, rows[k], f"{k}: the READ FIRST's table does not carry the warning {w[:80]}: {rows[k]}")
                self.assertIn("WARNING", rows[k].upper())
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
