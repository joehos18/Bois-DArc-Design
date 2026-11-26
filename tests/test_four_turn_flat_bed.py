"""The FLAT-BED 4-Sided Turn (the `four_turn` op, cozy/vector/four_turn.py helper / plan_four_turn, 11-24) came in with no tests.
These are its. A 3D body is carved from a SQUARE blank in four flat setups - the blank rolled a quarter turn by hand between them,
clamped on 1 in of full square stock left at BOTH ends - each turn a relief cut to the centre line + 1/16.

(The ROTARY 4-Sided Turn, the same idea on the A axis, is tests/test_four_turn_cash_tango.py.)

What is locked here:
  * square stock only; 1 in end blocks at both ends, never cut, the clamps on them; a body that does not fit is REFUSED, not shrunk;
  * no turn cuts through the blank: at least 1/4 in of wood under the deepest cut, and a 3/4 in sprue into each end block;
  * WHICH face is up at each turn (a body that is not the same all round: its key is up at turn 1, at the BACK at turn 2, under
    the blank at turn 3, at the FRONT at turn 4) - and the setup words say the same roll;
  * Cash writes .nc, Tango writes Tango - .ngc; the whole job generates green on both (own audit + CozyCheck, Tango's Redline gate)."""
import math
import os
import struct
import unittest

import numpy as np

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.vector import four_turn as FT
from cozy.vector import workspace as W

DATE = "11-25-2026"


def _stl(path, tris):
    with open(path, "wb") as f:
        f.write(b"\0" * 80 + struct.pack("<I", len(tris)))
        for t in tris:
            f.write(struct.pack("<12fH", 0, 0, 0, *np.asarray(t, np.float32).ravel(), 0))
    return path


def _shaft(length, radius, n_x=40, n_a=48):
    """a round shaft along X (inches), its axis on Y = Z = 0, both ends closed. radius: a number or a function of x / length"""
    xs = np.linspace(0.0, length, n_x)
    rs = [radius(x / length) if callable(radius) else radius for x in xs]
    an = np.linspace(0, 2 * math.pi, n_a, endpoint=False)
    P = np.array([[[x, r * math.cos(a), r * math.sin(a)] for a in an] for x, r in zip(xs, rs)])
    tris = []
    for i in range(n_x - 1):
        for j in range(n_a):
            k = (j + 1) % n_a
            tris += [[P[i, j], P[i + 1, j], P[i + 1, k]], [P[i, j], P[i + 1, k], P[i, k]]]
    for i in (0, n_x - 1):
        c = np.array([xs[i], 0.0, 0.0])
        tris += [[c, P[i, j], P[i, (j + 1) % n_a]] for j in range(n_a)]
    return tris


def _box(x0, x1, y0, y1, z0, z1):
    v = np.array([[x, y, z] for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)])
    quads = ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3))
    return [[v[a], v[b], v[c]] for q in quads for a, b, c in ((q[0], q[1], q[2]), (q[0], q[2], q[3]))]


def leg(path, length=8.0, r0=1.15, r1=0.8):
    """a tapered round leg"""
    return _stl(path, _shaft(length, lambda u: r0 + (r1 - r0) * u))


def keyed(path, length=8.0):
    """a 1 in round shaft with a KEY standing 0.3 proud on its +Z side only (0.3 wide, the middle 2 in of its length): not the same
    all round, so each turn's picture says which face is up"""
    return _stl(path, _shaft(length, 0.5) + _box(3.0, 5.0, -0.15, 0.15, 0.0, 0.8))


def job(c, name, stl, w=12.0, s=3.0, machine=None, **op):
    c.vector_new(name, w, s, s, machine=machine, date=DATE)
    return c.vector_add_op(name, "four_turn", [], label="Leg", stl=stl, **op)


def maps(c, name):
    r = c.store.recipe(name)
    info = FT.build_four_turn_maps(c, name, r, r["ops"][0])
    return info, {deg: np.load(c.store.p(name, *info["files"][deg].split("/"))) for deg in FT.ANGLES}


