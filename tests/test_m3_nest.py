"""M3 nesting / tiling / recipe import / fixtures / reliefs from vectors / export."""
import os
import tempfile
import unittest

import numpy as np
from shapely.geometry import Point, box

from common import LAYOUT, cleanup, needs_layout, temp_engine
from cozy.core.api import Cozy
from cozy.nest import bed as BED
from cozy.nest import nester as N
from cozy.nest import tile


class Nester(unittest.TestCase):
    def test_grain_lock_gap_defects_and_dog_lanes(self):
        parts = [dict(id=f"s{k}", poly=box(0, 0, 18, 6), grain=True) for k in range(4)] + \
                [dict(id=f"d{k}", poly=Point(2, 2).buffer(2, quad_segs=32), grain=False) for k in range(3)]
        B = BED.describe("clamps")
        board = dict(name="b", l=40.0, w=30.0, defects=[[20, 10, 22, 12]], repeat=False)
        r = N.nest(parts, [board], keepouts_fn=lambda i: N.keepouts_on_board(B, (2, 2), 40, 30, 0.25))
        placed = r["sheets"][0]["placements"]
        polys = [p["poly"] for p in placed]
        for i, a in enumerate(polys):
            for b in polys[i + 1:]:
                self.assertGreaterEqual(a.distance(b), 0.375 - 1e-6)             # a cut path fits between every two parts
            self.assertGreaterEqual(a.distance(box(20, 10, 22, 12)), 0.1875 - 1e-6)
            self.assertTrue(box(0.25, 0.25, 39.75, 29.75).buffer(1e-6).contains(a))
        for p in placed:
            if p["id"].startswith("s"):
                self.assertIn(p["angle"], (0, 180))                               # grain locked
        keep = N.keepouts_on_board(B, (2, 2), 40, 30, 0.25)
        for a in polys:
            bnd = N.band(a, 0.25)
            self.assertFalse(any(bnd.intersects(k) for k in keep))               # no cut over a dog hole

    def test_offcuts(self):
        free = box(0, 0, 30, 20).difference(box(0, 0, 10, 20))
        o = N.offcuts(free)
        self.assertAlmostEqual(o[0]["l"] * o[0]["w"], 20 * 20, delta=20)


class Tiling(unittest.TestCase):
    def test_shift_is_whole_pitches_and_pins_land_on_dogs(self):
        p = tile.plan(90, 8, 0.5, waste=5.5)
        self.assertEqual(p["slide"] % 4.0, 0.0)
        cols = set(BED.describe()["dog_holes"])
        for t in p["tiles"]:
            for (x, y) in t["registration_drill_g54"]:
                self.assertIn((x, y), cols)                                       # drilled over a dog hole ...
                self.assertIn((round(x - p["slide"], 4), y), cols)               # ... and after the slide it is over one again
        self.assertGreaterEqual(p["tiles"][-1]["part_x"][1], 90.0)
        for a, b in zip(p["tiles"], p["tiles"][1:]):
            self.assertAlmostEqual(a["part_x"][1] - b["part_x"][0], 0.5, 6)      # the blend overlap

    def test_relief_seam_blends(self):
        d = tempfile.mkdtemp()
        hm = os.path.join(d, "hm.npy")
        np.save(hm, np.ones((50, 450)))
        r = tile.relief(hm, 90, 8, 0.25, os.path.join(d, "t"), blend=0.5)
        a = np.load(r["files"][0]["npy"])
        self.assertAlmostEqual(float(a[:, -1].max()), 0.0, 6)                    # tile 1 fades to nothing at its far edge
        b = np.load(r["files"][1]["npy"])
        self.assertAlmostEqual(float(b[:, 0].max()), 0.0, 6)                     # a flat relief = 0 deep everywhere ...
        np.save(hm, np.zeros((50, 450)))
        r = tile.relief(hm, 90, 8, 0.25, os.path.join(d, "t2"), blend=0.5)
        a = np.load(r["files"][0]["npy"])
        b = np.load(r["files"][1]["npy"])
        self.assertAlmostEqual(float(a[:, 0].min()), -0.25, 6)                   # ... a pocketed one: full depth at the start of tile 1,
        self.assertAlmostEqual(float(a[:, -1].min()), 0.0, 6)                    # faded out at its end,
        self.assertAlmostEqual(float(b[:, 0].min()), -0.25, 6)                   # carved in full by tile 2


