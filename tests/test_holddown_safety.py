"""Sawyer's L14 #168 (10-23): a carved part's setup - the blank has a frame round the part and no screw or clamp ever sits in or near
the part (moved into the waste, or the setup refused); Generate / Publish check it again. And L14 #167 / ladder #128: a 3D op refused
for depth names a catalog bit that reaches, or says to cut from both sides."""
import math
import unittest

import numpy as np

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.vector import holddown_safety as HS
from cozy.vector import workspace as W

# arm_scroll_R of the Lady's Chair R4 as Setup from a body saw it: a 2.688 x 3.665 x 2.774 box (Sawyer, L14 #168)
PW, PH, PT = 2.688, 3.665, 2.774
RES = 0.03125


def carved_tops(pw=PW, ph=PH, deep=2.0):
    """a dome over an ellipse filling the box: its top at the middle, deep below it at the rim, nothing in the box's corners"""
    nx, ny = math.ceil(pw / RES), math.ceil(ph / RES)
    rows = []
    for i in range(ny):
        y = (i + 0.5) * RES
        row = []
        for j in range(nx):
            x = (j + 0.5) * RES
            u, v = (x - pw / 2) / (pw / 2), (y - ph / 2) / (ph / 2)
            rr = u * u + v * v
            row.append(-1 if rr > 1 else int(round(deep * rr * 1000)))
        rows.append(row)
    return rows


def part(label="arm_scroll_R", tops=None, size=(PW, PH, PT)):
    return dict(label=label, size=list(size), res=RES, tops=tops if tops is not None else carved_tops(size[0], size[1]))


def dome_tris(at, pw=PW, ph=PH, deep=2.773, n=40):
    """the same dome as triangles in the blank's frame (inches, z from the blank top), its top at the blank top"""
    xs, ys = np.linspace(0, pw, n), np.linspace(0, ph, n)
    def z(x, y):
        u, v = (x - pw / 2) / (pw / 2), (y - ph / 2) / (ph / 2)
        return -deep * min(1.0, u * u + v * v)
    T = []
    for i in range(n - 1):
        for j in range(n - 1):
            q = [(xs[j], ys[i]), (xs[j + 1], ys[i]), (xs[j + 1], ys[i + 1]), (xs[j], ys[i + 1])]
            P = [(at[0] + a, at[1] + b, z(a, b)) for a, b in q]
            T += [*P[0], *P[1], *P[2], *P[0], *P[2], *P[3]]
    return T


