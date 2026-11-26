"""Fusion add-in map, group B (10-20): arc text, number run, field text, shop code (QR + our Code 128), length, scatter, 13 face patterns,
wave / basket reliefs, knurl, maze, drawer bins + lids, bit labels. Geometry first (fast), then the commands on a temp engine, then two
jobs through the workspace (own audit + CozyCheck) to green."""
import math
import os
import unittest

import numpy as np
from shapely.geometry import LineString, Point, Polygon, box

from common import cleanup, temp_engine
from cozy.addins import bins as BN
from cozy.addins import labels as L
from cozy.addins import shopcode as SC
from cozy.addins import textures as T
from cozy.core.api import Cozy

DATE = "10-20-2026"
try:
    import zxingcpp  # noqa: F401  (Apache-2.0: a barcode reader we did not write, so it proves our Code 128 encoder)
    HAS_READER = True
except ImportError:
    HAS_READER = False


class Labels(unittest.TestCase):
    def test_arc_text_stands_on_or_hangs_inside_its_circle(self):
        top = L.arc_text("COZY", 5, 5, 3.0, 0.5)
        r = [math.hypot(x - 5, y - 5) for v in top["vectors"] for x, y in v["pts"]]
        self.assertGreater(min(r), 3.0 - 0.02)                 # the letters stand on the arc (baseline on it)
        self.assertLess(max(r), 3.0 + 0.5 * 1.3)
        self.assertGreater(np.mean([y for v in top["vectors"] for _, y in v["pts"]]), 5 + 2.5)   # over the top
        low = L.arc_text("EST 2026", 5, 5, 3.0, 0.5, center_deg=270, inside=True)
        r = [math.hypot(x - 5, y - 5) for v in low["vectors"] for x, y in v["pts"]]
        self.assertLess(max(r), 3.0 + 0.02)                    # hanging inside
        self.assertLess(np.mean([y for v in low["vectors"] for _, y in v["pts"]]), 5 - 2.0)
        # reads left to right along the bottom: the first letter (E) is left of the last (6)
        self.assertLess(low["vectors"][0]["pts"][0][0], low["vectors"][-1]["pts"][0][0])
        with self.assertRaises(ValueError):
            L.arc_text("X", 0, 0, 0.25, 0.5)                   # radius under the letter height
        with self.assertRaises(ValueError):
            L.arc_text("A VERY LONG LINE OF TEXT THAT GOES ROUND", 0, 0, 1.0, 0.5)

    def test_number_run_spreads_and_refuses_overlaps(self):
        n = L.number_run(1, 1, 11, 1, start=8, count=4, step=2, prefix="D", digits=2, height=0.4)
        self.assertEqual([t["text"] for t in n["texts"]], ["D08", "D10", "D12", "D14"])
        self.assertEqual((n["texts"][0]["x"], n["texts"][-1]["x"]), (1.0, 11.0))
        d = L.number_run(0, 0, 10, 10, count=3, height=0.4)
        self.assertAlmostEqual(d["angle_deg"], 45.0)
        with self.assertRaises(ValueError):
            L.number_run(0, 0, 1, 0, count=20, height=0.5)     # 20 numbers in an inch overlap

    def test_fields_fill_and_refuse_typos(self):
        f = dict(w="11-1/2", material="walnut")
        self.assertEqual(L.fill_fields("{w} {material} {{x}}", f), "11-1/2 walnut {x}")
        with self.assertRaises(ValueError):
            L.fill_fields("{width}", f)


class ShopCode(unittest.TestCase):
    def test_our_code128_encodes_by_the_book(self):
        self.assertTrue(all(sum(map(int, p)) == 11 for p in SC.C128[:106]))
        self.assertEqual(SC.code128_values("123456"), [105, 12, 34, 56, 44, 106])     # set C, checksum 44
        self.assertEqual(SC.code128_values("LJ01-57")[:3], [104, 44, 42])              # set B: L J
        with self.assertRaises(ValueError):
            SC.code128_values("café")

    @unittest.skipUnless(HAS_READER, "zxing-cpp (the independent barcode reader) is not installed on this machine")
    def test_our_code128_reads_back(self):
        for data in ("LJ01-57", "PART 123456", "Bin 2x1 #7"):
            self.assertEqual(SC.read_back(SC.raster("code128", data, 3)), data)

    def test_qr_reads_back_and_merges_its_modules(self):
        self.assertEqual(SC.read_back(SC.raster("qr", "LJ01-57 Lady Chair")), "LJ01-57 Lady Chair")
        v = SC.vectors("qr", "LJ01-57", 2, 2, 0.125)
        self.assertEqual(v["modules"], 29)                     # version 1 + 4-module quiet zones
        dark = sum(Polygon(x["pts"]).area for x in v["vectors"] if Polygon(x["pts"]).exterior.is_ccw) - \
            sum(Polygon(x["pts"]).area for x in v["vectors"] if not Polygon(x["pts"]).exterior.is_ccw)
        self.assertLess(len(v["vectors"]), v["dark"])          # touching squares merged into fewer outlines
        self.assertAlmostEqual(abs(dark), v["dark"] * 0.125 ** 2, 6)
        with self.assertRaises(ValueError):
            SC.check_bit(0.125, "pocket", 0.125)               # a 1/8 bit can't pocket 1/8 modules readably


