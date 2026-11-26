"""Shop utilities, add-ins group C (10-20): Tool Use, Tool Compare, the Feed Tuner (a new program, never the original; CozyCheck again)
and the Design Clock (its minutes on the quote)."""
import os
import tempfile
import unittest

from common import cleanup, temp_engine
from cozy import shop_api as SA
from cozy.core.api import Cozy

RECT = dict(closed=True, pts=[[1, 1], [11, 1], [11, 7], [1, 7]])
WINDOW = dict(closed=True, pts=[[3, 3], [6, 3], [6, 5], [3, 5]])

PROGRAM = """(COZY CAD - FEED TEST)
(TOOL T2: 1/4 downcut)
G90 G94 G17
G20
G28 G91 Z0.
G90
T2 M6
S18000 M3
G4 P2000
G54
G0 Z0.7500
G0 X1.0000 Y1.0000
G0 Z0.1500
(Outline)
G1 Z-0.1000 F20
G1 X3.0000 F100
G1 Y2.0000
G1 X1.0000
G0 Z0.1500
(Window)
G0 X1.5000 Y1.5000
G1 Z-0.1000 F20
G1 X2.5000 F80
G0 Z0.7500
M5
G28 G91 Z0.
G90
M30
"""


def write(path, text):
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write(text)
    return path


