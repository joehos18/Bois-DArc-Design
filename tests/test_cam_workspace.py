"""3j CAM workspace: setups as one choice, ops with Why lines, Joe's choices win + are remembered, status lights, one piece at a time."""
import copy
import os
import unittest

from common import DOOR, cleanup, temp_engine
from cozy.core.api import Cozy


class Workspace(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng, cls.dir = temp_engine()
        cls.c = Cozy("Joe", cls.eng)
        r = copy.deepcopy(DOOR); r["cam"] = {"date": "10-17-2026"}
        cls.c.create("Door", r)

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.dir)

    def test_1_tree(self):
        t = self.c.cam_tree("Door")
        self.assertEqual([s["id"] for s in t["setups"]], ["S-tenons", "S-stile-L", "S-stile-R", "S-rail-bot", "S-rail-top", "S-panel"])
        self.assertEqual([s["type"] for s in t["setups"]], ["leaf", "flat", "flat", "flat", "flat", "carving"])
        for s in t["setups"]:
            for op in s["ops"]:
                self.assertTrue(op["why"].get("tool"), op["id"])
                self.assertEqual(op["light"], "yellow")
        self.assertFalse(t["all_green"])

    def test_2_one_piece_at_a_time(self):
        with self.assertRaises(RuntimeError) as e:
            self.c.cam_generate("Door", "S-stile-L")
        self.assertIn("S-tenons must PASS", str(e.exception))

    def test_3_generate_and_joes_choice(self):
        st = self.c.wait(self.c.cam_generate("Door", "S-tenons"), 600)
        self.assertEqual(st["status"], "done", st.get("error"))
        self.assertEqual(self.c.cam_tree("Door")["setups"][0]["light"], "green")
        self.c.cam_set("Door", "S-tenons/1", "feed", 65)
        op = self.c.cam_tree("Door")["setups"][0]["ops"][0]
        self.assertEqual(op["light"], "yellow")
        self.assertIn("STALE", op["status"])
        self.assertIn("Joe's choice: 65", op["why"]["feed"])
        st = self.c.wait(self.c.cam_generate("Door", "S-tenons"), 600)
        self.assertEqual(st["status"], "done", st.get("error"))
        t = self.c.cam_tree("Door")
        self.assertEqual(t["setups"][0]["light"], "green")
        pic = t["setups"][0]["picture"]                                    # the simulation: CozyCheck's simulated wood of THIS generation
        self.assertTrue(pic.startswith(st["result"]["folder"]) and os.path.getsize(pic) > 10000, pic)
        self.assertIsNone(t["setups"][1]["picture"])                       # never generated -> no picture
        nc = open(os.path.join(st["result"]["folder"], "NC", "10-17-2026 Door Rail Tenons.nc")).read()
        self.assertIn("F65.0", nc)
        hist = self.eng.store.history("Door", 5)
        self.assertTrue(any(h["command"] == "cam_set" and h["caller"] == "Joe" for h in hist))

    def test_4c_a_pass_depth_typed_as_a_fraction_stays_that_deep(self):
        self.c.cam_set("Door", "S-stile-L/1", "depth_per_pass", "1/8")
        self.assertEqual(self.c.store.recipe("Door")["cam"]["overrides"]["S-stile-L/1"]["depth_per_pass"], 0.125)
        self.c.cam_set("Door", "S-stile-L/1", "feed", 80)
        self.assertEqual(self.c.store.recipe("Door")["cam"]["overrides"]["S-stile-L/1"]["feed"], 80)
        with self.assertRaises(ValueError):
            self.c.cam_set("Door", "S-stile-L/1", "feed", "1/2")

    def test_4_choices_checked(self):
        with self.assertRaises(ValueError):
            self.c.cam_set("Door", "S-stile-L/1", "tool", 7)            # a ball nose cannot cut a mortise
        with self.assertRaises(ValueError):
            self.c.cam_set("Door", "S-stile-L/1", "feed", 5000)
        with self.assertRaises(ValueError):
            self.c.cam_set("Door", "S-panel/F", "depth_per_pass", 0.1)  # not a choice for the relief finish

    def test_5_model_change_makes_it_stale(self):
        st = self.c.wait(self.c.cam_generate("Door", "S-tenons"), 600) if self.c.cam_tree("Door")["setups"][0]["light"] != "green" else None
        self.c.set_parameter("Door", "TenonLength", 0.75)
        self.assertEqual(self.c.cam_tree("Door")["setups"][0]["light"], "yellow")
        self.c.set_parameter("Door", "TenonLength", 0.875)
        self.assertEqual(self.c.cam_tree("Door")["setups"][0]["light"], "green")     # back to the inputs it was generated from

    def test_5b_changed_file_and_nan(self):
        if self.c.cam_tree("Door")["setups"][0]["light"] != "green":
            self.c.wait(self.c.cam_generate("Door", "S-tenons"), 600)
        from cozy.cam import workspace
        rec = workspace.load_state(self.c, "Door")["S-tenons/1"]
        with open(rec["file"], "a") as f:
            f.write("(tampered)" + chr(10))
        op = self.c.cam_tree("Door")["setups"][0]["ops"][0]
        self.assertEqual(op["light"], "yellow")
        self.assertIn("changed on disk", op["status"])
        with self.assertRaises(ValueError):
            self.c.cam_set("Door", "S-tenons/1", "feed", "nan")

    def test_6_publish_needs_all_green(self):
        with self.assertRaises(RuntimeError) as e:
            self.c.cam_publish("Door", os.path.join(self.dir, "pub", "NC"))
        self.assertIn("not every setup is green", str(e.exception))


@unittest.skipUnless(os.environ.get("COZY_SLOW"), "set COZY_SLOW=1 for the full workspace run (about 3 min)")
class WholeWorkspace(unittest.TestCase):
    def test_generate_all_and_publish(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            r = copy.deepcopy(DOOR); r["cam"] = {"date": "10-17-2026"}
            c.create("Door", r)
            st = c.wait(c.cam_generate("Door"), 3600)
            self.assertEqual(st["status"], "done", st.get("error"))
            self.assertTrue(c.cam_tree("Door")["all_green"])
            t = c.cam_tree("Door")
            self.assertEqual(t["setups"][-1]["light"], "green")
            self.assertTrue(all(s["picture"] for s in t["setups"]))           # a simulated-wood picture for every setup             # the carving setup really passed CozyCheck (GPT review fix)
            man = c.cam_publish("Door", os.path.join(d, "pub", "NC"))
            self.assertEqual(len(man["programs"]), 10)
            self.assertTrue(os.path.exists(os.path.join(d, "pub", "READ FIRST.md")))
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
