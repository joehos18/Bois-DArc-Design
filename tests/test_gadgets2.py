"""Gadgets + add-ins batch 2 (10-19, plan 'Cozy CAD Gadgets + Add-ins Plan 10-19-2026'): the box maker, dovetail joints, halftone, probe
grid + carve to the surface, turned profile on the rotary, the texture options, gears with profile shift / root fillet / helix, Voronoi /
honeycomb / kerf patterns, parameter CSV, cut-list export, the sketch checker, the hardware library, OpenCAMLib. Geometry first (fast),
then jobs through the workspace (own audit + CozyCheck) to green."""
import json
import math
import os
import tempfile
import unittest

import numpy as np

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.vector import dovetails as DV
from cozy.vector import geom as G


class Dovetails(unittest.TestCase):
    def test_layout_and_fit(self):
        lay = DV.layout(4, 0.5)
        self.assertAlmostEqual(lay["angle"], math.degrees(math.atan(1 / 6)), 6)      # 1:6, the softwood slope
        self.assertAlmostEqual(lay["edge"] * 2 + lay["count"] * lay["tail_tip"] + (lay["count"] - 1) * lay["pin_narrow"], 4.0, 9)
        self.assertAlmostEqual(DV.check_fit(lay, 0.5), 0.004, 5)                       # the glue line each side, at every depth
        lay2 = DV.layout(4, 0.5 - 0.125)
        self.assertAlmostEqual(DV.check_fit(lay2, 0.5, "half_blind", 0.125), 0.004, 5)
        with self.assertRaises(ValueError):
            DV.layout(2, 0.5, count=4)                                                  # tails too thin at the baseline

    def test_tail_board_and_dovetail_bit(self):
        lay = DV.layout(4, 0.5)
        part, waste = DV.tail_board(10, 4, lay, ("start", "end"))
        self.assertTrue(part.is_valid)
        self.assertLess(part.area, 40.0)
        self.assertTrue(G.Polygon([(0, 0), (10, 0), (10, 4), (0, 4)]).contains(part))
        # a tail at the end is as wide as the layout says (half way along it)
        c = lay["centres"][0]
        seg = part.intersection(G.LineString([(0.25, c - 0.9), (0.25, c + 0.9)]))
        self.assertAlmostEqual(seg.length, lay["tail_tip"] - 2 * 0.25 * lay["tan"], 3)
        b = DV.layout(3, 0.375, method="dovetail_bit")
        self.assertEqual(b["angle"], 14.0)
        T2, T10 = DV.tails_dovetail_bit(b, 0.5)
        self.assertTrue(all(s["pts"][0, 2] < 0 for s in T2))                            # the slots go DOWN into the end grain
        self.assertTrue(all(abs(s["pts"][0, 2] + 0.375) < 1e-9 for s in T10))           # one pass at the baseline
        for s in T10:                                                                   # every T10 pass starts and ends in air
            self.assertLess(s["pts"][:, 1].min(), -0.25)
            self.assertGreater(s["pts"][:, 1].max(), 0.5 + 0.25)
        # the cone (r0 at the tip, 14 deg) makes the tail flank at every height: inner socket = one centred pass
        r_mouth = DV.DOVETAIL_BIT_R - 0.375 * math.tan(math.radians(14))
        self.assertAlmostEqual(2 * r_mouth, b["pin_narrow"], 9)


