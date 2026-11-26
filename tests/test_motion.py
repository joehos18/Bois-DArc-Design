"""3g-5 joints + motion check, and the design pre-flight."""
import copy
import unittest

from common import DOOR_X, FOUR, cleanup, temp_engine
from cozy.core.api import Cozy


def four_with_joints():
    r = copy.deepcopy(FOUR)
    W = 10.375
    r["components"]["doors"]["joints"] = [
        dict(id="hinge_1", kind="revolute", use="door_1", origin=[DOOR_X[0], 0, 0], axis=[0, 0, -1], limits=[0, 110]),   # left-hinged, opens out
        dict(id="hinge_2", kind="revolute", use="door_2", origin=[DOOR_X[1] + W, 0, 0], axis=[0, 0, 1], limits=[0, 110]), # right-hinged
        dict(id="slide_1", kind="slider", use="door_1", axis=[1, 0, 0], limits=[0, 4]),                                    # into door 2 on purpose
    ]
    return r


class Motion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng, cls.dir = temp_engine()
        cls.c = Cozy("Joe", cls.eng)
        cls.c.create("Four", four_with_joints())

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.dir)

    def test_joints_listed(self):
        j = {x["id"]: x for x in self.c.joints("Four")}
        self.assertEqual(sorted(j), ["hinge_1", "hinge_2", "slide_1"])
        self.assertEqual(j["hinge_1"]["paths"], ["doors/door_1"])

    def test_door_swings_clear(self):
        for h in ("hinge_1", "hinge_2"):
            r = self.c.motion_check("Four", h, 11)
            self.assertTrue(r["clear"], r["first_hit"])
            self.assertEqual(r["clear_up_to"], 110)
            self.assertEqual(r["unit"], "deg")

    def test_slide_hits_the_next_door(self):
        r = self.c.motion_check("Four", "slide_1", 4)                  # refined to 0.05 in; the gap between door 1 and door 2 is 2-1/8
        self.assertFalse(r["clear"])
        self.assertAlmostEqual(r["first_hit"]["at"], 2.15, 6)
        self.assertTrue(r["first_hit"]["other"].startswith("doors/door_2/"))
        self.assertAlmostEqual(r["clear_up_to"], 2.1, 6)
        self.assertTrue(r["sampled"])
        self.assertGreaterEqual(r["steps"], 80)

    def test_bad_steps_refused(self):
        for bad in (0, -1):
            with self.assertRaises(Exception):
                self.c.motion_check("Four", "hinge_1", bad)

    def test_preflight_passes(self):
        p = self.c.preflight("Four")
        self.assertTrue(p["pass_"])
        bad = four_with_joints(); bad["components"]["doors"]["joints"].append(dict(a="door_1", b="gone", kind="glued"))
        self.c.create("Broken", bad)
        q = self.c.preflight("Broken")
        self.assertFalse(q["pass_"])
        self.assertIn("no part", str(q["checks"][3]["detail"]))
        self.assertTrue(p["pass_"], p)
        self.assertEqual([c["name"] for c in p["checks"]], ["sketches fully constrained", "one wood body per part", "no parts interfere",
                                                             "every glued joint touches", "sketch profiles closed (info)"])


if __name__ == "__main__":
    unittest.main()


class MirroredAndShared(unittest.TestCase):
    """GPT review 10-17: a hinge inside a MIRRORED assembly turns the other way; a joint whose assembly is used twice is checked for both."""

    def test_mirrored_parent_flips_the_hinge_and_both_uses_are_checked(self):
        from common import MAP
        W = 10.375
        r = {"name": "Pair", "params": {}, "reliefs": {"door_field": MAP},
             "components": {"door": {"type": "frame_panel_door"},
                            "hinged": {"children": [{"name": "leaf", "component": "door", "at": [0, 0, 0]},
                                                    {"name": "stop", "component": "door", "at": [W + 0.25, 0, 0]}],
                                       "joints": [dict(id="h", kind="revolute", use="leaf", origin=[W, 0, 0], axis=[0, 0, 1], limits=[0, 30])]},
                            "pair": {"children": [{"name": "right", "component": "hinged", "at": [0, 0, 0]},
                                                  {"name": "left", "component": "hinged", "at": [-1, 0, 0], "mirror": "x"}]}},
             "root": "pair"}
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.create("Pair", r)
            m = c.motion_check("Pair", "h", 6)
            self.assertEqual(sorted(u["use"] for u in m["uses"]), ["pair/left/leaf", "pair/right/leaf"])
            hit = {u["use"]: u["first_hit"] for u in m["uses"]}
            # hinged at the side next to the stop door and swinging INTO the cabinet side of it: both uses must hit the same way
            self.assertEqual(bool(hit["pair/right/leaf"]), bool(hit["pair/left/leaf"]))
        finally:
            cleanup(d)


class InterferenceCheckCoverage(unittest.TestCase):
    """Sawyer's L14 #160 (10-23): "no parts interfere" never passes over parts it did not check - no parts, or a part with no solid"""

    def test_nothing_or_unsolid_parts_never_pass(self):
        from cozy import fc
        from cozy.model.motion import interference_check
        fc.load()
        import FreeCAD
        import Part
        r = interference_check({})
        self.assertFalse(r["pass_"])
        self.assertIn("nothing checked", r["detail"])
        a = Part.makeBox(2, 2, 2)
        b = Part.makeBox(2, 2, 2, FreeCAD.Vector(1, 0, 0))
        c = Part.makeBox(2, 2, 2, FreeCAD.Vector(2, 0, 0))
        shell = Part.makeBox(2, 2, 2, FreeCAD.Vector(10, 0, 0)).Shells[0]        # a mesh brought in as a shell: no solid
        r = interference_check({"a": a})
        self.assertTrue(r["pass_"])
        self.assertIn("nothing for it to interfere with", r["detail"])
        r = interference_check({"a": a, "b": b})
        self.assertFalse(r["pass_"])
        self.assertAlmostEqual(r["detail"][0]["volume"], 4.0, 6)
        r = interference_check({"a": a, "c": c})                                    # touching faces: no overlap
        self.assertTrue(r["pass_"], r)
        self.assertEqual(r["checked"], 2)
        r = interference_check({"a": a, "c": c, "seat": shell})
        self.assertFalse(r["pass_"], r)
        self.assertEqual((r["checked"], r["given"]), (2, 3))
        self.assertIn("not checked: seat", str(r["detail"]))
