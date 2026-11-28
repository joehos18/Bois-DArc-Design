"""End-to-end Cash first-cut readiness & machine-safety tests (2026-11-27).

Verifies:
1. cam_nc_combine supports BOTH Cash (.nc, Masso G3, G28 G91 Z0.) and Tango (Tango - ... .ngc,
   Redline RTS-2, G53 G0 Z0., redline.check_file clean).
2. Tilted-leaf joinery refuses Tango up front (folding vertical leaf is Cash-only).
3. A complete Cash first-cut pine calibration & 3D relief job (2D Pocket, Peck Drill, 90 deg V-Carve,
   5/8 in 3D Relief in 1 in stock preserving 3/8 in solid backing wood, and Tabbed Profile Cutout)
   passes own audit, CozyCheck, MassoPost.check, fractional Cut List with IDC checklist on Line 1,
   and READ FIRST.
"""
import os
import shutil
import tempfile
import unittest

import numpy as np

from common import ROOT, cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.libs.shop import Shop
from cozy.post import masso as MP
from cozy.post import redline as RL
from cozy.vector import readfirst as RF
from cozy.vector import tilted_leaf as TL
from cozy.vector import workspace as W


def _rect(x0, y0, w, h):
    return dict(closed=True, pts=[[x0, y0], [x0 + w, y0], [x0 + w, y0 + h], [x0, y0 + h]])


def _circle(cx, cy, r, n=32):
    a = np.linspace(0.0, 2.0 * np.pi, n, endpoint=False)
    return dict(closed=True, pts=[[float(cx + r * np.cos(t)), float(cy + r * np.sin(t))] for t in a])


def _relief_dome_tris(x0, y0, w, h, base=-0.625, rise=0.525, n=28):
    """Build a 5/8 in deep carved medallion inside 1 in stock (leaves 3/8 in solid backing wood)."""
    xs = np.linspace(x0, x0 + w, n + 1)
    ys = np.linspace(y0, y0 + h, n + 1)
    X, Y = np.meshgrid(xs, ys)
    cx, cy = x0 + w / 2.0, y0 + h / 2.0
    rad = min(w, h) * 0.36
    r = np.hypot(X - cx, Y - cy)
    Z = np.where(r <= rad, base + rise * np.sqrt(np.clip(1.0 - (r / rad) ** 2, 0.0, 1.0)), base)
    # Keep 0.25 in outer rim at Z=0
    border = (X <= x0 + 0.25) | (X >= x0 + w - 0.25) | (Y <= y0 + 0.25) | (Y >= y0 + h - 0.25)
    Z = np.where(border, 0.0, Z)
    tris = []
    for i in range(n):
        for j in range(n):
            p00 = (float(X[i, j]), float(Y[i, j]), float(Z[i, j]))
            p10 = (float(X[i, j + 1]), float(Y[i, j + 1]), float(Z[i, j + 1]))
            p01 = (float(X[i + 1, j]), float(Y[i + 1, j]), float(Z[i + 1, j]))
            p11 = (float(X[i + 1, j + 1]), float(Y[i + 1, j + 1]), float(Z[i + 1, j + 1]))
            tris += [*p00, *p10, *p11, *p00, *p11, *p01]
    return tris


