"""M1: CAM reads the FreeCAD model. Fast: extraction + the joinery programs vs the dresser's. Slow (COZY_SLOW=1): the whole door."""
import copy
import os
import tempfile
import unittest

import numpy as np

from common import DOOR, MAP, cleanup, needs_g, needs_layout, temp_engine
from cozy.cam import door_cam, from_model as fm
from cozy.cam.joinery import MirrorFrame, frame
from cozy.core.api import Cozy
from panel_surface import dresser_panel_z

RIVER = r"/path/to/shop-drive\River\Fusion 360 Post\Pine Welsh Dresser\NC"


def body(path):
    L = open(path).read().splitlines()
    k = next(i for i, s in enumerate(L) if s == "G54") + 2
    return L[k:]


class FromModel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng, cls.dir = temp_engine()
        cls.c = Cozy("Rowan", cls.eng)
        cls.c.create("Door", copy.deepcopy(DOOR))
        cls.d = cls.eng.design("Door")

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.dir)

    def test_left_stile_cuts_mirror_right(self):
        L = {c["name"]: c["box"] for c in fm.placed_cuts(self.d, "door/stile_L")}
        R = {c["name"]: c["box"] for c in fm.placed_cuts(self.d, "door/stile_R")}
        W = 10.375
        for k in L:                                    # x mirrored about the door centre, y and z the same
            self.assertAlmostEqual(L[k][0] + L[k][3], W - R[k][0], 6)
            self.assertEqual(L[k][1:3] + L[k][4:], R[k][1:3] + R[k][4:])

    def test_tenons_from_the_rail_body(self):
        for p in ("door/rail_bot", "door/rail_top"):
            for t in fm.tenons(self.d, p):
                self.assertEqual((t["tw"], t["tt"], t["tl"], t["W"], t["t"]), (1.25, 0.3125, 0.875, 2.0, 0.875))
                self.assertTrue(t["centred"])

    @needs_layout
    def test_panel_surface_matches_dresser(self):
        z, _ = dresser_panel_z()
        hf = fm.heightfield(self.d, "door/panel", 0.01, MAP)
        self.assertEqual(hf["z"].shape, z.shape)
        self.assertLess(float(np.abs(hf["z"] - z).max()), 2e-6)     # layout.json rounds to 5 decimals; the model is exact
        self.assertEqual(hf["relief"]["cells"], [176, 169, 364, 1125])

    def test_heightfield_any_width(self):
        """a door whose panel is not a whole number of 0.01 cells wide (the second-door run, 10-17) - no holes at the far edge"""
        r = copy.deepcopy(DOOR)
        r["params"] = dict(r.get("params", {}), DoorWidth=14.0, DoorHeight=22.0)
        self.c.create("Wide", r)
        hf = fm.heightfield(self.eng.design("Wide"), "door/panel", 0.01, None)
        self.assertTrue(np.isfinite(hf["z"]).all())
        self.assertEqual(hf["z"].shape[1], int(round(hf["w"] / 0.01)) + 1)
        self.assertGreater(hf["z"].shape[1] * 0.01, hf["w"])                     # the case: last cell centre past the edge
        self.assertTrue(np.array_equal(hf["z"][:, -1], hf["z"][:, -2]))           # the edge is the flat tongue

    def test_handedness_guard(self):
        with self.assertRaises(MirrorFrame):
            frame([0, 0, 0, 2, 0.875, 17.875], "+x", "z", "y", False, False)

    @needs_g
    def test_joinery_programs_identical_to_dresser(self):
        out = tempfile.mkdtemp(prefix="cozy_m1_")
        jin, rin, meta = door_cam.plan(self.c, "Door", relief_map=MAP, work=os.path.join(out, "prep"))
        from cozy.plugins import loader
        st = self.c.wait(loader.run(self.c, "joinery", jin, out_dir=os.path.join(out, "j")), 600)
        self.assertEqual(st["status"], "done", st.get("error"))
        self.assertTrue(st["result"]["result"]["all_pass"])
        D = "10-17-2026 Dresser Door "
        for new, old in (("Stile Left", "Stiles Left"), ("Stile Right", "Stiles Right"), ("Rail Bottom", "Rails Bottom"),
                         ("Rail Top", "Rails Top"), ("Rail Tenons", "Rail Tenons")):
            ref = os.path.join(RIVER, D + old + ".nc")
            if os.path.exists(ref):
                self.assertEqual(body(os.path.join(out, "j", D + new + ".nc")), body(ref), new)
        cleanup(out)


@unittest.skipUnless(os.environ.get("COZY_SLOW"), "set COZY_SLOW=1 for the full door run (about 3 min)")
class WholeDoor(unittest.TestCase):
    def test_whole_door_passes(self):
        eng, d = temp_engine()
        c = Cozy("Rowan", eng)
        c.create("Door", copy.deepcopy(DOOR))
        s = door_cam.run(c, "Door", os.path.join(d, "cam"), MAP, log=lambda m: None)
        self.assertTrue(s["all_pass"])
        self.assertEqual(len(s["files"]), 10)
        cleanup(d)


if __name__ == "__main__":
    unittest.main()