class Shop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng, cls.d = temp_engine()
        cls.c = Cozy("Rowan", cls.eng)
        cls.nc = os.path.join(cls.d, "programs")
        os.makedirs(cls.nc)
        write(os.path.join(cls.nc, "10-20-2026 Feed Test.nc"), PROGRAM)
        write(os.path.join(cls.nc, "10-20-2026 Other.nc"), PROGRAM.replace("T2 M6", "T7 M6"))
        cls.clock = os.path.join(cls.d, "design_clock.json")
        cls._clock = SA._clock_path
        SA._clock_path = lambda: cls.clock

    @classmethod
    def tearDownClass(cls):
        SA._clock_path = cls._clock
        cleanup(cls.d)

    def test_tool_use_by_folder_and_by_job(self):
        r = self.c.tool_use(folder=self.nc)
        self.assertEqual([b["tool"] for b in r["bits"]], [2, 7])
        self.assertEqual(r["bit_changes"], 2)
        self.assertTrue(all(b["minutes"] > 0 for b in r["bits"]), r["bits"])
        self.assertIn("tool", r["columns"])
        c = self.c
        c.mfg_setup("Shop Plate", w="12", h="8", t="3/4", x=2, y=2, holddown="screws")
        c.mfg_geometry("Shop Plate", "outline", [RECT])
        c.mfg_geometry("Shop Plate", "window", [WINDOW])
        c.mfg_op("Shop Plate", "pocket", ["window"], label="Window", params=dict(depth=0.25))
        c.mfg_op("Shop Plate", "profile", ["outline"], label="Cutout")
        r = c.tool_use("Shop Plate")
        self.assertEqual(r["kind"], "vector_job")
        self.assertEqual(sum(b and len(b["programs"]) for b in r["bits"]), len(r["programs"]))
        self.assertGreaterEqual(len(r["programs"]), 2)
        self.assertIn("bit change", r["sentence"])
        with self.assertRaises(Exception):
            c.tool_use()

    def test_tool_compare(self):
        other = os.path.join(self.d, "other")
        os.makedirs(other, exist_ok=True)
        write(os.path.join(other, "a.nc"), PROGRAM.replace("T2 M6", "T7 M6"))
        write(os.path.join(other, "b.nc"), PROGRAM.replace("T2 M6", "T5 M6"))
        r = self.c.tool_compare(self.nc, other)
        self.assertEqual(r["both"], ["T7"])
        self.assertEqual(r["only_a"], ["T2"])
        self.assertEqual(r["only_b"], ["T5"])
        self.assertEqual(r["bit_changes_apart"], 4)
        self.assertEqual(r["bit_changes_together"], 3)

    def test_feed_tuner_makes_a_new_program_and_checks_it(self):
        # its own folder: the tuned programs it writes beside the original must not join the folder tool_use / tool_compare count
        tune = os.path.join(self.d, "tune")
        os.makedirs(tune, exist_ok=True)
        src = write(os.path.join(tune, "10-20-2026 Feed Test.nc"), PROGRAM)
        before = open(src).read()
        s = self.c.feed_sections(src)
        titles = [x["title"] for x in s["sections"]]
        self.assertEqual(len(titles), 3, titles)
        self.assertTrue(titles[0].startswith("T2") and titles[1] == "Outline" and titles[2] == "Window", titles)
        self.assertEqual(s["sections"][1]["cut_feeds"], "100")
        self.assertEqual(s["sections"][1]["plunge_feeds"], "20")
        r = self.c.feed_tune(src, sections="2:50, 3:150")
        self.assertEqual(open(src).read(), before, "the original is never changed")
        self.assertNotEqual(r["out"], src)
        self.assertTrue(os.path.basename(r["out"]).endswith("Feed Test feeds tuned.nc"), r["out"])
        new = open(r["out"]).read()
        self.assertIn("G1 X3.0000 F50", new)
        self.assertIn("G1 X2.5000 F120", new)
        self.assertIn("G1 Z-0.1000 F20", new, "plunges keep their feed")
        self.assertEqual(r["light"], "green", r["after"])
        self.assertGreater(r["after"]["masso_min"], 0)
        # all at once, plunges too
        long_src = write(os.path.join(self.d, "10-20-2026 Long.nc"), PROGRAM.replace("G1 X1.0000\n", "G1 X1.0000\n" + "G1 X3.0000\nG1 X1.0000\n" * 60))
        r2 = self.c.feed_tune(long_src, scale=200, plunge=True)
        self.assertIn("Long feeds 200%", r2["out"])
        self.assertIn("F40", open(r2["out"]).read())
        self.assertLess(r2["after"]["masso_min"], r2["before"]["masso_min"])
        # the Masso's own cap
        r3 = self.c.feed_tune(src, scale=300, max_feed=250, out=os.path.join(self.d, "capped.nc"))
        self.assertGreater(r3["capped_moves"], 0)
        self.assertNotIn("F300", open(r3["out"]).read())
        with self.assertRaises(ValueError):
            self.c.feed_tune(src, sections="9:50")
        with self.assertRaises(ValueError):
            self.c.feed_tune(src, out=src)
        with self.assertRaises(PermissionError):
            self.c.feed_tune(r"D:\10-14-2026 Dog Hole Test.nc")

    def test_design_clock_goes_on_the_quote(self):
        c = self.c
        r = c.design_clock_add("Clock Plate", 30)
        self.assertEqual(r["total_min"], 30)
        c.design_clock_add("Clock Plate", 15.5)
        self.assertEqual(c.design_clock("Clock Plate")["total_min"], 45.5)
        self.assertEqual(SA.design_minutes("Clock Plate"), 45.5)
        self.assertEqual(SA.design_minutes("Clock Plate Box Walls"), 45.5, "a job made from the design counts its time")
        self.assertEqual(SA.design_minutes("Nobody"), 0.0)
        self.assertIn("designs", c.design_clock())
        with self.assertRaises(ValueError):
            c.design_clock_add("Clock Plate", 0)
        c.mfg_setup("Clock Plate", w="12", h="8", t="3/4", x=2, y=2, holddown="screws")
        c.mfg_geometry("Clock Plate", "outline", [RECT])
        c.mfg_op("Clock Plate", "profile", ["outline"], label="Cutout")
        q = c.quote("Clock Plate")
        self.assertEqual(q["design_min"], 45.5)
        self.assertAlmostEqual(q["total_with_design_h"], q["total_h"] + 45.5 / 60.0, places=2)
        self.assertIn("Design Clock", q["sentence"])


if __name__ == "__main__":
    unittest.main()
