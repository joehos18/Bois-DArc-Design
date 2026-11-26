"""Regression tests for the 4 3D carving strategy bugs uncovered by the 5/8 in deep 19-strategy torture test:
1. cam3d.horizontal / flat: continuous swept-cutter clearance prevents gouging steep curved flanks adjacent to flat floors.
2. cam3d.morph / blend: audit zone matches the swept ribbon between two open guide curves (clipped to boundary), not the whole boundary.
3. cam_ops._build_profile3d: finish pass audit region matches `side` (not narrower `band`), avoiding false gouge on sloped tops while still catching real gouges.
4. workspace.build relief detail/fine tapered ball: caps single plunge at peck_limit - 0.02 instead of step=None, preserving R4 single-pass everywhere shallow while preventing CozyCheck plunge failures on deep 5/8 in reliefs.
"""
import os
import shutil
import tempfile
import unittest

import numpy as np
from shapely.geometry import box as sbox

from common import ROOT, cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.libs.shop import Shop
from cozy.vector import cam3d as C3
from cozy.vector import cam3d_safety as C3S
from cozy.vector import sim
from cozy.vector import workspace as W


def _steep_dome_relief(w=6.0, h=4.0, res=0.02, depth=0.625):
    nx, ny = int(round(w / res)) + 1, int(round(h / res)) + 1
    xs, ys = np.linspace(0.0, w, nx), np.linspace(0.0, h, ny)
    X, Y = np.meshgrid(xs, ys)
    Z = np.full((ny, nx), -depth, dtype=np.float64)
    r = np.hypot(X - 2.2, Y - 2.0) / 1.05
    Z = np.maximum(Z, -depth + (depth - 0.04) * np.sqrt(np.clip(1.0 - r * r, 0.0, 1.0)))
    dx = np.maximum(np.maximum(3.85 - X, X - 5.05), 0.0)
    dy = np.maximum(np.maximum(1.10 - Y, Y - 2.90), 0.0)
    Z = np.maximum(Z, np.clip(-0.25 - 1.35 * np.hypot(dx, dy), -depth, -0.25))
    edge_d = np.minimum(np.minimum(X - 0.35, (w - 0.35) - X), np.minimum(Y - 0.35, (h - 0.35) - Y))
    rim = np.where(edge_d <= 0.0, 0.0, np.clip(-edge_d * 3.5, -depth, 0.0))
    Z = np.clip(np.where(edge_d <= 0.0, 0.0, np.maximum(Z, rim)), -depth, 0.0)
    return xs, ys, Z


def _grid_tris(xs, ys, Z):
    ny, nx = Z.shape
    out = []
    for i in range(ny - 1):
        for j in range(nx - 1):
            p00 = (float(xs[j]), float(ys[i]), float(Z[i, j]))
            p10 = (float(xs[j + 1]), float(ys[i]), float(Z[i, j + 1]))
            p11 = (float(xs[j + 1]), float(ys[i + 1]), float(Z[i + 1, j + 1]))
            p01 = (float(xs[j]), float(ys[i + 1]), float(Z[i + 1, j]))
            out.extend((*p00, *p10, *p11, *p00, *p11, *p01))
    return out