class Textures(unittest.TestCase):
    R = box(1.25, 1.25, 10.75, 8.75)

    def test_scatter_keeps_its_gap_and_repeats(self):
        a = T.scatter(self.R, "circle", 25, 0.6, 0.0, 0.2, seed=3)
        self.assertEqual(a["placed"], 25)
        cs = [Polygon(v["pts"]).centroid for v in a["vectors"]]
        self.assertGreaterEqual(min(p.distance(q) for i, p in enumerate(cs) for q in cs[i + 1:]), 0.6 + 0.2 - 0.01)
        self.assertEqual(a, T.scatter(self.R, "circle", 25, 0.6, 0.0, 0.2, seed=3))
        self.assertTrue(all(self.R.contains(Polygon(v["pts"])) for v in a["vectors"]))
        for s in T.SHAPES:
            self.assertGreater(T.scatter(self.R, s, 5, 0.5)["placed"], 0, s)

    def test_every_face_pattern_stays_in_its_region(self):
        reg = Point(6, 5).buffer(3.0)
        self.assertEqual(len(T.STYLES), 13)
        for s in T.STYLES:
            v = T.face_pattern(reg, s, 0.375, 10)
            self.assertTrue(v, s)
            for x in v:
                g = Polygon(x["pts"]) if x["closed"] else LineString(x["pts"])
                self.assertTrue(reg.buffer(1e-6).contains(g), s)
        # crosshatch lines cross but are not cut into pieces where they do
        self.assertLess(len(T.face_pattern(self.R, "crosshatch", 0.5)), 80)

    def test_wave_and_basket_heightmaps(self):
        z = T.wave_map(6, 4, 1.0, 0.1)
        self.assertAlmostEqual(z.max(), 0.0, 6)
        self.assertAlmostEqual(z.min(), -0.1, 3)
        b = T.basket_map(6, 3, 0.5, 3, 0.125)
        self.assertLessEqual(b.max(), 1e-9)
        self.assertGreaterEqual(b.min(), -0.125 - 1e-9)
        # neighbouring blocks run the other way: along X in one, along Y in the next
        blk = int(round(1.5 / 0.01))
        a, c = b[:blk, :blk], b[:blk, blk:2 * blk]
        self.assertGreater(np.abs(np.diff(a, axis=0)).mean(), np.abs(np.diff(a, axis=1)).mean())
        self.assertGreater(np.abs(np.diff(c, axis=1)).mean(), np.abs(np.diff(c, axis=0)).mean())

    def test_maze_is_one_tree(self):
        m = T.maze(Point(5, 5).buffer(3.2), 0.5, seed=4)
        cells = m["cells"]
        segs = sum(len(v["pts"]) - 1 for v in m["vectors"])
        self.assertEqual(segs, cells - 1 + 1)                  # a spanning tree (cells - 1 corridors) + the entrance stub
        self.assertGreater(len(m["solution"]), 5)
        w = T.maze(self.R, 0.5, cut="walls")
        self.assertGreater(w["walls"], 10)
        with self.assertRaises(ValueError):
            T.maze(box(0, 0, 0.7, 0.7), 0.5)


class Bins(unittest.TestCase):
    def test_feet_fit_the_baseplate_pockets(self):
        W, H, cells, plate = BN.baseplate(3, 2)
        self.assertEqual(len(cells), 6)
        p = BN.bin_parts(2, 1)
        self.assertEqual(len(p["feet"]), 2)
        # a 2x1 bin set on cells (0,0)-(1,0): every foot inside its pocket with the gap all round
        from shapely import affinity
        for k, foot in enumerate(p["feet"]):
            placed = affinity.translate(foot, 1.25 + 0.02, 1.25 + 0.02)
            pocket = cells[k * 2]
            self.assertTrue(pocket.contains(placed))
            self.assertAlmostEqual(pocket.exterior.distance(placed.exterior), 0.02, 3)
        self.assertEqual(BN.parse_bins("2x1:3, 1x1"), [(2, 1)] * 3 + [(1, 1)])
        with self.assertRaises(ValueError):
            BN.parse_bins("2by1")
        lid = BN.lid(3.0, 2.0, 2.5, 1.5)
        self.assertTrue(lid["outline"].contains(lid["plug"]))


