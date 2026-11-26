"""T2 (11-17-2026), on top of T1: an OPT-IN meaning for a cut-out's tab width.

Today the tab width is the length of PATH the bit is lifted over, so the wood left is the width less the bit's diameter (T1 says so
and fails a cut-out whose tabs leave nothing). T2 adds one setting on a profile op, tab_width_is_wood, OFF unless it is turned on:
  * OFF (nothing said, or false): every program is byte for byte the program written today, the setting is not even in the op's
    settings, and nothing goes stale;
  * ON: the width typed is the WOOD LEFT across the cut on a straight run - the bit is lifted over the width plus its own diameter;
  * it is read strictly: true / false / yes / no / on / off / 1 / 0 only. The text "false" never turns it on. Anything else is refused.
What the default means is Joe's decision: this card does not change it.

The wood left is measured from the WRITTEN program by tests/test_tabs_hold.py's own reader and grid (cell 0.004 in; widths agree with
the audit within 0.012 in), not taken from the settings."""
import hashlib
import os
import tempfile
import unittest

from shapely.geometry import box

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.vector import bits as B
from cozy.vector import cam2d_more as C2
from cozy.vector import program as PG
from cozy.vector import sim
from cozy.vector import toolpaths as TP
from cozy.vector import workspace as W
from test_tabs_hold import TOL, m_lifts, m_neck

KEY = "tab_width_is_wood"
RO = " REVIEW ONLY NOT FOR MACHINE"


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng, cls.d = temp_engine()
        cls.c = Cozy("Rowan", cls.eng)
        cls.n = 0

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.d)

    def job(self, t=0.75, w=8, h=7, shape=None, **op):
        """a plate cut out of a blank: a new job each time; returns its name"""
        type(self).n += 1
        name = f"{type(self).__name__} {type(self).n}{RO}"
        self.c.vector_new(name, w, h, t, date="11-17-2026")
        self.c.vector_add_shape(name, "rect", id="plate", **(shape or dict(x0=2, y0=2, x1=5, y1=5)))   # a square: tabs at mid-side
        self.c.vector_add_op(name, "profile", ["plate"], label="Cut-out", **op)
        return name

    def set(self, name, value, op="op1"):
        try:
            self.c.vector_set(name, op, KEY, value)
        except ValueError as e:
            if "is not a choice here" in str(e):
                self.fail(f"there is no {KEY} setting on a profile op: {e}")
            raise

    def planned(self, name):
        from cozy.m3_api import _planner
        s = _planner(self.c, name)(self.c, name)["setups"][0]
        return s, next(p for p in s["programs"] if p["kind"] == "profile")

    def written(self, name, tag=""):
        """the profile program as the generator writes it (workspace.build + program.write): (file, spec, program, setup)"""
        s, p = self.planned(name)
        segs, spec = W.build(p, s)
        f = os.path.join(tempfile.mkdtemp(prefix="t2_", dir=self.d), f"{tag or 'p'}.nc")
        PG.write(f, segs, "TEST", "t2", "t2", p["tool"], "a", "d", "s", "1")
        return f, spec, p, s

    @staticmethod
    def sha(f):
        return hashlib.sha256(open(f, "rb").read()).hexdigest()

    def today(self, p, s):
        """the same program by TODAY's rule, written here without the workspace's tab line: the lift IS the width typed"""
        eff, T = p["eff"], float(s["stock"][4])
        tabs = dict(count=eff["tabs"], width=eff["tab_width"], height=eff["tab_height"] + max(0.0, eff["depth"] - T)) if eff["tabs"] else None
        region = W.G.regions(p["vectors"])
        if eff.get("allowance") or eff.get("last_pass"):
            segs, _ = C2.profile_plus(region, [], eff, tabs)
        else:
            segs = TP.profile(region, [], eff["side"], eff["tool"], eff["depth"], eff["depth_per_pass"], eff["feed"], eff["plunge"],
                              eff["direction"], tabs, eff["ramp"] or None)
        f = os.path.join(tempfile.mkdtemp(prefix="t2_", dir=self.d), "today.nc")
        PG.write(f, segs, "TEST", "t2", "t2", p["tool"], "a", "d", "s", "1")
        return f


