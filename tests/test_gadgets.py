"""Cozy CAD's own versions of the VCarve gadget capabilities (cozy/vector/gadgets.py, plan 'Cozy CAD Gadgets + Add-ins Plan 10-19-2026'):
shapes (gear, spiral, valance, flute layout), vector edits (resize circles, box around, inside / outside radii), and the two CAM ones
(a chamfer with a FLAT bit stepped down the bevel; a dado from a rectangle) - each CAM one through our own audit, and the job ones
through the workspace (own audit + CozyCheck) to green."""
import math
import os
import tempfile
import unittest

import numpy as np

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.vector import gadgets as GD
from cozy.vector import geom as G
from cozy.vector import program as PG
from cozy.vector import sim

STOCK = (0, 0, 12, 8, 0.75)


def _audit(segs, tool, spec):
    d = tempfile.mkdtemp()
    f = os.path.join(d, "t.nc")
    PG.write(f, segs, "TEST", "t", "t", tool, "a", "d", "s", "1")
    return sim.audit(f, dict(spec, stock=STOCK, tool=tool))


class Shapes(unittest.TestCase):
    def test_gear_sizes(self):
        v = GD.gear(24, 5, 4, diametral_pitch=12, bore=0.5)          # pitch dia 2.000, outside dia (N + 2) / P = 2.1667
        P = np.asarray(v[0]["pts"])
        r = np.hypot(P[:, 0] - 5, P[:, 1] - 4)
        self.assertAlmostEqual(r.max() * 2, 26 / 12, 3)
        self.assertAlmostEqual(r.min() * 2, (24 - 2.5) / 12, 3)       # root = pitch - 2 x 1.25 / P
        self.assertTrue(G.Polygon(P).is_valid)
        self.assertEqual(len(v), 2)                                     # + the bore
        self.assertAlmostEqual(GD.circle_of(v[1]["pts"])[2], 0.5, 3)

    def test_spirals_fill_their_width(self):
        for kind in ("archimedes", "logarithmic", "involute", "golden"):
            P = np.asarray(GD.spiral(kind, 4.0, 3, 6, 4)[0]["pts"])
            self.assertAlmostEqual(np.hypot(P[:, 0] - 6, P[:, 1] - 4).max() * 2, 4.0, 2, kind)

    def test_valance_shape(self):
        v = GD.valance(30, 6, 3, 2.5, 1, 1)[0]
        poly = G.Polygon(v["pts"])
        self.assertTrue(poly.is_valid)
        self.assertAlmostEqual(poly.bounds[2] - poly.bounds[0], 30, 6)
        self.assertFalse(poly.contains(G.Point(16, 1 + 2.4)))        # the arch opening at the middle
        self.assertTrue(poly.contains(G.Point(16, 1 + 2.6)))

    def test_flute_layout(self):
        f = GD.flutes(0, 0, 20, 3, 5, 1.5, 1.5)
        self.assertEqual(len(f), 5)
        self.assertEqual([p["pts"][0][1] for p in f], [0.5, 1.0, 1.5, 2.0, 2.5])
        self.assertEqual(f[0]["pts"][0][0], 1.5)
        self.assertEqual(f[0]["pts"][1][0], 18.5)