class Generators(unittest.TestCase):
    def test_halftone_dots(self):
        from cozy.vector import halftone as HT
        dark = np.zeros((50, 100))
        dark[:, 50:] = 1.0
        pts, s, H = HT.dots(dark, 0, 0, 4, 0.1, 45)
        r = np.array([p[2] for p in pts])
        x = np.array([p[0] for p in pts])
        self.assertTrue((r[x > 2.2] > 0.09).all() and (x[r > 0] > 1.7).all())          # black half: big dots; white half: none
        self.assertAlmostEqual(HT.depth_for(25, 0.1), 0.1, 9)                           # 90 deg V: depth = radius
        self.assertAlmostEqual(HT.max_radius_for(25), 0.125, 9)

    def test_probe_surface(self):
        from cozy.vector import probegrid as PR
        d = tempfile.mkdtemp()
        try:
            f = os.path.join(d, "p.probe")                                              # bCNC: 3 header lines, then x y z
            with open(f, "w") as fh:
                fh.write("0 4 5\n0 2 3\n-1 1 10\n")
                for y in (0, 1, 2):
                    for x in (0, 1, 2, 3, 4):
                        fh.write(f"{x} {y} {0.01 * x - 0.02 * y}\n")
            P, fmt = PR.read(f)
            self.assertEqual(fmt, "bcnc")
            s = PR.Surface(P)
            self.assertTrue(s.regular)
            self.assertAlmostEqual(float(s(2.5, 1.5)), 0.025 - 0.03, 9)                 # bilinear on a plane is exact
            with self.assertRaises(ValueError):
                s(6.0, 1.0)                                                             # never extrapolated far
            segs = [dict(pts=np.array([[0, 0, -0.1], [4, 2, -0.1]]), feed=60, plunge=20)]
            m, orig, hi = PR.map_segs(segs, s, 0.25)
            self.assertLessEqual(np.hypot(*np.diff(orig[0][:, :2], axis=0).T).max(), 0.25 + 1e-9)
            self.assertAlmostEqual(m[0]["pts"][-1][2], -0.1 + 0.04 - 0.04, 4)
        finally:
            cleanup(d)

    def test_turned_drop_never_digs(self):
        from cozy.vector import turned as TU
        P = TU.profile([[1, 0.9], [2, 0.5], [3, 0.9]], 1.0, 4.0)
        xs = np.arange(0, 4.001, 0.01)
        z = TU.drop(P, xs, 7, 1.0)
        R = TU.radius_at(P, xs, 1.0)
        self.assertTrue((z >= R - 1e-9).all())                                          # the ball's tip is never inside the part
        self.assertLess(float(z[200]), 0.52)                                            # and gets down into the V (a ball can't reach its point)
        with self.assertRaises(ValueError):
            TU.profile([[0.1, 0.5], [3, 0.5]], 1.0, 4.0)                                # too close to the chuck

    def test_turned_rough_cuts_wood_and_rest_takes_what_it_left(self):
        from cozy.vector import turned as TU
        R0 = 1.7734375                                                                  # 10-22 L13 leg: 2-1/2 square, 29 long
        P = TU.profile([[0.5, 0.875], [1.0, 0.875], [4.5, 0.7], [14.5, 0.6], [16.5, 0.9], [17, 1.1], [17.5, 0.9], [18.5, 0.75],
                        [20.5, 0.75], [22, 1.25], [22.5, 1.25], [22.51, 1.7678], [28.5, 1.7678]], R0, 29)
        s = TU.rough(P, R0, 29, 1, 0.125, 0.02, 150, 30)
        z = np.concatenate([g["pts"][:, 2] for g in s])
        self.assertLessEqual(z.max(), 1e-9)                                             # 10-22: every level was ABOVE the blank (air)
        self.assertLess(z.min(), -1.1)                                                  # down to the 1.2 dia waist
        xs = np.arange(0.0, 29.0 + 0.01, 0.02)
        r = TU.rough(P, R0, 29, 2, 0.125, 0.02, 100, 15, after=1, finish_tool=7)
        self.assertTrue(r)
        floor = TU.rest_floor(P, R0, 29, 2, 7, 0.02) - R0
        for g in r:
            i = np.clip(np.round(g["pts"][:, 0] / 0.02).astype(int), 0, len(xs) - 1)
            self.assertTrue((g["pts"][:, 2] >= floor[i] - 1e-6).all())                 # never below the ball's surface or past T2's reach
        self.assertGreaterEqual(min(float(g["pts"][:, 2].min()) for g in r), -1.0 - 1e-6)

    def test_rotary_feeds_go_by_the_wood(self):
        """Joe 10-22: "the feed for pine will be different for ... cherry or white oak" - never pine's numbers for a hardwood"""
        from cozy.vector import gadgets_ops as GO
        f, src = GO.rot_feeds(None, 1, "pine", "rough")
        self.assertEqual((f["feed"], f["depth_per_pass"]), (150, 0.25))                  # the T1B cabriole numbers
        with self.assertRaisesRegex(ValueError, "white oak"):
            GO.rot_feeds(None, 1, "white oak", "rough")

        class Shop:                                                                     # Joe's proven oak numbers win once he sets them
            def feed(self, tool, mat, op):
                if (tool, mat, op) == (1, "white oak", "rotary_rough"):
                    return dict(feed=90, plunge=20, depth_per_pass=0.125, key="T1|white oak|rotary_rough")
                raise KeyError(op)

        class C:
            shop = Shop()
        f, src = GO.rot_feeds(C(), 1, "white oak", "rough")
        self.assertEqual(f["feed"], 90)
        self.assertIn("T1|white oak", src)

    def test_turned_picks_a_ball_that_reaches(self):
        from cozy.vector import gadgets_ops as GO

        def tool_for(dia, low):
            rec = dict(stock=dict(t=dia, w=10, h=dia), rotary=dict(dia=dia, length=10))
            op = dict(id="TU", type="turned", profile=[[1, dia / 2], [5, low], [9, dia / 2]])
            eff, why = {}, {}
            GO.helper(None, rec, op, [], eff, why, None)
            return eff["tool"], why["tool"]
        self.assertEqual(tool_for(2.0, 0.5)[0], 7)                                      # 0.5 deep: the 1/4 ball
        t, w = tool_for(3.5355, 0.6)                                                    # 10-22 L13 leg: 1.17 deep, past T7's 1-1/8
        self.assertEqual(t, 29)
        self.assertIn("reaches", w)
        self.assertEqual(tool_for(5.0, 0.6)[0], 29)                                     # 1.9 deep: T29's measured 4.5 reach (Joe 10-24)
        with self.assertRaises(ValueError) as e:
            tool_for(10.0, 0.4)                                                         # 4.6 deep: no proven ball - name what to measure
        self.assertIn("T92", str(e.exception))