class Commands(unittest.TestCase):
    def test_commands_on_a_job(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new("Sign", 14, 10, 0.75, "pine", date=DATE)
            r = c.vector_text_arc("Sign", "OUR COZY SHOP", 3.5, 7, 4, height=0.6)
            self.assertTrue(r["op"])
            r = c.vector_text_arc("Sign", "EST 2026", 3.0, 7, 4, height=0.5, inside=True, op="none")
            self.assertIsNone(r["op"])
            c.vector_number_run("Sign", 2, 8.5, 12, 8.5, count=8, height=0.4)
            f = c.vector_text_fields("Sign", "{w} x {h} {material}", 2, 1.5, height=0.3)
            self.assertEqual(f["text"], "14 x 10 pine")
            c.vector_shop_code("Sign", "LJ01-57", 10.5, 1.3, module=0.06, op="none")
            ln = c.vector_length("Sign", [f["object"]])
            self.assertGreater(ln["inches"], 1.0)
            self.assertIn("'", ln["feet_inches"])
            with self.assertRaises(ValueError):
                c.vector_shop_code("Sign", "LJ01-57", 1, 1, module=0.125, op="pocket")       # T4 1/8 needs 1/4 modules
            self.assertIn("rings", c.shop_code("LJ01-57", rings=True))
            c.vector_new("Panel", 12, 9, 0.75, "pine", date=DATE)
            self.assertEqual(c.vector_scatter("Panel", "star", 10, 0.6)["placed"], 10)
            self.assertTrue(c.vector_face_pattern("Panel", "dots", 0.5, margin=2.5)["op"])
            w = c.vector_wave("Panel", 1.0, 0.08, res=0.02, margin=3)
            self.assertTrue(os.path.exists(w["map"]) and w["depth"] > 0.07)
            c.vector_new("Grip", 6, 5, 0.75, "pine", date=DATE)
            k = c.vector_knurl("Grip", 0.2)
            self.assertAlmostEqual(k["depth"], 0.1, 6)                                       # 90 deg V: half the pitch
            with self.assertRaises(ValueError):
                c.vector_knurl("Grip", 0.4)                                                  # past T25's known cone
            with self.assertRaises(ValueError):
                c.vector_maze("Grip", 0.375)                                                 # T7 1/4 needs 1/2 cells
            with self.assertRaises(ValueError) as deep:
                c.drawer_bins("Too Deep", 2, 2, "1x1:1", height=2.5, date=DATE)   # cavity 2.25, past T3 SHOP-144's 2.0 in flute
            self.assertIn("past the 2.0 in flute", str(deep.exception))
            r = c.drawer_bins("Shop Bins", 2, 2, "1x1:2, 2x1:1", date=DATE)       # default 1.5 in builds: cavity 1.25 on T3, cutout 1.535 on T1
            self.assertEqual(r["jobs"], ["Shop Bins Baseplate", "Shop Bins Bin Feet", "Shop Bins Bins"])
            self.assertAlmostEqual(r["grid"]["pitch_mm"], 42.0)
            self.assertIn("cavities: SHOP-144 1/4 upcut, 2 in cut, 1/8 per pass; cut-out: T1 1/2 compression", r["why"][-1])
            bins = {o["label"]: o for o in c.store.recipe("Shop Bins Bins")["ops"]}
            self.assertEqual(bins["Cavities"]["tool"], 3)
            self.assertAlmostEqual(bins["Cavities"]["depth_per_pass"], 0.125)
            self.assertAlmostEqual(bins["Cavities"]["depth"], 1.25)
            self.assertEqual(bins["Cutout"]["tool"], 1)
            from cozy.vector import workspace as W
            planned = {q["label"]: q for s in W.plan(c, "Shop Bins Bins")["setups"] for q in s["programs"]}
            self.assertEqual(planned["Cavities"]["tool"], 3)
            self.assertAlmostEqual(planned["Cavities"]["eff"]["depth_per_pass"], 0.125)
            self.assertEqual(planned["Cutout"]["tool"], 1)
            self.assertAlmostEqual(planned["Cutout"]["eff"]["depth"], 1.535, places=3)
            plate = {o["label"]: o for o in c.store.recipe("Shop Bins Baseplate")["ops"]}
            feet = {o["label"]: o for o in c.store.recipe("Shop Bins Bin Feet")["ops"]}
            self.assertEqual(plate["Cell Pockets"]["tool"], 2)
            self.assertNotIn("tool", plate["Cutout"])
            self.assertEqual(feet["Foot Channels"]["tool"], 2)
            self.assertEqual(c.lid_make("Shop Bin", for_bin="1x1", date=DATE)["jobs"], ["Shop Bin Lid"])
            pdf = os.path.join(d, "labels.pdf")
            lab = c.bit_labels(pdf, numbers="1,2,25")
            self.assertEqual(lab["bits"], ["T1", "T2", "T25"])
            self.assertGreaterEqual(lab["smallest_pt"], 10.0)
            self.assertTrue(os.path.getsize(pdf) > 2000)
        finally:
            cleanup(d)

    def test_a_wave_cell_typed_as_a_fraction_stays_that_size(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new("Weave", 8, 6, "3/4", "pine", date=DATE)
            w = c.vector_wave("Weave", "1", "1/8", angle=30, res="1/10", margin="1-1/4")
            self.assertGreater(w["depth"], 0.1)
            meta = os.path.splitext(w["map"])[0] + ".json"
            import json
            with open(meta) as f:
                self.assertAlmostEqual(json.load(f).get("res_in", 0.1), 0.1, places=4)
            b = c.vector_basket("Weave", strand="1/2", strands=3, depth="1/8", gap="1/16", res="1/10", margin="1-1/4")
            self.assertGreater(b["depth"], 0.05)
            with self.assertRaises(ValueError):
                c.vector_wave("Weave", 1.0, 0.08, angle="1/2", res=0.1, margin=1.25)
        finally:
            cleanup(d)

    def test_field_text_stays_live(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new("Tag", 6, 3, 0.5, "pine", date=DATE)
            f = c.vector_text_fields("Tag", "{t} {material} v{version}", 1.5, 1.2, height=0.3, op="none")
            r = c.store.recipe("Tag")
            r["material"] = "walnut"
            c.store.save_recipe("Tag", r)
            ch = c.vector_text_refresh("Tag")["changed"]
            self.assertEqual(len(ch), 1)
            self.assertIn("walnut", ch[0]["now"])
            self.assertTrue(ch[0]["now"].startswith("1/2 "))
            self.assertNotEqual(ch[0]["was"], f["text"].replace("pine", "walnut"))            # the version moved on too
        finally:
            cleanup(d)

    def test_a_sign_line_cuts_as_a_centre_line_or_an_outline(self):
        from cozy.vector import program as PG
        from cozy.vector import sim
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.vector_new("Sign", 10, 6, "3/4", "pine", date=DATE)
            r = c.vector_sign_text("Sign", "A", 3, 2, height="1", stroke="centre")
            self.assertEqual(r["stroke"], "centre")
            pl = W.plan(c, "Sign")
            p = [q for q in pl["setups"][0]["programs"] if q["op"] == r["op"]][0]
            self.assertAlmostEqual(p["eff"]["max_depth"], 0.0625, places=4)
            self.assertIn("centre-line", p["why"]["max_depth"])
            segs, spec = W.build(p, pl["setups"][0])
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertAlmostEqual(float(zs.min()), -0.0625, places=3)
            f = os.path.join(d, "sign.nc")
            PG.write(f, segs, "TEST", "sign", "sign", p["tool"], "a", "d", "s", "1")
            a = sim.audit(f, spec)
            self.assertTrue(a["pass_"], a["fails"])
            with self.assertRaises(ValueError) as cm:
                c.vector_sign_text("Sign", "A", 3, 2, stroke="centre", op="pocket", id="no-pocket")
            self.assertIn("pocket", str(cm.exception))
            o = c.vector_sign_text("Sign", "A", 6, 2, height="1", stroke="outline", id="out")
            self.assertEqual(o["stroke"], "outline")
            outline = [q for q in W.plan(c, "Sign")["setups"][0]["programs"] if q["op"] == o["op"]][0]
            self.assertAlmostEqual(outline["eff"]["max_depth"], 0.125, places=3)
            self.assertNotIn("centre-line", outline["why"]["max_depth"])
            bare = c.vector_sign_text("Sign", "B", 1, 1, op="none", id="bare")
            self.assertIsNone(bare["op"])
        finally:
            cleanup(d)

    def test_jobs_go_green(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new("Knurl Knob", 6, 5, 0.75, "pine", date=DATE)
            c.vector_knurl("Knurl Knob", 0.25)
            for j in ["Knurl Knob"] + c.lid_make("Shop Bin", for_bin="2x1", date=DATE)["jobs"]:
                res = c.wait(c.vector_generate(j), 1800)
                self.assertEqual(res["status"], "done", res.get("error"))
                self.assertTrue(c.vector_tree(j)["all_green"], j)
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
