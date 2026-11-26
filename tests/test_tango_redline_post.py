"""TASK_006: Tango (OneFinity Gen 2, Redline RTS-2, .ngc) next to Cash (Gen 1, Masso G3, .nc).

Every program each writer posts for Tango: G54 before the first move, no G81-G89 / G73 / G76 canned cycles, no G43 / H word, no
G54.1, G4 P in SECONDS, A inside the 720 deg soft limit (refused cleanly past it), and the header and file name say "Tango" -
while the same job posted for Cash is unchanged Masso (G4 P2000, G28, .nc) and says "Cash". Flat 2D, drill pecks, 3D relief,
the rotary wrap and the twist."""
import os
import re
import shutil
import tempfile
import unittest

import numpy as np

import common  # noqa: F401  (puts the engine on the path)
from cozy.libs.shop import Shop
from cozy.post import masso, redline
from cozy.post.masso import MassoPost
from cozy.post.redline import TangoPost
from cozy.vector import program as PG
from cozy.vector import rotary as RO
from cozy.vector import spiral as SP

CASH = Shop().machine()
TANGO = Shop().machine(redline.TANGO_ID)
CANNED = re.compile(r"\bG(73|76|8[1-9])\b")


def codes(lines):
    """the code part of each line (comments removed)"""
    return [re.sub(r"\([^)]*\)", "", ln).strip().upper() for ln in lines]


def flat_segs():
    """a 2D profile (two passes round a 2 x 1 rectangle) and a hop to a second one"""
    rect = np.array([[1, 1], [3, 1], [3, 2], [1, 2], [1, 1]], float)
    segs = [dict(pts=np.c_[rect, np.full(len(rect), z)], feed=100, plunge=20) for z in (-0.125, -0.25)]
    segs.append(dict(pts=np.c_[rect + [5, 0], np.full(len(rect), -0.125)], feed=100, plunge=20))
    return segs


def drill_segs():
    """three 1/4 holes 3/4 deep in 1/4 pecks - the drill is G0 / G1, never a canned cycle"""
    out = []
    for x in (1.0, 2.0, 3.0):
        P = [[x, 1.0, 0.0]]
        for d in (0.25, 0.5, 0.75):
            P += [[x, 1.0, -d], [x, 1.0, 0.05]]
        out.append(dict(pts=np.array(P, float), feed=60, plunge=15, drill=True))
    return out


def relief_segs():
    """a 3D raster over a dome (Z changes along every row) - what a relief finish writes"""
    xs = np.linspace(0.5, 3.5, 61)
    out = []
    for k, y in enumerate(np.arange(0.5, 2.51, 0.25)):
        z = -0.3 + 0.25 * np.exp(-((xs - 2.0) ** 2 + (y - 1.5) ** 2))
        P = np.c_[xs, np.full_like(xs, y), z]
        out.append(dict(pts=P[::-1] if k % 2 else P, feed=150, plunge=30))
    return out


def wrap_segs(radius, a_list):
    """rotary-wrap passes along X at these A angles (y = the arc length at the blank surface)"""
    return [dict(pts=np.array([[0.5, np.radians(a) * radius, -0.1], [4.5, np.radians(a) * radius, -0.1]]), feed=120, plunge=20)
            for a in a_list]


class TangoBase(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="cozy_tango_")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def read(self, f):
        with open(f, encoding="ascii") as fh:
            return fh.read().splitlines()

    def assert_tango_safe(self, lines):
        c = codes(lines)
        first_move = next(i for i, s in enumerate(c) if re.search(r"[XYZA]-?\d", s) and "G53" not in s)
        self.assertIn("G54", c[:first_move], "G54 must be set before the first move")
        self.assertEqual([s for s in c if CANNED.search(s)], [], "a canned cycle on Tango")
        self.assertEqual([s for s in c if re.search(r"\bG43|\bG49|\bH\d", s)], [], "a tool length offset on Tango")
        self.assertEqual([s for s in c if "G54.1" in s], [], "G54.1 on Tango")
        self.assertEqual([s for s in c if s.startswith("G28")], [], "G28 on Tango")
        for s in c:
            dw = re.search(r"\bG4 P([\d.]+)", s)
            if dw:
                self.assertLess(float(dw.group(1)), 60, f"{s}: G4 P is seconds on Tango")
            for a in re.findall(r"\bA(-?[\d.]+)", s):
                self.assertLessEqual(abs(float(a)), 720.0)
        self.assertTrue(any(TangoPost.MACHINE_LINE in ln for ln in lines[:12]), "the header must say Tango")
        self.assertFalse(any("Cash -" in ln and "MACHINE" in ln for ln in lines), "a Tango program must not say Cash")
        self.assertEqual(c[-1], "M30")
        self.assertEqual(TangoPost(TANGO).check(lines), [])

    def assert_cash(self, lines):
        c = codes(lines)
        self.assertIn("G54", c)
        self.assertIn("G4 P2000", c)                                  # Masso: milliseconds
        self.assertTrue(any(MassoPost.MACHINE_LINE in ln for ln in lines[:12]), "the header must say Cash")
        self.assertFalse(any("Tango -" in ln and "MACHINE" in ln for ln in lines))
        self.assertEqual(MassoPost(CASH).check(lines), [])