JOBS = (dict(),                                                       # the shop default: T5, 4 tabs 3/8 wide
        dict(t=1, tool=1, tabs=4, tab_width="1/4", tab_height=0.15),  # the plaque's cut-out in small
        dict(tabs=6, tab_width="5/16", tab_height="3/16", ramp=0),
        dict(shape=dict(x0=2, y0=2, x1=6, y1=4, r=0.5), tabs=5),      # round corners
        dict(allowance=0.02, last_pass=0.02),                         # two rings
        dict(tabs=0),                                                 # no tabs
        dict(side="inside", tabs=0),                                  # a window
        dict(depth="1/4", tool=2))                                    # not through


class OffIsToday(Base):
    def test_nothing_said_or_false_said_when_the_op_is_added_writes_todays_program(self):
        """8 jobs x (nothing, False, "false", "FALSE", " no ", "off", 0, "0", ""): every program the same bytes as today's rule writes"""
        for k, kw in enumerate(JOBS):
            f0, spec, p, s = self.written(self.job(**kw))
            want = self.sha(self.today(p, s))
            self.assertEqual(self.sha(f0), want, f"job {k}: the workspace does not write today's program")
            for off in (False, "false", "FALSE", " no ", "off", 0, "0", ""):
                with self.subTest(job=k, said=off):
                    f, spec, p, s = self.written(self.job(**dict(kw, **{KEY: off})))
                    self.assertEqual(self.sha(f), want)

    def test_turned_off_as_a_choice_writes_todays_program_and_is_not_in_the_settings(self):
        """vector_set false: the same bytes, the setting is not in the op's settings, the tree offers it as a choice"""
        for k, kw in enumerate(JOBS[:5]):
            with self.subTest(job=k):
                name = self.job(**kw)
                f0, spec0, p0, s0 = self.written(name)
                self.set(name, False)
                f, spec, p, s = self.written(name)
                self.assertEqual(self.sha(f), self.sha(f0))
                self.assertNotIn(KEY, p["eff"])
                self.assertEqual(W._inputs_hash(s, p), W._inputs_hash(s0, p0), "turning it off made the program stale")
                self.assertIn(KEY, [q for st in self.c.vector_tree(name)["setups"] for q in st["programs"]][0]["editable"])

    def test_off_with_leads_and_an_entry_point_writes_the_same_program(self):
        """the dressed profile (dressups.profile_dressed has its own tab line): off = the program with nothing said"""
        name = self.job()
        self.c.cam_leads(name, "op1", lead_in=0.2, lead_out=0.2)
        self.c.cam_entry(name, "op1", x=2.0, y=3.5)
        f0, spec0, p0, s0 = self.written(name)
        self.assertTrue(p0.get("dress"), "the job is not dressed: the test's job is wrong")
        self.set(name, False)
        self.assertEqual(self.sha(self.written(name)[0]), self.sha(f0))
        self.assertEqual(len(m_lifts(f0, 0.75)), 4)
        for L in m_lifts(f0, 0.75):
            self.assertAlmostEqual(L["length"], 0.375, places=3)     # today's lift: the width typed