class AddIns(unittest.TestCase):
    def test_gears(self):
        from cozy.addins import gears as GR
        pts, g = GR.profile(24, diametral_pitch=12)
        P = np.asarray(pts)
        r = np.hypot(P[:, 0], P[:, 1])
        self.assertAlmostEqual(r.max() * 2, 26 / 12, 3)
        self.assertTrue(G.Polygon(P).is_valid)
        _, g2 = GR.profile(12, module_mm=2, profile_shift=0.4)
        self.assertAlmostEqual(g2["ra"], g2["rp"] + g2["mn"] * 1.4, 9)
        self.assertTrue(GR.params(12, module_mm=2)["undercut"])                         # 12 teeth at 20 deg undercut ...
        self.assertFalse(GR.params(12, module_mm=2, profile_shift=0.4)["undercut"])     # ... a +0.4 shift cures it
        m, gh = GR.solid(20, 0.5, module_mm=2, helix_deg=20, herringbone=True, bore=0.25)
        self.assertTrue(m.is_watertight)
        self.assertAlmostEqual(gh["mt"], gh["mn"] / math.cos(math.radians(20)), 9)
        mp = GR.mesh_pair_check(GR.params(12, module_mm=2, profile_shift=0.4), GR.params(30, module_mm=2))
        self.assertGreater(mp["centre_distance"], mp["standard_centre"])                # a + shift spreads the pair apart
        self.assertTrue(mp["ok"])

    def test_patterns(self):
        from cozy.addins import patterns as PT
        v = PT.voronoi(6, 6, n=12, web=0.3, seed=3)
        polys = [G.Polygon(x["pts"]) for x in v]
        self.assertGreaterEqual(len(polys), 8)
        for i, a in enumerate(polys):                                                   # every web at least `web` wide
            for b in polys[i + 1:]:
                self.assertGreaterEqual(a.distance(b), 0.3 - 1e-3)
        self.assertEqual(v, PT.voronoi(6, 6, n=12, web=0.3, seed=3))                    # repeatable
        h = PT.honeycomb(6, 6, cell=1.0, web=0.25)
        from shapely.geometry import box
        self.assertTrue(all(box(0.5, 0.5, 5.5, 5.5).buffer(1e-6).contains(G.Polygon(x["pts"])) for x in h))
        k = PT.kerf(4, 6)
        self.assertGreater(len(k), 6)

    def test_sketch_checker_and_hardware(self):
        from cozy.addins import hardware as HW, sketchcheck as SK
        found = SK.vectors([("a", [dict(closed=False, pts=[[0, 0], [1, 0], [1, 1], [0, 0.01]])]),
                            ("b", [dict(closed=True, pts=[[0, 0], [1, 1], [1, 0], [0, 1]])])], closed_needed={"a", "b"})
        kinds = {f["kind"] for f in found}
        self.assertTrue({"open", "self-crossing"} <= kinds)
        self.assertIsNotNone(SK.repair_close(dict(closed=False, pts=[[0, 0], [1, 0], [1, 1], [0, 0.01]])))
        cuts = HW.cuts_for("m10_insert", 2, 2, T=1.0)
        self.assertAlmostEqual(cuts[0]["d"], 16 / 25.4, 4)                              # Joe's M10 insert: drill 16
        with self.assertRaises(ValueError):
            HW.cuts_for("m10_insert", 2, 2, T=0.75)                                     # a 20 mm insert does not fit 3/4 stock

    def test_cutlist_export(self):
        from cozy.addins import data
        d = tempfile.mkdtemp()
        try:
            rows = [dict(part="Front", qty=1, T=0.5, W=3, L=8), dict(part="Back", qty=1, T=0.5, W=3, L=8), dict(part="End", qty=2, T=0.5, W=3, L=6)]
            for fmt in ("csv", "json", "html"):
                r = data.cutlist_export(rows, os.path.join(d, f"cl.{fmt}"))
                self.assertEqual(r["groups"], 2)
                self.assertAlmostEqual(r["board_feet"], (0.5 * 3 * 8 * 2 + 0.5 * 3 * 6 * 2) / 144, 3)
        finally:
            cleanup(d)

    def test_opencamlib(self):
        from cozy.cam import ocl
        st = ocl.status()
        if not st["installed"]:
            self.skipTest("opencamlib not installed on this machine")
        yy, xx = np.mgrid[0:120, 0:120] * 0.01
        Z = -0.1 * np.exp(-((xx - 0.6) ** 2 + (yy - 0.6) ** 2) / 0.05)
        cc = ocl.cross_check(Z, 0.01, 7, sample=300)
        self.assertLess(cc["max_below_in"], 0.003)                                      # ours never sits lower than the exact drop