class TestCashCutReadiness(unittest.TestCase):
    def setUp(self):
        self.eng, self.d = temp_engine()
        self.tmp = tempfile.mkdtemp(prefix="cozy_cash_ready_")
        self.shop_dir = os.path.join(self.tmp, "shopdata")
        shutil.copytree(os.path.join(ROOT, "shopdata"), self.shop_dir)
        self.eng.shop = Shop(self.shop_dir)
        self._env = os.environ.get("COZY_SHOPDATA")
        os.environ["COZY_SHOPDATA"] = self.shop_dir
        self.c = Cozy("Joe", self.eng)

    def tearDown(self):
        if self._env is None:
            os.environ.pop("COZY_SHOPDATA", None)
        else:
            os.environ["COZY_SHOPDATA"] = self._env
        cleanup(self.d)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_01_cam_nc_combine_tango_and_cash(self):
        for mach, expect_ext, expect_prefix in (("Cash", ".nc", None), ("Tango", ".ngc", "Tango - ")):
            doc = f"Combine {mach}"
            self.c.mfg_setup(doc, w="8", h="6", t="3/4", x=2, y=2, holddown="vacudogs", machine=mach)
            self.c.mfg_geometry(doc, "pocket_box", [_rect(1.0, 1.0, 2.5, 2.0)])
            self.c.mfg_geometry(doc, "v_diamond", [dict(closed=True, pts=[[5.5, 2.0], [6.5, 3.0], [5.5, 4.0], [4.5, 3.0]])])
            self.c.mfg_op(doc, "pocket", ["pocket_box"], id="op1", label="Pocket", params=dict(depth=0.25))
            self.c.mfg_op(doc, "vcarve", ["v_diamond"], id="op2", label="Diamond")
            for q in [q for s in self.c.vector_tree(doc)["setups"] for q in s["programs"]]:
                r = W.generate(self.c, doc, q["id"], log=lambda m: None)
                self.assertTrue(r["pass_"], f"{mach} {q['id']} failed: {r.get('fails')}")
            self.c.cam_nc_program(doc, "Both", ops="op1, op2")
            out = os.path.join(self.tmp, f"out_{mach}")
            res = self.c.cam_nc_combine(doc, "Both", out)
            base = os.path.basename(res["file"])
            self.assertTrue(base.endswith(expect_ext), base)
            if expect_prefix:
                self.assertTrue(base.startswith(expect_prefix), base)
                self.assertEqual(RL.check_file(res["file"], "Tango"), [])
            else:
                lines = open(res["file"], encoding="ascii").read().splitlines()
                self.assertEqual(MP.MassoPost(self.c.shop.machine()).check(lines), [])
            text = open(res["file"], encoding="ascii").read().splitlines()
            self.assertEqual(text[-1], "M30")
            self.assertEqual(text.count("M30"), 1)
            self.assertEqual(res["machine"], mach)
            self.assertTrue(os.path.exists(res["read_first"]))

    def test_02_tilted_leaf_refuses_tango(self):
        fake_rec = {"name": "Angled Test", "machine": "Tango", "tilted": {"part": {"L": 24, "W": 3, "T": 1.5}, "joints": []}}
        with self.assertRaisesRegex(ValueError, "Cash only"):
            TL._plan(self.c, "Angled Test", fake_rec, {})

    def test_03_cash_first_cut_suite_all_green(self):
        doc = "Cash First Cut Proof"
        # 12 x 8 x 1 in pine blank on VacuDogs: 2D pocket, peck drill, 90 deg V-carve,
        # 5/8 in 3D domed relief (leaves 3/8 in solid backing wood), and tabbed profile cutout.
        self.c.mfg_setup(doc, w="12", h="8", t="1", x=2, y=2, holddown="vacudogs", machine="Cash")
        self.c.mfg_model(doc, tris=_relief_dome_tris(6.5, 1.5, 4.0, 4.0, base=-0.625, rise=0.525))
        self.c.mfg_geometry(doc, "outer", [_rect(0.5, 0.5, 11.0, 7.0)])
        self.c.mfg_geometry(doc, "pocket_cal", [_rect(1.25, 1.25, 2.5, 2.0)])
        self.c.mfg_geometry(doc, "drill_pts", [_circle(1.75, 5.5, 0.125), _circle(3.25, 5.5, 0.125)])
        self.c.mfg_geometry(doc, "v_star", [dict(closed=True, pts=[[5.25, 5.0], [6.25, 5.75], [5.25, 6.5], [4.25, 5.75]])])
        self.c.mfg_geometry(doc, "relief_box", [_rect(6.5, 1.5, 4.0, 4.0)])

        self.c.mfg_op(doc, "pocket", ["pocket_cal"], id="op1", label="Calibration Pocket", params=dict(depth=0.25))
        self.c.mfg_op(doc, "drill", ["drill_pts"], id="op2", label="Dowel Holes", params=dict(depth=0.5))
        self.c.mfg_op(doc, "vcarve", ["v_star"], id="op3", label="V-Carve Test")
        self.c.mfg_op(doc, "zlevel", ["relief_box"], id="op4", label="Relief Rough")
        self.c.mfg_op(doc, "parallel", ["relief_box"], id="op5", label="Relief Finish", params=dict(stepover=0.05))
        self.c.mfg_op(doc, "profile", ["outer"], id="op6", label="Perimeter Cutout", params=dict(depth=1.0, side="outside", tabs=4, tab_height=0.25, tab_width=0.75))

        tree = self.c.vector_tree(doc)
        progs = [q for s in tree["setups"] for q in s["programs"]]
        self.assertGreaterEqual(len(progs), 6)
        post = MP.MassoPost(self.c.shop.machine())
        for q in progs:
            res = W.generate(self.c, doc, q["id"], log=lambda m: None)
            self.assertTrue(res["pass_"], f"{q['label']} FAILED: {res.get('fails')}")
            lines = open(res["file"], encoding="ascii").read().splitlines()
            self.assertEqual(post.check(lines), [], f"MassoPost rejected {q['label']}")
            if q["op"] in ("op4", "op5"):
                zs = []
                for ln in lines:
                    code = ln.split("(")[0]
                    for tok in code.split():
                        if tok.startswith("Z"):
                            zs.append(float(tok[1:]))
                self.assertGreaterEqual(min(zs), -0.626, f"{q['label']} violated 3/8 in backing wood: min Z={min(zs)}")

        out_dir = os.path.join(self.tmp, "packet")
        os.makedirs(out_dir, exist_ok=True)
        RF.write(self.c, doc, self.c.vector_tree(doc), W.load_state(self.c, doc), out_dir)
        rf_txt = open(os.path.join(out_dir, "READ FIRST.md"), encoding="utf-8").read()
        cl_txt = open(os.path.join(out_dir, "CUT LIST.md"), encoding="utf-8").read()
        self.assertIn("**Machine: CASH**", rf_txt)
        self.assertIn("AIR PASS", rf_txt)
        self.assertIn("IDC Woodcraft CNC Operations Checklist", cl_txt.splitlines()[0])


if __name__ == "__main__":
    unittest.main()