class OnMeansWoodLeft(Base):
    def measure(self, name, D, T, w, n, h):
        """my reader and grid on the written program, then the engine's own audit of it"""
        f, spec, p, s = self.written(name)
        self.assertIs(p["eff"].get(KEY), True, f"{KEY} is not ON in the op's settings")
        lf = m_lifts(f, T)
        self.assertEqual(len(lf), n)
        part = W.G.regions(p["vectors"])
        for L in lf:
            self.assertAlmostEqual(L["length"], w + D, places=3, msg="the bit is lifted over the width plus its diameter")
            self.assertAlmostEqual(L["chord"], L["length"], places=4, msg="a tab landed on a corner: the test's shape is wrong")
            joined, wood, hh = m_neck(f, D, T, part, L["mid"], half=w / 2 + D + 0.45)
            self.assertTrue(joined)
            self.assertAlmostEqual(wood, w, delta=TOL)
            self.assertAlmostEqual(hh, h, delta=0.001)
        a = sim.audit(f, spec)
        t = a["tabs"]
        self.assertEqual((t["hold"], t["asked"]["count"], t["found"]), (n, n, n))
        for b in t["each"]:
            self.assertAlmostEqual(b["wood_in"], w, delta=0.001)
            self.assertAlmostEqual(b["height_in"], h, delta=0.001)
        self.assertFalse(t["less_than_typed"])
        self.assertNotIn("LESS", t["message"])
        self.assertIn("as typed", t["message"])
        self.assertIn("tab_width_is_wood is on", t["message"])
        self.assertFalse([x for x in a["fails"] if "TABS" in x])
        return f, a

    def test_on_the_bit_is_lifted_over_the_width_plus_its_diameter_and_the_wood_left_is_the_width(self):
        """1/8, 1/4 and 1/2 in bits x tabs 1/8, 1/4 and 3/8 wide: the lift is the sum, the wood left is the width typed"""
        for tool, T, h in ((4, 0.25, 0.1), (5, 0.75, 0.125), (1, 1.0, 0.15)):
            D = B.bit(tool)["dia"]
            for w in (0.125, 0.25, 0.375):
                with self.subTest(tool=tool, width=w):
                    name = self.job(t=T, tool=tool, tabs=4, tab_width=w, tab_height=h, **{KEY: True})
                    self.measure(name, D, T, w, 4, h)

    def test_the_bull_plaque_cut_out_with_it_on_leaves_12_tabs_of_a_quarter_inch(self):
        """R4's cut-out, its own numbers (22 x 16 x 1 blank, 18 x 12 panel, T1 1/2 in, 12 tabs 1/4 wide 0.15 tall, 1.02 deep)"""
        type(self).n += 1
        name = f"Bull relief plaque 18 x 12 cut-out only{RO} {type(self).n}"
        c = self.c
        c.vector_new(name, 22, 16, 1, date="11-17-2026", x=0, y=0)
        c.vector_add_shape(name, "rect", id="panel", x0=2, y0=2, x1=20, y1=14)
        c.vector_add_op(name, "profile", ["panel"], label="Cut-out", id="cutout", tool=1, feed=120, plunge=30, depth_per_pass=0.25,
                        side="outside", direction="climb", tabs=12, tab_width=0.25, tab_height=0.15, ramp=0)
        c.vector_set(name, "cutout", "depth", 1.02)
        f0, spec0, p0, s0 = self.written(name)                 # as it is today: 12 lifts of 1/4 in, nothing left
        self.assertEqual([round(L["length"], 3) for L in m_lifts(f0, 1.0)], [0.25] * 12)
        self.assertEqual(sim.audit(f0, spec0)["tabs"]["hold"], 0)
        self.set(name, True, op="cutout")
        f, a = self.measure(name, 0.5, 1.0, 0.25, 12, 0.15)
        self.assertEqual({round(L["z"], 4) for L in m_lifts(f, 1.0)}, {-0.85})
        self.assertIn("12 of 12 hold - wood left across the cut 1/4 in at the narrowest", a["tabs"]["message"])
        self.assertIn("1/2 in bit T1 is lifted over 3/4 in of path", a["tabs"]["message"])

    def test_on_with_leads_and_an_entry_point(self):
        """the dressed profile has its own tab line: it must read the switch too"""
        name = self.job(tool=1, t=1, tabs=4, tab_width="1/4", tab_height=0.15, **{KEY: "yes"})
        self.c.cam_leads(name, "op1", lead_in=0.2, lead_out=0.2)
        self.c.cam_entry(name, "op1", x=2.0, y=3.5)
        f, spec, p, s = self.written(name)
        self.assertTrue(p.get("dress"), "the job is not dressed: the test's job is wrong")
        lf = m_lifts(f, 1.0)
        self.assertEqual(len(lf), 4)
        for L in lf:
            self.assertAlmostEqual(L["length"], 0.75, places=3)
        t = sim.audit(f, spec)["tabs"]
        self.assertEqual((t["hold"], t["asked"]["count"], t["found"]), (4, 4, 4))
        for b in t["each"]:                                    # (the entry point moves the tabs toward the corners: the chord rule)
            self.assertLessEqual(b["wood_in"], 0.25 + 1e-6)
            self.assertGreaterEqual(b["wood_in"], 0.0625)

    def test_on_with_stock_to_leave_and_a_last_pass_both_rings_lift_over_the_sum(self):
        name = self.job(allowance=0.02, last_pass=0.02, **{KEY: True})
        f, spec, p, s = self.written(name)
        lf = m_lifts(f, 0.75)
        self.assertEqual(len(lf), 8)                           # 4 on each ring
        for L in lf:
            self.assertAlmostEqual(L["length"], 0.375 + 0.25, places=3)
        t = sim.audit(f, spec)["tabs"]
        self.assertEqual((t["hold"], t["asked"]["count"], t["found"]), (4, 4, 4))
        self.assertGreater(min(b["wood_in"] for b in t["each"]), 0.375 - 0.03)    # (the two rings' lifts sit 0.016 in apart on a plate)

    def test_on_in_a_nested_sheet(self):
        """a nested job's cut-out op is the same profile op: its choice reaches every sheet"""
        c = self.c
        name = "Nest" + RO
        c.nest_new(name, "pine", "3/4")
        c.nest_parts_from(name, "rect", name="rail", w="3-1/2", l="8-1/2", qty=1)
        c.nest_boards(name, boards=[dict(name="A", w="11-1/4", l=30)])
        c.nest_run(name, gap="3/8")
        f0, spec0, p0, s0 = self.written(name)
        self.assertEqual({round(L["length"], 3) for L in m_lifts(f0, 0.75)}, {0.375})
        self.set(name, True, op="cut")
        f, spec, p, s = self.written(name)
        self.assertIs(p["eff"].get(KEY), True)
        self.assertEqual({round(L["length"], 3) for L in m_lifts(f, 0.75)}, {0.625})
        self.assertEqual(sim.audit(f, spec)["tabs"]["wood_in"], [0.375, 0.375])

    def test_on_changes_the_settings_the_why_line_and_the_inputs_hash(self):
        name = self.job()
        s0, p0 = self.planned(name)
        self.set(name, True)
        s, p = self.planned(name)
        self.assertIs(p["eff"].get(KEY), True)
        self.assertNotEqual(W._inputs_hash(s, p), W._inputs_hash(s0, p0))              # a choice changed: yellow until generated
        self.assertIn("tab_width_is_wood is ON: the tab width is the WOOD LEFT", p["why"]["tabs"])
        self.assertIn("0.25 in bit T5 is lifted over 0.625 in of path", p["why"]["tabs"])
        self.assertNotIn("leaves 0.125 in of wood", p["why"]["tabs"])
        self.set(name, False)                                                          # and off again: exactly as before
        s, p = self.planned(name)
        self.assertNotIn(KEY, p["eff"])
        self.assertEqual(W._inputs_hash(s, p), W._inputs_hash(s0, p0))
        self.assertIn("0.25 in bit T5 leaves 0.125 in of wood across the cut", p["why"]["tabs"])

    def test_generate_with_it_on_is_green_and_says_the_wood_left_is_as_typed(self):
        """T1's red job (1/2 in bit, 4 tabs 1/4 wide, 1 in stock) with the switch on: green, 1/4 in of wood at every tab"""
        name = self.job(t=1, tool=1, tabs=4, tab_width="1/4", tab_height=0.15, **{KEY: True})
        r = self.c.wait(self.c.vector_generate(name), 900)
        self.assertEqual(r["status"], "done", r.get("error"))
        q = [x for st in self.c.vector_tree(name)["setups"] for x in st["programs"]][0]
        self.assertEqual(q["light"], "green", q["status"])
        self.assertIn("TABS: 4 of 4 hold - wood left across the cut 1/4 in at the narrowest, 0.150 in tall, as typed", q["status"])
        self.assertEqual([b["wood_in"] for b in q["audit"]["tabs"]["each"]], [0.25] * 4)
        self.assertIs(q["settings"].get(KEY), True)


