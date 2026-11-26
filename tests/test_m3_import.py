"""M3 import (plan 7h, engine side): a REAL sample of each format from Joe's files, sizes and units checked. A sample missing on this
machine skips (Area51 / GOLF_SIM have no designs folder); the formats we make ourselves are always tested."""
import os
import tempfile
import unittest

import numpy as np

import common  # noqa: F401  (puts the cozycad root on sys.path)

from cozy.io import detect, universal

D = r"/path/to/workspace\Claude\designs\critters\cnc"
SAMPLES = {
    "dxf": os.path.join(D, "chip_outline.dxf"),
    "stl": os.path.join(D, "chip_face_carving.stl"),
    "png16": os.path.join(D, "chip_heightmap.png"),
    "png": os.path.join(D, "chip_front.png"),
    "json": os.path.join(D, "chip_parts.json"),
}


def have(k):
    return unittest.skipUnless(os.path.exists(SAMPLES[k]), f"needs {SAMPLES[k]}")


class RealSamples(unittest.TestCase):
    @have("dxf")
    def test_chip_outline_dxf(self):
        s = universal.read_summary(SAMPLES["dxf"])
        self.assertEqual(s["kind"], "vector")
        self.assertAlmostEqual(s["size_in"][0], 7.2982, 3)                 # Chip is 7.3 x 9.03 in (the Fusion build)
        self.assertAlmostEqual(s["size_in"][1], 9.03, 3)
        self.assertIn("OUTLINE_all_layers", s["layers"])
        self.assertEqual(s["layers"]["SCREWS"]["closed"], 4)

    @have("stl")
    def test_chip_carving_stl(self):
        s = universal.read_summary(SAMPLES["stl"])
        self.assertEqual(s["kind"], "mesh")
        self.assertGreater(s["triangles"], 1000)
        self.assertLess(max(s["size"]), 20)                                  # inches, not millimetres

    @have("png16")
    def test_heightmap_picture(self):
        s = universal.read_summary(SAMPLES["png16"])
        self.assertIn(s["kind"], ("heightmap", "picture"))
        self.assertGreater(s["width_px"], 100)


C = r"/path/to/workspace\Claude\designs"
EVERY = [  # (file, kind, a check) - one real file of each type found on Rowan 10-18
    (os.path.join(C, "bath_builtins", "packet_test", "Bath Hutch - Production Packet R1.pdf"), "vector", lambda s: s["size_in"] == [8.5, 11.0]),
    (os.path.join(C, "longhorn_console", "fusion_out", "longhorn_console_60.step"), "cad", lambda s: s["count"] == 31),
    (os.path.join(C, "bath_builtins", "cam", "mesh", "bridge_back_A.stl"), "mesh", lambda s: s["size"] == [20.25, 24.5, 0.25]),
    (os.path.join(C, "desk10", "joined", "bottom_L.ply"), "mesh", lambda s: s["size"] == [15.5, 31.5, 0.75]),
    (os.path.join(C, "h3_split", "royal_armchair_44in_600k.glb"), "mesh", lambda s: abs(s["size"][2] - 44.0) < 0.01),
    (os.path.join(C, "cnc_table_r6", "phone", "IMG_1540.HEIC"), "picture", lambda s: (s["width_px"], s["height_px"]) == (3024, 4032)),
    (os.path.join(C, "crown", "firefly_test", "firefly_crest_crop_hi3d_relief.exr"), "heightmap", lambda s: s["bits"] == 32),
    (os.path.join(C, "bath_builtins", "cam", "nc", "H01BD.nc"), "gcode", lambda s: s["units"] == "in"),
    (os.path.join(C, "longhorn_console", "fusion_out", "cutlist.csv"), "table", lambda s: s["rows"] > 0),
    (os.path.join(C, "entry_table", "vcarve", "et_aprons_0p75.crv"), "closed", lambda s: "own app" in s["route"]),
    (os.path.join(C, "longhorn_console", "fusion_out", "longhorn_console_60.f3d"), "closed", lambda s: "own app" in s["route"]),
]


class EveryType(unittest.TestCase):
    def test_real_files(self):
        seen = 0
        for f, kind, ok in EVERY:
            if not os.path.exists(f):
                continue
            with self.subTest(f=os.path.basename(f)):
                s = universal.read_summary(f)
                self.assertEqual(s["kind"], kind)
                self.assertTrue(ok(s), s)
                seen += 1
        if not seen:
            self.skipTest("no real samples on this machine")


class MadeHere(unittest.TestCase):
    def test_every_kind_is_detected(self):
        d = tempfile.mkdtemp()
        files = {"a.nc": "G20\nG90\nT2 M6\nS18000 M3\nG0 X1 Y1\nG1 Z-0.1 F20\nM30\n", "b.csv": "name,qty,T,W,L\nshelf,2,0.75,7.25,20\n",
                 "c.rlf": "x", "d.crv": "x", "e.f3d": "x", "f.step": "ISO-10303-21;\n", "g.dwg": "AC1032", "h.eps": "%!PS-Adobe-3.0 EPSF-3.0\n"}
        for n, t in files.items():
            with open(os.path.join(d, n), "w") as f:
                f.write(t)
        k = {n: detect.detect(os.path.join(d, n))["kind"] for n in files}
        self.assertEqual(k["a.nc"], "gcode")
        self.assertEqual(k["b.csv"], "table")
        for n in ("c.rlf", "d.crv", "e.f3d"):
            self.assertEqual(k[n], "closed", n)                              # closed formats: never decoded
        self.assertEqual(k["f.step"], "cad")
        self.assertEqual(k["g.dwg"], "vector")
        s = universal.read_summary(os.path.join(d, "a.nc"))
        self.assertEqual((s["tools"], s["units"]), ([2], "in"))

    def test_step_read_through_freecad(self):
        from cozy import fc
        fc.load()
        import Part
        d = tempfile.mkdtemp()
        p = os.path.join(d, "box.step")
        Part.makeBox(25.4 * 2, 25.4 * 3, 25.4 * 0.75).exportStep(p)          # a 2 x 3 x 3/4 in block, written in mm like every STEP
        r = universal.read_cad(p)
        b = r["bodies"][0]["box_in"]
        self.assertTrue(np.allclose(b[3:], [2, 3, 0.75], atol=1e-4))
        self.assertAlmostEqual(r["bodies"][0]["volume_in3"], 4.5, 3)


if __name__ == "__main__":
    unittest.main()