class Profiles(unittest.TestCase):
    def test_tango_profile_and_post_choice(self):
        self.assertEqual(TANGO["short"], "Tango")
        self.assertEqual(TANGO["extension"], ".ngc")
        self.assertEqual(TANGO["rotary"]["a_soft_limit_deg"], 720.0)
        for w in ("G43", "G81", "G82", "G83", "G54.1"):
            self.assertIn(w, TANGO["words"]["forbidden"])
            self.assertNotIn(w, TANGO["words"]["supported_g"])
        self.assertNotIn("holder", TANGO, "Tango's collet nut is NOT measured yet - no number until Joe measures it")
        self.assertIsInstance(redline.post_for(TANGO), TangoPost)
        self.assertIsInstance(redline.post_for("Tango"), TangoPost)
        for m in (CASH, None, "Cash"):
            p = redline.post_for(m)
            self.assertIsInstance(p, MassoPost)
            self.assertNotIsInstance(p, TangoPost)

    def test_file_names_name_the_machine(self):
        self.assertEqual(masso.program_name("Sign Face V-Carve", "11-22-2026", machine="Tango"), "Tango - 11-22-2026 Sign Face V-Carve.ngc")
        self.assertEqual(masso.program_name("Sign Face V-Carve", "11-22-2026", machine="Cash"), "Cash - 11-22-2026 Sign Face V-Carve.nc")
        self.assertEqual(masso.program_name("L14 Arm Scroll R", "11-22-2026", machine="Tango"), "Tango - 11-22-2026 Arm Scroll R.ngc")
        self.assertEqual(masso.program_name("Sign Face", "11-22-2026"), "11-22-2026 Sign Face.nc")   # the default: unchanged
        with self.assertRaises(ValueError):
            masso.program_name("Sign Face", "11-22-2026", machine="Buzz")

    def test_headers(self):
        tool = ("SHOP-026", "EANOSIC E218", "1/4 upcut, 1 in flute", 0.25, 1.0, 18000)
        t = TangoPost(TANGO).header("JOB", "n", "t", "area", 2, tool, "d", "s", "r")
        self.assertIn("(MACHINE: Tango - OneFinity Gen 2, Redline RTS-2 - .ngc program, NOT for Cash)", t[:4])
        self.assertEqual(codes(t)[-8:], ["G90 G94 G17", "G20", "G53 G0 Z0.", "T2 M6", "S18000 M3", "G4 P2.", "G54", "G0 Z0.7500"])
        self.assertEqual(TangoPost(TANGO).trailer(), ["G0 Z0.7500", "M5", "G53 G0 Z0.", "M30"])
        self.assertIn("G55", codes(TangoPost(TANGO).header("J", "n", "t", "a", 2, tool, "d", "s", "r", offset="G55")))
        with self.assertRaises(ValueError):
            TangoPost(TANGO).header("J", "n", "t", "a", 2, tool, "d", "s", "r", offset="G54.1 P3")
        c = MassoPost(CASH).header("JOB", "n", "t", "area", 2, tool, "d", "s", "r")
        self.assertIn("(MACHINE: Cash - OneFinity Gen 1, Masso G3 - .nc program, NOT for Tango)", c[:4])
        self.assertTrue(all(len(x) <= 100 for x in t + c))