class SheetFraction(unittest.TestCase):
    def test_a_sheet_and_a_gap_typed_as_fractions_stay_those_sizes(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.nest_new("Frac", "pine", "3/4")
            self.assertEqual(c.store.recipe("Frac")["thickness"], 0.75)
            c.nest_parts_from("Frac", "rect", name="rail", w="3-1/2", l="8-1/2", qty=1)
            part = c.store.recipe("Frac")["parts"][0]
            self.assertEqual(part["w"], 3.5)
            self.assertEqual(part["l"], 8.5)
            c.nest_boards("Frac", boards=[dict(name="A", w="11-1/4", l=30, defects=[["1/2", "1/4", 2, 1]])])
            b = c.store.recipe("Frac")["boards"]["boards"][0]
            self.assertEqual(b["w"], 11.25)
            self.assertEqual(b["l"], 30.0)
            self.assertEqual(b["defects"], [[0.5, 0.25, 2.0, 1.0]])
            s = c.nest_run("Frac", gap="3/8")
            self.assertEqual(c.store.recipe("Frac")["rules"]["gap"], 0.375)
            self.assertGreaterEqual(s["parts_placed"], 1)
        finally:
            cleanup(d)


class Jobs(unittest.TestCase):
    @needs_layout
    def test_recipe_import_and_sheets(self):
        from cozy.io import recipes
        r = recipes.read_parts(LAYOUT)
        self.assertGreater(r["count"], 50)
        self.assertTrue(any(p["name"].startswith("cup_shelf") and p["qty"] == 2 for p in r["parts"]))
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            g = c.nest_sheets(LAYOUT)
            self.assertTrue(any(x["T"] == 0.75 and x["species"] == "pine" for x in g))
            c.nest_new("N", "pine", 0.75)
            c.nest_parts_from("N", LAYOUT)
            rec = c.store.recipe("N")
            self.assertTrue(any("tile" in a["why"] for a in rec["set_aside"]))  # the 52 in parts are set aside, not lost
            c.nest_boards("N", boards=[dict(name="A", l=44, w=38)])
            s = c.nest_run("N")
            self.assertGreaterEqual(s["parts_placed"], 7)
            t = c.vector_tree("N")
            self.assertEqual(t["setups"][0]["programs"][0]["tool"], 5)
            self.assertTrue(any(k["name"] == "dog hole" for k in t["setups"][0]["keepouts"]))
        finally:
            cleanup(d)


class FilesOut(unittest.TestCase):
    def test_fixtures_watertight(self):
        from cozy import fixtures
        d = tempfile.mkdtemp()
        for k in ("rail_jaws", "vacudog_pad", "dog_stop"):
            r = fixtures.make(k, d)
            self.assertTrue(r["watertight"], k)
            self.assertTrue(os.path.exists(r["threemf"]) and os.path.exists(r["dxf"]))

    def test_a_rail_jaw_typed_as_a_fraction_stays_that_size(self):
        from cozy import fixtures
        d = tempfile.mkdtemp()
        r = fixtures.make("rail_jaws", d, height="1-1/2", thickness="3/4", groove_depth="1/4", note="measured")
        self.assertEqual(r["params"]["height"], 1.5)
        self.assertEqual(r["params"]["thickness"], 0.75)
        self.assertEqual(r["params"]["groove_depth"], 0.25)
        self.assertEqual(r["params"]["groove_deg"], 90.0)
        self.assertEqual(r["params"]["note"], "measured")
        again = fixtures.make("rail_jaws", d, height=1.5)
        self.assertEqual(again["params"]["height"], 1.5)
        with self.assertRaises(ValueError):
            fixtures.make("rail_jaws", d, groove_deg="1/2")

    def test_relief_from_vectors_profiles(self):
        from cozy.relief import shapes
        sq = [dict(closed=True, pts=[[0, 0], [4, 0], [4, 2], [0, 2]], layer="0")]
        d = tempfile.mkdtemp()
        for prof, top in (("flat", 0.25), ("angle", 0.25), ("round", 0.25), ("dome", 0.25)):
            m = shapes.from_vectors(None, sq, prof, 0.25, 30, 0.0, 0.01, os.path.join(d, prof + ".npy"))
            self.assertAlmostEqual(m["depth_in"], top, 2)
            self.assertAlmostEqual(m["w_in"], 4.0, 1)
        z = np.load(os.path.join(d, "angle.npy"))
        self.assertLess(float(z[z.shape[0] // 2, 3]), 0.05)                      # the angle profile starts low at the edge

    def test_export_heightmap_3mf(self):
        from cozy.io import exports, mesh_out
        d = tempfile.mkdtemp()
        np.save(os.path.join(d, "h.npy"), np.random.rand(30, 60))
        r = exports.export(None, heightmap=os.path.join(d, "h.npy"), w=6.0, depth=0.25, fmt="3mf")
        m = mesh_out.read_mesh(r["path"])
        self.assertTrue(m["watertight"])
        self.assertAlmostEqual(m["bbox"][3] - m["bbox"][0], 6.0, 2)


class BedAsBuilt(unittest.TestCase):
    """10-19: the bed as built (bed_cam.py, fence frame = machine - 0.25) - the leaf skips a column at the hinge bevel; mag locks are keep-outs"""

    def test_grid_columns_rows_and_mag_keepouts(self):
        from cozy.nest import bed as BED
        from cozy.nest import nester
        d = BED.describe("clamps")
        xs = sorted({x for x, _ in d["dog_holes"]})
        ys = sorted({y for _, y in d["dog_holes"]})
        self.assertEqual(xs[:7], [4.25 + 4 * i for i in range(7)])
        self.assertIn(36.25, xs)
        self.assertNotIn(32.25, xs)                                   # the hinge bevel
        self.assertEqual((ys[0], ys[-1], len(ys)), (1.5, 45.5, 12))
        self.assertEqual(len(d["mag_pockets"]), 4)
        keep = nester.keepouts_on_board(d, (2.0, 2.0), 30.0, 44.0, 0.5)
        mx0, my0, mx1, my1 = d["mag_pockets"][1]                       # the front-left mag lock
        self.assertTrue(any(k.contains(nester.Point((mx0 + mx1) / 2 - 2.0, (my0 + my1) / 2 - 2.0)) for k in keep))


if __name__ == "__main__":
    unittest.main()


class SheetKeys(unittest.TestCase):
    """#221 (Sawyer 10-24): a sheet given as {w, h} was a KeyError 'l'; #222: one usable size, said the same way everywhere"""

    def test_sheet_takes_h_or_length_for_l_and_refuses_unknown_keys(self):
        from cozy.nest import job as NJ
        r = dict(rules=dict(margin=0.25), parts=[], layout=None)
        self.assertEqual(NJ.set_boards(r, sheet=dict(w=24, h=40))["boards"]["sheet"], dict(w=24.0, l=40.0))
        self.assertEqual(NJ.set_boards(r, sheet=dict(width=24, length=40))["boards"]["sheet"], dict(w=24.0, l=40.0))
        with self.assertRaisesRegex(ValueError, "unknown key"):
            NJ.set_boards(r, sheet=dict(w=24, depth=40))
        self.assertEqual(NJ.set_boards(r, sheet=dict(w=46, l=40))["boards"]["sheet"], dict(w=46.0, l=40.0))
        self.assertEqual(NJ.set_boards(r, sheet=dict(w=47.5, l=47.5))["boards"]["sheet"], dict(w=47.5, l=47.5))
        with self.assertRaisesRegex(ValueError, "47-1/2 x 47-1/2 in"):
            NJ.set_boards(r, sheet=dict(w=48, l=40))
