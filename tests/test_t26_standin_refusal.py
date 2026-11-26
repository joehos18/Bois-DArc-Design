"""T26 (Paris CNC backlog, builds on T19): a safety number that is a STAND-IN must not read green silently.

T19 (filed, not applied) named the stand-ins and put them in cozy/vector/standins.py. T26 makes the two
places that turn a stand-in holder into a "clean pass" refuse by name instead of passing:
  - cam_machine_sim: the collet-nut / stick-out / clamp / screw heights in HOLDER are stand-ins; a program
    judged with them must carry the named stand-in warning and cannot read all_pass.
  - the rotary reach (rotary3d): the collet-nut radius is a stand-in; the reach/rough/finish result
    surfaces the named stand-in rather than a silent clean pass.

RED on base+T19 (T26 absent): cam_machine_sim reads all_pass True with no stand-in key, and rotary3d has
no holder_standins.  GREEN on base+T19+T26.

Test-only guard; nothing applied to a shared repo, no machine, no network.
"""
import os
import shutil
import tempfile
import unittest

import numpy as np

from common import ROOT, cleanup, temp_engine


def dome_tris(w=6.0, h=4.0, n=24, base=-0.35, rise=0.3, pad=None):
    xs, ys = np.linspace(0, w, n + 1), np.linspace(0, h, int(n * h / w) + 1)
    X, Y = np.meshgrid(xs, ys)
    r = np.hypot(X - w * 0.4, Y - h / 2)
    Z = np.maximum(base, base + rise * np.sqrt(np.clip(1 - (r / (min(w, h) * 0.35)) ** 2, 0, 1)))
    if pad is not None:
        Z = np.where((X > pad[0]) & (X < pad[2]) & (Y > pad[1]) & (Y < pad[3]), base + 0.2, Z)
    out = []
    for i in range(len(ys) - 1):
        for j in range(len(xs) - 1):
            p = [(X[i][j], Y[i][j], Z[i][j]), (X[i + 1][j], Y[i + 1][j], Z[i + 1][j]),
                 (X[i + 1][j + 1], Y[i + 1][j + 1], Z[i + 1][j + 1]), (X[i][j + 1], Y[i][j + 1], Z[i][j + 1])]
            out += [p[0], p[1], p[2], p[0], p[2], p[3]]
    return [c for v in out for c in v]


def rect(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


class T26(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from cozy.core.api import Cozy
        from cozy.libs.shop import Shop
        from cozy.vector import workspace as W
        cls.eng, cls.d = temp_engine()
        cls.shop_dir = tempfile.mkdtemp(prefix="cozy_shop_")
        shutil.rmtree(cls.shop_dir)
        shutil.copytree(os.path.join(ROOT, "shopdata"), cls.shop_dir)
        cls.eng.shop = Shop(cls.shop_dir)
        cls._env = os.environ.get("COZY_SHOPDATA")
        os.environ["COZY_SHOPDATA"] = cls.shop_dir
        cls.c = Cozy("Joe", cls.eng)
        c = cls.c
        c.mfg_setup("T26", w="4", h="4", t="1", x=2, y=3, holddown="vacudogs")
        c.mfg_model("T26", tris=dome_tris(4, 4, n=12, base=-0.25, rise=0.2))
        c.mfg_op("T26", "parallel", [], label="Finish", params=dict(stepover=0.06))
        r = W.generate(c, "T26", "op1/main", log=lambda m: None)
        cls.gen_pass = r["pass_"]

    @classmethod
    def tearDownClass(cls):
        if cls._env is None:
            os.environ.pop("COZY_SHOPDATA", None)
        else:
            os.environ["COZY_SHOPDATA"] = cls._env
        from cozy.vector import bits as B
        B.load_custom()
        cleanup(cls.d)
        shutil.rmtree(cls.shop_dir, ignore_errors=True)

    def test_a_standin_holder_cannot_read_green(self):
        """the default sim holder is a stand-in: the sim must NOT read all_pass and must name it."""
        self.assertTrue(self.gen_pass, "the program under test must generate green")
        ms = self.c.cam_machine_sim("T26")
        self.assertTrue(ms["programs"] and ms["programs"][0]["checked"], "the program must have been judged")
        self.assertIn("standins", ms, "the sim result must surface the stand-ins it relied on")
        self.assertTrue(ms["standins"], "a stand-in holder must produce a named warning, not a silent pass")
        self.assertFalse(ms["all_pass"], "a program judged with a stand-in holder cannot read green")
        joined = " ".join(ms["standins"]).lower()
        self.assertIn("stand-in", joined)
        self.assertIn("collet nut", joined)

    def test_b_a_measured_holder_control(self):
        """a fully measured holder is NOT gated: no stand-in note, and all_pass is the real check only."""
        measured = dict(nut_dia=1.336, stick_extra=0.5, clamp_height=1.0, screw_height=0.15)
        ms = self.c.cam_machine_sim("T26", holder=measured)
        self.assertEqual(ms["standins"], [], "a measured holder must leave no stand-in warning")
        real = all(p["pass_"] for p in ms["programs"] if p.get("checked"))
        self.assertEqual(ms["all_pass"], real, "a measured holder is gated only by the real check")

    def test_c_rotary_reach_names_the_standin(self):
        from cozy.vector import rotary3d as R3
        self.assertTrue(R3.holder_standins("nut"), "the rotary nut holder is a stand-in - the reach must name it")
        self.assertFalse(R3.holder_standins("extender"), "the Amana extender is a specification, not a stand-in")


if __name__ == "__main__":
    unittest.main()
