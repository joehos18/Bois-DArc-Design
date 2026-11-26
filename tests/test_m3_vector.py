"""M3 vector CAM: text -> vectors, toolpaths (profile / pocket / drill / V-carve / engrave), the vector job workspace (Why lines, Joe's
choices win and turn the light yellow, one piece at a time, own audit + CozyCheck before green, publish all-green only, never a stick)."""
import datetime
import math
import os
import tempfile
import unittest

import numpy as np

from common import cleanup, temp_engine
from cozy import rundate
from cozy.core.api import Cozy
from cozy.vector import bits as B
from cozy.vector import geom as G
from cozy.vector import program as PG
from cozy.vector import sim
from cozy.vector import text as TX
from cozy.vector import toolpaths as TP


class Geometry(unittest.TestCase):
    def test_even_odd_regions(self):
        o = TX.outline("O", "arial bold", 2.0)
        reg = G.regions(o["vectors"])
        self.assertEqual(len(G.polys(reg)), 1)
        self.assertEqual(len(reg.interiors), 1)                    # the O keeps its hole

    def test_text_cap_height(self):
        o = TX.outline("H", "arial bold", 1.5, 0, 0)
        x0, y0, x1, y1 = o["bbox"]
        self.assertAlmostEqual(y1 - y0, 1.5, 2)                   # cap height = the height of H
        self.assertAlmostEqual(y0, 0.0, 3)

    def test_levels(self):
        self.assertEqual(TP.levels(0.785, 0.17), [-0.17, -0.34, -0.51, -0.68, -0.785])
        with self.assertRaises(ValueError):
            TP.levels(0.5, 0)


class Bits(unittest.TestCase):
    def test_masso_tool_numbers(self):
        with self.assertRaises(ValueError) as e:
            B.bit(101)
        self.assertIn("T1-T100", str(e.exception))
        with self.assertRaises(ValueError):
            B.bit(11)                                              # a V-bit with no proven geometry
        self.assertEqual(B.bit(25)["angle"], 90.0)

    def test_v_width(self):
        self.assertAlmostEqual(B.v_width_at_depth(25, 0.125), 0.25, 9)


def _write(segs, tool):
    d = tempfile.mkdtemp()
    f = os.path.join(d, "t.nc")
    PG.write(f, segs, "TEST", "t", "t", tool, "a", "d", "s", "1")
    return f


class Toolpaths(unittest.TestCase):
    SQ = G.Polygon([(2, 2), (6, 2), (6, 5), (2, 5)])
    STOCK = (1, 1, 7, 6, 0.75)

    def test_profile_outside_climb_tabs(self):
        segs = TP.profile(self.SQ, None, "outside", 5, 0.785, 0.17, 100, 20, "climb", dict(count=4, width=0.375, height=0.16), 1.0)
        f = _write(segs, 5)
        a = sim.audit(f, dict(kind="profile", stock=self.STOCK, tool=5, region=self.SQ, side="outside", depth=0.785))
        self.assertTrue(a["pass_"], a["fails"])
        self.assertEqual(a["gouge_in"], 0.0)
        p = segs[0]["pts"]                                         # climb outside = clockwise (part on the bit's right)
        area = 0.5 * np.sum(p[:-1, 0] * p[1:, 1] - p[1:, 0] * p[:-1, 1])
        self.assertLess(area, 0)
        last = segs[-1]["pts"]
        self.assertAlmostEqual(last[:, 2].max(), -0.785 + 0.16, 6)  # the tabs stand on the last pass
        self.assertAlmostEqual(last[:, 2].min(), -0.785, 6)

    def test_tabs_rise_straight_up_and_leave_no_wedge_along_a_side(self):
        segs = TP.profile(self.SQ, None, "outside", 5, 0.75, 0.25, 100, 20, "climb", dict(count=2, width=0.5, height=0.125))
        last = segs[-1]["pts"]
        d = np.diff(last, axis=0)
        self.assertTrue(np.all((np.abs(d[:, 2]) < 1e-9) | (np.hypot(d[:, 0], d[:, 1]) < 1e-9)), last)   # level or straight up/down
        on_tab = last[:, 2] > -0.75 + 1e-9
        run = np.hypot(*np.diff(last[:, :2], axis=0).T)
        self.assertAlmostEqual(float(np.sum(run[on_tab[:-1] & on_tab[1:]])), 2 * 0.5, 6)                 # wood left = the 2 tabs only

    def test_two_tabs_on_one_long_side_leave_only_the_tabs(self):
        """10-23 #142: on the arched L11 panel two tabs fell on each 20 in side with no point between them - the move from one tab to
        the next stayed at tab height and left a 0.125 skin 19.7 in long"""
        board = G.Polygon([(0, 0), (20, 0), (20, 6), (0, 6)])
        segs = TP.profile(board, None, "outside", 5, 0.535, 0.17, 100, 20, "climb", dict(count=4, width=0.375, height=0.16))
        last = segs[-1]["pts"]
        on_tab = last[:, 2] > -0.535 + 1e-9
        run = np.hypot(*np.diff(last[:, :2], axis=0).T)
        self.assertAlmostEqual(float(np.sum(run[on_tab[:-1] & on_tab[1:]])), 4 * 0.375, 6)              # the 4 tabs, nothing between

    def test_pocket_offset_and_raster(self):
        for strat in ("offset", "raster"):
            segs = TP.pocket(self.SQ, 2, 0.25, 0.125, 100, 15, 0.4, strat)
            f = _write(segs, 2)
            a = sim.audit(f, dict(kind="pocket", stock=self.STOCK, tool=2, region=self.SQ, depth=0.25, uncut_limit_pct=1.0))
            self.assertTrue(a["pass_"], (strat, a["fails"]))

    def test_raster_cuts_both_directions(self):
        segs = TP.pocket(self.SQ, 2, 0.125, 0.125, 100, 15, 0.4, "raster", finish_wall=False)
        p = segs[0]["pts"]
        dx = np.diff(p[:, 0])
        self.assertTrue((dx > 1).any() and (dx < -1).any())        # zig-zag (Joe 10-11)

    def test_drill_pecks(self):
        segs = TP.drill([(3, 3)], 2, 0.785, 0.25, 30)
        z = segs[0]["pts"][:, 2]
        self.assertAlmostEqual(z.min(), -0.785, 6)
        self.assertGreater((z > 0.05).sum(), 1)                   # it comes out between pecks

    def test_vcarve_sharp_and_exact(self):
        o = TX.outline("AV", "arial", 1.0, 3, 3)
        reg = G.regions(o["vectors"])
        vs, fs, info = TP.vcarve(reg, 25, 0.125, 0.125, 60, 20, flat_tool=4, flat_feeds=dict(feed=50, plunge=15, depth_per_pass=0.0625, stepover=0.4))
        f = _write(vs, 25)
        F = G.offset(reg, -0.125)
        a = sim.audit(f, dict(kind="vcarve", stock=(2, 2, 7, 5, 0.75), tool=25, region=reg, max_depth=0.125, uncut_limit_pct=2.0,
                              uncut_exclude=None if F.is_empty else F))
        self.assertTrue(a["pass_"], a["fails"])
        self.assertLess(a["stats"]["v_mean_left_in"], 0.003)

    def test_vcarve_refuses_past_known_cone(self):
        with self.assertRaises(ValueError):
            TP.vcarve(self.SQ, 25, 0.2, 0.2, 60, 20)

    def test_program_is_straight_lines_and_masso_clean(self):
        segs = TP.pocket(self.SQ, 2, 0.25, 0.125, 100, 15, 0.4, "offset")
        f = _write(segs, 2)
        txt = open(f).read()
        code_lines = "\n".join(ln for ln in txt.splitlines() if not ln.lstrip().startswith("("))
        self.assertNotIn("G2 ", code_lines)
        self.assertNotIn("G3 ", code_lines)
        self.assertTrue(txt.rstrip().endswith("M30"))
        self.assertIn("T2 M6", txt)


