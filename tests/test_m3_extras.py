"""M3 VCarve extras (plan 7b): chamfer, fluting, prism, texture, rest machining, moulding, V-inlay, dogbones, two-sided - each one written as
a real program and passed through our own audit (CozyCheck runs in test_m3_vector's workspace test and the overnight extras run)."""
import math
import os
import tempfile
import unittest

import numpy as np

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.vector import extras as X
from cozy.vector import geom as G
from cozy.vector import program as PG
from cozy.vector import sim
from cozy.vector import text as TX

STOCK = (0, 0, 12, 8, 0.75)


def _audit(segs, tool, spec):
    d = tempfile.mkdtemp()
    f = os.path.join(d, "t.nc")
    PG.write(f, segs, "TEST", "t", "t", tool, "a", "d", "s", "1")
    return sim.audit(f, dict(spec, stock=STOCK, tool=tool))


class Extras(unittest.TestCase):
    R = G.Polygon(G.rect(2, 2, 7, 5, r=0.3)["pts"])

    def test_chamfer(self):
        segs, dep = X.chamfer(self.R, 25, 0.0625, 0.125, 60, 20)
        self.assertAlmostEqual(dep, 0.0625, 9)                         # 90 deg bit: depth = width
        a = _audit(segs, 25, dict(kind="band", zone=self.R.boundary.buffer(0.0655), depth=dep))
        self.assertTrue(a["pass_"], a["fails"])

    def test_fluting_ramps_both_ends(self):
        segs = X.fluting([G.LineString([(2, 6), (9, 6)])], 7, 0.125, 0.75, 0.125, 90, 25)
        z = segs[0]["pts"][:, 2]
        self.assertAlmostEqual(z[0], 0.0, 9)
        self.assertAlmostEqual(z[-1], 0.0, 9)
        self.assertAlmostEqual(z.min(), -0.125, 9)
        a = _audit(segs, 7, dict(kind="band", zone=G.LineString([(2, 6), (9, 6)]).buffer(0.128), depth=0.125))
        self.assertTrue(a["pass_"], a["fails"])

    def test_prism_is_a_full_v(self):
        reg = G.regions(TX.outline("A", "arial bold", 1.5, 3, 2)["vectors"])
        segs = X.prism(reg, 25, 0.3, 0.125, 60, 20)
        a = _audit(segs, 25, dict(kind="vcarve", region=reg, max_depth=0.3, uncut_limit_pct=4.0))
        self.assertTrue(a["pass_"], a["fails"])

    def test_prism_flats_a_wide_shape(self):
        # wider than the cone at this depth: the middle has to sit flat, the same rule a V-carve uses
        reg = G.Polygon([(2.5, 2.2), (4.2, 2.2), (4.2, 3.6), (2.5, 3.6)])
        segs = X.prism(reg, 25, 0.125, 0.125, 40, 12)
        a = _audit(segs, 25, dict(kind="vcarve", region=reg, max_depth=0.125, uncut_limit_pct=4.0))
        self.assertTrue(a["pass_"], a["fails"])

    def test_texture_repeats_with_its_seed(self):
        a = X.texture(self.R, 25, 0.04, 0.15, 60, 20, seed=3)
        b = X.texture(self.R, 25, 0.04, 0.15, 60, 20, seed=3)
        c = X.texture(self.R, 25, 0.04, 0.15, 60, 20, seed=4)
        self.assertTrue(all(np.array_equal(p["pts"], q["pts"]) for p, q in zip(a, b)))
        self.assertFalse(len(a) == len(c) and all(np.array_equal(p["pts"], q["pts"]) for p, q in zip(a, c)))
        r = _audit(a, 25, dict(kind="band", zone=self.R.buffer(0.003), depth=0.04))
        self.assertTrue(r["pass_"], r["fails"])

    def test_rest_reaches_the_corners(self):
        sq = G.Polygon([(2, 2), (6, 2), (6, 5), (2, 5)])
        segs = X.rest(sq, 5, 4, 0.25, 0.0625, 50, 15)
        self.assertTrue(segs)
        P = np.vstack([s["pts"][:, :2] for s in segs])
        d = np.hypot(P[:, 0] - 2, P[:, 1] - 2).min()
        self.assertLess(d, 0.0625 * math.sqrt(2) + 0.01)               # the 1/8 bit gets into the corner the 1/4 left round
        self.assertTrue(all(sq.buffer(1e-6).contains(G.Point(*p)) for p in P[::7]))

    def test_moulding_follows_the_profile(self):
        u = np.linspace(0, 0.5, 51)
        cove = [[float(a), -float(np.sqrt(max(0.0, 0.25 ** 2 - (a - 0.25) ** 2)))] for a in u]      # a round cove r 1/4: the 1/4 ball reaches its bottom
        segs, dep = X.moulding([(1, 6), (10, 6)], cove, 7, 0.03, 90, 25)
        self.assertAlmostEqual(dep, 0.25, 2)
        v_segs, v_dep = X.moulding([(1, 6), (10, 6)], [[0, 0], [0.25, -0.12], [0.5, 0]], 7, 0.03, 90, 25)
        self.assertLess(v_dep, 0.12)                                   # ... but not the bottom of a sharp V (the ball rides on its sides)
        a = _audit(segs, 7, dict(kind="band", zone=G.LineString([(1, 6), (10, 6)]).buffer(0.5 + 0.135), depth=dep))
        self.assertTrue(a["pass_"], a["fails"])

    def test_moulding_profile_string_is_the_pairs_the_window_asks_for(self):
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.mfg_setup("Cove", w="12", h="4", t="0.75", x=2, y=3, holddown="vacudogs")
            c.mfg_geometry("Cove", "rail", [dict(closed=False, pts=[[1, 2], [10, 2]])])
            c.mfg_op("Cove", "moulding", ["rail"], label="Cove",
                     params=dict(profile="0, 0; 1/4, -1/8; 1/2, 0", step_across=0.04))
            pl = W.plan(c, "Cove")
            p = pl["setups"][0]["programs"][0]
            self.assertEqual(p["eff"]["profile"], [[0.0, 0.0], [0.25, -0.125], [0.5, 0.0]])
            segs, spec = W.build(p, pl["setups"][0])
            td = tempfile.mkdtemp()
            f = os.path.join(td, "cove.nc")
            PG.write(f, segs, "TEST", "cove", "cove", p["tool"], "a", "d", "s", "1")
            a = sim.audit(f, spec)
            self.assertTrue(a["pass_"], a["fails"])
            self.assertGreater(len(segs), 0)
            c.mfg_setup("ListCove", w="12", h="4", t="0.75", x=2, y=3, holddown="vacudogs")
            c.mfg_geometry("ListCove", "rail", [dict(closed=False, pts=[[1, 2], [10, 2]])])
            c.mfg_op("ListCove", "moulding", ["rail"],
                     params=dict(profile=[[0, 0], [0.25, -0.125], [0.5, 0]], step_across=0.04))
            listed = W.plan(c, "ListCove")["setups"][0]["programs"][0]
            self.assertEqual(listed["eff"]["profile"], [[0.0, 0.0], [0.25, -0.125], [0.5, 0.0]])
            c.mfg_setup("BadCove", w="12", h="4", t="0.75", x=2, y=3, holddown="vacudogs")
            c.mfg_geometry("BadCove", "rail", [dict(closed=False, pts=[[1, 2], [10, 2]])])
            with self.assertRaises(ValueError) as cm:
                c.mfg_op("BadCove", "moulding", ["rail"], params=dict(profile="0, 0; 1"))
            self.assertNotIn("could not convert", str(cm.exception))
            self.assertIn("profile", str(cm.exception).lower())
            c.mfg_setup("BackCove", w="12", h="4", t="0.75", x=2, y=3, holddown="vacudogs")
            c.mfg_geometry("BackCove", "rail", [dict(closed=False, pts=[[1, 2], [10, 2]])])
            c.mfg_op("BackCove", "moulding", ["rail"],
                     params=dict(profile="1/2, 0; 1/4, -1/8; 0, 0", step_across=0.04))
            back = W.plan(c, "BackCove")["setups"][0]["programs"][0]
            self.assertEqual(back["eff"]["profile"], [[0.0, 0.0], [0.25, -0.125], [0.5, 0.0]])
            segs, _spec = W.build(back, W.plan(c, "BackCove")["setups"][0])
            self.assertGreater(len(segs), 0)
            c.mfg_setup("SameU", w="12", h="4", t="0.75", x=2, y=3, holddown="vacudogs")
            c.mfg_geometry("SameU", "rail", [dict(closed=False, pts=[[1, 2], [10, 2]])])
            with self.assertRaises(ValueError) as cm:
                c.mfg_op("SameU", "moulding", ["rail"], params=dict(profile="0, 0; 0, -1/8; 1/2, 0"))
            self.assertIn("further across", str(cm.exception))
        finally:
            cleanup(d)

    def test_a_pocket_depth_typed_as_a_fraction_is_that_deep(self):
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.mfg_setup("Frac", w="10", h="6", t="0.75", x=2, y=3, holddown="vacudogs")
            c.mfg_geometry("Frac", "box", [dict(closed=True, pts=[[2, 2], [6, 2], [6, 4], [2, 4]])])
            c.mfg_op("Frac", "pocket", ["box"], params=dict(depth="1/4"))
            pl = W.plan(c, "Frac")
            p = pl["setups"][0]["programs"][0]
            self.assertEqual(p["eff"]["depth"], 0.25)
            segs, spec = W.build(p, pl["setups"][0])
            td = tempfile.mkdtemp()
            f = os.path.join(td, "pocket.nc")
            PG.write(f, segs, "TEST", "pocket", "pocket", p["tool"], "a", "d", "s", "1")
            a = sim.audit(f, spec)
            self.assertTrue(a["pass_"], a["fails"])
            self.assertAlmostEqual(a["lowest_z"], -0.25, places=3)
            c.mfg_geometry("Frac", "dado", [dict(closed=True, pts=[[2, 1.5], [8, 1.5], [8, 2], [2, 2]])])
            c.mfg_op("Frac", "dado", ["dado"], params=dict(depth="3/8"))
            dado = [q for s in W.plan(c, "Frac")["setups"] for q in s["programs"] if q["kind"] == "dado"][0]
            self.assertEqual(dado["eff"]["depth"], 0.375)
            c.mfg_geometry("Frac", "slot", [dict(closed=False, pts=[[2, 4.5], [8, 4.5]])])
            c.mfg_op("Frac", "slot", ["slot"], params=dict(depth="1/4", width="1/2"))
            slot = [q for s in W.plan(c, "Frac")["setups"] for q in s["programs"] if q["kind"] == "slot"][0]
            self.assertEqual(slot["eff"]["depth"], 0.25)
            self.assertEqual(slot["eff"]["width"], 0.5)
            c.mfg_geometry("Frac", "line", [dict(closed=False, pts=[[2, 5], [8, 5]])])
            c.mfg_op("Frac", "engrave", ["line"], params=dict(depth="1/16"))
            engv = [q for s in W.plan(c, "Frac")["setups"] for q in s["programs"] if q["kind"] == "engrave"][0]
            self.assertEqual(engv["eff"]["depth"], 0.0625)
            hm = os.path.join(tempfile.mkdtemp(), "hm.npy")
            np.save(hm, np.full((8, 12), 0.1))
            c.vector_add_op("Frac", "relief", [], file=hm, depth="1/4", x="1", y="1/2", allowance="1/32")
            rel = [q for s in W.plan(c, "Frac")["setups"] for q in s["programs"] if q["kind"] == "relief"][0]
            self.assertEqual(rel["eff"]["depth"], 0.25)
            self.assertEqual(rel["eff"]["x"], 1.0)
            self.assertEqual(rel["eff"]["y"], 0.5)
            self.assertEqual(rel["eff"]["allowance"], 0.03125)
            self.assertAlmostEqual(rel["eff"]["max_depth"], 0.25, places=4)
        finally:
            cleanup(d)

    def test_allowance_ramp_start_and_picture_place_keep_a_typed_fraction(self):
        from PIL import Image
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.mfg_setup("Frac2", w="10", h="6", t="0.75", x=2, y=3, holddown="vacudogs")
            c.mfg_geometry("Frac2", "box", [dict(closed=True, pts=[[2, 2], [6, 2], [6, 4], [2, 4]])])
            c.mfg_op("Frac2", "profile", ["box"], params=dict(depth="1/4", allowance="1/32", last_pass="1/64", side="outside"))
            c.mfg_geometry("Frac2", "pock", [dict(closed=True, pts=[[2.5, 2.5], [5, 2.5], [5, 3.5], [2.5, 3.5]])])
            c.mfg_op("Frac2", "pocket", ["pock"], params=dict(depth="1/4", ramp="1/2", depth_per_pass="1/8"))
            c.mfg_geometry("Frac2", "title", [dict(closed=True, pts=[[3, 3], [4, 3], [3.5, 3.8]])])
            c.mfg_op("Frac2", "vcarve", ["title"], params=dict(start_depth="1/16", max_depth="1/8"))
            c.mfg_geometry("Frac2", "field", [dict(closed=True, pts=[[1, 1], [8, 1], [8, 5], [1, 5]])])
            c.mfg_op("Frac2", "texture", ["field"], params=dict(depth="1/16", spacing="3/16"))
            c.mfg_geometry("Frac2", "win", [dict(closed=True, pts=[[7, 1.2], [9, 1.2], [9, 3], [7, 3]])])
            c.mfg_op("Frac2", "clear", ["win"], params=dict(depth="3/8"))
            pic = os.path.join(d, "dot.png")
            Image.new("L", (4, 4), 0).save(pic)
            c.mfg_op("Frac2", "photo_vcarve", [], params=dict(file=pic, x="1/2", y="1/4", width="2",
                                                             max_depth="1/16", spacing="1/8", min_depth="1/64"))
            c.mfg_op("Frac2", "halftone", [], params=dict(file=pic, x="1/2", y="1/4", width="1-1/2",
                                                      spacing="1/8", min_radius="1/64"))
            by = {}
            for q in W.plan(c, "Frac2")["setups"][0]["programs"]:
                by.setdefault(q["kind"], q)
            self.assertEqual(by["profile"]["eff"]["allowance"], 0.03125)
            self.assertEqual(by["profile"]["eff"]["last_pass"], 0.015625)
            self.assertEqual(by["pocket"]["eff"]["ramp"], 0.5)
            self.assertEqual(by["pocket"]["eff"]["depth_per_pass"], 0.125)
            self.assertEqual(by["vcarve"]["eff"]["start_depth"], 0.0625)
            self.assertEqual(by["texture"]["eff"]["spacing"], 0.1875)
            self.assertEqual(by["texture"]["eff"]["depth"], 0.0625)
            self.assertEqual(by["clear"]["eff"]["depth"], 0.375)
            self.assertEqual(by["photo_vcarve"]["eff"]["x"], 0.5)
            self.assertEqual(by["photo_vcarve"]["eff"]["y"], 0.25)
            self.assertEqual(by["photo_vcarve"]["eff"]["width"], 2.0)
            self.assertEqual(by["photo_vcarve"]["eff"]["max_depth"], 0.0625)
            self.assertEqual(by["photo_vcarve"]["eff"]["spacing"], 0.125)
            self.assertEqual(by["photo_vcarve"]["eff"]["min_depth"], 0.015625)
            self.assertEqual(by["halftone"]["eff"]["x"], 0.5)
            self.assertEqual(by["halftone"]["eff"]["y"], 0.25)
            self.assertEqual(by["halftone"]["eff"]["width"], 1.5)
            self.assertEqual(by["halftone"]["eff"]["spacing"], 0.125)
            self.assertEqual(by["halftone"]["eff"]["min_radius"], 0.015625)
            c.vector_new_rotary("TwistFrac", 2.5, 8.0)
            c.vector_add_op("TwistFrac", "turned", [], label="Round", profile=[[0.5, 1.0], [7.5, 1.0]],
                            allowance="1/32", stepover="1/16")
            c.vector_add_op("TwistFrac", "twist", [], label="Twist", x0="1-1/2", x1="6-1/2", starts=2,
                            pitch="2", hand="right", width="1/2", depth="1/5", r0="1", fade="1/2")
            turned = [q for s in W.plan(c, "TwistFrac")["setups"] for q in s["programs"] if q["kind"] == "turned"][0]
            self.assertEqual(turned["eff"]["allowance"], 0.03125)
            self.assertEqual(turned["eff"]["stepover"], 0.0625)
            tw = [q for s in W.plan(c, "TwistFrac")["setups"] for q in s["programs"] if q["kind"] == "twist"][0]
            self.assertEqual(tw["eff"]["x0"], 1.5)
            self.assertEqual(tw["eff"]["x1"], 6.5)
            self.assertEqual(tw["eff"]["width"], 0.5)
            self.assertEqual(tw["eff"]["depth"], 0.2)
            self.assertEqual(tw["eff"]["pitch"], 2.0)
            self.assertEqual(tw["eff"]["r0"], 1.0)
            self.assertEqual(tw["eff"]["fade"], 0.5)
        finally:
            cleanup(d)

    def test_a_lead_and_a_z_offset_typed_as_fractions_stay_those_sizes(self):
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.mfg_setup("Lead", w="10", h="6", t="0.75", x=2, y=3, holddown="vacudogs")
            c.mfg_geometry("Lead", "box", [dict(closed=True, pts=[[3, 2], [7, 2], [7, 4], [3, 4]])])
            c.mfg_op("Lead", "profile", ["box"], params=dict(depth="1/4", side="outside", lead_in="1/4", lead_out="3/8", z_offset="1/16"))
            pl = W.plan(c, "Lead")
            p = pl["setups"][0]["programs"][0]
            self.assertEqual(p["dress"]["lead_in"], 0.25)
            self.assertEqual(p["dress"]["lead_out"], 0.375)
            self.assertEqual(p["dress"]["z_offset"], 0.0625)
            segs, _spec = W.build(p, pl["setups"][0])
            self.assertGreater(len(segs), 0)
        finally:
            cleanup(d)

    def test_a_raster_spacing_typed_as_a_fraction_stays_that_far(self):
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.mfg_setup("Space", w="10", h="6", t="0.75", x=2, y=3, holddown="vacudogs")
            c.mfg_geometry("Space", "edge", [dict(closed=False, pts=[[1, 1], [8, 1]])])
            c.mfg_geometry("Space", "box", [dict(closed=True, pts=[[2, 2], [6, 2], [6, 4], [2, 4]])])
            c.mfg_op("Space", "moulding", ["edge"], params=dict(profile="0, 0; 1/4, -1/8; 1/2, 0", step_across="1/32"))
            c.mfg_op("Space", "texture", ["box"], params=dict(depth="1/16", spacing="3/16", min_depth="1/32"))
            hm = os.path.join(d, "hm.npy")
            np.save(hm, np.full((8, 12), 0.1))
            c.vector_add_op("Space", "relief", [], file=hm, depth="1/4", stepover="1/32",
                            detail_tool=8, detail_stepover="1/64", fine_tool=9, fine_stepover="1/64")
            c.mfg_setup("Pin", rotary=dict(dia="2", length="6"))
            c.mfg_op("Pin", "indexed", [], params=dict(holes="1-1/2, 0, 1/4", width="3/8"))
            by = {}
            for doc in ("Space", "Pin"):
                for s in W.plan(c, doc)["setups"]:
                    for p in s["programs"]:
                        by.setdefault(p["kind"], p)
            self.assertEqual(by["moulding"]["eff"]["step_across"], 0.03125)
            self.assertEqual(by["texture"]["eff"]["min_depth"], 0.03125)
            self.assertEqual(by["relief"]["eff"]["stepover"], 0.03125)
            self.assertEqual(by["relief"]["eff"]["detail_stepover"], 0.015625)
            self.assertEqual(by["relief"]["eff"]["fine_stepover"], 0.015625)
            self.assertEqual(by["indexed"]["eff"]["width"], 0.375)
            self.assertEqual(by["indexed"]["eff"]["holes"], [[1.5, 0.0, 0.25]])
            c.mfg_geometry("Space", "pock", [dict(closed=True, pts=[[2.2, 2.2], [4, 2.2], [4, 3.2], [2.2, 3.2]])])
            c.mfg_op("Space", "pocket", ["pock"], params=dict(depth="1/4"))
            c.mfg_geometry("Space", "line", [dict(closed=False, pts=[[2, 5], [7, 5]])])
            c.mfg_op("Space", "engrave", ["line"], params=dict(depth="1/16"))
            from cozy.addins import svg_export as SE
            items, _w, _h = SE.vector_job_items(c, "Space")
            deps = {i["name"]: i["depth"] for i in items}
            self.assertEqual(deps["pock"], 0.25)
            self.assertEqual(deps["line"], 0.0625)
        finally:
            cleanup(d)

    def test_inlay_male_is_mirrored_and_fits_the_cone(self):
        reg = G.regions(TX.outline("F", "arial bold", 1.0, 3, 3)["vectors"])
        r = X.inlay_regions(reg, 25, 0.08, 0.04, 0.02)
        self.assertAlmostEqual(r["male_depth"], 0.10, 9)
        cx = (reg.bounds[0] + reg.bounds[2]) / 2
        self.assertAlmostEqual(r["mirrored"].area, reg.area, 6)
        self.assertAlmostEqual(r["mirrored"].centroid.x, 2 * cx - reg.centroid.x, 6)   # the F reads backwards on the plug board
        with self.assertRaises(ValueError):
            X.inlay_regions(reg, 25, 0.1, 0.06, 0.02)                  # 0.14 deep: past the cone we know

    def test_dogbones(self):
        hole = G.Polygon([(2, 2), (4, 2), (4, 3), (2, 3)])
        dog = X.dogbones(hole, 0.25, "inside")
        reach = G.offset(G.offset(dog, -0.125), 0.125)
        self.assertTrue(reach.buffer(1e-3).contains(G.Point(2, 2)))     # a 1/4 bit now reaches the sharp corner
        part = G.Polygon([(2, 2), (6, 2), (6, 3), (3, 3), (3, 5), (2, 5)])     # an L: one inside corner at (3, 3)
        notched = X.dogbones(part, 0.25, "outside")
        self.assertLess(notched.area, part.area)