class Check(unittest.TestCase):
    def setUp(self):
        self.p = TangoPost(TANGO)
        tool = ("S", "M", "D", 0.25, 1.0, 18000)
        self.head = self.p.header("J", "n", "t", "a", 2, tool, "d", "s", "r")
        self.ok = self.head + ["G0 X1. Y1.", "G1 Z-0.1 F20", "G1 X2. F100"] + self.p.trailer()

    def bad(self, *extra, lines=None):
        return self.p.check(lines if lines is not None else self.head + list(extra) + self.p.trailer())

    def test_a_good_program_passes(self):
        self.assertEqual(self.p.check(self.ok), [])

    def test_canned_cycles_refused(self):
        for cyc in ("G81 X1. Y1. Z-0.5 R0.1 F20", "G82 X1. Y1. Z-0.5 R0.1 P1. F20", "G83 X1 Y1 Z-0.5 Q0.1 R0.1 F20", "G73 X1 Y1 Z-1 Q0.1 R0.1"):
            b = self.bad(cyc)
            self.assertTrue(any("forbidden on Tango" in x and "canned" in x for x in b), (cyc, b))

    def test_tool_length_offset_refused(self):
        b = self.bad("G43 H2 Z1.")
        self.assertTrue(any("G43 forbidden" in x for x in b), b)
        self.assertTrue(any("H word" in x for x in b), b)

    def test_g54_1_refused(self):
        self.assertTrue(any("G54.1 forbidden" in x for x in self.bad("G54.1 P3")))

    def test_missing_g54_refused(self):
        no_wcs = [ln for ln in self.ok if ln != "G54"]
        b = self.p.check(no_wcs)
        self.assertTrue(any("before any work offset" in x for x in b), b)
        self.assertTrue(any("no work offset line" in x for x in b), b)

    def test_other_offsets_ok(self):
        self.assertEqual(self.p.check([("G59.3" if ln == "G54" else ln) for ln in self.ok]), [])

    def test_masso_millisecond_dwell_refused(self):
        self.assertTrue(any("SECONDS on the Redline" in x for x in self.bad("G4 P2000")))

    def test_a_past_720_refused_cleanly(self):
        self.assertEqual(self.bad("G93 G1 A720.0000 F1200.0", "G94"), [])
        self.assertEqual(self.bad("G93 G1 A-720.0000 F1200.0", "G94"), [])
        b = self.bad("G93 G1 A720.5000 F1200.0", "G94")
        self.assertTrue(any("720 deg A soft limit" in x and "Cash" in x for x in b), b)
        self.assertTrue(any("soft limit" in x for x in self.bad("G93 G1 X2 Z0.8 A-1080 F40")))

    def test_a_cash_program_is_refused_on_tango_and_back(self):
        cash = MassoPost(CASH)
        tool = ("S", "M", "D", 0.25, 1.0, 18000)
        cash_prog = cash.header("J", "n", "t", "a", 2, tool, "d", "s", "r") + ["G0 X1 Y1", "G1 Z-0.1 F20"] + cash.trailer()
        b = self.p.check(cash_prog)
        self.assertTrue(any("G28 not supported on Tango" in x for x in b), b)
        self.assertTrue(any("SECONDS" in x for x in b), b)
        self.assertTrue(any("MILLISECONDS" in x for x in cash.check(self.ok)))      # Tango's G4 P2. on the Masso: 2 ms