class HolddownFraction(unittest.TestCase):
    def test_a_screw_and_an_import_move_typed_as_fractions_stay_there(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new("Screws", "10", "6", "3/4")
            c.vector_holddown("Screws", "screws", [["1/2", "3/4"], ["9", "5"]], r="1/4")
            hd = c.store.recipe("Screws")["holddown"]
            self.assertEqual(hd["r"], 0.25)
            self.assertEqual(hd["points"], [[0.5, 0.75], [9.0, 5.0]])
            svg = os.path.join(d, "box.svg")
            with open(svg, "w", encoding="utf-8") as f:
                f.write('<svg xmlns="http://www.w3.org/2000/svg"><rect x="0" y="0" width="20" height="10"/></svg>')
            c.vector_import("Screws", svg, id="box", dx="1/4", dy="1/8")
            obj = c.store.recipe("Screws")["objects"][-1]
            self.assertEqual(obj["dx"], 0.25)
            self.assertEqual(obj["dy"], 0.125)
        finally:
            cleanup(d)


class ReliefFraction(unittest.TestCase):
    def test_a_relief_and_a_tile_overlap_typed_as_fractions_stay_those_sizes(self):
        from PIL import Image
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            plan = c.tile_plan("50", "10", overlap="1/2")
            self.assertEqual(plan["overlap"], 0.5)
            c.vector_new("Dome", 6, 4, "3/4")
            c.vector_add_shape("Dome", "rect", id="box", x0=1, y0=1, x1=3, y1=2)
            dome = c.relief_from_vectors("Dome", height="1/4", base="1/16", res="1/10",
                                         out=os.path.join(d, "dome.npy"))
            self.assertEqual(dome["height"], 0.25)
            self.assertEqual(dome["base"], 0.0625)
            self.assertAlmostEqual(dome["res_in"], 0.1)
            png = os.path.join(d, "dot.png")
            im = Image.new("L", (4, 2), 0)
            im.putpixel((1, 0), 255)
            im.save(png)
            pic = c.relief_from_picture(png, "1", "1/8", smooth="0")
            self.assertAlmostEqual(pic["depth_in"], 0.125, places=3)
            c.vector_add_shape("Dome", "vectors", id="notch", vectors=[
                dict(closed=True, pts=[["0", "0"], ["1/2", "0"], ["1/2", "1/4"], ["0", "1/4"]])])
            notch = c.store.recipe("Dome")["objects"][-1]["vectors"][0]["pts"]
            self.assertEqual(notch[1], [0.5, 0.0])
            self.assertEqual(notch[2], [0.5, 0.25])
        finally:
            cleanup(d)


class EditFraction(unittest.TestCase):
    def test_an_offset_typed_as_a_fraction_stays_that_far(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new("Grow", 8, 6, "3/4")
            c.vector_add_shape("Grow", "rect", id="box", x0=1, y0=1, x1=3, y1=2)
            c.vector_edit("Grow", "offset", ["box"], "grown", distance="1/8")
            grown = c.store.recipe("Grow")["objects"][-1]
            xs = [p[0] for p in grown["vectors"][0]["pts"]]
            ys = [p[1] for p in grown["vectors"][0]["pts"]]
            self.assertAlmostEqual(min(xs), 0.875, places=3)
            self.assertAlmostEqual(max(xs), 3.125, places=3)
            self.assertAlmostEqual(min(ys), 0.875, places=3)
            self.assertAlmostEqual(max(ys), 2.125, places=3)
        finally:
            cleanup(d)


class ChoiceFraction(unittest.TestCase):
    def test_a_tab_typed_as_a_fraction_stays_that_size(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new("Tabs", 8, 6, "3/4")
            c.vector_add_shape("Tabs", "rect", id="box", x0=1, y0=1, x1=5, y1=4)
            c.vector_add_op("Tabs", "profile", ["box"])
            c.vector_add_op("Tabs", "pocket", ["box"], depth=0.25)
            c.vector_set("Tabs", "op1", "tab_height", "1/8")
            c.vector_set("Tabs", "op1", "tab_width", "3/8")
            c.vector_set("Tabs", "op1", "ramp", "1-1/2")
            c.vector_set("Tabs", "op1", "feed", 90)
            c.vector_set("Tabs", "op2", "stepover", 0.4)
            c.vector_set("Tabs", "op2", "angle", 45)
            c.vector_set("Tabs", "op2", "stepover", "1/2")
            npy = os.path.join(d, "bump.npy")
            np.save(npy, np.full((4, 4), 0.1, dtype=np.float32))
            c.vector_add_op("Tabs", "relief", ["box"], file=npy, depth="1/8")
            c.vector_set("Tabs", "op3", "stepover", "1/32")
            ov = c.store.recipe("Tabs")["cam"]["overrides"]
            self.assertEqual(ov["op1"]["tab_height"], 0.125)
            self.assertEqual(ov["op1"]["tab_width"], 0.375)
            self.assertEqual(ov["op1"]["ramp"], 1.5)
            self.assertEqual(ov["op1"]["feed"], 90)
            self.assertEqual(ov["op2"]["stepover"], 0.5)
            self.assertEqual(ov["op2"]["angle"], 45)
            self.assertEqual(ov["op3"]["stepover"], 0.03125)
            with self.assertRaises(ValueError):
                c.vector_set("Tabs", "op1", "feed", "1/2")
        finally:
            cleanup(d)

    def test_a_stepover_typed_when_the_op_is_added_stays_that_share(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.vector_new("Share", 8, 6, "3/4")
            c.vector_add_shape("Share", "rect", id="box", x0=1, y0=1, x1=5, y1=4)
            c.vector_add_shape("Share", "circle", id="hole", x=3, y=3, d="1")
            c.vector_holddown("Share", "vacudogs", points=[[2, 3]])
            c.vector_add_op("Share", "pocket", ["box"], depth="1/4", stepover="1/2", label="Pocket")
            c.vector_add_op("Share", "clear", ["box"], depth="1/4", stepover="1/2", label="Clear")
            c.vector_add_op("Share", "adaptive", ["box"], depth="1/4", stepover="1/2", label="Adaptive")
            c.vector_add_op("Share", "face", ["box"], depth="1/32", stepover="1/2", label="Face")
            c.vector_add_op("Share", "bore", ["hole"], depth="1/4", stepover="1/2", label="Bore")
            npy = os.path.join(d, "bump.npy")
            np.save(npy, np.full((8, 8), 0.1, dtype=np.float32))
            c.vector_add_op("Share", "zlevel", ["box"], file=npy, stepover="1/2", label="Rough")
            c.vector_add_op("Share", "horizontal", ["box"], file=npy, stepover="1/2", label="Flats")
            by = {p["label"]: p for s in c.vector_tree("Share")["setups"] for p in s["programs"]}
            for name in ("Pocket", "Clear", "Adaptive", "Face", "Bore", "Rough", "Flats"):
                self.assertAlmostEqual(by[name]["settings"]["stepover"], 0.5, places=4, msg=name)
        finally:
            cleanup(d)

    def test_a_profile_typed_as_the_board_thickness_cuts_through(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.vector_new("Thru", 8, 6, "3/4")
            c.vector_add_shape("Thru", "rect", id="box", x0=1, y0=1, x1=5, y1=4)
            c.vector_add_op("Thru", "profile", ["box"], depth="3/4")
            cut = c.vector_tree("Thru")["setups"][0]["programs"][0]
            self.assertAlmostEqual(cut["settings"]["depth"], 0.785, places=3)
            self.assertIn("0.035", cut["why"]["depth"])
            c.vector_add_op("Thru", "pocket", ["box"], depth="1/4")
            with self.assertRaisesRegex(ValueError, "cut-out"):
                c.cam_reorder("Thru", order="op1, op2")
        finally:
            cleanup(d)

    def test_a_clear_typed_as_the_board_thickness_cuts_through(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.vector_new("Waste", 8, 6, "3/4")
            c.vector_add_shape("Waste", "rect", id="win", x0=2, y0=2, x1=5, y1=4)
            c.vector_add_op("Waste", "clear", ["win"], depth="3/4")
            cut = c.vector_tree("Waste")["setups"][0]["programs"][0]
            self.assertAlmostEqual(cut["settings"]["depth"], 0.785, places=3)
            self.assertIn("0.035", cut["why"]["depth"])
            c.vector_add_op("Waste", "clear", ["win"], label="Shallow", depth="3/8")
            shallow = c.vector_tree("Waste")["setups"][0]["programs"][1]
            self.assertAlmostEqual(shallow["settings"]["depth"], 0.375, places=3)
        finally:
            cleanup(d)

    def test_a_drill_typed_as_the_board_thickness_cuts_through(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.vector_new("Holes", 8, 6, "3/4")
            c.vector_add_shape("Holes", "circle", id="h", x=3, y=3, d="1/4")
            c.vector_add_op("Holes", "drill", ["h"], depth="3/4")
            cut = c.vector_tree("Holes")["setups"][0]["programs"][0]
            self.assertAlmostEqual(cut["settings"]["depth"], 0.785, places=3)
            self.assertIn("0.035", cut["why"]["depth"])
            c.vector_add_op("Holes", "drill", ["h"], label="Shallow", depth="1/4")
            shallow = c.vector_tree("Holes")["setups"][0]["programs"][1]
            self.assertAlmostEqual(shallow["settings"]["depth"], 0.25, places=3)
        finally:
            cleanup(d)


class CentreLine(unittest.TestCase):
    def test_a_centre_line_letter_gets_a_v_groove(self):
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.vector_new("Name", 8, 6, "3/4")
            c.vector_add_text("Name", "A", height="1", x=3, y=3, single_line=True, id="letter")
            c.vector_add_op("Name", "vcarve", ["letter"], label="Letter")
            pl = W.plan(c, "Name")
            p = pl["setups"][0]["programs"][0]
            self.assertAlmostEqual(p["eff"]["max_depth"], 0.0625, places=4)
            self.assertIn("centre-line", p["why"]["max_depth"])
            segs, spec = W.build(p, pl["setups"][0])
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertAlmostEqual(float(zs.min()), -0.0625, places=3)
            f = os.path.join(d, "letter.nc")
            PG.write(f, segs, "TEST", "letter", "letter", p["tool"], "a", "d", "s", "1")
            a = sim.audit(f, spec)
            self.assertTrue(a["pass_"], a["fails"])
            c.vector_add_op("Name", "vcarve", ["letter"], label="Deeper", max_depth="1/8")
            deep = [q for q in W.plan(c, "Name")["setups"][0]["programs"] if q["label"] == "Deeper"][0]
            self.assertAlmostEqual(deep["eff"]["max_depth"], 0.125, places=4)
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Name", "vcarve", ["letter"], label="Too deep", max_depth="3/4")
            self.assertIn("cone", str(cm.exception))
            c.vector_new("Outline", 8, 6, "3/4")
            c.vector_add_text("Outline", "A", height="1", x=3, y=3, id="letter")
            c.vector_add_op("Outline", "vcarve", ["letter"])
            outline = W.plan(c, "Outline")["setups"][0]["programs"][0]
            self.assertAlmostEqual(outline["eff"]["max_depth"], 0.125, places=3)
            self.assertNotIn("centre-line", outline["why"]["max_depth"])
            c.vector_add_op("Name", "vcarve", ["letter"], label="Recessed", start_depth="1/16")
            rec = [q for q in W.plan(c, "Name")["setups"][0]["programs"] if q["label"] == "Recessed"][0]
            self.assertAlmostEqual(rec["eff"]["max_depth"], 0.0625, places=4)
            self.assertAlmostEqual(rec["eff"]["start_depth"], 0.0625, places=4)
            self.assertIn("ends 0.125 deep", rec["why"]["start_depth"])
            segs, spec = W.build(rec, W.plan(c, "Name")["setups"][0])
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertAlmostEqual(float(zs.min()), -0.125, places=3)
            f = os.path.join(d, "recessed.nc")
            PG.write(f, segs, "TEST", "recessed", "recessed", rec["tool"], "a", "d", "s", "1")
            a = sim.audit(f, spec)
            self.assertTrue(a["pass_"], a["fails"])
        finally:
            cleanup(d)

    def test_a_centre_line_keeps_the_same_stroke_when_nothing_changed(self):
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.vector_new("Name", 14, 8, "3/4")
            c.vector_add_text("Name", "COZY", height="1", x=1, y="4 1/2", single_line=True, id="line")
            c.vector_add_op("Name", "vcarve", ["line"], label="COZY")
            c.vector_add_text("Name", "SHOP", height="1 1/4", x=1, y="1 1/2", id="out")
            c.vector_add_op("Name", "vcarve", ["out"], label="SHOP")
            first = W.plan(c, "Name")["setups"][0]["programs"]
            second = W.plan(c, "Name")["setups"][0]["programs"]
            self.assertEqual([p["geo"] for p in first], [p["geo"] for p in second])
        finally:
            cleanup(d)


class Cone(unittest.TestCase):
    def test_a_v_bit_stops_at_the_cone_it_knows(self):
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.vector_new("Cone", 8, 6, "3/4")
            c.vector_add_shape("Cone", "rect", id="wide", x0=1, y0=1, x1=5, y1=4)
            c.vector_add_shape("Cone", "vectors", id="stroke", vectors=[{"closed": False, "pts": [[1.5, 2.5], [4.5, 2.5]]}])
            c.vector_add_text("Cone", "A", height="1", x=3, y=3, single_line=True, id="letter")
            c.vector_add_op("Cone", "engrave", ["stroke"], depth="1/16", label="Shallow")
            pl = W.plan(c, "Cone")
            shallow = [q for q in pl["setups"][0]["programs"] if q["label"] == "Shallow"][0]
            self.assertAlmostEqual(shallow["eff"]["depth"], 0.0625, places=4)
            segs, spec = W.build(shallow, pl["setups"][0])
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertAlmostEqual(float(zs.min()), -0.0625, places=3)
            f = os.path.join(d, "shallow.nc")
            PG.write(f, segs, "TEST", "shallow", "shallow", shallow["tool"], "a", "d", "s", "1")
            a = sim.audit(f, spec)
            self.assertTrue(a["pass_"], a["fails"])
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Cone", "engrave", ["stroke"], depth="1/4", label="Too deep")
            self.assertIn("cone", str(cm.exception))
            c.vector_set("Cone", "op1", "depth", "1/4")
            with self.assertRaises(ValueError) as cm:
                W.plan(c, "Cone")
            self.assertIn("cone", str(cm.exception))
            c.vector_set("Cone", "op1", "depth", "1/16")
            c.vector_add_op("Cone", "prism", ["wide"], label="Blank")
            blank = [q for q in W.plan(c, "Cone")["setups"][0]["programs"] if q["label"] == "Blank"][0]
            self.assertAlmostEqual(blank["eff"]["max_depth"], B.bit(25)["flute"], places=4)
            segs, spec = W.build(blank, W.plan(c, "Cone")["setups"][0])
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertAlmostEqual(float(zs.min()), -B.bit(25)["flute"], places=3)
            f = os.path.join(d, "blank.nc")
            PG.write(f, segs, "TEST", "blank", "blank", blank["tool"], "a", "d", "s", "1")
            a = sim.audit(f, spec)
            self.assertTrue(a["pass_"], a["fails"])
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Cone", "prism", ["wide"], max_depth="1/4", label="Deep prism")
            self.assertIn("cone", str(cm.exception))
            c.vector_add_op("Cone", "prism", ["wide"], tool=24, max_depth=0.2, label="Sixty")
            sixty = [q for q in W.plan(c, "Cone")["setups"][0]["programs"] if q["label"] == "Sixty"][0]
            self.assertAlmostEqual(sixty["eff"]["max_depth"], 0.2, places=4)
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Cone", "prism", ["wide"], tool=24, max_depth="1/4", label="Sixty deep")
            self.assertIn("cone", str(cm.exception))
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Cone", "fluting", ["stroke"], tool=25, depth="1/4", label="Flute")
            self.assertIn("cone", str(cm.exception))
            c.vector_add_op("Cone", "fluting", ["stroke"], tool=7, depth="1/4", label="Ball")
            ball = [q for q in W.plan(c, "Cone")["setups"][0]["programs"] if q["label"] == "Ball"][0]
            self.assertAlmostEqual(ball["eff"]["depth"], 0.25, places=4)
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Cone", "vcarve", ["letter"], start_depth="1/8", label="Recessed")
            self.assertIn("cone", str(cm.exception))
            c.vector_new("Outline", 8, 6, "3/4")
            c.vector_add_text("Outline", "A", height="1", x=3, y=3, id="letter")
            c.vector_add_op("Outline", "vcarve", ["letter"], max_depth="1/8", start_depth="1/8")
            outline = W.plan(c, "Outline")["setups"][0]["programs"][0]
            self.assertAlmostEqual(outline["eff"]["max_depth"], 0.125, places=4)
            self.assertAlmostEqual(outline["eff"]["start_depth"], 0.125, places=4)
            npy = os.path.join(d, "flat.npy")
            np.save(npy, np.zeros((40, 80), np.float32))
            with open(os.path.splitext(npy)[0] + ".json", "w") as f:
                f.write('{"res_in": 0.01}')    # the cell size the test always used (the old 0.01 default); a .npy needs its .json (Rowan 10-28)
            c.vector_new("Line", 8, 6, "3/4")
            c.vector_add_shape("Line", "vectors", id="line", vectors=[{"closed": False, "pts": [[1.5, 3], [5.5, 3]]}])
            c.vector_add_shape("Line", "rect", id="box", x0=1, y0=1, x1=5, y1=4)
            c.vector_add_op("Line", "project", ["line"], file=npy, cut_depth="1/16", label="Groove")
            pl = W.plan(c, "Line")
            groove = [q for q in pl["setups"][0]["programs"] if q["label"] == "Groove"][0]
            self.assertAlmostEqual(groove["eff"]["cut_depth"], 0.0625, places=4)
            segs, spec = W.build(groove, pl["setups"][0])
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertAlmostEqual(float(zs.min()), -0.0625, places=3)
            f = os.path.join(d, "groove.nc")
            PG.write(f, segs, "TEST", "groove", "groove", groove["tool"], "a", "d", "s", "1")
            a = sim.audit(f, spec)
            self.assertTrue(a["pass_"], a["fails"])
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Line", "project", ["line"], file=npy, cut_depth="1/4", label="Deep line")
            self.assertIn("cone", str(cm.exception))
            c.vector_set("Line", "op1", "cut_depth", "1/4")
            with self.assertRaises(ValueError) as cm:
                W.plan(c, "Line")
            self.assertIn("cone", str(cm.exception))
            c.vector_set("Line", "op1", "cut_depth", "1/16")
            c.vector_add_op("Line", "project", ["line"], file=npy, tool=7, cut_depth="1/4", label="Ball line")
            ball_line = [q for q in W.plan(c, "Line")["setups"][0]["programs"] if q["label"] == "Ball line"][0]
            self.assertAlmostEqual(ball_line["eff"]["cut_depth"], 0.25, places=4)
            c.vector_add_op("Line", "project", ["line"], file=npy, tool=24, cut_depth=0.2, label="Sixty line")
            sixty_line = [q for q in W.plan(c, "Line")["setups"][0]["programs"] if q["label"] == "Sixty line"][0]
            self.assertAlmostEqual(sixty_line["eff"]["cut_depth"], 0.2, places=4)
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Line", "project", ["line"], file=npy, tool=24, cut_depth="1/4", label="Sixty deep")
            self.assertIn("cone", str(cm.exception))
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Line", "texture", ["box"], depth="1/4", label="Deep texture")
            self.assertIn("cone", str(cm.exception))
            c.vector_add_op("Line", "texture", ["box"], depth="1/16", label="Texture")
            texture = [q for q in W.plan(c, "Line")["setups"][0]["programs"] if q["label"] == "Texture"][0]
            self.assertAlmostEqual(texture["eff"]["depth"], 0.0625, places=4)
        finally:
            cleanup(d)

    def test_a_flat_engrave_stops_at_its_flute(self):
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.vector_new("Flat", 8, 6, "3/4")
            c.vector_add_shape("Flat", "vectors", id="stroke", vectors=[{"closed": False, "pts": [[1.5, 3], [5.5, 3]]}])
            c.vector_add_op("Flat", "engrave", ["stroke"], tool=4, depth="1/4", label="Shallow")
            shallow = [q for q in W.plan(c, "Flat")["setups"][0]["programs"] if q["label"] == "Shallow"][0]
            self.assertAlmostEqual(shallow["eff"]["depth"], 0.25, places=4)
            segs, spec = W.build(shallow, W.plan(c, "Flat")["setups"][0])
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertAlmostEqual(float(zs.min()), -0.25, places=3)
            f = os.path.join(d, "flat.nc")
            PG.write(f, segs, "TEST", "flat", "flat", shallow["tool"], "a", "d", "s", "1")
            a = sim.audit(f, spec)
            self.assertTrue(a["pass_"], a["fails"])
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Flat", "engrave", ["stroke"], tool=4, depth="3/4", label="Too deep")
            self.assertIn("flute", str(cm.exception))
            c.vector_set("Flat", "op1", "depth", "3/4")
            with self.assertRaises(ValueError) as cm:
                W.plan(c, "Flat")
            self.assertIn("flute", str(cm.exception))
        finally:
            cleanup(d)

    def test_a_flat_cut_stops_at_its_flute(self):
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.vector_new("Reach", 8, 6, "3/4")
            c.vector_add_shape("Reach", "rect", id="box", x0=2, y0=2, x1=5, y1=4)
            c.vector_add_shape("Reach", "rect", id="dado", x0=2, y0=1.5, x1=5, y1=1.625)
            c.vector_add_shape("Reach", "circle", id="pilot", x=3, y=3, d="1/8")
            c.vector_add_shape("Reach", "circle", id="hole", x=4, y=3, d="1/2")
            c.vector_add_shape("Reach", "vectors", id="line", vectors=[{"closed": False, "pts": [[2, 3.5], [5, 3.5]]}])
            c.vector_add_op("Reach", "profile", ["box"], tool=4, depth="3/8", label="Shallow profile")
            shallow = [q for q in W.plan(c, "Reach")["setups"][0]["programs"] if q["label"] == "Shallow profile"][0]
            self.assertAlmostEqual(shallow["eff"]["depth"], 0.375, places=4)
            segs, spec = W.build(shallow, W.plan(c, "Reach")["setups"][0])
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertAlmostEqual(float(zs.min()), -0.375, places=3)
            f = os.path.join(d, "reach.nc")
            PG.write(f, segs, "TEST", "reach", "reach", shallow["tool"], "a", "d", "s", "1")
            a = sim.audit(f, spec)
            self.assertTrue(a["pass_"], a["fails"])
            for kind, ids, kw in (
                ("profile", ["box"], dict(tool=4, depth="5/8", label="Deep profile")),
                ("profile", ["box"], dict(tool=4, depth="3/4", label="Through profile")),
                ("pocket", ["box"], dict(tool=4, depth="5/8", label="Deep pocket")),
                ("dado", ["dado"], dict(tool=4, depth="5/8", label="Deep dado")),
                ("drill", ["pilot"], dict(tool=4, depth="5/8", label="Deep drill")),
                ("slot", ["line"], dict(tool=4, width="1/8", depth="5/8", label="Deep slot")),
                ("bore", ["hole"], dict(tool=4, depth="5/8", label="Deep bore")),
                ("adaptive", ["box"], dict(tool=4, depth="5/8", label="Deep adaptive")),
                ("face", ["box"], dict(tool=4, depth="5/8", label="Deep face")),
                ("clear", ["box"], dict(tool=4, depth="5/8", label="Deep clear")),
            ):
                with self.assertRaises(ValueError) as cm:
                    c.vector_add_op("Reach", kind, ids, **kw)
                self.assertIn("flute", str(cm.exception), kind)
            c.vector_add_op("Reach", "profile", ["box"], tool=2, depth="3/4", label="Quarter through")
            through = [q for q in W.plan(c, "Reach")["setups"][0]["programs"] if q["label"] == "Quarter through"][0]
            self.assertAlmostEqual(through["eff"]["depth"], 0.785, places=3)
            c.vector_add_op("Reach", "pocket", ["box"], tool=4, depth="1/4", label="Shallow pocket")
            pocket = [q for q in W.plan(c, "Reach")["setups"][0]["programs"] if q["label"] == "Shallow pocket"][0]
            self.assertAlmostEqual(pocket["eff"]["depth"], 0.25, places=4)
            c.vector_set("Reach", pocket["id"].split("/")[0], "depth", "5/8")
            with self.assertRaises(ValueError) as cm:
                W.plan(c, "Reach")
            self.assertIn("flute", str(cm.exception))
            c.vector_set("Reach", pocket["id"].split("/")[0], "depth", "1/4")
            c.vector_add_op("Reach", "drill", ["pilot"], tool=4, depth="3/4", cycle="spot", label="Spot")
            spot = [q for q in W.plan(c, "Reach")["setups"][0]["programs"] if q["label"] == "Spot"][0]
            segs, spec = W.build(spot, W.plan(c, "Reach")["setups"][0])
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertAlmostEqual(float(zs.min()), -0.0625, places=3)
            c.vector_new("Inch", 8, 6, "1")
            c.vector_add_shape("Inch", "rect", id="box", x0=2, y0=2, x1=5, y1=4)
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Inch", "profile", ["box"], tool=2, depth="1", label="Too deep")
            self.assertIn("flute", str(cm.exception))
            c.vector_add_op("Inch", "profile", ["box"], tool=1, depth="1", label="Half through")
            half = [q for q in W.plan(c, "Inch")["setups"][0]["programs"] if q["label"] == "Half through"][0]
            self.assertAlmostEqual(half["eff"]["depth"], 1.035, places=3)
        finally:
            cleanup(d)

    def test_a_bevel_a_flute_and_a_moulding_stop_at_the_bit(self):
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.vector_new("Bevel", 8, 6, "3/4")
            c.vector_add_shape("Bevel", "rect", id="edge", x0=2, y0=2, x1=3.2, y1=3.2)
            c.vector_add_op("Bevel", "chamfer", ["edge"], tool=4, width="1/4", angle=45, label="Shallow bevel")
            bevel = [q for q in W.plan(c, "Bevel")["setups"][0]["programs"] if q["label"] == "Shallow bevel"][0]
            segs, spec = W.build(bevel, W.plan(c, "Bevel")["setups"][0])
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertAlmostEqual(float(zs.min()), -0.25, places=3)
            f = os.path.join(d, "bevel.nc")
            PG.write(f, segs, "TEST", "bevel", "bevel", bevel["tool"], "a", "d", "s", "1")
            a = sim.audit(f, spec)
            self.assertTrue(a["pass_"], a["fails"])
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Bevel", "chamfer", ["edge"], tool=4, width="3/4", angle=45, label="Deep bevel")
            self.assertIn("flute", str(cm.exception))
            c.vector_set("Bevel", bevel["id"].split("/")[0], "width", "3/4")
            with self.assertRaises(ValueError) as cm:
                W.plan(c, "Bevel")
            self.assertIn("flute", str(cm.exception))
            c.vector_set("Bevel", bevel["id"].split("/")[0], "width", "1/4")
            c.vector_add_op("Bevel", "chamfer", ["edge"], tool=4, width="3/4", angle=30, label="Low bevel")
            low = [q for q in W.plan(c, "Bevel")["setups"][0]["programs"] if q["label"] == "Low bevel"][0]
            segs, _spec = W.build(low, W.plan(c, "Bevel")["setups"][0])
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertAlmostEqual(float(zs.min()), -0.433, places=3)

            c.vector_new("Column", 8, 6, "2")
            c.vector_add_shape("Column", "vectors", id="line", vectors=[{"closed": False, "pts": [[1.5, 3], [6.5, 3]]}])
            c.vector_add_op("Column", "fluting", ["line"], tool=4, depth="1/4", label="Flat flute")
            c.vector_add_op("Column", "fluting", ["line"], tool=7, depth="1", label="Ball flute")
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Column", "fluting", ["line"], tool=4, depth="3/4", label="Deep flat")
            self.assertIn("flute", str(cm.exception))
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Column", "fluting", ["line"], tool=7, depth="1-1/4", label="Deep ball")
            self.assertIn("flute", str(cm.exception))
            ball = [q for q in W.plan(c, "Column")["setups"][0]["programs"] if q["label"] == "Ball flute"][0]
            self.assertAlmostEqual(ball["eff"]["depth"], 1.0, places=4)
            c.vector_set("Column", ball["id"].split("/")[0], "depth", "1-1/4")
            with self.assertRaises(ValueError) as cm:
                W.plan(c, "Column")
            self.assertIn("flute", str(cm.exception))
            c.vector_set("Column", ball["id"].split("/")[0], "depth", "1")

            c.vector_new("Stick", 8, 6, "2")
            c.vector_add_shape("Stick", "vectors", id="rail", vectors=[{"closed": False, "pts": [[1.5, 3], [6.5, 3]]}])
            c.vector_add_op("Stick", "moulding", ["rail"], tool=7, profile="0, 0; 1/2, -1/4; 1, 0", label="Cove")
            cove = [q for q in W.plan(c, "Stick")["setups"][0]["programs"] if q["label"] == "Cove"][0]
            segs, spec = W.build(cove, W.plan(c, "Stick")["setups"][0])
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertGreater(float(zs.min()), -1.125)
            f = os.path.join(d, "cove.nc")
            PG.write(f, segs, "TEST", "cove", "cove", cove["tool"], "a", "d", "s", "1")
            a = sim.audit(f, spec)
            self.assertTrue(a["pass_"], a["fails"])
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Stick", "moulding", ["rail"], tool=7,
                                profile="0, 0; 1/2, -1-1/2; 1, 0", label="Deep cove")
            self.assertIn("flute", str(cm.exception))
        finally:
            cleanup(d)

    def test_a_twist_stops_at_the_bit(self):
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.vector_new_rotary("Barley", 4.0, 8.0)
            c.vector_add_op("Barley", "twist", [], label="Shallow twist", x0=1.5, x1=6.5, starts=1,
                            pitch=3.0, hand="right", width="1/2", depth="1/2", tool=7)
            shallow = [q for q in W.plan(c, "Barley")["setups"][0]["programs"] if q["label"] == "Shallow twist"][0]
            self.assertAlmostEqual(shallow["eff"]["depth"], 0.5, places=4)
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Barley", "twist", [], label="Deep twist", x0=1.5, x1=6.5, starts=1,
                                pitch=3.0, hand="right", width="1/2", depth="1-1/4", tool=7)
            self.assertIn("flute", str(cm.exception))
            c.vector_add_op("Barley", "twist", [], label="Long neck", x0=1.5, x1=6.5, starts=1,
                            pitch=3.0, hand="right", width="1/2", depth="1-1/4", tool=29)
            long = [q for q in W.plan(c, "Barley")["setups"][0]["programs"] if q["label"] == "Long neck"][0]
            self.assertEqual(long["tool"], 29)
            c.vector_set("Barley", long["id"].split("/")[0], "tool", 7)
            with self.assertRaises(ValueError) as cm:
                W.plan(c, "Barley")
            self.assertIn("flute", str(cm.exception))
        finally:
            cleanup(d)

    def test_a_rest_cut_stops_at_the_small_bit(self):
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.vector_new("Corner", 8, 6, "2")
            c.vector_add_shape("Corner", "rect", id="box", x0=2, y0=2, x1=5, y1=4)
            c.vector_add_op("Corner", "pocket", ["box"], tool=1, depth="3/8", rest_tool=4, label="Shallow rest")
            shallow = [q for q in W.plan(c, "Corner")["setups"][0]["programs"] if q["label"] == "Shallow rest Rest"][0]
            segs, spec = W.build(shallow, W.plan(c, "Corner")["setups"][0])
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertAlmostEqual(float(zs.min()), -0.375, places=3)
            f = os.path.join(d, "rest.nc")
            PG.write(f, segs, "TEST", "rest", "rest", shallow["tool"], "a", "d", "s", "1")
            a = sim.audit(f, spec)
            self.assertTrue(a["pass_"], a["fails"])
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Corner", "pocket", ["box"], tool=1, depth="3/4", rest_tool=4, label="Deep rest")
            self.assertIn("flute", str(cm.exception))
            c.vector_add_op("Corner", "pocket", ["box"], tool=1, depth="3/4", rest_tool=2, label="Reached")
            reached = [q for q in W.plan(c, "Corner")["setups"][0]["programs"] if q["label"] == "Reached Rest"][0]
            segs, _spec = W.build(reached, W.plan(c, "Corner")["setups"][0])
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertAlmostEqual(float(zs.min()), -0.75, places=3)
            c.vector_set("Corner", reached["id"].split("/")[0], "rest_tool", 4)
            with self.assertRaises(ValueError) as cm:
                W.plan(c, "Corner")
            self.assertIn("flute", str(cm.exception))
        finally:
            cleanup(d)

    def test_a_texture_stays_inside_the_shape_and_stops_at_the_bit(self):
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.vector_new("Grain", 8, 6, "2")
            c.vector_add_shape("Grain", "rect", id="box", x0=1, y0=1, x1=6, y1=4)
            c.vector_add_op("Grain", "texture", ["box"], tool=4, depth="1/4", label="Shallow")
            shallow = [q for q in W.plan(c, "Grain")["setups"][0]["programs"] if q["label"] == "Shallow"][0]
            segs, spec = W.build(shallow, W.plan(c, "Grain")["setups"][0])
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertLess(float(zs.min()), -0.2)
            self.assertGreater(float(zs.min()), -0.26)
            f = os.path.join(d, "tex.nc")
            PG.write(f, segs, "TEST", "tex", "tex", shallow["tool"], "a", "d", "s", "1")
            a = sim.audit(f, spec)
            self.assertTrue(a["pass_"], a["fails"])
            c.vector_add_op("Grain", "texture", ["box"], tool=4, depth="1/4", min_depth="1/8", label="Toolbox")
            boxy = [q for q in W.plan(c, "Grain")["setups"][0]["programs"] if q["label"] == "Toolbox"][0]
            segs, spec = W.build(boxy, W.plan(c, "Grain")["setups"][0])
            f = os.path.join(d, "box.nc")
            PG.write(f, segs, "TEST", "box", "box", boxy["tool"], "a", "d", "s", "1")
            a = sim.audit(f, spec)
            self.assertTrue(a["pass_"], a["fails"])
            c.vector_add_op("Grain", "texture", ["box"], tool=7, depth="1", label="Ball")
            ball = [q for q in W.plan(c, "Grain")["setups"][0]["programs"] if q["label"] == "Ball"][0]
            segs, spec = W.build(ball, W.plan(c, "Grain")["setups"][0])
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertLess(float(zs.min()), -0.9)
            f = os.path.join(d, "ball.nc")
            PG.write(f, segs, "TEST", "ball", "ball", ball["tool"], "a", "d", "s", "1")
            a = sim.audit(f, spec)
            self.assertTrue(a["pass_"], a["fails"])
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Grain", "texture", ["box"], tool=4, depth="3/4", label="Deep")
            self.assertIn("flute", str(cm.exception))
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Grain", "texture", ["box"], tool=7, depth="1.2", label="Deep ball")
            self.assertIn("flute", str(cm.exception))
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Grain", "texture", ["box"], depth="1/4", label="Deep v")
            self.assertIn("cone", str(cm.exception))
            c.vector_set("Grain", shallow["id"].split("/")[0], "depth", "3/4")
            with self.assertRaises(ValueError) as cm:
                W.plan(c, "Grain")
            self.assertIn("flute", str(cm.exception))
        finally:
            cleanup(d)

    def test_a_flat_floor_stops_at_the_bit(self):
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.vector_new("Floor", 8, 6, "2")
            c.vector_add_shape("Floor", "rect", id="box", x0=1, y0=1, x1=6, y1=4)
            c.vector_add_op("Floor", "vcarve", ["box"], max_depth="1/8", start_depth="1/16", flat_tool=4, label="Shallow")
            shallow = [q for q in W.plan(c, "Floor")["setups"][0]["programs"] if q["label"] == "Shallow Flats"][0]
            segs, spec = W.build(shallow, W.plan(c, "Floor")["setups"][0])
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertAlmostEqual(float(zs.min()), -0.1875, places=3)
            f = os.path.join(d, "flat.nc")
            PG.write(f, segs, "TEST", "flat", "flat", shallow["tool"], "a", "d", "s", "1")
            a = sim.audit(f, spec)
            self.assertTrue(a["pass_"], a["fails"])
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Floor", "vcarve", ["box"], max_depth="1/8", start_depth="1/2", flat_tool=4, label="Deep")
            self.assertIn("flute", str(cm.exception))
            c.vector_add_op("Floor", "vcarve", ["box"], max_depth="1/8", start_depth="1/2", flat_tool=1, label="Reached")
            reached = [q for q in W.plan(c, "Floor")["setups"][0]["programs"] if q["label"] == "Reached Flats"][0]
            segs, spec = W.build(reached, W.plan(c, "Floor")["setups"][0])
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertAlmostEqual(float(zs.min()), -0.625, places=3)
            f = os.path.join(d, "reached.nc")
            PG.write(f, segs, "TEST", "reached", "reached", reached["tool"], "a", "d", "s", "1")
            a = sim.audit(f, spec)
            self.assertTrue(a["pass_"], a["fails"])
            c.vector_set("Floor", reached["id"].split("/")[0], "flat_tool", 4)
            with self.assertRaises(ValueError) as cm:
                W.plan(c, "Floor")
            self.assertIn("flute", str(cm.exception))
        finally:
            cleanup(d)

    def test_a_depth_offset_stops_at_the_bit(self):
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.vector_new("Off", 8, 6, "2")
            c.vector_add_shape("Off", "rect", id="box", x0=1, y0=1, x1=6, y1=4)
            c.vector_add_op("Off", "profile", ["box"], tool=4, depth="1/4", side="inside", z_offset="-1/16", label="Shallow")
            shallow = [q for q in W.plan(c, "Off")["setups"][0]["programs"] if q["label"] == "Shallow"][0]
            segs, spec = W.build(shallow, W.plan(c, "Off")["setups"][0])
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertAlmostEqual(float(zs.min()), -0.3125, places=3)
            f = os.path.join(d, "shallow.nc")
            PG.write(f, segs, "TEST", "shallow", "shallow", shallow["tool"], "a", "d", "s", "1")
            a = sim.audit(f, spec)
            self.assertTrue(a["pass_"], a["fails"])
            c.vector_add_op("Off", "profile", ["box"], tool=4, depth="3/8", side="inside", z_offset="1/16", label="Lift")
            lift = [q for q in W.plan(c, "Off")["setups"][0]["programs"] if q["label"] == "Lift"][0]
            segs, spec = W.build(lift, W.plan(c, "Off")["setups"][0])
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertAlmostEqual(float(zs.min()), -0.3125, places=3)
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Off", "profile", ["box"], tool=4, depth="3/8", side="inside", z_offset="-0.14", label="Deep")
            self.assertIn("flute", str(cm.exception))
            c.vector_add_op("Off", "profile", ["box"], tool=1, depth="3/8", side="inside", z_offset="-0.14", label="Reached")
            reached = [q for q in W.plan(c, "Off")["setups"][0]["programs"] if q["label"] == "Reached"][0]
            segs, spec = W.build(reached, W.plan(c, "Off")["setups"][0])
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertAlmostEqual(float(zs.min()), -0.515, places=3)
            f = os.path.join(d, "reached.nc")
            PG.write(f, segs, "TEST", "reached", "reached", reached["tool"], "a", "d", "s", "1")
            a = sim.audit(f, spec)
            self.assertTrue(a["pass_"], a["fails"])
            c.vector_set("Off", shallow["id"].split("/")[0], "depth", "1/2")
            with self.assertRaises(ValueError) as cm:
                W.plan(c, "Off")
            self.assertIn("flute", str(cm.exception))
        finally:
            cleanup(d)

    def test_a_photo_vcarve_stops_at_the_cone(self):
        from PIL import Image
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.mfg_setup("Pic", w=8, h=6, t=2, x=2, y=3, holddown="screws")
            pic = os.path.join(d, "black.png")
            Image.new("L", (8, 8), 0).save(pic)
            with self.assertRaises(ValueError) as cm:
                c.mfg_op("Pic", "photo_vcarve", [], label="Dark", params=dict(
                    file=pic, x=1, y=1, width=2, max_depth=0.125, z_offset=-0.04))
            self.assertIn("cone", str(cm.exception))
            c.mfg_op("Pic", "photo_vcarve", [], label="Shallow", params=dict(
                file=pic, x=1, y=1, width=2, max_depth="1/16", z_offset="-1/16"))
            shallow = [q for q in W.plan(c, "Pic")["setups"][0]["programs"] if q["label"] == "Shallow"][0]
            segs, spec = W.build(shallow, W.plan(c, "Pic")["setups"][0])
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertAlmostEqual(float(zs.min()), -0.125, places=3)
            f = os.path.join(d, "shallow.nc")
            PG.write(f, segs, "TEST", "shallow", "shallow", shallow["tool"], "a", "d", "s", "1")
            a = sim.audit(f, spec)
            self.assertTrue(a["pass_"], a["fails"])
            c.mfg_op("Pic", "photo_vcarve", [], label="Lift", params=dict(
                file=pic, x=1, y=1, width=2, max_depth=0.125, z_offset=0.04))
            lift = [q for q in W.plan(c, "Pic")["setups"][0]["programs"] if q["label"] == "Lift"][0]
            segs, spec = W.build(lift, W.plan(c, "Pic")["setups"][0])
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertAlmostEqual(float(zs.min()), -0.085, places=3)
            f = os.path.join(d, "lift.nc")
            PG.write(f, segs, "TEST", "lift", "lift", lift["tool"], "a", "d", "s", "1")
            a = sim.audit(f, spec)
            self.assertTrue(a["pass_"], a["fails"])
            c.mfg_op("Pic", "photo_vcarve", [], label="Sixty", params=dict(
                file=pic, x=1, y=1, width=2, tool=24, max_depth=0.125, z_offset=-0.04))
            sixty = [q for q in W.plan(c, "Pic")["setups"][0]["programs"] if q["label"] == "Sixty"][0]
            segs, spec = W.build(sixty, W.plan(c, "Pic")["setups"][0])
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertAlmostEqual(float(zs.min()), -0.165, places=3)
            f = os.path.join(d, "sixty.nc")
            PG.write(f, segs, "TEST", "sixty", "sixty", sixty["tool"], "a", "d", "s", "1")
            a = sim.audit(f, spec)
            self.assertTrue(a["pass_"], a["fails"])
        finally:
            cleanup(d)

    def test_a_projected_line_stops_at_the_bit(self):
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            npy = os.path.join(d, "flat.npy")
            np.save(npy, np.zeros((20, 40), np.float32))
            with open(os.path.splitext(npy)[0] + ".json", "w") as f:
                f.write('{"res_in": 0.01}')    # the cell size the test always used (the old 0.01 default); a .npy needs its .json (Rowan 10-28)
            c.vector_new("Line", 8, 6, "2")
            c.vector_add_shape("Line", "vectors", id="line", vectors=[{"closed": False, "pts": [[1.5, 3], [5.5, 3]]}])
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Line", "project", ["line"], file=npy, tool=7, cut_depth=1.1, z_offset=-0.04, label="Past")
            self.assertIn("flute", str(cm.exception))
            c.vector_add_op("Line", "project", ["line"], file=npy, tool=7, cut_depth=1.0, z_offset=-0.04, label="Under")
            under = [q for q in W.plan(c, "Line")["setups"][0]["programs"] if q["label"] == "Under"][0]
            segs, spec = W.build(under, W.plan(c, "Line")["setups"][0])
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertAlmostEqual(float(zs.min()), -1.04, places=3)
            f = os.path.join(d, "under.nc")
            PG.write(f, segs, "TEST", "under", "under", under["tool"], "a", "d", "s", "1")
            a = sim.audit(f, spec)
            self.assertTrue(a["pass_"], a["fails"])
            c.vector_add_op("Line", "project", ["line"], file=npy, tool=7, cut_depth=1.1, z_offset=0.04, label="Lift")
            lift = [q for q in W.plan(c, "Line")["setups"][0]["programs"] if q["label"] == "Lift"][0]
            segs, spec = W.build(lift, W.plan(c, "Line")["setups"][0])
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertAlmostEqual(float(zs.min()), -1.06, places=3)
            f = os.path.join(d, "lift.nc")
            PG.write(f, segs, "TEST", "lift", "lift", lift["tool"], "a", "d", "s", "1")
            a = sim.audit(f, spec)
            self.assertTrue(a["pass_"], a["fails"])
        finally:
            cleanup(d)

    def test_a_projected_line_in_a_recess_stops_at_the_bit(self):
        import json
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            deep = os.path.join(d, "deep.npy")
            np.save(deep, np.full((24, 40), -0.20, np.float32))
            with open(os.path.join(d, "deep.json"), "w") as f:
                json.dump({"absolute": True, "res_in": 0.1}, f)
            shallow = os.path.join(d, "shallow.npy")
            np.save(shallow, np.full((24, 40), -0.04, np.float32))
            with open(os.path.join(d, "shallow.json"), "w") as f:
                json.dump({"absolute": True, "res_in": 0.1}, f)
            c.vector_new("Recess", 8, 6, "2")
            c.vector_add_shape("Recess", "vectors", id="line", vectors=[{"closed": False, "pts": [[1.4, 2.2], [4.4, 2.2]]}])
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Recess", "project", ["line"], file=deep, x=1, y=1, tool=7, cut_depth=1.0, label="Past")
            self.assertIn("flute", str(cm.exception))
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Recess", "project", ["line"], file=shallow, x=1, y=1, tool=7, cut_depth=1.05, z_offset=-0.05, label="Drop")
            self.assertIn("flute", str(cm.exception))
            c.vector_add_op("Recess", "project", ["line"], file=shallow, x=1, y=1, tool=7, cut_depth=1.0, label="Under")
            under = [q for q in W.plan(c, "Recess")["setups"][0]["programs"] if q["label"] == "Under"][0]
            segs, spec = W.build(under, W.plan(c, "Recess")["setups"][0])
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertAlmostEqual(float(zs.min()), -1.04, places=3)
            f = os.path.join(d, "under.nc")
            PG.write(f, segs, "TEST", "under", "under", under["tool"], "a", "d", "s", "1")
            a = sim.audit(f, spec)
            self.assertTrue(a["pass_"], a["fails"])
            c.vector_add_op("Recess", "project", ["line"], file=shallow, x=1, y=1, tool=7, cut_depth=1.05, z_offset=0.04, label="Lift")
            lift = [q for q in W.plan(c, "Recess")["setups"][0]["programs"] if q["label"] == "Lift"][0]
            segs, spec = W.build(lift, W.plan(c, "Recess")["setups"][0])
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertAlmostEqual(float(zs.min()), -1.05, places=3)
            f = os.path.join(d, "lift.nc")
            PG.write(f, segs, "TEST", "lift", "lift", lift["tool"], "a", "d", "s", "1")
            a = sim.audit(f, spec)
            self.assertTrue(a["pass_"], a["fails"])
            c.vector_add_op("Recess", "project", ["line"], file=deep, x=1, y=1, tool=25, cut_depth=0.04, label="Bowl")
            bowl = [q for q in W.plan(c, "Recess")["setups"][0]["programs"] if q["label"] == "Bowl"][0]
            segs, spec = W.build(bowl, W.plan(c, "Recess")["setups"][0])
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertAlmostEqual(float(zs.min()), -0.24, places=3)
            f = os.path.join(d, "bowl.nc")
            PG.write(f, segs, "TEST", "bowl", "bowl", bowl["tool"], "a", "d", "s", "1")
            a = sim.audit(f, spec)
            self.assertTrue(a["pass_"], a["fails"])
        finally:
            cleanup(d)

    def test_a_closed_projected_side_stops_at_the_flute(self):
        import json
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)

            def job(name, deep):
                res = 0.05
                Z = np.zeros((int(4 / res) + 1, int(6 / res) + 1), np.float32)
                # The rectangle's last side is the left one. The band sits on that side only.
                y0, y1 = int(round(0.70 / res)), int(round(2.30 / res))
                x0, x1 = int(round(0.30 / res)), int(round(0.70 / res))
                Z[y0:y1 + 1, x0:x1 + 1] = -deep
                npy = os.path.join(d, name + ".npy")
                np.save(npy, Z)
                with open(os.path.join(d, name + ".json"), "w", encoding="utf-8") as f:
                    json.dump({"res_in": res}, f)
                c.vector_new(name, 6, 4, "2", date="10-27-2026")
                c.vector_add_shape(name, "rect", id="box", x0=0.5, y0=0.5, x1=4.5, y1=2.5)
                c.vector_add_op(name, "project", ["box"], file=npy, tool=4, cut_depth=0.08, label="Band")

            with self.assertRaises(ValueError) as cm:
                job("Close", 0.46)
            self.assertIn("flute", str(cm.exception))
            job("LowClose", 0.20)
            prog = [q for q in W.plan(c, "LowClose")["setups"][0]["programs"] if q["label"] == "Band"][0]
            segs, _spec = W.build(prog, W.plan(c, "LowClose")["setups"][0])
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertAlmostEqual(float(zs.min()), -0.28, places=2)
            low = W.generate(c, "LowClose", prog["id"])
            self.assertTrue(low["pass_"], low.get("fails"))
        finally:
            cleanup(d)

    def test_a_finish_past_the_surface_stops_at_the_bit(self):
        import json
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)

            def save(name, z):
                path = os.path.join(d, name)
                n = int(round(1.6 / 0.02)) + 1
                np.save(path, np.full((n, n), z, np.float32))
                with open(os.path.splitext(path)[0] + ".json", "w") as f:
                    json.dump({"absolute": True, "res_in": 0.02}, f)
                return path

            deep = save("deep.npy", -1.10)
            shallow = save("shallow.npy", -0.50)
            c.vector_new("Skin", 8, 6, "2")
            c.vector_add_shape("Skin", "rect", id="box", x0=1.3, y0=1.3, x1=2.2, y1=2.2)
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Skin", "parallel", ["box"], file=deep, x=1, y=1, tool=7, stepover=0.12,
                                allowance=-0.04, label="Past")
            self.assertIn("flute", str(cm.exception))
            c.vector_add_op("Skin", "parallel", ["box"], file=shallow, x=1, y=1, tool=7, stepover=0.12,
                            allowance=-0.04, label="Under")
            c.vector_add_op("Skin", "parallel", ["box"], file=deep, x=1, y=1, tool=7, stepover=0.12,
                            allowance=0.02, label="Leave")
            planned = W.plan(c, "Skin")["setups"][0]
            under = [q for q in planned["programs"] if q["label"] == "Under"][0]
            segs, spec = W.build(under, planned)
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertAlmostEqual(float(zs.min()), -0.54, places=3)
            f = os.path.join(d, "under.nc")
            PG.write(f, segs, "TEST", "under", "under", under["tool"], "a", "d", "s", "1")
            a = sim.audit(f, spec)
            self.assertTrue(a["pass_"], a["fails"])
            leave = [q for q in planned["programs"] if q["label"] == "Leave"][0]
            segs, spec = W.build(leave, planned)
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertAlmostEqual(float(zs.min()), -1.08, places=3)
            f = os.path.join(d, "leave.nc")
            PG.write(f, segs, "TEST", "leave", "leave", leave["tool"], "a", "d", "s", "1")
            a = sim.audit(f, spec)
            self.assertTrue(a["pass_"], a["fails"])
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Skin", "parallel", ["box"], file=shallow, x=1, y=1, tool=7, stepover=0.12,
                                allowance=-0.70, label="Too")
            self.assertIn("flute", str(cm.exception))
        finally:
            cleanup(d)

    def test_a_rough_past_the_surface_stops_at_the_bit(self):
        import json
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)

            def save(name, z):
                path = os.path.join(d, name)
                n = int(round(1.6 / 0.02)) + 1
                np.save(path, np.full((n, n), z, np.float32))
                with open(os.path.splitext(path)[0] + ".json", "w") as f:
                    json.dump({"absolute": True, "res_in": 0.02}, f)
                return path

            deep = save("deep.npy", -0.48)
            shallow = save("shallow.npy", -0.40)
            c.vector_new("Clear", 8, 6, "2")
            c.vector_add_shape("Clear", "rect", id="box", x0=1.3, y0=1.3, x1=2.2, y1=2.2)
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Clear", "zlevel", ["box"], file=deep, x=1, y=1, tool=4, stepover=0.4,
                                allowance=-0.05, label="Past")
            self.assertIn("flute", str(cm.exception))
            c.vector_add_op("Clear", "zlevel", ["box"], file=shallow, x=1, y=1, tool=4, stepover=0.4,
                            allowance=-0.05, label="Under")
            c.vector_add_op("Clear", "zlevel", ["box"], file=deep, x=1, y=1, tool=4, stepover=0.4,
                            allowance=0.02, label="Leave")
            planned = W.plan(c, "Clear")["setups"][0]
            under = [q for q in planned["programs"] if q["label"] == "Under"][0]
            segs, spec = W.build(under, planned)
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertAlmostEqual(float(zs.min()), -0.45, places=3)
            f = os.path.join(d, "under.nc")
            PG.write(f, segs, "TEST", "under", "under", under["tool"], "a", "d", "s", "1")
            a = sim.audit(f, spec)
            self.assertTrue(a["pass_"], a["fails"])
            leave = [q for q in planned["programs"] if q["label"] == "Leave"][0]
            segs, spec = W.build(leave, planned)
            zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
            self.assertAlmostEqual(float(zs.min()), -0.46, places=3)
            f = os.path.join(d, "leave.nc")
            PG.write(f, segs, "TEST", "leave", "leave", leave["tool"], "a", "d", "s", "1")
            a = sim.audit(f, spec)
            self.assertTrue(a["pass_"], a["fails"])
        finally:
            cleanup(d)

    def test_a_profile_rough_past_the_floor_stops_at_the_bit(self):
        import json
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            res = 0.02
            n = 80
            yy, xx = np.mgrid[0:n, 0:n]
            R = np.hypot((xx - 40) * res, (yy - 40) * res)
            Z = np.where(R < 0.35, -0.02, np.where(R < 0.55, -0.02 - 0.38 * (R - 0.35) / 0.20, -0.40))
            hm = os.path.join(d, "boss.npy")
            np.save(hm, Z.astype(np.float32))
            with open(os.path.join(d, "boss.json"), "w", encoding="utf-8") as f:
                json.dump({"res_in": res, "absolute": True}, f)
            c.vector_new("Ring", 2.2, 2.2, 0.75, date="10-26-2026")
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Ring", "profile3d", [], label="Past", file=hm, x=0.3, y=0.3,
                                cut_depth=0.49, tool=7, rough_tool=4, allowance=-0.015)
            self.assertIn("flute", str(cm.exception))
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Ring", "profile3d", [], label="Drop", file=hm, x=0.3, y=0.3,
                                cut_depth=0.49, tool=7, rough_tool=4, z_offset=-0.02)
            self.assertIn("flute", str(cm.exception))
            c.vector_add_op("Ring", "profile3d", [], label="Under", file=hm, x=0.3, y=0.3,
                            cut_depth=0.40, tool=7, rough_tool=4, allowance=-0.015)
            c.vector_add_op("Ring", "profile3d", [], label="Leave", file=hm, x=0.3, y=0.3,
                            cut_depth=0.49, tool=7, rough_tool=4, allowance=0.02)
            c.vector_add_op("Ring", "profile3d", [], label="Reached", file=hm, x=0.3, y=0.3,
                            cut_depth=0.49, tool=7, rough_tool=6, allowance=-0.015)
            planned = W.plan(c, "Ring")["setups"][0]

            def low(label):
                p = [q for q in planned["programs"] if q["label"] == f"{label} Rough"][0]
                segs, spec = W.build(p, planned)
                zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
                path = os.path.join(d, label + ".nc")
                PG.write(path, segs, "TEST", label, label, p["tool"], "a", "d", "s", "1")
                a = sim.audit(path, spec)
                self.assertTrue(a["pass_"], a["fails"])
                return float(zs.min())

            self.assertAlmostEqual(low("Under"), -0.415, places=3)
            self.assertGreater(low("Leave"), -0.49)
            self.assertAlmostEqual(low("Reached"), -0.505, places=3)
        finally:
            cleanup(d)

    def test_a_surface_past_the_flute_stops_at_the_bit(self):
        import json
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)

            def save(name, z):
                path = os.path.join(d, name)
                n = int(round(1.6 / 0.02)) + 1
                np.save(path, np.full((n, n), z, np.float32))
                with open(os.path.splitext(path)[0] + ".json", "w") as f:
                    json.dump({"absolute": True, "res_in": 0.02}, f)
                return path

            ball = save("ball.npy", -1.20)
            near = save("near.npy", -1.11)
            okf = save("okf.npy", -1.00)
            rough = save("rough.npy", -0.55)
            shallow = save("shallow.npy", -0.40)
            c.vector_new("Skin", 8, 6, "2", date="10-26-2026")
            c.vector_add_shape("Skin", "rect", id="box", x0=1.3, y0=1.3, x1=2.2, y1=2.2)
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Skin", "parallel", ["box"], file=ball, x=1, y=1, tool=7, stepover=0.12, label="Deep")
            self.assertIn("flute", str(cm.exception))
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Skin", "parallel", ["box"], file=near, x=1, y=1, tool=7, stepover=0.12,
                                z_offset=-0.02, label="Drop")
            self.assertIn("flute", str(cm.exception))
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Skin", "zlevel", ["box"], file=rough, x=1, y=1, tool=4, stepover=0.4, label="Rough")
            self.assertIn("flute", str(cm.exception))
            c.vector_add_op("Skin", "parallel", ["box"], file=okf, x=1, y=1, tool=7, stepover=0.12,
                            z_offset=-0.02, label="Under")
            c.vector_add_op("Skin", "zlevel", ["box"], file=shallow, x=1, y=1, tool=4, stepover=0.4, label="Clear")
            c.vector_add_op("Skin", "parallel", ["box"], file=ball, x=1, y=1, tool=29, stepover=0.12, label="Neck")
            c.vector_add_op("Skin", "zlevel", ["box"], file=rough, x=1, y=1, tool=4, stepover=0.4,
                            allowance=0.10, label="Held")
            planned = W.plan(c, "Skin")["setups"][0]

            def low(label):
                p = [q for q in planned["programs"] if q["label"] == label][0]
                segs, spec = W.build(p, planned)
                zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
                path = os.path.join(d, label + ".nc")
                PG.write(path, segs, "TEST", label, label, p["tool"], "a", "d", "s", "1")
                a = sim.audit(path, spec)
                self.assertTrue(a["pass_"], a["fails"])
                return float(zs.min())

            self.assertAlmostEqual(low("Under"), -1.02, places=3)
            self.assertAlmostEqual(low("Clear"), -0.38, places=3)
            self.assertAlmostEqual(low("Neck"), -1.20, places=3)
            self.assertAlmostEqual(low("Held"), -0.45, places=3)
        finally:
            cleanup(d)

    def test_a_relief_floor_past_the_flute_stops_at_the_bit(self):
        import json
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            res = 0.04
            n = 40

            def save(name, z):
                path = os.path.join(d, name)
                np.save(path, np.full((n, n), z, np.float32))
                with open(os.path.splitext(path)[0] + ".json", "w", encoding="utf-8") as f:
                    json.dump({"absolute": True, "res_in": res}, f)
                return path

            deep = save("deep.npy", -1.20)
            near = save("near.npy", -1.11)
            okf = save("ok.npy", -1.00)
            shallow = save("shallow.npy", -0.40)
            c.vector_new("Carve", 8, 6, "2", date="10-26-2026")
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Carve", "relief", [], file=deep, x=1, y=1, tool=7, rough_tool=2,
                                stepover=0.08, label="Deep")
            self.assertIn("flute", str(cm.exception))
            with self.assertRaises(ValueError) as cm:
                c.vector_add_op("Carve", "relief", [], file=near, x=1, y=1, tool=7, rough_tool=2,
                                stepover=0.08, z_offset=-0.02, label="Drop")
            self.assertIn("flute", str(cm.exception))
            c.vector_add_op("Carve", "relief", [], file=okf, x=1, y=1, tool=7, rough_tool=2,
                            stepover=0.08, label="Under")
            c.vector_add_op("Carve", "relief", [], file=okf, x=1, y=1, tool=7, rough_tool=2,
                            stepover=0.08, z_offset=-0.02, label="Lower")
            c.vector_add_op("Carve", "relief", [], file=shallow, x=1, y=1, tool=7, rough_tool=2,
                            stepover=0.08, label="Shallow")
            c.vector_add_op("Carve", "relief", [], file=deep, x=1, y=1, tool=29, rough_tool=1,
                            stepover=0.12, label="Neck")
            planned = W.plan(c, "Carve")["setups"][0]

            def low(label):
                p = [q for q in planned["programs"] if q["label"] == label][0]
                segs, spec = W.build(p, planned)
                zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
                path = os.path.join(d, label + ".nc")
                PG.write(path, segs, "TEST", label, label, p["tool"], "a", "d", "s", "1")
                a = sim.audit(path, spec)
                self.assertTrue(a["pass_"], a["fails"])
                return float(zs.min())

            self.assertAlmostEqual(low("Under"), -1.00, places=3)
            self.assertAlmostEqual(low("Lower"), -1.02, places=3)
            self.assertAlmostEqual(low("Shallow"), -0.40, places=3)
            self.assertAlmostEqual(low("Neck"), -1.20, places=3)
        finally:
            cleanup(d)

    def test_a_dovetail_bit_tail_past_the_flute_stops_at_the_bit(self):
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)

            def tails(name, pin, zoff=None):
                c.dovetail_joint(name, 4, 0.5, pin, kind="through", method="dovetail_bit", count=1, date="10-27-2026")
                doc = f"{name} Tails"
                if zoff is not None:
                    rec = c.store.recipe(doc)
                    rec["ops"][0]["z_offset"] = zoff
                    c.store.save_recipe(doc, rec)
                return doc

            for name, pin, zoff in (("Deep", 0.48, -0.03), ("Past", 0.40, -0.12)):
                doc = tails(name, pin, zoff)
                with self.assertRaises(ValueError) as cm:
                    W.plan(c, doc)
                self.assertIn("flute", str(cm.exception))

            def tip(doc):
                planned = W.plan(c, doc)["setups"][0]
                out = {}
                for p in planned["programs"]:
                    segs, spec = W.build(p, planned)
                    zs = np.concatenate([np.asarray(g["pts"])[:, 2] for g in segs])
                    path = os.path.join(d, p["id"].replace("/", "_") + ".nc")
                    PG.write(path, segs, "TEST", p["label"], p["label"], p["tool"], "a", "d", "s", "1")
                    a = sim.audit(path, spec)
                    self.assertTrue(a["pass_"], (doc, p["label"], a["fails"]))
                    out[p["tool"]] = float(zs.min())
                return out

            full = tip(tails("Full", 0.48))
            lower = tip(tails("Lower", 0.48, -0.01))
            lift = tip(tails("Lift", 0.48, 0.02))
            short = tip(tails("Short", 0.375, -0.05))
            self.assertAlmostEqual(full[10], -0.48, places=3)
            self.assertAlmostEqual(full[2], -0.48, places=3)
            self.assertAlmostEqual(lower[10], -0.49, places=3)
            self.assertAlmostEqual(lift[10], -0.46, places=3)
            self.assertAlmostEqual(short[10], -0.425, places=3)
        finally:
            cleanup(d)

    def test_a_board_beside_the_cut_stops_at_the_flute(self):
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)

            def board(name, step_x, high):
                xs = np.arange(1.6, 5.41, 0.04)
                ys = np.arange(1.6, 5.41, 0.04)
                path = os.path.join(d, name + ".xyz")
                with open(path, "w", encoding="ascii") as f:
                    for y in ys:
                        for x in xs:
                            z = high if x >= step_x else 0.0
                            f.write(f"{x:.3f} {y:.3f} {z:.3f}\n")
                c.vector_new(name, 3, 3, "1", date="10-27-2026")
                c.vector_surface(name, path)
                c.vector_add_shape(name, "vectors", id="line",
                                   vectors=[dict(closed=False, pts=[[0.5, 1.0], [0.5, 2.0]])])
                c.vector_add_op(name, "profile", ["line"], tool=4, depth=0.30, side="on", label="Line")
                return W.plan(c, name)["setups"][0]["programs"][0]["id"]

            with self.assertRaises(ValueError) as cm:
                W.generate(c, "Wall", board("Wall", 2.54, 0.80))
            self.assertIn("flute", str(cm.exception))
            low = W.generate(c, "Low", board("Low", 2.54, 0.10))
            far = W.generate(c, "Far", board("Far", 3.20, 0.80))
            self.assertTrue(low["pass_"], low.get("fails"))
            self.assertTrue(far["pass_"], far.get("fails"))
        finally:
            cleanup(d)

    def test_a_hop_across_a_ridge_stops_at_the_flute(self):
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)

            def board(name, high):
                xs = np.arange(1.6, 5.41, 0.04)
                ys = np.arange(1.6, 5.41, 0.04)
                path = os.path.join(d, name + ".xyz")
                with open(path, "w", encoding="ascii") as f:
                    for y in ys:
                        for x in xs:
                            z = high if 2.70 <= x <= 2.90 else 0.0
                            f.write(f"{x:.3f} {y:.3f} {z:.3f}\n")
                c.vector_new(name, 3, 3, "1", date="10-27-2026")
                c.vector_surface(name, path)
                c.vector_add_shape(name, "vectors", id="lines", vectors=[
                    dict(closed=False, pts=[[0.5, 1.0], [0.5, 2.0]]),
                    dict(closed=False, pts=[[1.1, 1.0], [1.1, 2.0]]),
                ])
                c.vector_add_op(name, "profile", ["lines"], tool=4, depth=0.30, side="on", label="Lines")
                return W.plan(c, name)["setups"][0]["programs"][0]["id"]

            with self.assertRaises(ValueError) as cm:
                W.generate(c, "Ridge", board("Ridge", 0.80))
            self.assertIn("flute", str(cm.exception))
            low = W.generate(c, "LowRidge", board("LowRidge", 0.10))
            self.assertTrue(low["pass_"], low.get("fails"))
        finally:
            cleanup(d)

    def test_a_span_across_a_step_stops_at_the_flute(self):
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)

            def board(name, high):
                xs = np.arange(1.6, 5.41, 0.04)
                ys = np.arange(1.6, 5.41, 0.04)
                path = os.path.join(d, name + ".xyz")
                with open(path, "w", encoding="ascii") as f:
                    for y in ys:
                        for x in xs:
                            z = high if 2.72 <= x <= 3.02 else 0.0
                            f.write(f"{x:.3f} {y:.3f} {z:.3f}\n")
                c.vector_new(name, 3, 3, "1", date="10-27-2026")
                c.vector_surface(name, path)
                c.vector_add_shape(name, "vectors", id="line", vectors=[
                    dict(closed=False, pts=[[0.2, 1.0], [2.8, 1.0]]),
                ])
                c.vector_add_op(name, "profile", ["line"], tool=4, depth=0.30, side="on", label="Line")
                return W.plan(c, name)["setups"][0]["programs"][0]["id"]

            with self.assertRaises(ValueError) as cm:
                W.generate(c, "Span", board("Span", 0.80))
            self.assertIn("flute", str(cm.exception))
            low = W.generate(c, "LowSpan", board("LowSpan", 0.10))
            self.assertTrue(low["pass_"], low.get("fails"))
        finally:
            cleanup(d)


