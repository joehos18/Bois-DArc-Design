"""Joe's Carveco relief library -> Cozy reliefs (cozy/relief/carveco_rlf.py, 10-20)."""
import json
import os
import struct
import tempfile
import unittest

import numpy as np

import common  # noqa: F401  (puts the engine on the path)
from cozy.relief import carveco_rlf as cr


def _runs(mask):
    """the outline as Carveco writes it: top bit = inside, low 7 bits = count, long runs split into 127s"""
    out, flat, i = bytearray(), mask.ravel(), 0
    while i < len(flat):
        j = i
        while j < len(flat) and flat[j] == flat[i]:
            j += 1
        n = j - i
        while n > 0:
            k = min(n, 127)
            out.append(k | (0x80 if flat[i] else 0)); n -= k
        i = j
    return bytes(out)


def fake_rlf(path, mask, w_real=12.0, h_real=6.0, zmax=0.57, zmin=0.0, unit='"', seed=1):
    """a file laid out like Carveco's (the height block is filler: real files carry it encrypted)"""
    h, w = mask.shape
    s = lambda v: (lambda b: bytes([len(b)]) + b)(f"{v:.6f}".encode())
    text = (f"\r\n  Relief  RELIEF FILE   Relief   20 OCT 2026\r\n  Relief is {w} pixels wide by {h} pixels high\r\n"
            f"  In real units the relief is {w_real:.2f}{unit} wide by {h_real:.2f}{unit} high\r\n"
            f"  Maximum height in the relief is {zmax:.2f}{unit}, minimum height is {zmin:.2f}{unit}\r\n").encode()
    b = b"\x04\x01\x00\x01" + struct.pack(">HH", w, h) + b"\x01" + s(w_real) + s(h_real) + s(zmax) + s(zmin) + s(23890.9)
    b += b"\x01\x02\x00\x22" + s(0) + s(0) + s(0) + b"\x03\x00\x01\x00\x00\x00\x00" + _runs(mask)
    b += "0123456789abcdef0123456789abcdef".encode("utf-16-be")
    b += np.random.default_rng(seed).integers(0, 256, 13 + 2 * int(mask.sum()), dtype=np.uint8).tobytes()
    pv = np.zeros((120, 120, 3), np.uint8); pv[:, :] = (0x65, 0x21, 0x87); pv[0, 0] = (1, 2, 3)   # stored bottom row first, BGR
    b += pv.tobytes() + b"\x65\x87\x21\x43"
    with open(path, "wb") as f:
        f.write(text + b"\x1a" + b)


def blob(w=300, h=150):
    yy, xx = np.mgrid[0:h, 0:w]
    m = ((xx - w * 0.4) / (w * 0.3)) ** 2 + ((yy - h * 0.6) / (h * 0.3)) ** 2 < 1
    m[5, 5] = True                                               # a lone pixel near the TOP-left
    return m


class Reader(unittest.TestCase):
    def test_the_outline_sizes_and_preview_are_read_the_right_way_up(self):
        m = blob()
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "Blob.rlf")
            fake_rlf(p, m)
            r = cr.read_rlf(p)
        self.assertEqual(r["size_px"], [300, 150])
        self.assertTrue(np.array_equal(r["mask"], m))
        self.assertTrue(r["mask"][5, 5])                          # row 0 = the picture's top
        self.assertEqual(r["inside_px"], int(m.sum()))
        self.assertAlmostEqual(r["width_mm"], 12 * 25.4, places=3)   # inch file
        self.assertAlmostEqual(r["z_max_mm"], 0.57 * 25.4, places=3)
        self.assertEqual(r["units"], "in")
        self.assertTrue(r["layout_ok"])
        self.assertTrue(r["heights_encrypted"])
        self.assertEqual(tuple(r["preview"][-1, 0]), (3, 2, 1))   # bottom row first, BGR -> RGB, row 0 = top

    def test_a_broken_outline_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "Bad.rlf")
            fake_rlf(p, blob())
            raw = bytearray(open(p, "rb").read())
            raw[raw.index(b"\x1a") + 1] = 0x05                   # not the layout we know
            open(p, "wb").write(bytes(raw))
            with self.assertRaises(ValueError):
                cr.read_rlf(p)