class TestCam3dTortureFixes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng, cls.d = temp_engine()
        cls.shop_dir = tempfile.mkdtemp(prefix="cozy_shop_tt_")
        shutil.rmtree(cls.shop_dir)
        shutil.copytree(os.path.join(ROOT, "shopdata"), cls.shop_dir, ignore=shutil.ignore_patterns("freelib", "pictures"))
        cls.eng.shop = Shop(cls.shop_dir)
        cls._env = os.environ.get("COZY_SHOPDATA")
        os.environ["COZY_SHOPDATA"] = cls.shop_dir
        cls.c = Cozy("Joe", cls.eng)

    @classmethod
    def tearDownClass(cls):
        if cls._env is None:
            os.environ.pop("COZY_SHOPDATA", None)
        else:
            os.environ["COZY_SHOPDATA"] = cls._env
        cleanup(cls.d)
        shutil.rmtree(cls.shop_dir, ignore_errors=True)

    def test_horizontal_and_flat_never_gouge_steep_dome_foot(self):
        xs, ys, Z = _steep_dome_relief()
        x0, y0, res = 2.0, 3.0, float(xs[1] - xs[0])
        bnd = sbox(2.4, 3.4, 7.6, 6.6)
        for clear in (False, True):
            segs, _ = C3.horizontal(Z, x0, y0, res, bnd, 2, 0.4, 100.0, 15.0, top=np.zeros_like(Z), step=0.125, clear=clear)
            self.assertTrue(segs)
            worst_dip = max(C3S.pass_dip(Z, x0, y0, res, 2, np.asarray(s["pts"], float)) for s in segs)
            self.assertLessEqual(worst_dip, 1e-4, f"clear={clear}: swept move penetrates dome foot by {worst_dip:.4f}")

    def test_morph_and_blend_guide_curve_zone_matches_swept_ribbon(self):
        xs, ys, Z = _steep_dome_relief()
        x0, y0, res = 2.0, 3.0, float(xs[1] - xs[0])
        bnd = sbox(2.4, 3.4, 7.6, 6.6)
        rails = [np.array([[2.6, 3.8], [7.4, 4.0]]), np.array([[2.6, 6.2], [7.4, 6.0]])]
        for fn in (C3.morph, C3.blend):
            segs_r, info_r = fn(Z, x0, y0, res, bnd, 7, 0.05, 300.0, 40.0, curves=rails)
            self.assertTrue(segs_r)
            self.assertLess(info_r["zone"].area, bnd.area * 0.85, "guide-curve zone must stay inside the swept ribbon")
            segs_full, info_full = fn(Z, x0, y0, res, bnd, 7, 0.05, 300.0, 40.0, curves=None)
            self.assertTrue(segs_full)
            self.assertAlmostEqual(info_full["zone"].area, bnd.area, places=3, msg="no guide curves keeps full boundary")

    def test_profile3d_finish_region_covers_side_band_without_false_gouge(self):
        c, doc = self.c, "TT Profile3D Fix"
        c.mfg_setup(doc, w="6", h="4", t="1", x=2.0, y=3.0, holddown="vacudogs", date="11-26-2026")
        xs = np.linspace(1.0, 5.0, 81)
        ys = np.linspace(0.75, 3.25, 51)
        X, Y = np.meshgrid(xs, ys)
        r2 = np.clip(((X - 3.0) / 2.0) ** 2 + ((Y - 2.0) / 1.25) ** 2, 0.0, 1.0)
        Zm = -0.04 - 0.31 * r2
        c.mfg_model(doc, tris=_grid_tris(xs, ys, Zm), res=0.02, outside="floor")
        c.mfg_op(doc, "profile3d", [], label="Profile3D", params=dict(cut_depth="5/8"))
        for pid in ("op1/rough", "op1/main"):
            r = W.generate(c, doc, pid, log=lambda m: None)
            self.assertTrue(r["pass_"], f"{pid} failed: {r['fails']}")
            self.assertGreater(1.0 + r["audit"]["lowest_z"], 0.35, "3/8 in solid backing wood preserved")

    def test_relief_tapered_ball_detail_respects_peck_limit_on_deep_relief(self):
        c, doc = self.c, "TT Relief Detail Plunge"
        xs, ys, Z = _steep_dome_relief(res=0.02, depth=0.625)
        npy = os.path.join(self.d, "deep_5_8.npy")
        np.save(npy, (Z - Z.min()).astype(np.float32))
        with open(os.path.join(self.d, "deep_5_8.json"), "w", encoding="utf-8") as fh:
            fh.write('{"res_in": 0.02, "origin_in": [0.0, 0.0]}')
        c.vector_new(doc, 6.0, 4.0, 1.0, material="pine", x=2.0, y=3.0, date="11-26-2026")
        c.mfg_setup(doc, w="6", h="4", t="1", material="pine", x=2.0, y=3.0, holddown="vacudogs", date="11-26-2026")
        c.mfg_geometry(doc, "box", [dict(closed=True, pts=[[0.4, 0.4], [5.6, 0.4], [5.6, 3.6], [0.4, 3.6]])])
        c.vector_add_op(doc, "relief", ["box"], file=npy, x=0.0, y=0.0, depth="5/8", label="Deep",
                        stepover=0.05, detail_tool=8, detail_stepover=0.04)
        for pid in ("op1/rough", "op1/main", "op1/detail"):
            r = W.generate(c, doc, pid, log=lambda m: None)
            self.assertTrue(r["pass_"], f"{pid} failed: {r['fails']}")
            self.assertGreater(1.0 + r["audit"]["lowest_z"], 0.35, "3/8 in solid backing wood preserved")


if __name__ == "__main__":
    unittest.main()