class Workspace(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng, cls.d = temp_engine()
        c = Cozy("Rowan", cls.eng)
        D = "Mini Sign"
        c.vector_new(D, 7, 4, 0.75, date="10-17-2026")
        c.vector_add_text(D, "HI", height=1.0, x=3.5, y=1.5, font="arial bold", align="center", id="title")
        c.vector_add_shape(D, "rect", id="outline", x0=0.5, y0=0.5, x1=6.5, y1=3.5, r=0.5)
        c.vector_holddown(D, "screws", [[0.25, 0.25], [6.75, 3.75]], r=0.15)
        c.vector_add_op(D, "vcarve", ["title"], label="Letters")
        c.vector_add_op(D, "profile", ["outline"], label="Cutout")
        cls.c, cls.D = c, D

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.d)

    def test_1_tree_has_why_and_yellow(self):
        t = self.c.vector_tree(self.D)
        progs = [q for s in t["setups"] for q in s["programs"]]
        self.assertEqual([q["light"] for q in progs], ["yellow"] * len(progs))
        cut = progs[-1]
        self.assertEqual(cut["tool"], 5)
        self.assertIn("compression", cut["why"]["tool"])
        self.assertEqual(cut["settings"]["depth"], 0.785)
        # cam.date is the job record (the date passed to vector_new). The file name is the day the program is generated.
        self.assertEqual(self.c.store.recipe(self.D)["cam"]["date"], "10-17-2026")
        self.assertEqual(t["date"], rundate.job_date())                # DATE-1b: the engine's one date source (pin / run / today)
        self.assertTrue(all(q["file"].startswith(f"{t['date']} Mini Sign") for q in progs))

    def test_2_one_piece_at_a_time(self):
        t = self.c.vector_tree(self.D)
        last = [q for s in t["setups"] for q in s["programs"]][-1]["id"]
        with self.assertRaises(RuntimeError):
            self.c.vector_generate(self.D, last)

    def test_3_generate_all_green_then_override_turns_yellow(self):
        r = self.c.wait(self.c.vector_generate(self.D), 900)
        self.assertEqual(r["status"], "done", r.get("error"))
        t = self.c.vector_tree(self.D)
        self.assertTrue(t["all_green"], [(q["id"], q["status"]) for s in t["setups"] for q in s["programs"]])
        self.c.vector_set(self.D, "op2", "feed", 90)
        t = self.c.vector_tree(self.D)
        cut = [q for s in t["setups"] for q in s["programs"]][-1]
        self.assertEqual(cut["light"], "yellow")
        self.assertIn("Joe's choice", cut["why"]["feed"]) if self.c.caller == "Joe" else self.assertIn("choice: 90", cut["why"]["feed"])
        with self.assertRaises(RuntimeError):
            self.c.vector_publish(self.D, os.path.join(self.d, "out", "NC"))      # not all green -> nothing published
        r = self.c.wait(self.c.vector_generate(self.D), 900)
        self.assertEqual(r["status"], "done", r.get("error"))
        man = self.c.vector_publish(self.D, os.path.join(self.d, "out", "NC"))
        self.assertEqual(len(man["programs"]), len([q for s in t["setups"] for q in s["programs"]]))
        self.assertTrue(os.path.exists(os.path.join(self.d, "out", "READ FIRST.md")))
        q = self.c.quote(self.D)
        self.assertGreater(q["total_h"], 0)
        self.assertIn("18-hour shop days", q["sentence"])

    def test_4_bad_choices_refused(self):
        with self.assertRaises(ValueError):
            self.c.vector_set(self.D, "op1", "tool", 101)            # not postable on the Masso
        with self.assertRaises(ValueError):
            self.c.vector_set(self.D, "op2", "tool", 25)             # a V-bit cannot cut the profile
        with self.assertRaises(ValueError):
            self.c.vector_set(self.D, "op2", "feed", 9999)


if __name__ == "__main__":
    unittest.main()