class Blank(unittest.TestCase):
    def setUp(self):
        self.eng, self.d = temp_engine()
        self.c = Cozy("Joe", self.eng)
        self.stl = leg(os.path.join(self.d, "leg.stl"))

    def tearDown(self):
        cleanup(self.d)

    def refused(self, why, *a, **k):
        with self.assertRaises((ValueError, FileNotFoundError)) as e:
            job(self.c, *a, **k)
        self.assertIn(why, str(e.exception))
        self.assertEqual(self.c.store.recipe(a[0])["ops"], [], "the refused op was saved")

    def test_square_stock_only(self):
        self.c.vector_new("Flat", 12.0, 3.0, 2.5, date=DATE)
        with self.assertRaises(ValueError) as e:
            self.c.vector_add_op("Flat", "four_turn", [], stl=self.stl)
        self.assertIn("square stock", str(e.exception))
        self.assertIn("12 x 3 x 2-1/2", str(e.exception))        # in fractions, as the shop reads them

    def test_an_end_block_under_1_in_is_refused(self):
        self.refused("under 1 in", "Thin", self.stl, end_block="3/4")

    def test_a_blank_with_nothing_left_to_carve_is_refused(self):
        self.refused("less than 1 in to carve", "Stub", self.stl, w=2.5)

    def test_no_body_or_a_body_that_is_not_there_is_refused(self):
        self.c.vector_new("None", 12.0, 3.0, 3.0, date=DATE)
        with self.assertRaises(ValueError) as e:
            self.c.vector_add_op("None", "four_turn", [])
        self.assertIn("3D mesh", str(e.exception))
        with self.assertRaises(FileNotFoundError):
            self.c.vector_add_op("None", "four_turn", [], stl=os.path.join(self.d, "gone.stl"))

    def test_a_body_too_long_for_the_blank_is_refused_not_shrunk(self):
        """an 8 in leg in a 9 in blank (7 in between the end blocks): the leg Joe drew is 8 in - it is not cut as a 7 in one"""
        self.refused("grow blank to 10 in", "Short", self.stl, w=9.0)

    def test_a_body_too_fat_for_the_blank_is_refused_not_shrunk(self):
        fat = leg(os.path.join(self.d, "fat.stl"), r0=1.6, r1=1.2)        # 3-1/5 in across in a 3 in square
        self.refused("grow the square", "Fat", fat)

    def test_asked_to_fit_it_is_shrunk_and_the_why_says_by_how_much(self):
        job(self.c, "Fit", self.stl, w=9.0, fit_length=True)
        tw = [q for s in W.plan(self.c, "Fit")["setups"] for q in s["programs"]][0]
        self.assertIn("8 in long", tw["why"]["fit"])
        self.assertIn("7 in", tw["why"]["fit"])


