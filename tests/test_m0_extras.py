"""M0 extras from plan R1.6-R1.11: inches + fractions, commands registered with buttons, job time estimate (calibrated)."""
import copy
import os
import tempfile
import unittest

from common import DOOR, ROOT, cleanup, temp_engine
from cozy import units
from cozy.cam import timing
from cozy.core.api import Cozy


class Units(unittest.TestCase):
    def test_parse(self):
        for t, v in (("1-3/4", 1.75), ("15/16", 0.9375), ("10.375", 10.375), ("3/4 in", 0.75), ("1 1/2", 1.5), ('2"', 2.0), (7, 7.0)):
            self.assertAlmostEqual(units.parse(t), v, 12, t)
        self.assertAlmostEqual(units.parse("25.4 mm"), 1.0, 12)
        with self.assertRaises(ValueError):
            units.parse("a lot")

    def test_frac(self):
        self.assertEqual(units.frac(17.875), "17-7/8")
        self.assertEqual(units.frac(0.6875), "11/16")
        self.assertEqual(units.frac(7.15025), "7-5/32")       # nearest 1/64

    def test_set_parameter_takes_fractions(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.create("Door", copy.deepcopy(DOOR))
            c.set_parameter("Door", "DoorHeight", "18-1/2")
            self.assertEqual(c.parameters("Door")["DoorHeight"]["value"], 18.5)
        finally:
            cleanup(d)


class Registry(unittest.TestCase):
    def test_toolbar_commands_have_buttons(self):
        a = Cozy("Rowan").api()["commands"]
        for n in ("create", "parameters", "set_parameter", "tree", "cut_list", "run_door_cam", "plugins", "health"):
            self.assertTrue(a[n]["button"], n)
            self.assertTrue(a[n]["panel"].startswith("Cozy_"), n)

    def test_every_named_button_is_on_the_toolbar(self):
        import re
        wb = os.path.join(ROOT, "freecad_mod", "OurCozyShop")
        registered = set(re.findall(r'\("(Cozy_\w+)", \w+\)', open(os.path.join(wb, "cozy_commands.py"), encoding="utf-8").read()))
        registered |= set(re.findall(r'^    "(Cozy_\w+)": \(', open(os.path.join(wb, "cozy_m3_commands.py"), encoding="utf-8").read(), re.M))   # M3 panels
        on_bar = set(re.findall(r'"(Cozy_\w+)"', open(os.path.join(wb, "InitGui.py"), encoding="utf-8").read()))
        for n, x in Cozy("Rowan").api()["commands"].items():
            if x["panel"]:
                self.assertIn(x["panel"], registered, n)
                self.assertIn(x["panel"], on_bar, n)
        self.assertEqual(registered - on_bar, set())             # every command is reachable from a tab

    def test_health_reports_code_version(self):
        h = Cozy("Rowan").health()
        self.assertRegex(h["cozy"], r"^[0-9a-f]{7,}$")
        self.assertEqual((h["cozy_on_disk"], h["stale"], h["pid"]), (h["cozy"], False, os.getpid()))     # loaded code = disk code


class JobTime(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "timing.json")
        self.progs = [dict(file="tenons", setup="leaf", setup_id="leaf", bit=1, runs=4, masso_min=2.2),
                      dict(file="stile L", setup="flat", setup_id="sL", bit=2, runs=1, masso_min=5.6),
                      dict(file="stile R", setup="flat", setup_id="sR", bit=2, runs=1, masso_min=5.6),
                      dict(file="rough", setup="carving", setup_id="panel", bit=2, runs=1, masso_min=4.9),
                      dict(file="finish", setup="carving", setup_id="panel", bit=7, runs=1, masso_min=21.0)]

    def test_estimate_adds_shop_time(self):
        e = timing.estimate(self.progs, hand=dict(glue_frame=1), path=self.path)
        self.assertAlmostEqual(e["machine_min"], 2.2 * 4 + 5.6 + 5.6 + 4.9 + 21.0, 6)
        self.assertAlmostEqual(e["air_min"], 2.2 + 5.6 + 5.6 + 4.9 + 21.0, 6)            # one air pass per program
        D = timing.DEFAULTS
        setups = D["setup_min"]["leaf"] + 3 * D["reload_min"]["leaf"] + 2 * D["setup_min"]["flat"] + D["setup_min"]["carving"]
        bits = 3 * D["bit_change_min"]                                                       # T1 -> T2 -> (T2) -> T7
        self.assertAlmostEqual(e["shop_min"], e["machine_min"] + e["air_min"] + setups + bits, 6)
        self.assertEqual(e["hand_min"], 20.0)
        self.assertTrue(e["defaults_used"])

    def test_calibration_learns(self):
        f = timing.record_actual("carving", 25.9, 31.08, "panel R+F", path=self.path)
        self.assertAlmostEqual(f, 1.2, 4)
        e = timing.estimate(self.progs, path=self.path)
        carving = [p for p in e["programs"] if p["file"] == "finish"][0]
        self.assertAlmostEqual(carving["cutting_min"], 21.0 * 1.2, 6)
        self.assertEqual(e["calibrated"], ["carving"])

    def test_best_order_groups_bits(self):
        mixed = [self.progs[3], self.progs[1], self.progs[4], self.progs[2], self.progs[0]]
        e = timing.estimate(mixed, path=self.path)
        self.assertLessEqual(e["best_bit_changes"], e["bit_changes"])
        self.assertEqual(e["best_order"][0], "tenons")


if __name__ == "__main__":
    unittest.main()