class ReadStrictly(Base):
    ON = (True, "true", "True", "TRUE", " true ", "yes", "Yes", "YES", "on", "ON", 1, "1", 1.0)
    OFF = (False, "false", "False", "FALSE", " false ", "no", "No", "NO", "off", "OFF", 0, "0", 0.0, "", " ", None)
    BAD = ("y", "n", "t", "f", "enable", "maybe", "wood", "truee", "falsee", 2, "2", -1, 0.5, [True], {"a": 1})

    def lift(self, name):
        f, spec, p, s = self.written(name)
        return round(m_lifts(f, 0.75)[0]["length"], 3), p["eff"].get(KEY)

    def test_said_when_the_op_is_added(self):
        for v in self.ON:
            with self.subTest(on=v):
                self.assertEqual(self.lift(self.job(**{KEY: v})), (0.625, True))
        for v in self.OFF:
            with self.subTest(off=v):
                self.assertEqual(self.lift(self.job(**{KEY: v})), (0.375, None))
        for v in self.BAD:
            with self.subTest(refused=v):
                with self.assertRaisesRegex(ValueError, "tab_width_is_wood must be true or false"):
                    self.job(**{KEY: v})

    def test_said_as_a_choice(self):
        name = self.job()
        for v in self.ON:
            with self.subTest(on=v):
                self.set(name, v)
                self.assertEqual(self.lift(name), (0.625, True))
                self.assertIs(self.c.store.recipe(name)["cam"]["overrides"]["op1"][KEY], True)
        for v in self.OFF:
            with self.subTest(off=v):
                self.set(name, True)
                self.set(name, v)
                self.assertEqual(self.lift(name), (0.375, None))
                self.assertIs(self.c.store.recipe(name)["cam"]["overrides"]["op1"][KEY], False)
        self.set(name, True)
        for v in self.BAD:
            with self.subTest(refused=v):
                with self.assertRaisesRegex(ValueError, "tab_width_is_wood must be true or false"):
                    self.c.vector_set(name, "op1", KEY, v)
                self.assertEqual(self.lift(name), (0.625, True))               # a refused value changes nothing

    def test_said_in_the_manufacture_window(self):
        """mfg_set is the MANUFACTURE window's way in. It reads sizes out of text (3/4, 1-1/2 ...); this is a switch, not a size"""
        name = self.job()

        def mset(v):
            try:
                self.c.mfg_set(name, "op1", KEY, v)
            except ValueError as e:
                if "is not a size" in str(e) or "is not a choice here" in str(e):
                    self.fail(f"mfg_set cannot set {KEY} to {v!r}: {e}")
                raise
        for v, want in (("true", (0.625, True)), ("false", (0.375, None)), ("Yes", (0.625, True)), ("off", (0.375, None)),
                        (True, (0.625, True)), (0, (0.375, None)), ("1", (0.625, True)), ("0", (0.375, None))):
            with self.subTest(said=v):
                mset(v)
                self.assertEqual(self.lift(name), want)
        mset("true")
        for v in ("maybe", "wood", "2", "3/4"):
            with self.subTest(refused=v):
                with self.assertRaisesRegex(ValueError, "tab_width_is_wood must be true or false"):
                    mset(v)
                self.assertEqual(self.lift(name), (0.625, True))
        self.c.mfg_set(name, "op1", KEY)                       # given back to the helper: off
        self.assertEqual(self.lift(name), (0.375, None))
        self.assertNotIn(KEY, self.c.store.recipe(name).get("cam", {}).get("overrides", {}).get("op1", {}))

    def test_a_choice_wins_over_what_the_op_was_added_with(self):
        name = self.job(**{KEY: True})
        self.assertEqual(self.lift(name), (0.625, True))
        self.set(name, "false")
        self.assertEqual(self.lift(name), (0.375, None))
        name = self.job(**{KEY: "false"})
        self.set(name, "true")
        self.assertEqual(self.lift(name), (0.625, True))


if __name__ == "__main__":
    unittest.main()
