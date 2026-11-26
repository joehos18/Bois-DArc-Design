"""Side B of a two-sided vector job starts from side A's wood, flipped (Add-ins A finding, 10-20): side A's THROUGH cut-out kerf is
already gone, so the own audit must not call it this program's gouge - but a side-B program that cuts where the wood must stay is
still a gouge. Repro of the old false red: a top-face cut-out, then a hinge-cup pocket on the bottom face."""
import os
import tempfile
import unittest

import numpy as np
from shapely.geometry import Point, box

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.vector import sim


def _nc(path, pts, tool=2):
    with open(path, "w", encoding="ascii") as f:
        f.write(f"T{tool} M6\nG90 G20\n")
        x, y, z = pts[0]
        f.write(f"G0 X{x:.4f} Y{y:.4f} Z0.2000\n")
        for x, y, z in pts:
            f.write(f"G1 X{x:.4f} Y{y:.4f} Z{z:.4f} F20\n")
        f.write("G0 Z0.2000\n")
    return path


class SideB(unittest.TestCase):
    def _field_with_kerf(self):
        f = sim.Field((-0.5, -0.5, 10.5, 6.5), 0.02)
        X, Y = np.meshgrid(f.xs, f.ys)
        f.S = np.where((np.abs(X - 8.0) < 0.15) & (Y > 0) & (Y < 6), -0.785, f.S).astype(np.float32)   # side A's cut-out kerf
        return f

    def test_side_a_kerf_is_not_this_programs_gouge(self):
        d = tempfile.mkdtemp(prefix="cozy_sideb_")
        try:
            # a 1/2 deep pocket well inside its circle, away from the kerf
            nc = _nc(os.path.join(d, "cup.nc"), [(3.0, 3.0, -0.1), (3.0, 3.0, -0.25), (3.1, 3.0, -0.25), (3.0, 3.0, -0.25)])
            spec = dict(kind="pocket", region=Point(3.0, 3.0).buffer(0.6), depth=0.25, stock=(0, 0, 10, 6, 0.75), uncut_limit_pct=100.0)
            a = sim.audit(nc, dict(spec), field=self._field_with_kerf())
            self.assertGreater(a["gouge_in"], 0.7, "without pre_cut the old kerf reads as a gouge (the old false red)")
            a = sim.audit(nc, dict(spec), field=self._field_with_kerf(), pre_cut=True)
            self.assertTrue(a["pass_"], a["fails"])
            self.assertEqual(a["gouge_in"], 0.0)
        finally:
            cleanup(d)

    def test_a_real_side_b_gouge_is_still_caught(self):
        d = tempfile.mkdtemp(prefix="cozy_sideb_")
        try:
            # the pocket's program wanders 1 in outside its circle, 0.25 deep, where the wood must stay
            nc = _nc(os.path.join(d, "bad.nc"), [(3.0, 3.0, -0.1), (3.0, 3.0, -0.25), (5.0, 3.0, -0.25)])
            spec = dict(kind="pocket", region=Point(3.0, 3.0).buffer(0.6), depth=0.25, stock=(0, 0, 10, 6, 0.75), uncut_limit_pct=100.0)
            a = sim.audit(nc, dict(spec), field=self._field_with_kerf(), pre_cut=True)
            self.assertFalse(a["pass_"])
            self.assertAlmostEqual(a["gouge_in"], 0.25, 2)
            # a profile on side B: cutting below its depth inside the cut is caught; the deeper kerf beside it is not
            nc2 = _nc(os.path.join(d, "prof.nc"), [(1.0, 1.0, -0.1), (1.0, 1.0, -0.5), (2.0, 1.0, -0.5)])
            spec2 = dict(kind="profile", region=box(1.2, 1.2, 1.8, 1.8), side="outside", depth=0.3, stock=(0, 0, 10, 6, 0.75))
            a2 = sim.audit(nc2, dict(spec2), field=self._field_with_kerf(), pre_cut=True)
            self.assertTrue(any("below the profile depth" in x for x in a2["fails"]), a2["fails"])
        finally:
            cleanup(d)

    def test_two_sided_job_goes_green(self):
        """the whole job: a door cut out on the top face, a 35 mm hinge cup on its bottom face - both setups green"""
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new("Two", 14, 10, 0.75, date="10-20-2026")
            c.vector_add_shape("Two", "rect", id="door", x0=1, y0=1, x1=13, y1=9)
            c.vector_add_shape("Two", "circle", id="cup", x=4, y=8.114, d=1.378)
            c.vector_add_op("Two", "pocket", ["cup"], label="Cup", depth=0.5, face="bottom", strategy="offset")
            c.vector_add_op("Two", "profile", ["door"], label="Cutout")
            j = c.vector_generate("Two")
            for _ in range(60):
                if c.wait(j, 60)["status"] != "running":
                    break
            t = c.vector_tree("Two")
            self.assertEqual({(s["id"], p["light"]) for s in t["setups"] for p in s["programs"]}, {("S-blank", "green"), ("S-bottom", "green")}, t)
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