class TwoSided(unittest.TestCase):
    def test_bottom_ops_get_their_own_mirrored_setup(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new("T", 10, 6, 0.75, date="10-18-2026")
            c.vector_add_shape("T", "rect", id="a", x0=1, y0=1, x1=3, y1=2)
            c.vector_add_op("T", "pocket", ["a"], label="Top", depth=0.125)
            c.vector_add_op("T", "pocket", ["a"], label="Under", depth=0.125, face="bottom")
            t = c.vector_tree("T")
            self.assertEqual([s["id"] for s in t["setups"]], ["S-blank", "S-bottom"])
            self.assertIn("FLIP", t["setups"][1]["setup"])
            from cozy.vector import workspace as W
            pl = W.plan(c, "T")
            xs = np.asarray(pl["setups"][1]["programs"][0]["vectors"][0]["pts"])[:, 0]
            self.assertAlmostEqual(xs.min(), 2 + 10 - 3, 6)              # mirrored about the blank centre (x 2 .. 12)
            self.assertAlmostEqual(xs.max(), 2 + 10 - 1, 6)
        finally:
            cleanup(d)


class ReliefOp(unittest.TestCase):
    def test_relief_rough_and_finish_go_green(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            hm = os.path.join(d, "dome.npy")
            c.relief_tool("spin", hm, profile=[[0, .15], [0.6, .1], [1.0, 0.0]], center=[0, 0], res=0.01)
            c.vector_new("R", 4, 4, 0.75, date="10-18-2026")
            c.vector_add_op("R", "relief", [], label="Dome", file=hm, x=0.98, y=0.98, depth=0.15)
            ids = [q["id"] for s in c.vector_tree("R")["setups"] for q in s["programs"]]
            self.assertEqual(ids, ["op1/rough", "op1/main"])
            r = c.wait(c.vector_generate("R"), 1800)
            self.assertEqual(r["status"], "done", r.get("error"))
            t = c.vector_tree("R")
            self.assertTrue(t["all_green"], [(q["id"], q["status"]) for s in t["setups"] for q in s["programs"]])
        finally:
            cleanup(d)


class ChamferDrawing(unittest.TestCase):
    def test_a_chamfer_drawn_out_uses_the_bevel_it_will_cut(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.vector_new("Bevel", "8", "6", "3/4")
            c.vector_add_shape("Bevel", "rect", id="edge", x0=1, y0=1, x1=4, y1=3)
            c.vector_add_op("Bevel", "chamfer", ["edge"], label="Edge", width="1/8")
            from cozy.addins import svg_export as SE
            items, w, h = SE.vector_job_items(c, "Bevel")
            deps = {i["name"]: i["depth"] for i in items}
            self.assertAlmostEqual(deps["edge"], 0.125, places=6)
            self.assertEqual(w, 8.0)
            self.assertEqual(h, 6.0)
        finally:
            cleanup(d)


class RowFractions(unittest.TestCase):
    def test_a_list_of_fraction_rows_stays_those_sizes(self):
        from cozy.vector.cam_rotary_more import parse_rows
        holes = parse_rows([["1-1/2", "0", "1/4"]], 3, "holes")
        self.assertEqual(holes, [[1.5, 0.0, 0.25]])
        profile = parse_rows([["0", "0"], ["1/4", "-1/8"], ["1/2", "0"]], 2, "profile")
        self.assertEqual(profile[1], [0.25, -0.125])
        self.assertEqual(parse_rows([[1.5, 0, 0.25]], 3, "holes"), [[1.5, 0.0, 0.25]])


if __name__ == "__main__":
    unittest.main()
