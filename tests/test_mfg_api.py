"""Cozy CAD MANUFACTURE workspace (10-19): the engine commands the window's CAM screens use - setup with the bed's hold-downs,
picked geometry replaced in place, ops added and changed, Joe's overrides set and given back, the state the window reads, and the
G-code reader the 3D view draws from."""
import os
import tempfile
import unittest

from common import cleanup, temp_engine
from cozy import mfg_api as M
from cozy.core.api import Cozy
from cozy.nest import bed as BED

RECT = dict(closed=True, pts=[[1, 1], [11, 1], [11, 7], [1, 7]])
WINDOW = dict(closed=True, pts=[[3, 3], [6, 3], [6, 5], [3, 5]])


class Manufacture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng, cls.d = temp_engine()
        cls.c = Cozy("Rowan", cls.eng)

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.d)

    def test_1_setup_then_ops_then_overrides(self):
        c = self.c
        r = c.mfg_setup("Plate", w="12", h="8", t="3/4", x=2, y=2, holddown="screws")
        self.assertEqual(r["stock"]["t"], 0.75)
        self.assertEqual(len(r["holddown"]["keepouts"]), 4)
        self.assertEqual(c.mfg_state("Plate")["kind"], "vector_job")
        g = c.mfg_geometry("Plate", "outline", [RECT])
        self.assertFalse(g["replaced"])
        c.mfg_geometry("Plate", "window", [WINDOW])
        c.mfg_op("Plate", "profile", ["outline"], label="Cutout")
        c.mfg_op("Plate", "pocket", ["window"], label="Window", params=dict(depth=0.25))
        st = c.mfg_state("Plate")
        progs = [q for s in st["tree"]["setups"] for q in s["programs"]]
        self.assertEqual([q["label"] for q in progs], ["Cutout", "Window"])
        self.assertTrue(all(q["light"] == "yellow" for q in progs))
        self.assertIn("tool", progs[0]["why"])
        # Joe's value wins and is remembered; giving it back returns the helper's
        c.mfg_set("Plate", "op2", "depth", "5/16")
        self.assertEqual(c.mfg_state("Plate")["overrides"]["op2"]["depth"], 0.3125)
        q = [q for s in c.mfg_state("Plate")["tree"]["setups"] for q in s["programs"] if q["op"] == "op2"][0]
        self.assertIn("Joe's choice", q["why"]["depth"])
        c.mfg_set("Plate", "op2", "depth", None)
        self.assertNotIn("op2", c.mfg_state("Plate")["overrides"])
        # geometry replaced in place: the op keeps it
        g = c.mfg_geometry("Plate", "window", [dict(WINDOW, pts=[[3, 3], [7, 3], [7, 5], [3, 5]])])
        self.assertTrue(g["replaced"])
        self.assertEqual(c.mfg_state("Plate")["ops"][1]["objects"], ["window"])
        # change an op's own inputs: face + label; overrides stay
        c.mfg_set("Plate", "op1", "tabs", 6)
        c.mfg_op("Plate", id="op1", label="Cut out", face="bottom")
        st = c.mfg_state("Plate")
        self.assertEqual(st["ops"][0]["face"], "bottom")
        self.assertEqual(st["overrides"]["op1"]["tabs"], 6)
        self.assertEqual([s["id"] for s in st["tree"]["setups"]], ["S-blank", "S-bottom"])
        # the 3D view draws every object on the blank before anything is generated: G54 inches, closed loops closed
        tp = c.mfg_toolpaths("Plate")
        obj = {o["id"]: o for o in tp["objects"]}
        self.assertEqual(set(obj), {"outline", "window"})
        line = obj["outline"]["lines"][0]
        self.assertEqual(line[:2], [3.0, 3.0])                                    # (1, 1) on a blank at (2, 2)
        self.assertEqual(line[-2:], line[:2])

    def test_a_screw_and_a_drawn_point_typed_as_fractions_stay_there(self):
        c = self.c
        c.mfg_setup("FracHold", w="10", h="6", t="3/4", x=2, y=2, holddown="screws",
                    points=[["1/2", "3/4"], [9, 5]], r="1/4")
        hd = c.store.recipe("FracHold")["holddown"]
        self.assertEqual(hd["r"], 0.25)
        self.assertEqual(hd["points"], [[0.5, 0.75], [9.0, 5.0]])
        c.mfg_geometry("FracHold", "box", [dict(closed=True, pts=[["1/2", "1/4"], ["2", "1/4"], ["2", 1], ["1/2", 1]])])
        pts = c.store.recipe("FracHold")["objects"][-1]["vectors"][0]["pts"]
        self.assertEqual(pts[0], [0.5, 0.25])
        self.assertEqual(pts[2], [2.0, 1.0])

    def test_2_bad_inputs_refused(self):
        c = self.c
        c.mfg_setup("Bad", w=6, h=4, t=0.75)
        with self.assertRaises(ValueError):
            c.mfg_setup("Bad2", w=46, h=4, t=0.75, x=2, y=2)                 # past the 47.5 bed
        with self.assertRaises(ValueError):
            c.mfg_geometry("Bad", "g", [])
        c.mfg_geometry("Bad", "g", [dict(closed=True, pts=[[1, 1], [3, 1], [3, 3], [1, 3]])])
        with self.assertRaises(ValueError):
            c.mfg_op("Bad", "pocket", ["g"], params=dict(depth=2.0))          # through the stock: a profile's job
        with self.assertRaises((ValueError, KeyError)):
            c.mfg_set("Bad", "nope", "depth", 1)
        with self.assertRaises(ValueError):
            c.mfg_setup("Bad", w=6, h=4, t=0.75, holddown="glue")

    def test_3_rotary_setup(self):
        r = self.c.mfg_setup("Leg", rotary=dict(dia="2-1/2", length=20))
        self.assertAlmostEqual(r["rotary"]["dia"], 2.5)
        self.assertEqual(self.c.mfg_state("Leg")["kind"], "rotary")

    def test_4_the_stamp_says_when_the_job_changed(self):
        """10-23 L13b #133: ops changed through the API, the window kept the old programs - its watch asks with the stamp it shows"""
        from cozy.vector import workspace as W
        c = self.c
        c.mfg_setup("Watch", w="12", h="8", t="3/4")
        c.mfg_geometry("Watch", "outline", [RECT])
        st = c.mfg_state("Watch")
        s0 = st["stamp"]
        self.assertTrue(s0 and "tree" in st)
        self.assertEqual(c.mfg_state("Watch", stamp=s0), dict(doc="Watch", stamp=s0, same=True))      # nothing changed: no tree built
        c.mfg_op("Watch", "profile", ["outline"], label="Cutout")                                    # an op added by another caller
        st = c.mfg_state("Watch", stamp=s0)
        self.assertNotEqual(st["stamp"], s0)
        self.assertNotIn("same", st)
        self.assertEqual([q["label"] for s in st["tree"]["setups"] for q in s["programs"]], ["Cutout"])
        s1 = st["stamp"]
        gen = W.load_state(c, "Watch")                                                               # a program generated
        gen["op1/main"] = dict(time="10-23 9:00", pass_=False, fails=["test"])
        W._save_state(c, "Watch", gen)
        self.assertNotEqual(c.mfg_state("Watch", stamp=s1)["stamp"], s1)
        self.assertNotEqual(c.mfg_state("Nobody")["stamp"], s1)                                     # a job not made yet has one too
        self.assertEqual(c.mfg_state("Nobody", stamp="-|-|-")["same"], True)


