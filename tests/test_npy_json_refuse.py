"""Rowan 10-28 (machine safety): a heightmap .npy is never imported at a guessed size.
No .json beside it, or a .json with no resolution, is refused on every import path
(relief_cam.load, curved_inlay.from_relief via relief_cam, gadgets_ops rotary3d, shapes
load/combine); with a good .json an 18 x 18 in map keeps its size. Same texts as the Rust port."""
import json
import os
import shutil
import tempfile
import unittest

import numpy as np

from cozy.relief import shapes as SH
from cozy.vector import curved_inlay as CI
from cozy.vector import gadgets_ops as GO
from cozy.vector import relief_cam as RC

NO_JSON = "no .json beside masked.npy: size unknown, cannot import"
NO_RES = "masked.json has no resolution (res_in): size unknown, cannot import"


class NpyJsonRefuse(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="cozy-npy-json-")
        self.addCleanup(shutil.rmtree, self.d, True)

    def map(self, meta=None):
        """37 x 37 cells at 0.5 in = 18 x 18 in (the old 0.01 fallback made it 0.36 in)"""
        p = os.path.join(self.d, "masked.npy")
        np.save(p, -np.tile(np.arange(37) * 0.01, (37, 1)).astype(np.float32))
        if meta is not None:
            with open(os.path.join(self.d, "masked.json"), "w") as f:
                json.dump(meta, f)
        return p

    def rotary3d(self, p):
        op = dict(kind="rotary3d", tool=7, eff=dict(file=p))
        return GO.build(op, dict(stock=[0, 0, 18, 18], rotary=dict(dia=4.0)), None, [])

    # -- no .json beside the .npy
    def test_relief_cam_refuses_no_json(self):
        with self.assertRaises(ValueError) as c:
            RC.load(self.map())
        self.assertEqual(str(c.exception), NO_JSON)

    def test_curved_inlay_from_relief_refuses_no_json(self):
        with self.assertRaises(ValueError) as c:
            CI.from_relief(self.map(), 0.0, 0.0)
        self.assertEqual(str(c.exception), NO_JSON)

    def test_rotary3d_refuses_no_json(self):
        with self.assertRaises(ValueError) as c:
            self.rotary3d(self.map())
        self.assertEqual(str(c.exception), NO_JSON)

    def test_shapes_combine_refuses_no_json(self):
        p = self.map()
        with self.assertRaises(ValueError) as c:
            SH.combine(p, p, "merge_high", os.path.join(self.d, "out.npy"))
        self.assertEqual(str(c.exception), NO_JSON)

    # -- a .json with no resolution
    def test_relief_cam_refuses_json_without_res(self):
        with self.assertRaises(ValueError) as c:
            RC.load(self.map(dict(w_in=18.0, res_in=0, res=None)))
        self.assertEqual(str(c.exception), NO_RES)

    def test_curved_inlay_from_relief_refuses_json_without_res(self):
        with self.assertRaises(ValueError) as c:
            CI.from_relief(self.map(dict(absolute=False)), 0.0, 0.0)
        self.assertEqual(str(c.exception), NO_RES)

    def test_rotary3d_refuses_json_without_res(self):
        with self.assertRaises(ValueError) as c:
            self.rotary3d(self.map(dict(w_in=18.0)))
        self.assertEqual(str(c.exception), NO_RES)

    def test_shapes_combine_refuses_when_neither_json_has_res(self):
        p = self.map(dict(w_in=18.0))
        with self.assertRaises(ValueError) as c:
            SH.combine(p, p, "merge_high", os.path.join(self.d, "out.npy"))
        self.assertEqual(str(c.exception), NO_RES)

    # -- a good .json: the 18 x 18 keeps its size
    def test_relief_cam_good_json_keeps_18_by_18(self):
        Z, x0, y0, res = RC.load(self.map(dict(res_in=0.5)))
        self.assertEqual(res, 0.5)
        self.assertEqual(((Z.shape[1] - 1) * res, (Z.shape[0] - 1) * res), (18.0, 18.0))

    def test_curved_inlay_good_json_keeps_18_by_18(self):
        hs, _ = CI.from_relief(self.map(dict(res_in=0.5)), 0.0, 0.0)
        self.assertEqual(tuple(hs.bounds), (0.0, 0.0, 18.0, 18.0))

    def test_shapes_load_good_json_keeps_its_res(self):
        z, res = SH._load(self.map(dict(res_in=0.5)))
        self.assertEqual((z.shape, res), ((37, 37), 0.5))

    def test_rotary3d_good_json_is_not_refused(self):
        try:
            self.rotary3d(self.map(dict(res_in=0.5)))
        except Exception as e:                                   # other missing op fields are not this test's business
            self.assertNotIn("size unknown", str(e))


if __name__ == "__main__":
    unittest.main()