"""The interactive FEA study (cozy/fea_study.py, 11-24: gmsh C3D10 + CalculiX) came in with no tests. These are its: the small parts on
their own, and the whole study on boards whose answer beam theory gives - the way tests/test_fem.py proves the older strength light.

11-25, found by the shelf test: a board "on its two ends" was held along the grain by a STRIP of one end face a fifth of the thickness
tall. On a normal or fine mesh that strip is two rows of nodes - a clamp, not a pin: the sag read 17 in 100 too small and the "peak
stress" was the clamp's own (3.8 x the bending stress; a rail that is safe 2.1 times over read 0.55). It is one row now."""
import math
import os
import tempfile
import unittest

from common import ROOT, cleanup, temp_engine
from cozy import fea_study as FEA
from cozy import fem

SHOP = os.path.join(ROOT, "shopdata")
needs_fem = unittest.skipUnless(os.path.exists(os.path.join(fem.BIN, "ccx.exe")) and os.path.exists(os.path.join(fem.BIN, "gmsh.exe")),
                                "needs FreeCAD 1.1's gmsh + ccx")
IN = 25.4


class SmallParts(unittest.TestCase):
    def test_a_sag_is_said_as_a_shop_fraction_never_a_decimal(self):
        for v, want in ((0.0, "0 in"), (0.25, "1/4 in"), (0.0781, "5/64 in"), (0.0703, "1/16 in"), (1.5, "1-1/2 in"), (-0.125, "1/8 in"), (30.0, "30 in"),
                        (0.004, "1/256 in"), (0.001, "1/1024 in")):
            self.assertEqual(FEA.frac_64(v), want)
            self.assertNotIn(".", FEA.frac_64(v))

    def test_von_mises(self):
        self.assertAlmostEqual(FEA._von_mises((10.0, 0, 0, 0, 0, 0)), 10.0)                 # one pull: itself
        self.assertAlmostEqual(FEA._von_mises((0, 0, 0, 5.0, 0, 0)), 5.0 * math.sqrt(3))     # pure shear: sqrt(3) x
        self.assertAlmostEqual(FEA._von_mises((7.0, 7.0, 7.0, 0, 0, 0)), 0.0)                # even pressure: none

    def test_the_skin_of_a_mesh_is_the_faces_only_one_tet_has(self):
        one = [[1, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10]]
        self.assertEqual(len(FEA._extract_boundary_faces(one)), 4)
        two = one + [[2, 2, 3, 4, 11, 12, 13, 14, 15, 16, 17]]          # shares the face 2-3-4
        skin = FEA._extract_boundary_faces(two)
        self.assertEqual(len(skin), 6)
        self.assertNotIn((2, 3, 4), [tuple(sorted(t)) for t in skin])

    def test_nodes_in_a_box(self):
        import numpy as np
        N = np.array([[0.0, 0, 0], [10.0, 0, 0], [10.0, 5.0, 2.0], [50.0, 0, 0]])
        ids = np.array([7, 8, 9, 10])
        self.assertEqual(FEA._select_nodes_in_bbox(N, ids, [9, -1, -1, 11, 6, 3], tol=0.1).tolist(), [8, 9])
        self.assertEqual(FEA._select_nodes_in_bbox(N, ids, [11, 6, 3, 9, -1, -1], tol=0.1).tolist(), [8, 9])     # corners either way round

    def test_the_displacements_are_read_from_calculix_dat(self):
        d = tempfile.mkdtemp(prefix="cozy_fea_")
        try:
            p = os.path.join(d, "job.dat")
            with open(p, "w") as f:
                f.write("\n displacements (vx,vy,vz) for set NOUT and time  0.1000000E+01\n\n"
                        "         1  1.000000E-03 -2.000000E-03  3.500000E+00\n"
                        "        12  0.000000E+00  0.000000E+00 -1.250000E-01\n\n stresses ...\n")
            self.assertEqual(FEA._parse_displacements(p), {1: (0.001, -0.002, 3.5), 12: (0.0, 0.0, -0.125)})
            with open(p, "w") as f:
                f.write("nothing here\n")
            self.assertEqual(FEA._parse_displacements(p), {})
        finally:
            cleanup(d)

    def test_the_materials_are_the_shops_woods_plus_the_rest(self):
        import json
        shop = json.load(open(os.path.join(SHOP, "materials.json"), encoding="utf-8"))["materials"]
        m = FEA.available_materials(SHOP)
        for k, v in shop.items():
            self.assertEqual((m[k]["kind"], m[k]["E_gpa"], m[k]["MOR_mpa"], m[k]["name"]), ("orthotropic_wood", float(v["E_gpa"]), float(v["MOR_mpa"]), v["name"]))
            self.assertAlmostEqual(m[k]["density_kg_m3"], float(v.get("density_lb_ft3", 35.0)) * 16.018463, delta=0.06)
        for k in ("baltic_birch_plywood", "a36_steel", "aluminum_6061", "petg", "pla"):
            self.assertEqual(m[k]["id"], k)
            self.assertGreater(m[k]["E_gpa"], 0)
        self.assertEqual(set(m), set(shop) | set(FEA.EXTRA_MATERIALS))