class HoldDownSafety(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng, cls.d = temp_engine()
        cls.c = Cozy("Rowan", cls.eng)

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.d)

    def test_setup_and_generate_model_use_the_same_minimum_clearance_in_inches(self):
        with self.assertRaises(ValueError) as setup:
            self.c.mfg_setup("SameClearSetup", w=3.25, h=4.25, t=3, part=part())
        doc = "SameClearGenerate"
        self.c.mfg_setup(doc, w=6.78, h=7.67, t=2.813, points=[[3.4, 3.8]])
        self.c.mfg_model(doc, tris=dome_tris((2, 2)), res=0.04)
        with self.assertRaises(ValueError) as generate:
            HS.refuse_if_unsafe(self.c, doc, W.plan(self.c, doc), "Generate")
        for error in (setup.exception, generate.exception):
            self.assertIn("needs 1.1875 in clear", str(error))
            self.assertIn("Joe's minimum 1.1875 in clearance from the part", str(error))
        self.assertEqual(HS.need(0.25, 0.25), 1.1875)
        self.assertGreater(HS.need(1.0, 0.75, 1.5), 1.1875)

    def clear_of(self, r, cells, dia=None):
        hd = r["holddown"]
        want = HS.need(dia or HS.biggest_bit(), hd["r"], cells[3])
        for k, pt in enumerate(hd["points"]):
            self.assertGreaterEqual(HS.distance(pt, cells[0], cells[1]), want - 1e-9, f"screw {k + 1} at {pt}")

    def test_carved_part_gets_a_frame_and_screws_clear_of_it(self):
        r = self.c.mfg_setup("Arm", holddown="screws", part=part())
        st = r["stock"]
        # R4's rule: the part + 2 in all round, 1/16 above and below (R4's own arm_scroll_R blank was 6.78 x 7.67 x 2.813)
        self.assertEqual((st["w"], st["h"], st["t"]), (6.688, 7.665, 2.899))
        self.assertEqual(r["part"]["at"], [2.0, 2.0, 0.0625])
        self.assertEqual(len(r["holddown"]["points"]), 4)
        self.assertEqual(r["holddown"]["points"][0], [0.5, 0.5])                 # the shop's places are already in the frame
        rec = self.c.store.recipe("Arm")
        cells = HS.part_cells(rec)
        self.clear_of(r, cells)
        for k in r["holddown"]["keepouts"]:                                   # every keep-out outside the part's box + its clearance
            x, y = k["x"] - st["x"], k["y"] - st["y"]
            self.assertFalse(2.0 - 0.5 < x < 2.0 + PW + 0.5 and 2.0 - 0.5 < y < 2.0 + PH + 0.5, k)
        # its 3D ops cut only round the part (footprint + band), never where the screws are
        pl = W.plan(self.c, "Arm")
        zone = HS.zone_polygon(pl["setups"][0]["part_zone"]) if pl["setups"] else HS.zone_polygon(HS.zone_rings(rec))
        from shapely.geometry import Point
        self.assertTrue(zone.contains(Point(st["x"] + 2.0 + PW / 2, st["y"] + 2.0 + PH / 2)))
        for k in r["holddown"]["keepouts"]:
            self.assertFalse(zone.intersects(Point(k["x"], k["y"]).buffer(k["r"])), k)
        HS.refuse_if_unsafe(self.c, "Arm", pl, "Generate")                   # nothing to say

    def test_clamps_too(self):
        r = self.c.mfg_setup("ArmClamps", holddown="clamps", part=part())
        self.clear_of(r, HS.part_cells(self.c.store.recipe("ArmClamps")))

    def test_a_typed_blank_too_small_is_refused_with_the_screw_named(self):
        with self.assertRaises(ValueError) as e:
            self.c.mfg_setup("ArmSmall", w=3.25, h=4.25, t=3, part=part())
        m = str(e.exception)
        self.assertIn("Setup refused", m)
        self.assertIn("screw 1 at (0.5, 0.5)", m)
        self.assertIn("arm_scroll_R", m)
        self.assertIn("needs 1.1875 in clear", m)
        self.assertIn("6.688 x 7.665 x 2.899", m)
        with self.assertRaises(ValueError) as e:                               # smaller than the part itself
            self.c.mfg_setup("ArmSmaller", w=2.5, h=4, t=3, part=part())
        self.assertIn("smaller than arm_scroll_R", str(e.exception))
        self.assertFalse(self.c.store.exists("ArmSmall"))

    def test_a_screw_typed_into_the_part_is_moved_into_the_waste(self):
        r = self.c.mfg_setup("ArmMove", w=6.688, h=7.665, t=2.899, part=part(), points=[[3.344, 3.83], [0.5, 0.5]])
        self.assertEqual(len(r["moved"]), 1)
        self.assertIn("screw 1 was inside arm_scroll_R", r["moved"][0])
        self.assertEqual(r["holddown"]["points"][1], [0.5, 0.5])                # the safe one stays
        self.clear_of(r, HS.part_cells(self.c.store.recipe("ArmMove")))

    def test_a_flat_board_body_is_set_up_as_it_always_was(self):
        nx, ny = math.ceil(12 / RES), math.ceil(8 / RES)
        board = dict(label="plate", size=[12, 8, 0.75], res=RES, tops=[[0] * nx for _ in range(ny)])
        a = self.c.mfg_setup("Board", part=board, holddown="screws")
        b = self.c.mfg_setup("Board2", w=12, h=8, t=0.75, holddown="screws")
        self.assertEqual(a["stock"], b["stock"])
        self.assertEqual(a["holddown"], b["holddown"])
        self.assertNotIn("part", a)
        self.assertNotIn("part", self.c.store.recipe("Board"))
        pl = W.plan(self.c, "Board")
        HS.refuse_if_unsafe(self.c, "Board", pl, "Publish")                   # the board's own corner screws: unchanged, fine
        # a plain typed blank (no body) is untouched too
        self.assertEqual(b["holddown"]["points"], [[0.5, 0.5], [11.5, 0.5], [0.5, 7.5], [11.5, 7.5]])

    def test_generate_and_publish_check_again(self):
        c = self.c
        c.mfg_setup("ArmLater", holddown="screws", part=part())
        c.vector_holddown("ArmLater", "screws", points=[[3.344, 3.83], [0.5, 0.5]])   # a screw put in the part after the setup
        pl = W.plan(c, "ArmLater")
        for doing in ("Generate", "Publish"):
            with self.assertRaises(ValueError) as e:
                HS.refuse_if_unsafe(c, "ArmLater", pl, doing)
            self.assertIn(f"{doing} refused", str(e.exception))
            self.assertIn("screw 1 at (3.344, 3.83) is inside arm_scroll_R", str(e.exception))

    def test_an_old_setup_the_parts_own_box_is_caught_by_its_model(self):
        """the setup Sawyer had: blank = the part's tight box, screws 1/2 in in from its corners, the part as the Manufacturing Model"""
        c = self.c
        c.mfg_setup("ArmOld", w=PW, h=PH, t=PT, holddown="screws")
        c.mfg_model("ArmOld", tris=dome_tris((0.0, 0.0)), label="arm_scroll_R")
        with self.assertRaises(ValueError) as e:
            HS.refuse_if_unsafe(c, "ArmOld", W.plan(c, "ArmOld"), "Publish")
        self.assertIn("Manufacturing Model (arm_scroll_R)", str(e.exception))

    def test_a_model_with_no_resolution_is_refused_not_guessed(self):
        """review R7 (10-29): a job's Manufacturing Model with no res was judged at a guessed 0.01 in"""
        c = self.c
        c.mfg_setup("ArmNoRes", w=PW, h=PH, t=PT, holddown="screws")
        c.mfg_model("ArmNoRes", tris=dome_tris((0.0, 0.0)), label="arm_scroll_R")
        r = c.store.recipe("ArmNoRes")
        r["model"].pop("res")
        c.store.lock("ArmNoRes", c.caller, "test")
        c.store.save_recipe("ArmNoRes", r)
        with self.assertRaises(ValueError) as e:
            HS.model_cells(c, "ArmNoRes", c.store.recipe("ArmNoRes"))
        self.assertIn("has no resolution (res)", str(e.exception))

    def test_a_too_deep_3d_op_names_a_bit_that_reaches(self):
        c = self.c
        c.mfg_setup("ArmDeep", holddown="screws", part=part())
        c.mfg_model("ArmDeep", tris=dome_tris((2.0, 2.0), deep=2.773), label="arm_scroll_R")
        with self.assertRaises(ValueError) as e:
            c.mfg_op("ArmDeep", "adaptive3d", [], label="3D Adaptive")
        m = str(e.exception)
        self.assertIn("past the 1.0 in T2 can reach", m)
        self.assertIn("try T1 (SpeTool W02012 1/2 compression, 3 in reach)", m)
        with self.assertRaises(ValueError) as e:                               # no ball reaches 2.773: both sides
            c.mfg_op("ArmDeep", "parallel", [], label="Parallel")
        self.assertIn("cut it from both sides", str(e.exception))
        # with the bit that reaches, the op goes in, and its 3D program cuts only round the part (the zone), not the frame
        r = c.mfg_op("ArmDeep", "adaptive3d", [], label="3D Adaptive", params=dict(tool=1))
        self.assertTrue(r)
        pl = W.plan(c, "ArmDeep")
        s = pl["setups"][0]
        p = s["programs"][0]
        from cozy.vector import cam_ops as CO
        Z, x0, y0, res, bnd = CO._target(p, s)
        st = c.store.recipe("ArmDeep")["stock"]
        for k in c.store.recipe("ArmDeep")["holddown"]["points"]:
            from shapely.geometry import Point
            self.assertFalse(bnd.intersects(Point(st["x"] + k[0], st["y"] + k[1]).buffer(0.25)), k)


