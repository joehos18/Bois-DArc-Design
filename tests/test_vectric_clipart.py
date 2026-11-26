"""Joe's purchased Vectric clipart -> Cozy reliefs (cozy/relief/vectric_clipart.py, 10-20)."""
import os
import struct
import tempfile
import unittest

import numpy as np

import common  # noqa: F401  (puts the engine on the path)
from cozy.relief import vectric_clipart as vc


class Grid(unittest.TestCase):
    def test_the_row_width_is_found_from_the_data(self):
        for w, h in ((300, 120), (512, 512), (777, 250)):
            yy, xx = np.mgrid[0:h, 0:w]
            g = (np.sin(xx / 17.0) + np.cos(yy / 11.0) + 2) * 10000
            g[: h // 5] = 0                                       # background, like a clip's margins
            self.assertEqual(vc.row_width(g.astype(np.uint16).ravel(), lo=100, hi=2000), w, (w, h))

    def test_the_outline_sizes_the_model_and_a_stray_pair_does_not(self):
        pts = [(-70.0, -60.0), (70.0, -60.0), (70.0, 60.0), (-70.0, 60.0)] * 10
        b = b"\xff\xff\x01\x00\x0avdLineSpan" + b"".join(b"\x00\x00" + struct.pack("<dd", *p) + b"\x00" * 8 for p in pts)
        b += struct.pack("<dd", 2900.0, -2900.0)                  # one stray pair
        self.assertAlmostEqual(vc.outline_span(b), 140.0, delta=0.5)
        self.assertIsNone(vc.outline_span(b"\x00" * 64))


@unittest.skipUnless(os.path.isdir(vc.SRC), "Joe's clipart folder is not on this machine")
class JoesClipart(unittest.TestCase):
    def test_a_purchased_model_becomes_a_relief_the_right_way_up(self):
        path = os.path.join(vc.SRC, "Design&Make", "Western Scenes - Cattle Roping", "Cowboy Lassoing Calf.v3m")
        if not os.path.exists(path):
            self.skipTest("model not here")
        r = vc.read_v3m(path)
        self.assertEqual(r["h"].shape, (2000, 2000))
        self.assertAlmostEqual(float(r["h"].max()), 1.0)
        self.assertTrue(4.0 < r["width_mm"] / 25.4 < 7.0, r["width_mm"])
        self.assertTrue(0.2 < r["depth_mm"] / 25.4 < 0.6, r["depth_mm"])
        # the horse's legs are near the BOTTOM of the picture: more relief in the lower half's rows than at the very top
        h = r["h"]
        self.assertGreater((h[1300:1600] > 0).mean(), (h[0:200] > 0).mean())
        with tempfile.TemporaryDirectory() as d:
            m = vc.convert(path, "Western", out_root=d, force=True)
            self.assertTrue(os.path.exists(m["heightmap"]))
            from PIL import Image
            with Image.open(m["heightmap"]) as im:
                self.assertEqual(im.mode[:3], "I;1")              # 16-bit, one channel

    def test_the_catalog_knows_ready_models_from_previews(self):
        c = vc.catalog()
        if not any(e["state"] == "ready" for e in c):
            self.skipTest("no locally converted Vectric clipart on this host")
        self.assertTrue(all(e["state"] == "ready" or "preview" in e["state"] or e["state"].startswith("2D") for e in c))


if __name__ == "__main__":
    unittest.main()