class Writers(TangoBase):
    """each Paris CNC writer, posted for both machines"""

    def post_both(self, write, what, *a, **kw):
        out = {}
        for mach, prof in (("Cash", CASH), ("Tango", TANGO)):
            f = os.path.join(self.d, masso.program_name(what, "11-22-2026", machine=mach))
            write(f, *a, machine=prof, **kw)
            out[mach] = (f, self.read(f))
            self.assertEqual(redline.check_file(f, prof), [], f)
        self.assertTrue(os.path.basename(out["Tango"][0]).startswith("Tango - "))
        self.assertTrue(out["Tango"][0].endswith(".ngc"))
        self.assertTrue(os.path.basename(out["Cash"][0]).startswith("Cash - "))
        self.assertTrue(out["Cash"][0].endswith(".nc"))
        self.assert_tango_safe(out["Tango"][1])
        self.assert_cash(out["Cash"][1])
        return out

    def flat(self, segs, what):
        return self.post_both(lambda f, machine: PG.write(f, segs, "SIGN", what, what, 2, "24 x 12 pine", "front-left top",
                                                          "screws", "1 run", machine=machine), what)

    def same_body(self, out):
        """the cutting moves are the same on both machines - only the header and trailer differ"""
        def mid(lines):
            c = [s for s in codes(lines) if s]
            return c[c.index("G54") + 2:]
        cash, tango = mid(out["Cash"][1]), mid(out["Tango"][1])
        self.assertEqual(cash[:-4], tango[:-3])

    def test_flat_2d(self):
        self.same_body(self.flat(flat_segs(), "Sign Profile"))

    def test_drill_pecks_are_never_a_canned_cycle(self):
        out = self.flat(drill_segs(), "Shelf Pin Holes")
        self.same_body(out)
        c = codes(out["Tango"][1])
        self.assertGreaterEqual(sum(1 for s in c if re.fullmatch(r"G1 Z-0\.7500( F\d+)?", s)), 3)   # each hole reaches its 3/4 depth

    def test_3d_relief(self):
        out = self.flat(relief_segs(), "Dome Relief Finish")
        self.same_body(out)
        self.assertGreater(sum(1 for s in codes(out["Tango"][1]) if s.startswith("G1") and "Z" in s and "X" in s), 100)

    def test_rotary_wrap(self):
        segs = wrap_segs(1.0, (0, 90, 180, 270, 360, 450))
        out = self.post_both(lambda f, machine: RO.write(f, segs, "LEG", "Wrap", "wrap", 2, 1.0, 5.0, machine=machine), "Leg Wrap")
        self.assertIn("G93 G1 A450.0000 F120.0", codes(out["Tango"][1]))         # 90 deg in 0.5 s

    def test_rotary_wrap_past_720_is_refused_on_tango_only(self):
        segs = wrap_segs(1.0, (0, 360, 725))
        f = os.path.join(self.d, masso.program_name("Leg Wrap Long", "11-22-2026", machine="Tango"))
        with self.assertRaises(RuntimeError) as e:
            RO.write(f, segs, "LEG", "Wrap", "wrap", 2, 1.0, 5.0, machine=TANGO)
        self.assertIn("720 deg A soft limit", str(e.exception))
        self.assertFalse(os.path.exists(f), "a refused program must not be left on disk")
        fc = os.path.join(self.d, masso.program_name("Leg Wrap Long", "11-22-2026", machine="Cash"))
        RO.write(fc, segs, "LEG", "Wrap", "wrap", 2, 1.0, 5.0, machine=CASH)            # Cash unwinds: unchanged
        self.assertEqual(MassoPost(CASH).check(self.read(fc)), [])

    def twist(self, x1, pitch):
        passes, _ = SP.plan(1.0, x1, 2, pitch, "right", 0.5, 0.2, 7)
        return passes

    def test_twist_inside_720(self):
        passes = self.twist(2.5, 2.0)                                # 1 1/2 in at a 2 in pitch: under one turn a pass
        out = self.post_both(lambda f, machine: SP.write(f, passes, "LEG", "Twist", "t", 7, 1.0, 4.0, 150, 20, machine=machine),
                             "Leg Twist")
        a = [abs(float(v)) for s in codes(out["Tango"][1]) for v in re.findall(r"\bA(-?[\d.]+)", s)]
        self.assertGreater(max(a), 90)
        self.assertLessEqual(max(a), 720)

    def test_twist_past_720_is_refused_on_tango_only(self):
        passes = self.twist(7.0, 1.0)                                # 6 in at a 1 in pitch: 6 turns a pass
        f = os.path.join(self.d, masso.program_name("Long Twist", "11-22-2026", machine="Tango"))
        with self.assertRaises(RuntimeError) as e:
            SP.write(f, passes, "LEG", "Twist", "t", 7, 1.0, 8.0, 150, 20, machine=TANGO)
        self.assertIn("720 deg A soft limit", str(e.exception))
        self.assertFalse(os.path.exists(f))
        fc = os.path.join(self.d, masso.program_name("Long Twist", "11-22-2026", machine="Cash"))
        SP.write(fc, passes, "LEG", "Twist", "t", 7, 1.0, 8.0, 150, 20, machine=CASH)
        a = [abs(float(v)) for s in codes(self.read(fc)) for v in re.findall(r"\bA(-?[\d.]+)", s)]
        self.assertGreater(max(a), 720)
        self.assertEqual(MassoPost(CASH).check(self.read(fc)), [])

    def test_check_file_catches_a_wrong_name(self):
        f = os.path.join(self.d, "11-22-2026 Sign Profile.nc")
        PG.write(f, flat_segs(), "SIGN", "x", "x", 2, "a", "d", "s", "1 run", machine=TANGO)
        b = redline.check_file(f, TANGO)
        self.assertTrue(any("must start with 'Tango - '" in x for x in b), b)
        self.assertTrue(any("is .ngc" in x for x in b), b)


if __name__ == "__main__":
    unittest.main()
