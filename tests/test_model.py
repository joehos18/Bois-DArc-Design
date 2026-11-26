"""The FreeCAD model: matches the dresser door in layout.py (layout.json, read-only), every operation proves itself, joints touch."""
import copy
import json
import math
import sys
import types
import unittest

from common import DOOR, LAYOUT, needs_layout
from cozy import fc
from cozy.model import partlib
from cozy.model.design import Design

X0, Z0 = 3.0625, 7.0625            # door_1 front-bottom-left in the dresser


def layout_solid(name, L):
    """door_1 part straight from layout.json: box minus its cuts, plus its tapered extrudes (the Fusion recipe)."""
    FreeCAD = fc.load()
    import Part
    p = next(q for q in L["parts"] if q["name"] == name)
    x, y, z, dx, dy, dz = p["box"]
    s = Part.makeBox(dx, dy, dz, FreeCAD.Vector(x, y, z))
    for op in L["ops"]:
        if op["part"] != name:
            continue
        if op["op"] == "cut":
            x, y, z, dx, dy, dz = op["box"]
            s = s.cut(Part.makeBox(dx, dy, dz, FreeCAD.Vector(x, y, z)))
        elif op["op"] == "tex":
            pts = op["pts"]; yb = op["off"]; rise = op["rise"]; inset = rise * math.tan(math.radians(op["taper"]))
            u0, w0, u1, w1 = pts[0][0], pts[0][2], pts[2][0], pts[2][2]
            from cozy.parts.frame_panel_door import loft_field
            f = loft_field(Part, FreeCAD.Vector, dict(base=[u0, w0, u1, w1], y_base=yb, rise=rise, inset=inset))
            s = s.fuse(f)
    s = s.removeSplitter()
    return s.translated(FreeCAD.Vector(-X0, 0, -Z0))


@needs_layout
class MatchesLayout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.L = json.load(open(LAYOUT))
        cls.d = Design(copy.deepcopy(DOOR))
        cls.d.build("MatchesLayout")

    def check(self, occ_name, layout_name, tol):
        o = next(o for o in self.d.occurrences() if o.name == occ_name)
        mine = self.d.world_shape(o, self.d.body(o.comp).Shape)
        ref = layout_solid(layout_name, self.L)
        common = mine.common(ref).Volume
        self.assertAlmostEqual(mine.Volume, ref.Volume, delta=tol, msg=occ_name)
        self.assertAlmostEqual(common, ref.Volume, delta=tol, msg=f"{occ_name}: the solids are not in the same place")
        bm, br = mine.BoundBox, ref.BoundBox
        for a, b in ((bm.XMin, br.XMin), (bm.XMax, br.XMax), (bm.YMin, br.YMin), (bm.YMax, br.YMax), (bm.ZMin, br.ZMin), (bm.ZMax, br.ZMax)):
            self.assertAlmostEqual(a, b, delta=1e-4, msg=occ_name)

    def test_stile_left_mirrored(self):
        self.check("stile_L", "door_1_stile_L", 1e-6)

    def test_stile_right(self):
        self.check("stile_R", "door_1_stile_R", 1e-6)

    def test_rail_bottom(self):
        self.check("rail_bot", "door_1_rail_bot", 1e-6)

    def test_rail_top_mirrored(self):
        self.check("rail_top", "door_1_rail_top", 1e-6)

    def test_panel(self):
        self.check("panel", "door_1_panel", 2e-4)        # layout rounds to 5 decimals and stores the bevel as a 3-decimal angle

    def test_joints_touch_and_never_interfere(self):
        d = self.d
        shapes = {o.name: d.world_shape(o, d.body(o.comp).Shape) for o in d.occurrences() if d.defs[o.comp]["kind"] == "part"}
        names = sorted(shapes)
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                self.assertLess(shapes[a].common(shapes[b]).Volume, 1e-7, f"{a} and {b} interfere")
        for j in d.defs["door"]["joints"]:
            dist = shapes[j["a"]].distToShape(shapes[j["b"]])[0]
            if j.get("contact", True):
                self.assertLess(dist, 1e-7, f"joint {j} does not touch")

    def test_tenon_fills_mortise_with_fit(self):
        d = self.d
        o_r = next(o for o in d.occurrences() if o.name == "rail_bot")
        o_s = next(o for o in d.occurrences() if o.name == "stile_R")
        st = d.world_shape(o_s, d.tools(o_s.comp)[0].Shape)          # mortise_bot tool body
        rl = d.world_shape(o_r, d.body(o_r.comp).Shape)
        inside = rl.common(st).Volume
        ten = 0.875 * 0.3125 * 1.25
        self.assertAlmostEqual(inside, ten, places=6)                  # the whole right tenon sits in the mortise

    def test_parameter_flex_moves_geometry(self):
        r = copy.deepcopy(DOOR); r["params"] = {"TenonLength": 0.75}
        d2 = Design(r); d2.build("Flex")
        self.assertLess(d2.proof("door/door_rail")["volume"], self.d.proof("door/door_rail")["volume"])
        self.assertGreater(d2.proof("door/door_stile")["volume"], self.d.proof("door/door_stile")["volume"])


class ProvesItself(unittest.TestCase):
    def test_vanishing_cut_fails_loudly(self):
        from cozy.parts import frame_panel_door as F
        bad = types.ModuleType("bad_door")
        bad.PARAMS, bad.DEFAULTS, bad.SPECIES, bad.loft_field = F.PARAMS, F.DEFAULTS, "pine", F.loft_field

        def build(p=None):
            b = F.build(p)
            b["definitions"]["door_stile"]["cuts"].append(dict(name="ghost", kind="mortise", why="lands outside the stile", box=[10, 0, 0, 1, 1, 1]))
            return b
        bad.build = build
        sys.modules["bad_door"] = bad
        partlib.register("bad_door", "bad_door")
        r = copy.deepcopy(DOOR); r["components"] = {"door": {"type": "bad_door"}}
        with self.assertRaises(RuntimeError) as e:
            Design(r).build("Bad")
        self.assertIn("recompute failed", str(e.exception))


if __name__ == "__main__":
    unittest.main()