class Convert(unittest.TestCase):
    def _export(self, d, rel, mask, zmin, zmax):
        """stand-in for Carveco's 16-bit TIFF export: 0..65535 = min..max, the background at 0 mm"""
        from PIL import Image
        yy, xx = np.mgrid[0:mask.shape[0], 0:mask.shape[1]]
        z = np.where(mask, zmin + (zmax - zmin) * (0.3 + 0.7 * np.sin(xx / 40.0) ** 2), 0.0)
        if zmin < 0:
            z = np.where(mask, -np.abs(z) - 0.01, 0.0)            # a dish: carved below the background
        g = np.round((z - zmin) / (zmax - zmin) * 65535).astype(np.uint16)
        os.makedirs(os.path.join(d, "tif"), exist_ok=True)
        Image.fromarray(g).save(os.path.join(d, "tif", cr.tif_name(rel)))
        return z

    def test_a_relief_becomes_open_files_with_the_right_heights(self):
        m = blob()
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "src", "Animals"))
            fake_rlf(os.path.join(d, "src", "Animals", "Blob.rlf"), m, w_real=100, h_real=50, zmax=3.0, zmin=0.0, unit="mm")
            z = self._export(d, os.path.join("Animals", "Blob.rlf"), m, 0.0, 3.0)
            meta = cr.convert(os.path.join("Animals", "Blob.rlf"), os.path.join(d, "src"), os.path.join(d, "tif"), os.path.join(d, "out"))
            for k in ("heightmap", "stl"):
                self.assertTrue(os.path.exists(meta[k]), k)
            self.assertEqual(meta["check"]["outline_mismatch_px"], 0)
            self.assertAlmostEqual(meta["width_mm"], 100.0)
            self.assertAlmostEqual(meta["depth_mm"], 3.0)
            from PIL import Image
            with Image.open(meta["heightmap"]) as im:
                self.assertEqual(im.mode[:3], "I;1")
                h = np.array(im) / 65535.0
            self.assertLess(np.abs(h * 3.0 - z).max(), 3.0 / 30000)
            n = int.from_bytes(open(meta["stl"], "rb").read()[80:84], "little")
            self.assertEqual(os.path.getsize(meta["stl"]), 84 + 50 * n)
            side = json.load(open(meta["heightmap"].replace("_hm16.png", "_relief.json")))
            self.assertEqual(side["engine"], "Carveco library")

    def test_a_dish_below_zero_keeps_its_rim_at_zero(self):
        m = blob()
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "src", "Dishes"))
            fake_rlf(os.path.join(d, "src", "Dishes", "Bowl.rlf"), m, w_real=10, h_real=5, zmax=0.0, zmin=-1.0)
            self._export(d, os.path.join("Dishes", "Bowl.rlf"), m, -25.4, 0.0)
            info = cr.read_rlf(os.path.join(d, "src", "Dishes", "Bowl.rlf"))
            z, g = cr.heights_mm(os.path.join(d, "tif", cr.tif_name(os.path.join("Dishes", "Bowl.rlf"))), info)
            self.assertAlmostEqual(float(z[~m].max()), 0.0, places=3)
            self.assertLess(float(z[m].max()), 0.0)
            self.assertEqual(cr.outline_check(g, info)["outline_mismatch_px"], 0)


class StlGrid(unittest.TestCase):
    def test_a_big_relief_gets_an_stl_under_30_mb(self):
        big = dict(width_mm=48 * 25.4, height_mm=48 * 25.4)          # a 48 in frame, 2016 px
        s = cr.stl_step_in(big, (2016, 2016))
        self.assertLessEqual(cr.stl_bytes(big, s), 30 * 2**20)
        self.assertGreater(cr.stl_bytes(big, s - 0.005), 30 * 2**20)  # no coarser than it has to be
        small = dict(width_mm=6 * 25.4, height_mm=3 * 25.4)          # a 6 in clip, 2000 px: 0.01 in as the Vectric clips
        self.assertAlmostEqual(cr.stl_step_in(small, (1000, 2000)), 0.01)
        coarse = dict(width_mm=10 * 25.4, height_mm=10 * 25.4)       # 10 in at 200 px: never finer than its own pixels
        self.assertAlmostEqual(cr.stl_step_in(coarse, (200, 200)), 0.05)
        m = blob()                                                   # and the size estimate is the size written
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "t.stl")
            info = dict(width_mm=101.6, height_mm=50.8)
            from cozy.relief.vectric_clipart import write_stl
            write_stl(m.astype(float), info["width_mm"], info["height_mm"], 3.0, p, step_in=0.02)
            self.assertEqual(os.path.getsize(p), cr.stl_bytes(info, 0.02))


class Library(unittest.TestCase):
    def test_the_carveco_folder_is_its_own_root_and_not_listed_twice(self):
        from cozy.relief import library
        from PIL import Image
        with tempfile.TemporaryDirectory() as d:
            for sub in ("Animals", os.path.join("Carveco", "Rose")):
                os.makedirs(os.path.join(d, sub))
            Image.fromarray(np.zeros((8, 8), np.uint16)).save(os.path.join(d, "Animals", "Horse_hm16.png"))
            Image.fromarray(np.zeros((8, 8), np.uint16)).save(os.path.join(d, "Carveco", "Rose", "Petal 1_hm16.png"))
            roots = [dict(r) for r in library.DEFAULT_ROOTS if "Cozy Clipart" in r["path"]]
            self.assertEqual(len(roots), 2)
            for r in roots:
                r["path"] = r["path"].replace(r"/path/to/shop-drive\1 Joes Folder\Cozy Clipart", d)
            old = library.roots
            library.roots = lambda: roots
            try:
                got = {(e["name"], e["engine"]) for e in library.scan()}
            finally:
                library.roots = old
        self.assertEqual(got, {("Horse_hm16", "Vectric clipart"), ("Petal 1_hm16", "Carveco library")})


@unittest.skipUnless(os.path.isdir(cr.SRC), "Joe's Carveco relief folder is not on this machine")
class JoesReliefs(unittest.TestCase):
    def test_every_file_has_the_layout_we_read(self):
        bad = []
        for d, _s, fs in os.walk(cr.SRC):
            for f in fs:
                if f.lower().endswith(".rlf") and not cr.read_rlf(os.path.join(d, f))["layout_ok"]:
                    bad.append(f)
        self.assertEqual(bad, [])

    def test_the_ant_is_the_size_carveco_says(self):
        p = os.path.join(cr.SRC, "Animals", "Ant.rlf")
        if not os.path.exists(p):
            self.skipTest("Ant not here")
        r = cr.read_rlf(p)
        self.assertEqual(r["size_px"], [1000, 1000])
        self.assertAlmostEqual(r["width_mm"], 25.0)
        self.assertAlmostEqual(r["z_max_mm"], 1.357946)
        self.assertEqual(r["inside_px"], 186284)                  # = the non-zero pixels of Carveco's own TIFF export of it


if __name__ == "__main__":
    unittest.main()