def board_step(folder, name, length, width, thick):
    """a plain board as a STEP file (mm), X along its length, lying flat: written by gmsh itself, hidden"""
    with open(os.path.join(folder, name + ".geo"), "w") as f:
        f.write('SetFactory("OpenCASCADE");\nBox(1) = {0, 0, 0, %.6f, %.6f, %.6f};\nSave "%s.step";\n' % (length, width, thick, name))
    fem._run([os.path.join(fem.BIN, "gmsh.exe"), name + ".geo", "-0"], folder, timeout=120)
    return os.path.join(folder, name + ".step")


@needs_fem
class AgainstBeamTheory(unittest.TestCase):
    """test_fem's rail: 30 x 3 x 7/8 in pine"""
    L, B, H = 30 * IN, 3 * IN, 0.875 * IN

    @classmethod
    def setUpClass(cls):
        cls.d = tempfile.mkdtemp(prefix="cozy_fea_")
        cls.step = board_step(cls.d, "rail", cls.L, cls.B, cls.H)
        cls.mats = FEA.available_materials(SHOP)
        cls.I = cls.B * cls.H ** 3 / 12

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.d)

    def run_it(self, **kw):
        return FEA.run_study(self.step, SHOP, work_dir=tempfile.mkdtemp(prefix="run_", dir=self.d), **kw)

    def test_a_rail_on_its_two_ends_matches_beam_theory_at_every_mesh(self):
        """the study's own defaults: 225 lbf over a 4 in patch at mid span, the rail resting on its two ends"""
        E = self.mats["pine"]["E_gpa"] * 1000
        F, c = 225 * FEA.LBF_N, 4 * IN
        sig = (F * self.L / 4 - F * c / 8) * (self.H / 2) / self.I
        sag = F / (384 * E * self.I) * (8 * self.L ** 3 - 4 * self.L * c ** 2 + c ** 3) / IN
        for fine in ("coarse", "normal"):
            with self.subTest(fine):
                r = self.run_it(material="pine", mesh_fineness=fine)
                self.assertLess(abs(r["sag_in"] / sag - 1), 0.04, (r["sag_in"], sag))
                self.assertLess(abs(r["max_stress_mpa"] / sig - 1), 0.06, (r["max_stress_mpa"], sig))
                self.assertEqual(r["light"], "red")                 # safe 2.1 times over, but it sags 5/8 in: past L/120
                self.assertAlmostEqual(r["safety_factor"], self.mats["pine"]["MOR_mpa"] / sig, delta=0.15)
                self.assertEqual((r["grain_axis"], r["span_frac"], r["load_lbf"]), ("X", "30 in", 225.0))
                self.assertEqual(r["sag_limit_frac"], "1/8 in")     # L/240
                self.assertEqual(r["sag_frac"], FEA.frac_64(r["sag_in"]))
                self.assertIn(r["sag_frac"], r["why"])

    def test_a_cantilever_with_a_load_on_its_tip_matches_beam_theory(self):
        E = self.mats["pine"]["E_gpa"] * 1000
        F, a = 10 * FEA.LBF_N, 1 * IN
        c = self.L - a / 2                                           # the load's middle, from the wall
        sag = F * c * c * (3 * self.L - c) / (6 * E * self.I) / IN
        sig = F * c * (self.H / 2) / self.I
        r = self.run_it(material="pine", support_preset="cantilever_x0", load_kind="tip", load_lbf=10.0, patch_in=1.0)
        self.assertLess(abs(r["sag_in"] / sag - 1), 0.04, (r["sag_in"], sag))
        self.assertLess(abs(r["max_stress_mpa"] / sig - 1), 0.10, (r["max_stress_mpa"], sig))
        twice = self.run_it(material="pine", support_preset="cantilever_x0", load_kind="tip", load_lbf=20.0, patch_in=1.0)
        self.assertAlmostEqual(twice["sag_in"] / r["sag_in"], 2.0, delta=0.01)       # twice the load, twice the sag
        self.assertAlmostEqual(twice["safety_factor"] / r["safety_factor"], 0.5, delta=0.01)
        other = self.run_it(material="pine", support_preset="cantilever_x1", load_kind="tip", load_lbf=10.0, patch_in=1.0)
        self.assertGreater(other["sag_in"], 0)                       # held at the far end: a study, not a refusal

    def test_steel_sags_less_by_its_stiffness_and_goes_green(self):
        pine = self.run_it(material="pine", support_preset="cantilever_x0", load_kind="tip", load_lbf=5.0, patch_in=1.0, mesh_fineness="coarse")
        steel = self.run_it(material="a36_steel", support_preset="cantilever_x0", load_kind="tip", load_lbf=5.0, patch_in=1.0, mesh_fineness="coarse")
        self.assertAlmostEqual(pine["sag_in"] / steel["sag_in"], 200.0 / self.mats["pine"]["E_gpa"], delta=0.06 * 200.0 / self.mats["pine"]["E_gpa"])
        self.assertEqual(steel["light"], "green")
        self.assertIn("isotropic", steel["why"])
        self.assertIn("grain", pine["why"])

    def test_the_boards_own_weight_adds_sag(self):
        bare = self.run_it(material="pine", load_lbf=20.0, mesh_fineness="coarse")
        own = self.run_it(material="pine", load_lbf=20.0, mesh_fineness="coarse", include_gravity=True)
        self.assertGreater(own["sag_in"], bare["sag_in"])
        self.assertTrue(own["include_gravity"])

    def test_the_mesh_for_the_window_is_whole(self):
        r = self.run_it(material="walnut", load_lbf=20.0, mesh_fineness="coarse")
        m = r["mesh"]
        n = len(m["positions_mm"])
        self.assertEqual((len(m["displacements_mm"]), len(m["von_mises_mpa"]), len(m["safety_factor"])), (n, n, n))
        self.assertEqual(len(m["triangles"]), r["surface_triangles"])
        self.assertEqual({i for t in m["triangles"] for i in t}, set(range(n)))     # every skin node used, none out of range
        xs = [p[0] for p in m["positions_mm"]]
        self.assertAlmostEqual(min(xs), 0.0, delta=0.01)
        self.assertAlmostEqual(max(xs), self.L, delta=0.01)
        self.assertGreater(r["auto_deform_scale"], 1.0)
        self.assertEqual(r["material_id"], "walnut")

    def test_what_it_cannot_study_is_refused(self):
        with self.assertRaises(FileNotFoundError):
            FEA.run_study(os.path.join(self.d, "no such.step"), SHOP)
        with self.assertRaises(ValueError) as e:
            self.run_it(material="unobtainium")
        self.assertIn("pine", str(e.exception))                      # it says what it does have

    def test_the_commands(self):
        from cozy.core.api import Cozy
        eng, p = temp_engine()
        try:
            c = Cozy("Joe", eng)
            self.assertEqual(c.fea_materials(), FEA.available_materials(eng.shop.root))
            r = c.fea_run(self.step, material="pine", load_lbf=20.0, mesh_fineness="coarse")
            self.assertIn(r["light"], ("green", "yellow", "red"))
            self.assertEqual(r["material_id"], "pine")
        finally:
            cleanup(p)


if __name__ == "__main__":
    unittest.main()