class Maps(unittest.TestCase):
    """the four pictures, on a 12 x 3 x 3 in blank"""

    @classmethod
    def setUpClass(cls):
        cls.eng, cls.d = temp_engine()
        cls.c = Cozy("Joe", cls.eng)
        job(cls.c, "Leg", leg(os.path.join(cls.d, "leg.stl")))
        cls.info, cls.Z = maps(cls.c, "Leg")
        job(cls.c, "Key", keyed(os.path.join(cls.d, "key.stl")))
        cls.kinfo, cls.K = maps(cls.c, "Key")
        cls.res = 0.025

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.d)

    def at(self, Z, x, y):
        return float(Z[int(round(y / self.res)), int(round(x / self.res))])

    def test_the_end_blocks_are_never_cut(self):
        for name, Zs in (("Leg", self.Z), ("Key", self.K)):
            for deg, Z in Zs.items():
                x = np.arange(Z.shape[1]) * self.res
                ends = (x < 1.0 + 1e-6) | (x > 12.0 - 1.0 - 1e-6)
                self.assertEqual(float(np.abs(Z[:, ends]).max()), 0.0, f"{name} turn {deg}")
                self.assertLess(float(Z[:, ~ends].min()), -0.5)             # and between them it IS carved

    def test_no_turn_goes_through_the_blank(self):
        """to the centre line + 1/16, with 1/4 in of wood (or more) always under the cut"""
        self.assertAlmostEqual(self.info["cut_depth"], 1.5 + 0.0625)
        for deg, Z in self.Z.items():
            self.assertGreaterEqual(float(Z.min()), -self.info["cut_depth"] - 1e-6, deg)
            self.assertLessEqual(float(Z.max()), 0.0)
        thin = FT.build_four_turn_maps
        self.c.vector_new("Slim", 8.0, 0.5, 0.5, date=DATE)                  # a 1/2 in square: half + 1/16 would leave 3/16
        r = self.c.store.recipe("Slim")
        info = thin(self.c, "Slim", r, dict(id="op1", type="four_turn", stl=leg(os.path.join(self.d, "slim.stl"), length=5.0, r0=0.2, r1=0.15), sprue="1/8"))
        self.assertAlmostEqual(info["cut_depth"], 0.25)                      # ... so it stops 1/4 in from the bottom
        for deg in FT.ANGLES:
            self.assertGreaterEqual(float(np.load(self.c.store.p("Slim", *info["files"][deg].split("/"))).min()), -0.25 - 1e-6)

    def test_a_sprue_holds_the_part_to_each_end_block(self):
        """3/4 in square, the first 3/8 in past each end block: no turn cuts into it"""
        for deg, Z in self.Z.items():
            for x in (1.0 + 0.2, 12.0 - 1.0 - 0.2):
                for y in (1.5 - 0.35, 1.5, 1.5 + 0.35):
                    self.assertGreaterEqual(self.at(Z, x, y), -(1.5 - 0.375) - 1e-6, (deg, x, y))

    def test_a_round_leg_is_the_same_picture_at_every_turn(self):
        for deg in (90, 180, 270):
            self.assertLess(float(np.abs(self.Z[deg] - self.Z[0]).max()), 0.02, deg)
        mid = self.at(self.Z[0], 6.0, 1.5)                                   # the leg's top line: its radius under the blank's top
        self.assertAlmostEqual(mid, -(1.5 - (1.15 + (0.8 - 1.15) * 0.5)), delta=0.02)

    def test_which_face_is_up_at_each_turn(self):
        """the keyed shaft, in the middle of its length (X 6 on the blank). Y 0 is the FRONT of the blank (the fence side)"""
        floor = -self.kinfo["cut_depth"]
        # the body is set in the blank by the middle of its bounding box: shaft + key stand 1.3 tall (-0.5 .. 0.8), so the shaft's
        # axis sits 0.15 off the blank's centre line, away from the key, and the key's top 0.65 from it
        off = 0.15
        K = self.K
        beside = (6.0, 1.5 + 0.3)                                # beside the key, still over the shaft
        self.assertAlmostEqual(self.at(K[0], 6.0, 1.5), -(1.5 - 0.65), delta=0.02)          # turn 1: the key is UP, its flat top
        self.assertAlmostEqual(self.at(K[0], *beside), -(1.5 - (0.4 - off)), delta=0.03)    # ... the shaft low beside it
        self.assertAlmostEqual(self.at(K[180], *beside), -(1.5 - (0.4 + off)), delta=0.03)  # turn 3: key under the blank - bare shaft, high
        # lying on its side the key reaches 0.65 from the centre line; the shaft only 0.35 on that side, 0.65 on the other
        self.assertAlmostEqual(self.at(K[90], 6.0, 1.5 + 0.5), -(1.5 - 0.15), delta=0.02)   # turn 2: the key lies at the BACK ...
        self.assertAlmostEqual(self.at(K[90], 6.0, 1.5 - 0.7), floor, delta=0.02)           # ... nothing past the shaft at the front
        self.assertAlmostEqual(self.at(K[270], 6.0, 1.5 - 0.5), -(1.5 - 0.15), delta=0.02)  # turn 4: at the FRONT
        self.assertAlmostEqual(self.at(K[270], 6.0, 1.5 + 0.7), floor, delta=0.02)
        self.assertLess(float(np.abs(K[90] - K[270][::-1]).max()), 0.03)                    # (the two side turns are each other's mirror)

    def test_the_setup_words_say_the_same_roll(self):
        """each quarter turn takes the face that was UP to the BACK (away from the fence): said in so many words"""
        setups = W.plan(self.c, "Key")["setups"]
        self.assertEqual([s["turn_deg"] for s in setups], [0, 90, 180, 270])
        self.assertIn("0 deg face UP", setups[0]["setup"])
        for s in setups[1:]:
            self.assertIn("the face that was UP goes to the BACK", s["setup"])
            self.assertIn("ONLY on the two 1 in square end blocks", s["setup"])


class Plan(unittest.TestCase):
    def setUp(self):
        self.eng, self.d = temp_engine()
        self.c = Cozy("Joe", self.eng)
        self.stl = leg(os.path.join(self.d, "leg.stl"))

    def tearDown(self):
        cleanup(self.d)

    def test_four_setups_each_clamped_on_the_end_blocks_only(self):
        job(self.c, "Leg", self.stl)
        setups = W.plan(self.c, "Leg")["setups"]
        self.assertEqual([s["id"] for s in setups], ["turn_0", "turn_90", "turn_180", "turn_270"])
        for s in setups:
            x0, y0, x1, y1, t = s["stock"]
            self.assertEqual((x1 - x0, y1 - y0, t), (12.0, 3.0, 3.0))
            self.assertEqual(len(s["keepouts"]), 2)
            for k in s["keepouts"]:
                on_left, on_right = k["x"] + k["r"] <= x0 + 1.0, k["x"] - k["r"] >= x1 - 1.0
                self.assertTrue(on_left or on_right, k)                       # a clamp sits wholly on an end block
            for q in s["programs"]:
                self.assertEqual(q["kind"], "relief")
                for v in q["vectors"]:                                        # the carved window: clear of both end blocks by the bit
                    xs = [p[0] for p in v["pts"]]
                    r = FT.B.bit(q["tool"])["dia"] / 2
                    self.assertGreaterEqual(min(xs) - r, x0 + 1.0 - 1e-6)
                    self.assertLessEqual(max(xs) + r, x1 - 1.0 + 1e-6)
                self.assertGreaterEqual(FT.B.reach(q["tool"]), q["eff"]["depth"] - 1e-6, q["id"])     # every bit reaches its depth
                self.assertEqual(q["eff"]["depth"], 1.5625)
        self.assertEqual(sum(len(s["programs"]) for s in setups), len({q["file"] for s in setups for q in s["programs"]}))

    def test_a_3_in_square_gets_the_long_ball_by_itself(self):
        job(self.c, "Leg", self.stl)
        q = [q for s in W.plan(self.c, "Leg")["setups"] for q in s["programs"]]
        self.assertEqual({x["tool"] for x in q if x["part"] == "main"}, {29})        # 1-9/16 deep: past the 1/4 ball's 1-1/8 flute
        self.assertEqual({x["tool"] for x in q if x["part"] == "rough"}, {1})

    def test_cash_writes_nc_and_tango_writes_tango_ngc(self):
        job(self.c, "OnCash", self.stl)
        job(self.c, "OnTango", self.stl, machine="Tango")
        cash = [q["file"] for s in W.plan(self.c, "OnCash")["setups"] for q in s["programs"]]
        tango = [q["file"] for s in W.plan(self.c, "OnTango")["setups"] for q in s["programs"]]
        self.assertTrue(all(f.endswith(".nc") and not f.startswith("Tango") for f in cash), cash)
        self.assertTrue(all(f.startswith("Tango - ") and f.endswith(".ngc") for f in tango), tango)
        self.assertEqual(len(cash), len(tango))
        for s in W.plan(self.c, "OnTango")["setups"]:
            for q in s["programs"]:
                self.assertIn("Tango", q["why"]["four_turn"])


