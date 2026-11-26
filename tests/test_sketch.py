"""3i: Fusion's constraint set on FreeCAD's solver - formula dimensions on parameters, dof, loud conflicts, preflight."""
import math
import unittest

import common  # noqa: F401
from cozy import fc
from cozy.model import sheet as sh
from cozy.model.sketch import Sketch, SketchConflict, preflight


class Sketches(unittest.TestCase):
    def setUp(self):
        FreeCAD = fc.load()
        self.doc = FreeCAD.newDocument("SketchTest")
        self.p = sh.create(self.doc, {"DoorWidth": 10.375, "DoorHeight": 17.875, "FrameWidth": 2.0})
        self.doc.recompute()

    def tearDown(self):
        fc.load().closeDocument(self.doc.Name)

    def door_outline(self):
        sk = Sketch(self.doc, "outline", self.p)
        r = sk.rect(0.3, 0.2, 9, 15)
        self.assertEqual(sk.dof(), 4)                       # a placed rectangle: x, y, width, height free
        sk.constrain("coincident", r.corner(0), sk.origin)
        sk.dim(r.bottom, "=DoorWidth")
        sk.dim(r.left, "=DoorHeight")
        return sk, r

    def test_formula_dims_fully_constrained(self):
        sk, r = self.door_outline()
        self.assertEqual(sk.dof(), 0)
        self.assertTrue(sk.fully_constrained())
        self.assertAlmostEqual(sk.length(r.bottom), 10.375, 9)
        self.assertAlmostEqual(sk.length(r.left), 17.875, 9)

    def test_parameter_change_moves_sketch(self):
        sk, r = self.door_outline()
        sh.set_value(self.p, "DoorWidth", 12.5)
        self.doc.recompute()
        sk.solve()
        self.assertAlmostEqual(sk.length(r.bottom), 12.5, 9)
        self.assertAlmostEqual(sk.length(r.top), 12.5, 9)

    def test_conflict_is_loud(self):
        sk, r = self.door_outline()
        with self.assertRaises(SketchConflict) as e:
            sk.dim(r.top, 11.0)                             # the top must equal the bottom (= DoorWidth) - they disagree
        self.assertIn("disagree", str(e.exception))
        self.assertTrue(sk.conflicts())

    def test_reference_dimension_never_locks(self):
        sk, r = self.door_outline()
        i = sk.dim(r.top, "=DoorWidth", ref=True)
        self.assertEqual(sk.dof(), 0)
        self.assertFalse(sk.obj.getDriving(i))
        self.assertEqual(sk.conflicts(), [])

    def test_formula_with_arithmetic(self):
        sk, r = self.door_outline()
        sk2 = Sketch(self.doc, "opening", self.p)
        o = sk2.rect(1, 1, 5, 12)
        sk2.constrain("fix", o.corner(0))
        sk2.dim(o.bottom, "=DoorWidth - 2 * FrameWidth")
        sk2.dim(o.left, "=DoorHeight - 2 * FrameWidth")
        self.assertEqual(sk2.dof(), 0)
        self.assertAlmostEqual(sk2.length(o.bottom), 6.375, 9)

    def test_unknown_parameter_refused(self):
        sk = Sketch(self.doc, "x", self.p)
        r = sk.rect(0, 0, 1, 1)
        with self.assertRaises(KeyError):
            sk.dim(r.bottom, "=TableLength / 2")

    def test_the_fusion_set(self):
        sk = Sketch(self.doc, "set", self.p)
        a = sk.line((0, 0), (4, 0.1)); b = sk.line((0, 1), (4, 1.3)); c = sk.line((0, 2), (3, 2.2))
        sk.constrain("horizontal", a); sk.constrain("parallel", a, b); sk.constrain("equal", a, b)
        sk.constrain("perpendicular", sk.line((5, 0), (5.2, 3)), a)
        sk.constrain("collinear", c, sk.line((5, 2.1), (7, 2.3)))
        circ = sk.circle((1, 5), 0.5); circ2 = sk.circle((1.1, 5.1), 0.8)
        sk.constrain("concentric", circ, circ2)
        sk.dim(circ, 0.25)
        m = sk.line((0, 8), (4, 8.2)); pt = sk.line((1.9, 9), (3, 9))
        sk.constrain("midpoint", pt.start, m)
        sk.constrain("fix", a)
        sk.solve()
        self.assertEqual(sk.conflicts(), [])
        g = sk.obj.Geometry
        self.assertAlmostEqual(g[a.i].StartPoint.y, g[a.i].EndPoint.y, 9)
        self.assertAlmostEqual(g[circ.i].Center.distanceToPoint(g[circ2.i].Center), 0, 9)
        self.assertAlmostEqual(g[circ.i].Radius, 0.25, 9)
        mid = (g[m.i].StartPoint + g[m.i].EndPoint) * 0.5
        self.assertAlmostEqual(mid.distanceToPoint(g[pt.i].StartPoint), 0, 9)

    def test_tangent_arc(self):
        sk = Sketch(self.doc, "tan", self.p)
        ln = sk.line((0, 0), (5, 0))
        ar = sk.arc((5, 1.2), 1.0, -math.pi / 2, 0)
        sk.constrain("coincident", ln.end, ar.start)
        sk.constrain("tangent", ln.end, ar.start)
        sk.solve()
        self.assertEqual(sk.conflicts(), [])

    def test_preflight_lists_loose_sketches(self):
        self.door_outline()
        loose = Sketch(self.doc, "loose", self.p)
        loose.rect(0, 0, 2, 2)
        self.doc.recompute()
        bad = dict(preflight(self.doc))
        self.assertIn("loose", bad)
        self.assertNotIn("outline", bad)
        self.assertEqual(bad["loose"], 4)


if __name__ == "__main__":
    unittest.main()