class Jobs(unittest.TestCase):
    def test_jobs_go_green(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            r = c.dovetail_joint("DT", 4, 0.5, 0.5, kind="through", date="10-19-2026")
            self.assertEqual(r["jobs"], ["DT Tails", "DT Pins"])
            t = c.vector_tree("DT Pins")
            self.assertIn("END UP", t["setups"][0]["setup"])
            for j in r["jobs"]:
                res = c.wait(c.vector_generate(j), 1800)
                self.assertEqual(res["status"], "done", res.get("error"))
                self.assertTrue(c.vector_tree(j)["all_green"], j)
            from PIL import Image
            pic = os.path.join(d, "dots.png")
            Image.fromarray((np.linspace(0, 255, 60)[None, :].repeat(30, 0)).astype(np.uint8)).save(pic)
            c.vector_new("HT", 6, 4, 0.75, date="10-19-2026")
            c.vector_add_halftone("HT", pic, 1, 1, 3)
            t = c.vector_tree("HT")["setups"][0]["programs"][0]
            self.assertIn("screen at 45", t["why"]["angle"])
            res = c.wait(c.vector_generate("HT"), 1800)
            self.assertTrue(c.vector_tree("HT")["all_green"], res)
            c.vector_new_rotary("TU", 1.5, 5.0, date="10-19-2026")
            c.vector_add_op("TU", "turned", [], label="Spindle", profile=[[1, 0.75], [2, 0.5], [3, 0.6], [4, 0.75]])
            res = c.wait(c.vector_generate("TU"), 3600)
            self.assertTrue(c.vector_tree("TU")["all_green"], res)
        finally:
            cleanup(d)

    def test_reading_a_job_never_waits_for_its_generate(self):
        import threading
        import time
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new_rotary("TU", 1.5, 5.0, date="10-22-2026")
            c.vector_add_op("TU", "turned", [], label="Spindle", profile=[[1, 0.75], [2, 0.5], [3, 0.75]])
            held, done = threading.Event(), threading.Event()

            def generating():                                                       # stands in for a Generate holding the job
                with W.doc_lock("TU"):
                    held.set()
                    done.wait(30)
            th = threading.Thread(target=generating)
            th.start()
            held.wait(5)
            t0 = time.time()
            t = c.vector_tree("TU", wait=False)                                     # 10-22 L13: a look waited minutes, freezing the window
            self.assertLess(time.time() - t0, 5)
            self.assertIn("busy", t)
            self.assertIn("busy", c.mfg_state("TU")["tree"])                        # the window's panel looks the same way
            done.set()
            th.join()
            self.assertNotIn("busy", c.vector_tree("TU"))
        finally:
            cleanup(d)

    def test_clearing_gives_a_form_value_back_to_the_helper(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new_rotary("TU", 1.5, 5.0, date="10-22-2026")
            c.vector_add_op("TU", "turned", [], label="Spindle", profile=[[1, 0.75], [2, 0.5], [3, 0.75]], tool=29)
            self.assertEqual(c.store.recipe("TU")["ops"][0].get("tool"), 29)
            self.assertTrue(c.mfg_set("TU", "op1", "tool", "")["cleared"])          # 10-22 L13: the form's T99 stayed
            self.assertIsNone(c.store.recipe("TU")["ops"][0].get("tool"))
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()


class FusionStoreCapabilities(unittest.TestCase):
    """the integrator's 10-19 scope addition: COZY SVG / DXF export, the Cozy Case, bodies -> flat panels, gear upgrades, dogbones on solids"""

    def test_case_flat_svg(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            r = c.case_make("Case", 24, 30, 10, fixed_shelves=1, adjustable_shelves=1)
            self.assertEqual({p["part"] for p in r["parts"]}, {"Case side", "Case top / bottom", "Case back (floats)", "Case fixed shelf",
                                                               "Case adjustable shelf"})
            self.assertTrue(c.preflight("Case")["pass_"])
            back = next(p for p in r["parts"] if p["part"].startswith("Case back"))
            self.assertLess(back["W"], 24 - 2 * 0.75 + 2 * 0.375 - 0.0625)     # floats: short of the rabbets by its movement
            side = next(p for p in c.flat_parts("Case") if p["part"] == "Case side")
            wh = {f["name"]: f for f in side["features"]}
            self.assertEqual(wh["dado_1"]["face"], "top")                       # the inner face lies up
            self.assertAlmostEqual(wh["dado_1"]["depth"], 0.25, 6)
            self.assertTrue(any(f["kind"] == "hole" for f in side["features"]))
            self.assertEqual(side["edge_work"], [])
            ex = c.export_svg("Case", os.path.join(d, "out", "case"))
            svg = open(ex["files"][0], encoding="utf-8").read()
            self.assertIn('width="', svg)
            self.assertIn('shaper:cutDepth="0.2500in"', svg)
            self.assertIn('data-cozy-kind="outside"', svg)
            dxf = open(ex["files"][1]).read()
            self.assertIn("POCKET_0.2500", dxf)
            lay = c.flat_layout("Case", date="10-19-2026")
            self.assertEqual(len(lay["jobs"]), 3)
            t = c.vector_tree(lay["jobs"][0])
            self.assertEqual(t["setups"][0]["programs"][-1]["label"], "Cutout")
        finally:
            cleanup(d)

    def test_dogbones(self):
        from cozy.addins import dogbone as DB
        d = dict(stock=[10, 6, 0.75], grain="x", cuts=[dict(name="mortise", kind="mortise", why="", box=[3, 2, 0.25, 2, 1, 0.5])])
        cuts = DB.part_cuts(d, 0.25)
        self.assertEqual(len(cuts), 4)                                          # a stopped mortise: four inside corners
        for k in cuts:
            cx, cy, cz, r = k["cyl"][:4]
            self.assertAlmostEqual(min(math.hypot(cx - a, cy - b) for a in (3, 5) for b in (2, 3)), 0.125, 6)   # reaches the corner
        open_ = dict(stock=[10, 6, 0.75], grain="x", cuts=[dict(name="dado", kind="dado", why="", box=[3, 0, 0.5, 1, 6, 0.25])])
        self.assertEqual(DB.part_cuts(open_, 0.25), [])                         # a through dado: nothing to relieve
        from cozy import fc
        try:
            fc.load()
            import Part
        except Exception:
            self.skipTest("FreeCAD not here")
        box = Part.makeBox(6, 4, 1).cut(Part.makeBox(2, 1.5, 0.5, fc.load().Vector(2, 1, 0.5)))
        new, n = DB.solid(box, 0.25, (0, 0, 1))
        self.assertEqual(n, 4)
        self.assertTrue(new.isValid())
        self.assertLess(new.Volume, box.Volume)

    def test_gear_upgrades(self):
        from cozy.addins import gears as GR
        p, g = GR.rack(6, diametral_pitch=4)
        self.assertTrue(G.Polygon(p).is_valid)
        self.assertAlmostEqual(g["length"], 6 * math.pi / 4, 9)
        ring, hole, gi = GR.internal(48, diametral_pitch=6)
        self.assertTrue(G.Polygon(ring).contains(G.Polygon(hole)))
        (a, b), mc = GR.pair(14, 30, diametral_pitch=3, shift1=0.2, backlash=0.004)
        self.assertTrue(mc["ok"])
        self.assertGreaterEqual(G.Polygon(a[0]).distance(G.Polygon(b[0])), 0.0)
        self.assertFalse(G.Polygon(a[0]).intersects(G.Polygon(b[0]).buffer(-1e-4)))     # backlash: they never overlap


class ShopFractions(unittest.TestCase):
    def test_a_knob_a_gap_and_a_gear_typed_as_fractions_stay_those_sizes(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.vector_new("Frac", 8, 6, "3/4", "pine")
            c.vector_add_shape("Frac", "rect", id="box", x0=1, y0=1, x1=3, y1=3)
            c.vector_hardware("Frac", "knob", "1/2", "3/4", angle=0)
            circ = next(o for o in c.store.recipe("Frac")["objects"] if o["type"] == "circle")
            self.assertEqual([circ["x"], circ["y"]], [0.5, 0.75])
            chk = c.vector_check("Frac", gap_tol="1/64")
            self.assertIn("findings", chk)
            c.vector_check("Frac", gap_tol=0.02)
            with self.assertRaises(ValueError):
                c.vector_hardware("Frac", "knob", "1/2", "3/4", angle="1/2")
            g = c.gear_make(12, diametral_pitch=8, face_width="1/2", bore="3/8", pressure_deg=20, out_dir=d)
            import trimesh
            m = trimesh.load(g["files"][0])
            self.assertAlmostEqual(float(m.bounds[1][2] - m.bounds[0][2]), 0.5, places=3)
            rad = np.hypot(m.vertices[:, 0], m.vertices[:, 1])
            self.assertAlmostEqual(float(rad.min()), 0.1875, places=3)
            with self.assertRaises(ValueError):
                c.gear_make(12, diametral_pitch=8, face_width="1/2", pressure_deg="1/2", out_dir=d)
            gpat = c.vector_pattern("Frac", "gear", teeth=12, diametral_pitch=8, backlash="1/64")
            self.assertTrue(gpat.get("object") or gpat.get("id") or gpat)
            probe = os.path.join(d, "grid.txt")
            with open(probe, "w", encoding="utf-8") as f:
                f.write("0 0 0\n1 0 0.01\n0 1 -0.01\n1 1 0.005\n")
            pr = c.probe_read(probe, res="1/8", out=os.path.join(d, "surf.npy"))
            with open(os.path.splitext(pr["heightmap"])[0] + ".json") as f:
                self.assertAlmostEqual(json.load(f)["res_in"], 0.125, places=4)
            import trimesh
            box = trimesh.creation.box(extents=(1, 0.6, 0.2))
            stl = os.path.join(d, "carv.stl")
            box.export(stl)
            rel = c.relief_from_stl(stl, width="2", out=os.path.join(d, "carv.npy"), res="1/4")
            meta = rel["json"] if isinstance(rel, dict) and "json" in rel else os.path.splitext(os.path.join(d, "carv.npy"))[0] + ".json"
            with open(meta) as f:
                self.assertAlmostEqual(json.load(f)["res_in"], 0.25, places=3)
        finally:
            cleanup(d)

    def test_a_pattern_typed_as_a_fraction_stays_that_size(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.vector_new("Frac", 8, 6, "3/4", "pine")
            honey = c.vector_pattern("Frac", "honeycomb", w="6", h="4", cell="1/2", web="1/8", margin="1/4", x="1/2", y="1/4")
            self.assertGreater(honey["vectors"], 0)
            made = c.store.recipe("Frac")["objects"][-1]["made_by"]
            self.assertEqual(made["cell"], 0.5)
            self.assertEqual(made["web"], 0.125)
            self.assertEqual(made["x"], 0.5)
            self.assertEqual(made["margin"], 0.25)
            vor = c.vector_pattern("Frac", "voronoi", w="6", h="4", n=12, web="1/8", margin="1/4", x="1/2", y="1/4", seed=3, relax=1)
            self.assertGreater(vor["vectors"], 0)
            self.assertEqual(c.store.recipe("Frac")["objects"][-1]["made_by"]["web"], 0.125)
            with self.assertRaises(ValueError):
                c.vector_pattern("Frac", "voronoi", w=6, h=4, n="1/2")
            ker = c.vector_pattern("Frac", "kerf", w="6", h="4", slot_len="1-1/2", bridge="1/4", row_gap="1/8", slot_w="1/4", margin="1/4")
            self.assertGreater(ker["vectors"], 0)
            self.assertEqual(c.store.recipe("Frac")["objects"][-1]["made_by"]["slot_len"], 1.5)
            c.vector_pattern("Frac", "honeycomb", w=6, h=4, cell=0.5)
            self.assertEqual(c.store.recipe("Frac")["objects"][-1]["made_by"]["cell"], 0.5)
            c.vector_pattern("Frac", "rack", teeth=6, diametral_pitch=4, height="1/2", x="1/4", backlash="1/64")
            rack = c.store.recipe("Frac")["objects"][-1]["made_by"]
            self.assertEqual(rack["height"], 0.5)
            self.assertEqual(rack["x"], 0.25)
            self.assertEqual(rack["backlash"], 0.015625)
            with self.assertRaises(ValueError):
                c.vector_pattern("Frac", "rack", teeth=6, diametral_pitch=4, pressure_deg="1/2")
            c.vector_pattern("Frac", "gear", teeth=12, diametral_pitch=8, x="1/2", y="3/4")
            gear = c.store.recipe("Frac")["objects"][-1]["made_by"]
            self.assertEqual(gear["x"], 0.5)
            self.assertEqual(gear["y"], 0.75)
            c.vector_pattern("Frac", "internal", teeth=30, diametral_pitch=6, rim="1/2", x="1", y="1/2")
            ring = c.store.recipe("Frac")["objects"][-1]["made_by"]
            self.assertEqual(ring["rim"], 0.5)
            self.assertEqual(ring["y"], 0.5)
            c.vector_pattern("Frac", "gear_pair", z1=14, z2=20, diametral_pitch=8, apart="1/4", x="1/2", y="1/4")
            pair = c.store.recipe("Frac")["objects"][-1]["made_by"]
            self.assertEqual(pair["apart"], 0.25)
            self.assertEqual(pair["x"], 0.5)
        finally:
            cleanup(d)

    def test_a_dogbone_bit_typed_as_a_fraction_stays_that_size(self):
        eng, d = temp_engine()
        try:
            from cozy import fc
            try:
                fc.load()
                import Part
            except Exception:
                self.skipTest("FreeCAD not here")
            step = os.path.join(d, "pocket.step")
            box = Part.makeBox(6, 4, 1).cut(Part.makeBox(2, 1.5, 0.5, fc.load().Vector(2, 1, 0.5)))
            box.exportStep(step)
            c = Cozy("Joe", eng)
            out = os.path.join(d, "bones.step")
            got = c.dogbone_solid(step, out, bit_dia="1/4")
            self.assertEqual(got["dogbones"], 4)
            self.assertTrue(got["valid"])
            self.assertLess(got["volume_after"], got["volume_before"])
            num = c.dogbone_solid(step, os.path.join(d, "bones_num.step"), bit_dia=0.25)
            self.assertEqual(num["dogbones"], 4)
            self.assertAlmostEqual(num["volume_after"], got["volume_after"], places=4)
            with self.assertRaises(KeyError):
                c.dogbone_solid(step, os.path.join(d, "bad.step"), bit_dia="1/4", axis="1/4")
        finally:
            cleanup(d)