class Edits(unittest.TestCase):
    def test_resize_circles_only_the_matching_ones(self):
        vs = [GD.circle(1, 1, 0.25), GD.circle(3, 1, 0.375), G.rect(0, 0, 5, 3)]
        out, n = GD.resize_circles(vs, 0.5, 0.3125)
        self.assertEqual(n, 1)
        self.assertAlmostEqual(GD.circle_of(out[0]["pts"])[2], 0.3125, 4)
        self.assertAlmostEqual(GD.circle_of(out[1]["pts"])[2], 0.75, 4)
        self.assertEqual(out[2]["pts"], vs[2]["pts"])

    def test_box_around_and_corner_radii(self):
        b = GD.box_around([GD.circle(2, 2, 1.0)], 0.5, 0.25)[0]
        x0, y0, x1, y1 = G.Polygon(b["pts"]).bounds
        self.assertAlmostEqual(x1 - x0, 3.0, 3)
        self.assertAlmostEqual(y1 - y0, 2.5, 3)
        sq = G.Polygon(G.rect(0, 0, 4, 4)["pts"])
        out = GD.radius_corners(sq, 0.0, 0.5)
        self.assertAlmostEqual(sq.area - out.area, (4 - math.pi) * 0.25, 2)
        L = G.Polygon([(0, 0), (4, 0), (4, 2), (2, 2), (2, 4), (0, 4)])  # one inside corner at (2, 2)
        self.assertGreater(GD.radius_corners(L, 0.5, 0.0).area, L.area)


class Cam(unittest.TestCase):
    R = G.Polygon(G.rect(2, 2, 7, 5)["pts"])

    def test_flat_bit_chamfer_steps_down_the_bevel(self):
        segs, dep = GD.stepped_chamfer(self.R, 0.25, 0.125, 45, 0.02, 0.2, 80, 25)
        self.assertAlmostEqual(dep, 0.125, 9)
        z = sorted({round(float(p[2]), 4) for s in segs for p in s["pts"]})
        self.assertEqual(z[0], -0.125)
        a = _audit(segs, 2, dict(kind="band", zone=self.R.boundary.buffer(0.125 + 0.25 + 0.003), depth=dep))
        self.assertTrue(a["pass_"], a["fails"])

    def test_dado_centre_line_when_the_bit_fits(self):
        segs, how = GD.dado(G.rect(1, 1, 9, 1.25)["pts"], 0.25, 0.375, 0.125, 100, 25)
        self.assertEqual(how, "centre line")
        self.assertEqual(len(segs), 3)
        self.assertEqual(segs[0]["pts"][0][0], 1.125)                # a radius in from each end; both directions: level 1 left->right, level 2 back
        self.assertEqual(segs[1]["pts"][0][0], 8.875)
        self.assertAlmostEqual(segs[0]["pts"][0][1], 1.125, 9)

    def test_jobs_go_green(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new("G", 12, 8, 0.75, date="10-19-2026")
            c.vector_add_shape("G", "rect", id="edge", x0=1, y0=1, x1=6, y1=4)
            c.vector_add_shape("G", "rect", id="dado1", x0=1, y0=5.5, x1=10, y1=5.75)
            c.vector_add_shape("G", "rect", id="dado2", x0=7, y0=1, x1=7.75, y1=4)
            c.vector_add_op("G", "chamfer", ["edge"], label="Bevel", tool=2, width=0.125)
            c.vector_add_op("G", "dado", ["dado1"], label="Dado A", depth=0.25)
            c.vector_add_op("G", "dado", ["dado2"], label="Dado B", depth=0.25)
            t = c.vector_tree("G")
            ops = [q for s in t["setups"] for q in s["programs"]]
            self.assertIn("FLAT", ops[0]["why"]["tool"])
            self.assertIn("centre-line", ops[1]["why"]["tool"])
            self.assertIn("pocketed", ops[2]["why"]["tool"])
            r_ = c.wait(c.vector_generate("G"), 1800)
            self.assertEqual(r_["status"], "done", r_.get("error"))
            t = c.vector_tree("G")
            self.assertTrue(t["all_green"], [(q["id"], q["status"]) for s in t["setups"] for q in s["programs"]])
            c.vector_shape("G", "gear", id="g", teeth=20, diametral_pitch=10, x=9, y=2.5)
            c.vector_edit("G", "box_around", ["g"], "gbox", off_x=0.25)
            c.vector_edit("G", "radius", ["edge"], "edge_r", inside=0.0, outside=0.25)
            ids = [o["id"] for o in c.vector_objects("G")["objects"]]
            self.assertTrue({"g", "gbox", "edge_r"} <= set(ids))
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
