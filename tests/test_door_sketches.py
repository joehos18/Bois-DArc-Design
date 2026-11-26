"""The door's layout sketches: fully constrained, driven by the sheet; flex the door and they stay at 0 dof with no conflicts,
and agree with the solids."""
import copy
import unittest

from common import DOOR
from cozy.model import sheet as sh
from cozy.model.design import Design
from cozy.model.sketch import preflight


class DoorSketches(unittest.TestCase):
    def build(self, params):
        r = copy.deepcopy(DOOR); r["params"] = params
        d = Design(r); d.build(f"Sk{len(params)}{int(sum(params.values()) * 1000) if params else 0}")
        return d

    def check(self, d, W, H, S):
        sk = {k.split("/")[-1]: v for k, v in d.sketches.items()}
        self.assertEqual(sorted(sk), ["Carving", "Door_outline", "Frame_opening", "Raised_field"])
        for name, (s, r) in sk.items():
            self.assertEqual(s.dof(), 0, name)
            self.assertEqual(s.conflicts(), [], name)
        s, r = sk["Door_outline"]
        self.assertAlmostEqual(s.length(r.bottom), W, 9); self.assertAlmostEqual(s.length(r.left), H, 9)
        s, r = sk["Frame_opening"]
        self.assertAlmostEqual(s.length(r.bottom), W - 2 * S, 9)
        # the skeleton agrees with the solids: the opening = the gap between the stiles
        boxes = {n["name"]: n["world_box"] for n in d.tree()["children"]}
        self.assertAlmostEqual(boxes["stile_R"][0] - boxes["stile_L"][3], W - 2 * S, 9)
        self.assertAlmostEqual(boxes["stile_R"][5], H, 9)
        self.assertEqual(preflight(d.doc), [])

    def test_dresser_door(self):
        self.check(self.build({}), 10.375, 17.875, 2.0)

    def test_flexed_door(self):
        self.check(self.build({"DoorWidth": 13.5, "DoorHeight": 22.0, "FrameWidth": 2.25}), 13.5, 22.0, 2.25)

    def test_sheet_edit_in_place(self):
        d = self.build({})
        sh.set_value(d.sheet, "DoorWidth", 12.0)
        d.doc.recompute()
        for name, (s, r) in d.sketches.items():
            s.solve()
            self.assertEqual(s.dof(), 0, name)
        s, r = d.sketches["door/Door_outline"]
        self.assertAlmostEqual(s.length(r.bottom), 12.0, 9)


if __name__ == "__main__":
    unittest.main()