SMALL = dict(w=6.0, s=2.0, tool=29)


class WholeJob(unittest.TestCase):
    """a 6 x 2 x 2 in pine blank, a 3 in tapered leg, finished with the long 1/2 ball T29: every program generated, audited by both
    checkers. (Left to itself on a 2 in square the helper picks the 1/4 ball T7, and the own audit refuses that finish - 6.6 % of
    the area left uncut on the leg's steep sides, limit 3 % - so on a small square the bit is named. On 3 in it picks T29 itself.)"""

    def whole(self, machine):
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            job(c, "Leg", leg(os.path.join(d, "leg.stl"), length=3.0, r0=0.8, r1=0.55), machine=machine, **SMALL)
            W.generate_all(c, "Leg", log=lambda *a: None)
            t = W.tree(c, "Leg")
            q = {x["id"]: x for s in t["setups"] for x in s["programs"]}
            self.assertTrue(t["all_green"], " || ".join(f"{k}: {v['light']} {str(v['status'])[:300]}" for k, v in q.items()))
            st = W.load_state(c, "Leg")
            self.assertEqual(len(q), 4 * len([k for k in q if k.startswith("op1_t0/")]))        # the same programs at each turn
            for pid in q:
                rec = st[pid]
                self.assertTrue(rec["pass"], (pid, rec["fails"]))
                self.assertTrue(rec["cozycheck"]["pass_"], pid)
                self.assertLessEqual(rec["audit"]["gouge_in"], 0.006, pid)
                yield pid, rec
        finally:
            cleanup(d)

    def test_cash_goes_green_and_never_cuts_an_end_block_or_through(self):
        from cozy.vector import four_turn as FT2
        n = 0
        for pid, rec in self.whole(None):
            n += 1
            self.assertTrue(rec["file"].endswith(".nc"))
            low, ends = math.inf, 0
            z = x = None
            for raw in open(rec["file"], encoding="ascii"):
                code = raw.split("(")[0].strip().upper()
                w = {k: float(v) for k, v in FT2._WORD.findall(code) if k in "XZ"}
                x, z = w.get("X", x), w.get("Z", z)
                if z is not None and z < -1e-6 and x is not None:
                    low = min(low, z)
                    if x < 2.0 + 1.0 - 1e-6 or x > 2.0 + 6.0 - 1.0 + 1e-6:        # the bit's centre over an end block, below the top
                        ends += 1
            self.assertEqual(ends, 0, f"{pid}: {ends} cutting moves over an end block")
            self.assertGreaterEqual(low, -(1.0 + 0.0625) - 1e-4, pid)              # centre line + 1/16 of a 2 in square: never deeper
            self.assertLess(low, -0.25, pid)                                       # ... and it does cut (the file was read)
        self.assertGreaterEqual(n, 8)

    def test_tango_goes_green_through_the_redline_gate(self):
        from cozy.post import redline as RL
        n = 0
        for pid, rec in self.whole("Tango"):
            n += 1
            name = os.path.basename(rec["file"])
            self.assertTrue(name.startswith("Tango - ") and name.endswith(".ngc"), name)
            self.assertEqual(RL.check_file(rec["file"], RL.TANGO_ID), [], pid)
        self.assertGreaterEqual(n, 8)


if __name__ == "__main__":
    unittest.main()
