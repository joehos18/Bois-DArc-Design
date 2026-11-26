"""R2-1 strength light (plan 7a FEM): gmsh + CalculiX from FreeCAD 1.1, checked against beam theory; structural parts only."""
import json
import os
import unittest

from common import MAP, ROOT, cleanup, temp_engine

FEM_BIN = r"C:\Program Files\FreeCAD 1.1\bin"
needs_fem = unittest.skipUnless(os.path.exists(os.path.join(FEM_BIN, "ccx.exe")), "needs FreeCAD 1.1's gmsh + ccx")


@needs_fem
class BeamTheory(unittest.TestCase):
    def test_simply_supported_rail_matches_beam_theory(self):
        from cozy import fc, fem
        fc.load()
        import Part
        mat = json.load(open(os.path.join(ROOT, "shopdata", "materials.json")))["materials"]["pine"]
        L, B, H = 30.0, 3.0, 0.875
        r = fem.beam_check(Part.makeBox(L, B, H), "x", mat, load_lbf=225.0, name="rail")
        F, E = 225 * fem.LBF_N, mat["E_gpa"] * 1000
        Lm, Bm, Hm, c = L * 25.4, B * 25.4, H * 25.4, 4 * 25.4
        I = Bm * Hm ** 3 / 12
        sig = (F * Lm / 4 - F * c / 8) * (Hm / 2) / I
        sag = F / (384 * E * I) * (8 * Lm ** 3 - 4 * Lm * c ** 2 + c ** 3) / 25.4
        self.assertLess(abs(r["stress_mpa"] / sig - 1), 0.03)
        self.assertLess(abs(r["sag_in"] / sag - 1), 0.02)
        self.assertEqual(r["light"], "red")                                 # 7/8 x 3 pine over 30 in: SF 2.1 but sags 0.6 in
        cleanup(r["folder"])

    def test_a_stout_short_rail_is_green(self):
        from cozy import fc, fem
        fc.load()
        import Part
        mat = json.load(open(os.path.join(ROOT, "shopdata", "materials.json")))["materials"]["white_oak"]
        r = fem.beam_check(Part.makeBox(16.0, 3.0, 1.75), "x", mat, name="stretcher")
        self.assertEqual(r["light"], "green", r["why"])
        cleanup(r["folder"])


@needs_fem
class DoorStrength(unittest.TestCase):
    def test_only_structural_parts_unless_named(self):
        from cozy.core.api import Cozy
        from test_sc_import import HAS_SC, make_door
        if not HAS_SC:
            self.skipTest("needs solidcraft-cli")
        import tempfile
        eng, d = temp_engine()
        sc = tempfile.mkdtemp(prefix="cozy_scfem_")
        try:
            c = Cozy("Rowan", eng)
            c.import_solidcraft("SC Door", make_door(sc), reliefs={"door_field": MAP})
            r = c.wait(c.strength("SC Door"), 600)["result"]
            self.assertEqual((r["light"], r["parts"]), ("grey", []))         # a door has no load-bearing part marked
            st = c.wait(c.strength("SC Door", part="stile_R"), 600)
            self.assertEqual(st["status"], "done", st.get("error"))
            p = st["result"]["parts"][0]
            self.assertEqual((p["component"], round(p["span_in"], 3)), ("door/door_stile", 17.875))   # laid flat along its grain
        finally:
            cleanup(d)
            cleanup(sc)


if __name__ == "__main__":
    unittest.main()