if __name__ == "__main__":
    unittest.main()


def test_typed_setup_moves_a_screw_inside_the_existing_laid_part():
    from test_two_sided import box_tris
    eng, directory = temp_engine()
    c, doc = Cozy("Rowan", eng), "Laid Arm Setup"
    try:
        c.mfg_setup(doc, w=6.78, h=7.67, t=1.25)
        c.mfg_lay(doc, tris=box_tris(2.5, 3.5, 1).reshape(-1).tolist(), res=.05)
        before_model = c.store.recipe(doc)["model"]
        result = c.mfg_setup(doc, w=6.78, h=7.67, t=1.25, points=[[3.4, 3.8], [.5, .5]])
        assert result["holddown"]["points"][0] != [3.4, 3.8]
        assert result["holddown"]["points"][1] == [.5, .5]
        assert "moved to" in result["moved"][0]
        assert c.store.recipe(doc)["model"] == before_model
        HS.refuse_if_unsafe(c, doc, W.plan(c, doc), "Generate")
    finally:
        cleanup(directory)


def test_typed_setup_refuses_when_existing_model_leaves_no_safe_screw_spot():
    import pytest
    eng, directory = temp_engine()
    c, doc = Cozy("Rowan", eng), "No Screw Waste"
    try:
        c.mfg_setup(doc, w=PW, h=PH, t=PT)
        c.mfg_model(doc, tris=dome_tris((0, 0)), label="arm_scroll_R", res=.05)
        before = c.store.recipe(doc)
        with pytest.raises(ValueError, match="Setup refused.*needs 1.1875 in clear"):
            c.mfg_setup(doc, w=PW, h=PH, t=PT, points=[[1, 1]])
        assert c.store.recipe(doc) == before
    finally:
        cleanup(directory)
