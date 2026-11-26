"""The body route's Windows op picks its bit to FIT and to REACH (11-11, Esme's Bench Cleat ruling).

The Bench's Cleat L / R: 38 mm thick with 11 mm windows. The cut-out bit was picked by reach alone, so the 1/2 in T1 was written onto
a Windows profile it cannot enter, Send said nothing and Generate stopped with "the 0.5 in bit does not fit inside these vectors".
body_jobs' own rule: "An op no shop bit can cut is BLOCKED and listed with why - never generated with a bit that cannot do it."
Design: tests/body_window_fit_design.py."""
import json
import os
import tempfile
import unittest

from common import cleanup, temp_engine
from test_body_route import needs_body_cli

DOC = "Winfit"


@needs_body_cli
class WindowsFit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import body_window_fit_design as D
        from cozy.core.api import Cozy
        cls.dir = tempfile.mkdtemp(prefix="cozy_winfit_")
        cls.export = D.build(cls.dir)
        cls.eng, cls.pd = temp_engine()
        cls.c = Cozy("Rowan", cls.eng)
        cls.r = cls.c.import_solidcraft(DOC, cls.export, name=DOC)
        cls.tree = cls.c.cam_tree(DOC)

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.dir)
        cleanup(cls.pd)

    def _ops(self, part):
        """the part's flat job as Send wrote it: [(label, tool)]"""
        job = next(s["job"] for s in self.tree["setups"] if s["job"].lower() == f"{DOC} {part}".lower())   # "Winfit Cleat"
        with open(os.path.join(self.pd, job, "recipe.json"), encoding="utf-8") as f:
            return [(o["label"], o["tool"]) for o in json.load(f)["ops"]]

    def _blocked(self, part):
        return [b for b in self.tree["blocked"] if b["part"].split(":")[0] == part]

    def test_send_took_every_part_the_body_route(self):
        self.assertEqual({n.split(":")[0]: v["route"] for n, v in self.r["routes"].items()},
                         {"cleat": "body", "mixed": "body", "post": "body", "plate": "body"})

    def test_windows_no_cut_bit_enters_are_blocked_at_send_with_why(self):
        """the Bench cleat: T1 reaches but is wider than the windows, T5 fits but is too short - listed, not given to T1"""
        bl = self._blocked("cleat")
        self.assertEqual(len(bl), 1, self.tree["blocked"])
        self.assertIn("windows", bl[0]["op"])
        self.assertIn("1.531 deep", bl[0]["op"])
        self.assertIn("no shop bit both fits and reaches 1.531", bl[0]["why"])
        self.assertIn("T5 reaches 1", bl[0]["why"])                       # the bit that fits, and how far it gets
        self.assertEqual(self._ops("cleat"), [("Cutout", 1)])              # no Windows op with a bit that cannot do it

    def test_one_window_the_bit_cannot_enter_blocks_the_windows_op(self):
        """a profile would cut the wide window and silently leave the narrow one out: the op is blocked whole"""
        bl = self._blocked("mixed")
        self.assertEqual(len(bl), 1, self.tree["blocked"])
        self.assertIn("no shop bit both fits and reaches 1.531", bl[0]["why"])
        self.assertEqual(self._ops("mixed"), [("Cutout", 1)])

    def test_windows_a_cut_bit_fits_and_reaches_are_as_before(self):
        """the control: nothing changes where the reach-picked bit also fits"""
        self.assertEqual(self._blocked("post"), [])
        self.assertEqual(self._ops("post"), [("Windows", 1), ("Cutout", 1)])
        self.assertEqual(self._blocked("plate"), [])
        self.assertEqual(self._ops("plate"), [("Windows", 5), ("Cutout", 5)])

    def test_every_program_generates_in_the_normal_flow_with_the_blocked_windows_listed(self):
        """a blocked op is not a setup: one piece at a time still lets every job through, and every program passes its checks"""
        from cozy.cam import workspace as W
        out = W.generate_all(self.c, DOC, lambda *a: None)
        t = self.c.cam_tree(DOC)
        bad = [(s["label"], o["label"], o["status"]) for s in t["setups"] for o in s["ops"] if o["light"] != "green"]
        self.assertEqual(bad, [], out)
        self.assertTrue(t["all_green"])
        self.assertEqual(sorted(o["label"] for s in t["setups"] for o in s["ops"]),
                         ["Cutout", "Cutout", "Cutout", "Cutout", "Windows", "Windows"])
        self.assertEqual(len(t["blocked"]), 2)


if __name__ == "__main__":
    unittest.main()
