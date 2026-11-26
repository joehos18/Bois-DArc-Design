"""Cozy CAD SCULPT workspace (M5, 10-19), engine side: reliefs opened from every source, shapes from vectors built on the relief's own
grid (the same maths as the shape editor), exports that read back, and the SAVE round trip - what the window sculpted is exactly what
the slot gives back and exactly what the relief CAM loads."""
import json
import os
import tempfile
import unittest

import numpy as np

from common import DOOR, cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.relief import sculpt as S
from cozy.relief import shapes
from cozy.vector import relief_cam as RC

SQUARE = dict(closed=True, pts=[[1, 1], [3, 1], [3, 2.5], [1, 2.5]])


def bumpy(nx=161, ny=101, res=0.025):
    y, x = np.mgrid[0:ny, 0:nx] * res
    return (0.2 * np.exp(-((x - 2) ** 2 + (y - 1.25) ** 2) / 0.4) + 0.03 * np.sin(5 * x) ** 2).astype(np.float32), res


class Files(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        cleanup(self.d)

    def test_write_read_keeps_heights_and_cell(self):
        z, res = bumpy()
        m = S.write(z, res, os.path.join(self.d, "a.npy"), source="test")
        z2, m2 = S.read(m["npy"])
        self.assertTrue(np.array_equal(z, z2))
        self.assertEqual((m2["res_in"], m2["nx"], m2["ny"]), (res, 161, 101))
        self.assertAlmostEqual(m2["w_in"], 4.0)
        self.assertAlmostEqual(m2["h_in"], 2.5)

    def test_blank_is_flat_at_its_base_and_refuses_huge(self):
        z, res = S.blank(6, 4, 0.02, base=0.05)
        self.assertEqual(z.shape, (201, 301))
        self.assertTrue(np.all(z == np.float32(0.05)))
        with self.assertRaises(ValueError):
            S.blank(47, 47, 0.001)

    def test_exports_read_back(self):
        z, res = bumpy()
        npy = S.export(z, res, os.path.join(self.d, "r.npy"))["path"]
        self.assertTrue(np.array_equal(S.load(npy)[0], z), "an npy keeps its own floor")
        exr = S.export(z, res, os.path.join(self.d, "r.exr"))
        ze, re_, _ = S.load(exr["path"], width_in=4.0)
        self.assertAlmostEqual(re_, res)
        self.assertLess(float(np.abs(ze - (z - z.min())).max()), 1e-6, "EXR keeps the float heights")
        png = S.export(z, res, os.path.join(self.d, "r.png"))
        zp, rp, _ = S.load(png["path"], width_in=4.0, depth_in=png["depth_in"])
        self.assertLess(float(np.abs(zp - (z - z.min())).max()), png["depth_in"] / 65535 * 1.01 + 1e-4, "16-bit PNG: one step")
        with self.assertRaises(ValueError):
            S.load(png["path"], width_in=4.0)                       # a picture needs its depth
        stl = S.export(z, res, os.path.join(self.d, "r.stl"), units="mm")
        self.assertEqual(stl["units"], "mm")
        zs, rs, notes = S.load(stl["path"], res=res)
        self.assertEqual(zs.shape, z.shape)
        self.assertLess(float(np.abs(zs - (z - z.min())).max()), 1e-4, "STL (mm) reads back in inches at the same grid")
        self.assertIn("mm", notes[0])

    def test_stl_is_a_closed_solid(self):
        import trimesh
        z, res = bumpy(41, 31, 0.05)
        p = S.export(z, res, os.path.join(self.d, "s.stl"), units="in", base_in=0.25)["path"]
        m = trimesh.load(p, force="mesh")
        self.assertTrue(m.is_watertight)
        self.assertGreater(m.volume, 0)
        self.assertAlmostEqual(float(m.bounds[0][2]), float(z.min()) - 0.25, places=4)

    def test_rlf_reads_through_carvecos_own_stl_export(self):
        z, res = bumpy(81, 51, 0.05)
        rlf = os.path.join(self.d, "Rose 3.rlf")
        with open(rlf, "wb") as f:
            f.write(b"closed Carveco data - never read")
        S.export(z, res, os.path.join(self.d, "Rose 3.stl"), units="mm")
        os.remove(os.path.join(self.d, "Rose 3.json"))              # Carveco's own export has no sidecar: mm is assumed for .rlf
        zr, rr, notes = S.load(rlf, res=res)
        self.assertLess(float(np.abs(zr - (z - z.min())).max()), 1e-4)
        self.assertIn("Carveco", notes[-1])
        # Joe's exported library: Rose\Rose 3.rlf -> My Reliefs\Rose_Rose3.stl
        lib, cat = os.path.join(self.d, "My Reliefs"), os.path.join(self.d, "Rose")
        os.makedirs(lib)
        os.makedirs(cat)
        rlf2 = os.path.join(cat, "Rose 3.rlf")
        with open(rlf2, "wb") as f:
            f.write(b"closed")
        S.export(z, res, os.path.join(lib, "Rose_Rose3.stl"), units="mm")
        old, S.CARVECO_STL = S.CARVECO_STL, (lib,)
        try:
            self.assertEqual(os.path.basename(S.rlf_to_stl(rlf2)[0]), "Rose_Rose3.stl")
        finally:
            S.CARVECO_STL = old


class Shapes(unittest.TestCase):
    def test_shape_on_the_grid_matches_the_shape_editor(self):
        d = tempfile.mkdtemp()
        try:
            for prof in shapes.PROFILES:
                m = shapes.from_vectors(None, [SQUARE], prof, height=0.3, angle=30, base=0.02, res=0.01, out=os.path.join(d, f"{prof}.npy"))
                ref = np.load(m["npy"])
                x0, y0 = m["origin_in"]
                z = S.shape([SQUARE], prof, 0.3, 30, 0.02, x0, y0, 0.01, ref.shape[1], ref.shape[0])
                self.assertLess(float(np.abs(z - ref).max()), 1e-6, prof)
        finally:
            cleanup(d)

    def test_dome_peaks_at_its_height_inside_the_outline_only(self):
        z = S.shape([SQUARE], "dome", 0.25, 45, 0.0, 0.0, 0.0, 0.02, 201, 151)
        self.assertAlmostEqual(float(z.max()), 0.25, places=2)
        self.assertEqual(float(z[0:40, :].max()), 0.0, "nothing below y = 0.8 (the outline starts at 1)")
        with self.assertRaises(ValueError):
            S.shape([SQUARE], "dome", 0.25, 45, 0, 10, 10, 0.02, 20, 20)


class SaveRoundTrip(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng, cls.d = temp_engine()
        cls.c = Cozy("Rowan", cls.eng)

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.d)

    def test_1_new_relief_job_save_open_and_cam_read_exactly_what_was_sculpted(self):
        c = self.c
        o = c.sculpt_open(w="4", h="2-1/2", res="0.025")
        self.assertEqual((o["nx"], o["ny"]), (161, 101))
        z, res = bumpy()
        S.write(z, res, o["npy"])                                    # the window's brushes wrote its working file
        r = c.sculpt_save("Sculpt Test", "sculpt", o["npy"], note="every brush")
        self.assertIn("new relief job", r["made"])
        self.assertEqual(r["asset"], "assets/sculpt_v1.png")
        self.assertEqual(r["npy_rel"], "assets/sculpt_v1.npy")
        slots = c.relief_slots("Sculpt Test")
        self.assertEqual(slots[0]["slot"], "sculpt")
        self.assertAlmostEqual(slots[0]["w_in"], 4.0)
        self.assertEqual(slots[0]["history"][-1]["op"], "sculpt")
        back = c.sculpt_open(doc="Sculpt Test", slot="sculpt")
        self.assertTrue(np.array_equal(np.load(back["npy"]), z), "the slot gives back exactly what was sculpted")
        Z, x0, y0, rres = RC.load(r["npy"], 2.0, 2.0)
        self.assertEqual(rres, res)
        self.assertTrue(np.array_equal(Z, z.astype(float) - float(z.max())), "the relief CAM reads exactly what was sculpted")
        # a second save is the next version; the first stays
        S.write(z * 0.5, res, o["npy"])
        r2 = c.sculpt_save("Sculpt Test", "sculpt", o["npy"])
        self.assertEqual(r2["asset"], "assets/sculpt_v2.png")
        self.assertTrue(os.path.exists(c.store.p("Sculpt Test", "assets", "sculpt_v1.npy")))
        self.assertEqual(len(c.relief_slots("Sculpt Test")[0]["history"]), 2)

    def test_2_the_relief_op_takes_the_saved_file_as_it_is(self):
        c = self.c
        c.mfg_setup("Sculpt Test", w="6", h="4-1/2", t="3/4", x=2, y=2, holddown="screws")
        saved = c.store.p("Sculpt Test", "assets", "sculpt_v2.npy")
        c.mfg_op("Sculpt Test", "relief", [], label="Sculpted", params=dict(file=saved, x=1.0, y=1.0))
        st = c.mfg_state("Sculpt Test")
        q = [q for s in st["tree"]["setups"] for q in s["programs"] if q["op"] == "op1"]
        self.assertTrue(q)
        used = c.store.p("Sculpt Test", *st["ops"][0]["file"].split("/"))
        with open(saved, "rb") as a, open(used, "rb") as b:
            self.assertEqual(a.read(), b.read(), "the op cuts a byte-identical copy of the saved sculpt")
        self.assertGreater(float(np.load(used).max()), 0.05)

    def test_3_a_part_owned_slot_keeps_its_depth(self):
        c = self.c
        c.create("Door S", DOOR)
        o = c.sculpt_open(doc="Door S", slot="door_field")
        z = np.load(o["npy"])
        size = {s["slot"]: s for s in c.relief_slots("Door S")}["door_field"]
        self.assertAlmostEqual(float(z.max()), size["depth_in"], places=3)
        r = c.sculpt_save("Door S", "door_field", o["npy"], note="no change")
        self.assertEqual(r["notes"], [])
        back = np.load(c.sculpt_open(doc="Door S", slot="door_field")["npy"])
        self.assertTrue(np.array_equal(back, z))
        self.assertNotIn("door_field", c.store.recipe("Door S").get("relief_sizes", {}))

    def test_4c_an_export_base_typed_as_a_fraction_stays_that_thick(self):
        import trimesh
        o = self.c.sculpt_open(w=2, h=1, res=0.1)
        e = self.c.sculpt_export(o["npy"], os.path.join(self.d, "base.stl"), units="in", base_in="1/8")
        self.assertAlmostEqual(e["base_in"], 0.125, places=4)
        m = trimesh.load(e["path"])
        self.assertAlmostEqual(float(m.bounds[1][2] - m.bounds[0][2]), 0.125, places=3)

    def test_4b_a_shape_placed_with_fractions_stays_on_that_grid(self):
        s = self.c.sculpt_shape([SQUARE], "dome", height="1/4", angle=45, base="1/16", x0="1/2", y0="1/4", res="1/50", nx=200, ny=160)
        self.assertAlmostEqual(s["max_in"], 0.3125, places=3)
        self.assertGreater(s["cells"], 0)
        with self.assertRaises(ValueError):
            self.c.sculpt_shape([SQUARE], "dome", height="1/4", angle="1/2", x0=0, y0=0, res=0.05, nx=80, ny=70)

    def test_4_shape_and_export_commands(self):
        c = self.c
        s = c.sculpt_shape([SQUARE], "round", height="1/8", x0=0, y0=0, res=0.02, nx=201, ny=151)
        self.assertAlmostEqual(s["max_in"], 0.125, places=3)
        o = c.sculpt_open(w=2, h=1, res=0.02)
        e = c.sculpt_export(o["npy"], os.path.join(self.d, "out", "flat.stl"), units="in")
        self.assertEqual(e["fmt"], "stl")
        with open(os.path.splitext(e["path"])[0] + ".json") as f:
            self.assertEqual(json.load(f)["stl_units"], "in")


if __name__ == "__main__":
    unittest.main()