class HoldDowns(unittest.TestCase):
    BED = BED.describe("vacudogs")

    def test_maglocks_need_one_under_the_blank(self):
        a0, b0, a1, b1 = self.BED["mag_pockets"][1]
        st = dict(w=8, h=14, t=0.75, x=a0 - 1, y=b0 - 1)
        pts, keep = M.holddown_keepouts("maglocks", st, self.BED)
        self.assertEqual(len(keep), 1)
        self.assertEqual(keep[0]["floor"], -0.75)                          # only a cut THROUGH the blank may not reach it
        with self.assertRaises(ValueError):
            M.holddown_keepouts("maglocks", dict(w=4, h=4, t=0.75, x=14, y=20), self.BED)

    def test_vacudogs_sit_under_the_blank(self):
        pts, keep = M.holddown_keepouts("vacudogs", dict(w=20, h=20, t=0.75, x=2, y=2), self.BED)
        self.assertTrue(keep)
        self.assertTrue(all(k["type"] == "rect" and k["floor"] == -0.75 for k in keep))

    def test_screws_and_clamps_sit_on_top(self):
        for kind in ("screws", "clamps"):
            pts, keep = M.holddown_keepouts(kind, dict(w=12, h=8, t=0.75, x=2, y=2), self.BED)
            self.assertTrue(keep and all(k["floor"] == 0.0 for k in keep), kind)


