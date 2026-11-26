"""TASK_012 (11-23-2026), Cash: a relief longer than Cash's 47 1/2 x 47 1/2 in bed, end to end.

A 60 in x 6 in signboard relief is split by tile_relief into Tile 1 + Tile 2 (a 1/2 in blended seam, a 6 in waste strip behind the part so
a dog row falls in it). Each tile is then CAMd like any relief (rough + finish) and Tile 1 also bores the two 20 mm registration holes;
every program must pass the engine's own audit AND CozyCheck (W.generate's pass_), and every move must stay inside Cash's bed.

Bugs this locks (found by this test):
  * tile_relief never passed `waste` to the plan, so a relief always got the 1.5 in default: no dog row in the strip, no pinned
    registration, whatever board Joe had;
  * a tile's .json held real depths but did not say "absolute", so relief_cam.load lifted each tile's own highest point to the stock top:
    Tile 2 (which never reaches the top here) carved higher than Tile 1 - a step at the seam the blend is there to prevent."""
import json
import math
import os
import re
import unittest

import numpy as np

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.nest import bed as BED
from cozy.nest import tile as TILE
from cozy.vector import relief_cam as RC
from cozy.vector import workspace as W

BED_IN = 47.5                 # Cash's cutting area, both ways
W_IN, H_IN, DEPTH, WASTE, BLEND, RES = 60.0, 6.0, 0.125, 6.0, 0.5, 0.05
PIN_R = 0.787 / 2             # the 20 mm dog pin


def circle(cx, cy, r, n=48):
    return dict(closed=True, pts=[[cx + r * math.cos(2 * math.pi * k / n), cy + r * math.sin(2 * math.pi * k / n)] for k in range(n)])


def moves(path):
    """every (x, y, z) the program goes to (modal G-code read simply: X/Y/Z words carry over)"""
    x = y = z = None
    out = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for raw in f:
            line = re.sub(r"\([^)]*\)", "", raw).upper()
            if line.startswith(("G53", "G28")) or "G53" in line:
                continue
            for k, v in re.findall(r"([XYZ])\s*(-?\d*\.?\d+)", line):
                if k == "X":
                    x = float(v)
                elif k == "Y":
                    y = float(v)
                else:
                    z = float(v)
            if None not in (x, y, z):
                out.append((x, y, z))
    return np.array(out)


class TileReliefEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng, cls.d = temp_engine()
        X, Y = np.meshgrid(np.arange(int(W_IN / RES) + 1) * RES, np.arange(int(H_IN / RES) + 1) * RES)
        # a carved band down the board: full height (the stock top) only near the left end, so Tile 2 never reaches the top
        frac = 1.0 - 0.15 * (X / W_IN) - 0.6 * np.exp(-((Y - H_IN / 2) / 1.2) ** 2) * (0.6 + 0.4 * np.sin(X / 3.0))
        cls.hm = os.path.join(cls.d, "sign 60.npy")
        np.save(cls.hm, np.clip(frac, 0.0, 1.0))
        cls.r = TILE.relief(cls.hm, W_IN, H_IN, DEPTH, os.path.join(cls.d, "tiles"), BLEND, res=RES, waste=WASTE)
        cls.meta = [json.load(open(f["meta"])) for f in cls.r["files"]]
        cls.c = Cozy("Joe", cls.eng)
        cls.gen = {}

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.d)

    # ------------------------------------------------------------------ the plan
    def test_1_two_tiles_each_inside_cashs_bed(self):
        p = self.r["plan"]
        self.assertEqual(p["count"], 2)
        self.assertEqual(len(self.r["files"]), 2)
        t1, t2 = p["tiles"]
        self.assertEqual(t1["part_x"][0], 0.0)
        self.assertEqual(t2["part_x"][1], W_IN)
        self.assertAlmostEqual(t1["part_x"][1] - t2["part_x"][0], BLEND, places=6, msg="the tiles overlap by the blend")
        self.assertEqual(p["slide"] % p["pitch"], 0.0, "the slide is whole dog pitches")
        for t in p["tiles"]:
            x0, y0, x1, y1 = t["g54_window"]
            self.assertGreaterEqual(min(x0, y0), 0.0)
            self.assertLessEqual(max(x1, y1), BED_IN, f"tile {t['n']} window past Cash's bed")

    def test_2_registration_holes_are_pinned_on_dog_holes(self):
        _, b = BED.profile()
        g = b["dog_grid"]
        cols, rows = BED.grid_lines(g)
        p = self.r["plan"]
        t1, t2 = p["tiles"]
        self.assertEqual(len(t1["registration_drill_g54"]), 2, "a 6 in waste strip has a dog row: Tile 1 drills two holes")
        self.assertEqual(t2["registration_drill_g54"], [], "the last tile drills none")
        self.assertIn("drop two 20 mm dog pins", t2["read_first"])
        h_top = TILE.BED.profile()[1].get("nesting", {}).get("fence_keepout_in", 2.0)
        for hx, hy in t1["registration_drill_g54"]:
            self.assertLessEqual(hx + PIN_R, BED_IN, "hole inside Cash's bed")
            self.assertGreater(hy - PIN_R, h_top + H_IN, "hole in the waste strip, clear of the part")
            self.assertLess(hy + PIN_R, h_top + H_IN + WASTE, "hole inside the board")
            self.assertTrue(any(abs(hx - c) < 1e-9 for c in cols) and any(abs(hy - r) < 1e-9 for r in rows), "drilled over a dog hole")
            self.assertTrue(any(abs(hx - p["slide"] - c) < 1e-9 for c in cols), "after the slide it sits over a dog hole again")
        self.assertEqual(self.meta[0]["registration_drill_g54"], [list(q) for q in t1["registration_drill_g54"]], "the tile file carries them")

    def test_3_tiles_carve_true_depths_and_meet_at_the_seam(self):
        """a tile's file is absolute: Tile 2 is read at its real depth, not lifted so its own top is the stock top"""
        self.assertTrue(all(m["absolute"] for m in self.meta))
        Z1, *_ = RC.load(self.r["files"][0]["npy"], 2.0, 2.0)
        Z2, *_ = RC.load(self.r["files"][1]["npy"], 2.0, 2.0)
        self.assertLess(float(Z2.max()), -0.005, "Tile 2 never reaches the stock top here - it must not be lifted to it")
        S = self.r["plan"]["slide"]
        j1 = int(round(S / RES))                                    # the seam's first column: Tile 1 still carves it in full
        np.testing.assert_allclose(Z1[:, j1], Z2[:, 0], atol=1e-6, err_msg="the two tiles disagree at the seam")
        self.assertTrue(np.all(Z1[:, -1] >= -1e-6), "Tile 1 fades to the stock top at the end of its blend")

    def test_3b_a_vacudog_point_that_is_not_a_dog_hole_is_refused(self):
        with self.assertRaisesRegex(ValueError, "not dog holes under this blank"):
            self.c.mfg_setup("T012 Bad Dogs", w="20", h="12", t="3/4", x=2, y=2, holddown="vacudogs", points=[[1.0, 1.0]])

    # ------------------------------------------------------------------ CAM: own audit + CozyCheck on every tile
    def _tile_job(self, n):
        if n in self.gen:
            return self.gen[n]
        m = self.meta[n - 1]
        x0, y0, x1, y1 = m["g54_window"]
        doc = f"T012 Sign Tile {n}"
        holes = m["registration_drill_g54"]
        w = max(x1, max([hx + PIN_R + 0.5 for hx, _ in holes], default=x1)) - x0
        st = self.c.mfg_setup(doc, w=str(round(w, 4)), h=str(H_IN + WASTE), t="3/4", x=x0, y=y0, holddown="vacudogs")
        if holes:                                  # the registration dog holes stay EMPTY (the READ FIRST says so): no VacuDog in them
            dogs = [p for p in st["holddown"]["points"] if all(math.hypot(p[0] + x0 - hx, p[1] + y0 - hy) > 1.0 for hx, hy in holes)]
            self.assertLess(len(dogs), len(st["holddown"]["points"]), "a VacuDog was placed under a registration hole")
            self.assertTrue(dogs)
            st = self.c.mfg_setup(doc, w=str(round(w, 4)), h=str(H_IN + WASTE), t="3/4", x=x0, y=y0, holddown="vacudogs", points=dogs)
            self.assertEqual(len(st["holddown"]["points"]), len(dogs))
            self.assertIn("leave those two dog holes EMPTY", m["read_first"])
        self.c.mfg_op(doc, "relief", [], label=f"Tile {n}", params=dict(file=self.r["files"][n - 1]["npy"], x=0.0, y=0.0))
        if holes:
            self.c.mfg_geometry(doc, "reg", [circle(hx - x0, hy - y0, PIN_R) for hx, hy in holes])
            self.c.mfg_op(doc, "bore", ["reg"], label="Registration holes", params=dict(depth="3/4"))
        out = []
        for s in W.plan(self.c, doc)["setups"]:
            for q in s["programs"]:
                out.append(W.generate(self.c, doc, q["id"], log=lambda msg: None))
        self.gen[n] = out
        return out

    def _check_green(self, n):
        rs = self._tile_job(n)
        self.assertTrue(rs, f"tile {n}: no programs")
        for r in rs:
            self.assertTrue(r["pass_"], f"tile {n} {r['program']}: {r['fails']}")
            mv = moves(r["file"])
            self.assertTrue(len(mv))
            self.assertGreaterEqual(float(mv[:, 0].min()), 0.0)
            self.assertGreaterEqual(float(mv[:, 1].min()), 0.0)
            self.assertLessEqual(float(mv[:, 0].max()), BED_IN, f"tile {n} {r['program']} travels past Cash's 47 1/2 in bed in X")
            self.assertLessEqual(float(mv[:, 1].max()), BED_IN, f"tile {n} {r['program']} travels past Cash's 47 1/2 in bed in Y")
        return rs

    def test_4_tile_1_relief_and_registration_holes_green(self):
        rs = self._check_green(1)
        self.assertTrue(any("Registration" in r["program"] or "bore" in r["program"].lower() for r in rs) or len(rs) >= 2,
                        [r["program"] for r in rs])

    def test_5_tile_2_relief_green_and_clear_of_the_pins(self):
        rs = self._check_green(2)
        S = self.r["plan"]["slide"]
        pins = [(hx - S, hy) for hx, hy in self.meta[0]["registration_drill_g54"]]
        for r in rs:
            mv = moves(r["file"])
            cut = mv[mv[:, 2] < 0.0]
            for px, py in pins:
                self.assertGreater(float(np.min(np.hypot(cut[:, 0] - px, cut[:, 1] - py))), PIN_R + 0.125,
                                   f"tile 2 {r['program']} cuts into the dog pin at G54 ({px}, {py})")


if __name__ == "__main__":
    unittest.main()