class Shapes(unittest.TestCase):
    def test_every_shape_the_gadget_dialogs_offer_is_made(self):
        eng, d = temp_engine()
        c = Cozy("Rowan", eng)
        c.mfg_setup("Shapes", w=12, h=8, t=0.75)
        for style in ("archimedes", "logarithmic", "involute", "golden"):
            r = c.vector_shape("Shapes", "spiral", style=style, width=4, turns=3, x=6, y=4)
            self.assertEqual(r["vectors"], 1, style)
        self.assertEqual(c.vector_shape("Shapes", "spiral", width=2, x=2, y=2)["vectors"], 1)      # archimedes when no style is given
        self.assertEqual(c.vector_shape("Shapes", "gear", teeth=20, diametral_pitch=10, x=3, y=3)["vectors"], 1)
        cleanup(d)

    def test_a_spiral_typed_as_a_fraction_stays_that_wide(self):
        eng, d = temp_engine()
        c = Cozy("Rowan", eng)
        c.mfg_setup("Shapes", w=12, h=8, t=0.75)
        c.vector_shape("Shapes", "spiral", id="wide", width="1-1/4", x="1/2", y="3/4")
        wide = eng.store.recipe("Shapes")["objects"][-1]
        self.assertEqual(wide["made_by"]["width"], 1.25)
        self.assertEqual(wide["made_by"]["x"], 0.5)
        self.assertEqual(wide["made_by"]["y"], 0.75)
        reach = max(((p[0] - 0.5) ** 2 + (p[1] - 0.75) ** 2) ** 0.5 for p in wide["vectors"][0]["pts"])
        self.assertAlmostEqual(reach, 0.625, places=3)
        c.vector_shape("Shapes", "spiral", id="plain", width=1.25, x=0.5, y=0.75)
        plain = eng.store.recipe("Shapes")["objects"][-1]
        self.assertEqual(plain["made_by"]["width"], 1.25)
        plain_reach = max(((p[0] - 0.5) ** 2 + (p[1] - 0.75) ** 2) ** 0.5 for p in plain["vectors"][0]["pts"])
        self.assertAlmostEqual(plain_reach, reach, places=5)
        with self.assertRaises(ValueError):
            c.vector_shape("Shapes", "spiral", width=2, turns="1/2")
        with self.assertRaises(ValueError):
            c.vector_shape("Shapes", "spiral", width=2, growth="1/2")
        c.vector_shape("Shapes", "gear", id="g", teeth=12, diametral_pitch=8, bore="3/8", x="1/2", y="1/4")
        gear = eng.store.recipe("Shapes")["objects"][-1]
        self.assertEqual(gear["made_by"]["bore"], 0.375)
        self.assertEqual(gear["made_by"]["x"], 0.5)
        with self.assertRaises(ValueError):
            c.vector_shape("Shapes", "gear", teeth=12, diametral_pitch=8, pressure_deg="1/2")
        c.vector_shape("Shapes", "valance", id="v", length="6", height="1-1/2", start="1/2", arc_height="3/4", x="1/4", y="1/8")
        val = eng.store.recipe("Shapes")["objects"][-1]
        self.assertEqual(val["made_by"]["length"], 6.0)
        self.assertEqual(val["made_by"]["height"], 1.5)
        self.assertEqual(val["made_by"]["arc_height"], 0.75)
        c.vector_shape("Shapes", "flutes", id="f", x="1/2", y="1/4", length="8", width="3-1/2", count=3, start="1/4", stop="1/2")
        fl = eng.store.recipe("Shapes")["objects"][-1]
        self.assertEqual(fl["made_by"]["width"], 3.5)
        self.assertEqual(fl["made_by"]["start"], 0.25)
        self.assertEqual(len(fl["vectors"]), 3)
        with self.assertRaises(ValueError):
            c.vector_shape("Shapes", "flutes", x=0, y=0, length=4, width=2, count="1/2", start=0, stop=0)
        cleanup(d)


class GcodeReader(unittest.TestCase):
    def test_rapids_cuts_arcs_and_thinning(self):
        d = tempfile.mkdtemp()
        f = os.path.join(d, "t.nc")
        with open(f, "w") as fh:
            fh.write("(header)\nG90 G20\nT5 M6\nG0 Z0.75\nG0 X1 Y1\nG1 Z-0.1 F20\nG1 X2 F100\nG3 X3 Y2 I0 J1\nG0 Z0.75\n")
        r = M.parse_nc(f)
        self.assertEqual(r["tool"], 5)
        self.assertEqual([x["rapid"] for x in r["runs"]], [True, False, True])
        cut = r["runs"][1]["pts"]
        self.assertAlmostEqual(cut[-3], 3.0, 3)
        self.assertAlmostEqual(cut[-2], 2.0, 3)
        thin = M.parse_nc(f, max_points=4)
        self.assertLessEqual(thin["points"], r["points"])
        cleanup(d)


if __name__ == "__main__":
    unittest.main()
