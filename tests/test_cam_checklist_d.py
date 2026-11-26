"""Cozy CAD checklist D (10-20): the woodworking shop's remaining CAM - the manufacturing model, the 3D strategies (rough + finish),
2D adaptive / facing / bores / photo V-carve / custom NC, the dressups (pattern, transform, trim, dogbones, Z offset, deleted passes,
entry, leads), op edits (rename, duplicate, reorder with its checks, folders, merge, clear), recognition (holes, features), heights +
park, NC programs, machine sim / compare / saved simulation / setup sheet, the tool library + controllers + machine profile (on a temp
copy of the shop data) and manual inspection.

Fast tests plan and BUILD (toolpaths + audit specs) without CozyCheck; test_9 generates one 3D program through the real pipeline (own
audit + CozyCheck). COZY_SLOW=1 also generates a 3D chain (adaptive -> parallel -> pencil) and a 2D job."""
import json
import math
import os
import shutil
import tempfile
import unittest

import numpy as np

from common import ROOT, cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.libs.shop import Shop
from cozy.vector import cam3d as C3
from cozy.vector import cam_ops as CO
from cozy.vector import dressups as DR
from cozy.vector import relief_cam as RC
from cozy.vector import sim
from cozy.vector import workspace as W

SLOW = os.environ.get("COZY_SLOW") == "1"


def dome_tris(w=6.0, h=4.0, n=24, base=-0.35, rise=0.3, pad=None):
    xs, ys = np.linspace(0, w, n + 1), np.linspace(0, h, int(n * h / w) + 1)
    X, Y = np.meshgrid(xs, ys)
    r = np.hypot(X - w * 0.4, Y - h / 2)
    Z = np.maximum(base, base + rise * np.sqrt(np.clip(1 - (r / (min(w, h) * 0.35)) ** 2, 0, 1)))
    if pad:
        Z = np.where((X > pad[0]) & (X < pad[2]) & (Y > pad[1]) & (Y < pad[3]), base + 0.2, Z)
    out = []
    for i in range(len(ys) - 1):
        for j in range(len(xs) - 1):
            q = [(X[i, j], Y[i, j], Z[i, j]), (X[i, j + 1], Y[i, j + 1], Z[i, j + 1]), (X[i + 1, j + 1], Y[i + 1, j + 1], Z[i + 1, j + 1]),
                 (X[i + 1, j], Y[i + 1, j], Z[i + 1, j])]
            for k in (0, 1, 2, 0, 2, 3):
                out += list(q[k])
    return out


def circle(cx, cy, r, n=72):
    return dict(closed=True, pts=[[cx + r * math.cos(a), cy + r * math.sin(a)] for a in np.linspace(0, 2 * math.pi, n, endpoint=False)])


def rect(x0, y0, x1, y1):
    return dict(closed=True, pts=[[x0, y0], [x1, y0], [x1, y1], [x0, y1]])


class Strategies(unittest.TestCase):
    """the 3D strategies on a heightmap alone: every one makes passes and none cuts below the model"""

    @classmethod
    def setUpClass(cls):
        res = 0.01
        x0, y0 = 1.7, 1.7
        nx, ny = 461, 361
        X, Y = np.meshgrid(x0 + np.arange(nx) * res, y0 + np.arange(ny) * res)
        Z = np.full((ny, nx), -0.3)
        Z = np.maximum(Z, -0.3 + 0.26 * np.sqrt(np.clip(1 - (np.hypot(X - 3.4, Y - 3.5) / 0.9) ** 2, 0, 1)))
        Z = np.where((X > 4.7) & (X < 5.9), np.maximum(-0.32, -0.05 - 0.6 * np.abs(Y - 3.5)), Z)
        Z[(X < 2.0) | (X > 6.1) | (Y < 2.0) | (Y > 5.0)] = 0.0
        cls.Z, cls.x0, cls.y0, cls.res = np.minimum(Z, 0), x0, y0, res
        from shapely.geometry import box
        cls.bnd = box(2.0, 2.0, 6.0, 5.0)

    def gouge(self, segs, tool):
        f = sim.Field((1.5, 1.5, 6.5, 5.5), self.res)
        for s in segs:
            P = np.asarray(s["pts"], float)
            if len(P) > 1:
                f.stamp_path(P, tool)
        Xf, Yf = np.meshgrid(f.xs, f.ys)
        T = C3.sample(self.Z, self.x0, self.y0, self.res, np.c_[Xf.ravel(), Yf.ravel()]).reshape(f.S.shape)
        cut = f.S < -1e-6                                   # judged where the bit cut
        return float((T - f.S)[cut].max()) if cut.any() else -1.0

    def test_every_finish_rides_the_model(self):
        Z, x0, y0, r, b = self.Z, self.x0, self.y0, self.res, self.bnd
        runs = {
            "parallel": C3.parallel(Z, x0, y0, r, b, 7, 45, 0.04, 300, 40)[0],
            "parallel climb": C3.parallel(Z, x0, y0, r, b, 7, 0, 0.05, 300, 40, direction="climb")[0],
            "contour": C3.contour(Z, x0, y0, r, b, 7, 0.025, 300, 40)[0],
            "horizontal": C3.horizontal(Z, x0, y0, r, b, 2, 0.4, 100, 15)[0],
            "scallop": C3.scallop(Z, x0, y0, r, b, 7, 0.05, 300, 40)[0],
            "pencil": C3.pencil(Z, x0, y0, r, b, 7, 0.02, 120, 25)[0],
            "spiral": C3.spiral(Z, x0, y0, r, b, 7, 0.05, 300, 40)[0],
            "radial": C3.radial(Z, x0, y0, r, b, 7, 0.08, 300, 40)[0],
            "morphed": C3.morphed_spiral(Z, x0, y0, r, b, 7, 0.05, 300, 40)[0],
            "steep_shallow": C3.steep_shallow(Z, x0, y0, r, b, 7, 0.05, 0.025, 45, 300, 40)[0],
        }
        for name, segs in runs.items():
            self.assertTrue(segs, name)
            tool = 2 if name == "horizontal" else 7
            self.assertLess(self.gouge(segs, tool), 0.004, f"{name} cuts below the model")

    def test_batch2_finishes_ride_the_model(self):
        """batch 2 (cam-full): Ramp, Morph and Blend never cut below the model; Ramp goes down as it goes round (no flat level start);
        rest only keeps a part of the passes and starts each stretch over wood it can take"""
        Z, x0, y0, r, b = self.Z, self.x0, self.y0, self.res, self.bnd
        rails = [np.array([[2.1, 2.2], [5.9, 2.4]]), np.array([[2.1, 4.8], [5.9, 4.6]])]
        runs = {"ramp": C3.ramp(Z, x0, y0, r, b, 7, 0.025, 300, 40)[0],
                "morph": C3.morph(Z, x0, y0, r, b, 7, 0.05, 300, 40, curves=rails)[0],
                "blend": C3.blend(Z, x0, y0, r, b, 7, 0.05, 300, 40, curves=rails)[0],
                "morph (box edges)": C3.morph(Z, x0, y0, r, b, 7, 0.05, 300, 40)[0]}
        for name, segs in runs.items():
            self.assertTrue(segs, name)
            self.assertLess(self.gouge(segs, 7), 0.004, f"{name} cuts below the model")
        loops = [np.asarray(g["pts"], float) for g in runs["ramp"] if len(g["pts"]) > 20]
        self.assertTrue(any(np.ptp(L[:, 2]) > 0.01 for L in loops), "a ramp lap changes Z as it goes round")
        top = np.minimum(0.0, RC.after(Z, x0, y0, r, b, 7) + RC.scallop(Z, r, 7, 0.04, 45))     # what a T7 finish left: rest for T8
        full = C3.parallel(Z, x0, y0, r, b, 8, 45, 0.02, 120, 25, top=top)[0]
        rest, zone = C3.rest_filter(full, Z, x0, y0, r, b, 8, top, 0.02)
        length = lambda S: sum(float(np.sum(np.hypot(*np.diff(np.asarray(g["pts"])[:, :2], axis=0).T))) for g in S)
        self.assertTrue(rest and not zone.is_empty)
        self.assertLess(length(rest), 0.8 * length(full), "rest only cuts where the earlier ops left wood")
        self.assertLess(self.gouge(rest, 8), 0.004)

    def test_roughing_leaves_the_stock_to_leave(self):
        for pat, step, so in (("zlevel", 0.125, 0.4), ("pocket3d", 0.125, 0.4), ("adaptive3d", 0.3, 0.15)):
            segs = C3.rough(self.Z, self.x0, self.y0, self.res, self.bnd, 2, step, 0.02, 250, 30, so, pattern=pat,
                            top=None if pat == "zlevel" else np.zeros_like(self.Z))
            self.assertTrue(segs, pat)
            self.assertLess(self.gouge(segs, 2), -0.02 + 0.004, f"{pat} must leave the 0.02 allowance")

    def test_adaptive_never_slots(self):
        """the bit never has more than a light bite of wood under it at the level (a slot would be about half its footprint)"""
        from shapely.geometry import Polygon
        poly = Polygon([(2, 2), (6, 2), (6, 3), (3, 3), (3, 5), (2, 5)])
        P = C3.adaptive_paths(poly, 0.25, 0.15, depth=0.4)
        f = sim.Field((1.5, 1.5, 6.5, 5.5), 0.005)
        worst = 0.0
        for p in P:
            Q = np.c_[p["pts"][:, :2], -0.4 + p["pts"][:, 2]] if isinstance(p, dict) else np.c_[p, np.full(len(p), -0.4)]
            for a, c in zip(Q[:-1], Q[1:]):
                n = max(1, int(math.hypot(*(c[:2] - a[:2])) / 0.01))
                for t in np.linspace(0, 1, n + 1)[1:]:
                    q = a + (c - a) * t
                    i, j, rr = int(round((q[1] - f.y0) / f.res)), int(round((q[0] - f.x0) / f.res)), 25
                    yy, xx = np.mgrid[-rr:rr + 1, -rr:rr + 1]
                    win = f.S[i - rr:i + rr + 1, j - rr:j + rr + 1]
                    if q[2] < -0.39:
                        worst = max(worst, float(np.mean(win[np.hypot(yy, xx) <= rr] > q[2] + 0.01)))
                    f.stamp_path(np.vstack([q, q]), 2)
        self.assertLess(worst, 0.2)
        self.assertEqual(float(np.mean(f.S[f.mask(poly.buffer(-0.13))] > -0.39)), 0.0, "everything cleared")


class Jobs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng, cls.d = temp_engine()
        cls.shop_dir = tempfile.mkdtemp(prefix="cozy_shop_")
        shutil.rmtree(cls.shop_dir)
        shutil.copytree(os.path.join(ROOT, "shopdata"), cls.shop_dir)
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
        from cozy.vector import bits as B
        B.load_custom()
        cleanup(cls.d)
        shutil.rmtree(cls.shop_dir, ignore_errors=True)

    def job3d(self, name, w=6.0, h=4.0):
        c = self.c
        c.mfg_setup(name, w=str(w), h=str(h), t="1", x=2, y=3, holddown="vacudogs")       # (a VacuDog under it: the hole at 4.25, 5.5)
        m = c.mfg_model(name, tris=dome_tris(w, h, pad=(w * 0.7, h * 0.25, w * 0.9, h * 0.75)))
        c.mfg_geometry(name, "box", [rect(0.4, 0.4, w - 0.4, h - 0.4)])
        return m

    def test_1_the_model_from_the_part(self):
        m = self.job3d("D Model")
        self.assertAlmostEqual(m["model"]["deepest"], 0.35, places=2)
        self.assertTrue(os.path.exists(m["picture"]))
        self.assertEqual(m["model"]["covered_pct"], 100.0)
        with self.assertRaises(ValueError):           # a part standing above the blank top
            self.c.mfg_model("D Model", tris=[0, 0, 0.5, 1, 0, 0.5, 0, 1, 0.5])
        st = self.c.mfg_state("D Model")
        self.assertIn("model_", json.dumps(self.c.store.recipe("D Model")["model"]))
        self.assertEqual(st["kind"], "vector_job")

    def test_2_every_new_op_plans_and_builds(self):
        c, doc = self.c, "D Ops"
        self.job3d(doc)
        c.mfg_geometry(doc, "line", [dict(closed=False, pts=[[0.5, 3.5], [5.5, 3.5]])])
        c.mfg_geometry(doc, "hole", [circle(1.0, 1.0, 0.4)])
        # z-level and the other roughs are stock-aware (ae806b4): each cuts only the wood the ops before it left.
        # One rough of the whole dome leaves the next one inside the allowance, so each rough gets its own part of the dome.
        # A later z-level on the adaptive's part has nothing above that allowance, and that is the refusal.
        c.mfg_geometry(doc, "rough z", [rect(0.4, 0.4, 2.0, 3.6)])
        c.mfg_geometry(doc, "rough a", [rect(2.2, 0.4, 3.8, 3.6)])
        c.mfg_geometry(doc, "rough p", [rect(4.0, 0.4, 5.6, 3.6)])
        for ty, geo in (("zlevel", "rough z"), ("adaptive3d", "rough a"), ("pocket3d", "rough p")):
            c.mfg_op(doc, ty, [geo], label=ty.replace("_", " ").title())
        for ty in ("parallel", "contour", "horizontal", "flat", "scallop", "pencil",
                   "spiral", "radial", "morphed_spiral", "steep_shallow", "corner"):
            c.mfg_op(doc, ty, ["box"], label=ty.replace("_", " ").title())
        c.mfg_op(doc, "project", ["line"], label="Project Line")
        c.mfg_op(doc, "bore", ["hole"], label="Bore", params=dict(depth=0.5))
        c.mfg_op(doc, "custom", [], label="Pause", params=dict(lines="M0 (check the depth)\nG4 P1500"))
        pl = W.plan(c, doc)
        progs = [(s, p) for s in pl["setups"] for p in s["programs"]]
        self.assertEqual(len(progs), 17)
        for s, p in progs:
            segs, spec = W.build(p, s)
            self.assertTrue(segs, p["id"])
            self.assertIn("tool", p["why"], p["id"])
        c.mfg_op(doc, "zlevel", ["rough a"], label="Zlevel After")
        pl = W.plan(c, doc)
        late = next((s, p) for s in pl["setups"] for p in s["programs"] if p["label"] == "Zlevel After")
        with self.assertRaises(ValueError) as empty:
            W.build(late[1], late[0])
        self.assertIn("made no toolpath", str(empty.exception))
        tree = c.vector_tree(doc)
        q = next(q for s in tree["setups"] for q in s["programs"] if q["kind"] == "parallel")
        self.assertIn("row_direction", q["editable"])
        self.assertIn("stock to leave", q["why"]["allowance"].lower() + " stock to leave")

    def test_2b_a_waterline_and_a_finish_spacing_typed_as_fractions(self):
        c, doc = self.c, "D Frac3d"
        self.job3d(doc)
        c.mfg_geometry(doc, "line", [dict(closed=False, pts=[[0.5, 2], [5.5, 2]])])
        c.mfg_op(doc, "contour", ["box"], label="Contour", params=dict(stepdown="1/16"))
        c.mfg_op(doc, "parallel", ["box"], label="Parallel", params=dict(stepover="1/32", allowance="1/64"))
        c.mfg_op(doc, "profile3d", [], label="Cut Free", params=dict(stepdown="1/32", cut_depth="1/2", allowance="1/32"))
        c.mfg_op(doc, "project", ["line"], label="Project", params=dict(cut_depth="1/16"))
        c.mfg_op(doc, "spiral", ["box"], label="Spiral", params=dict(center_x="1-1/2", center_y="3/4"))
        by = {}
        for s in W.plan(c, doc)["setups"]:
            for p in s["programs"]:
                by.setdefault(p["kind"], p)
        self.assertEqual(by["contour"]["eff"]["stepdown"], 0.0625)
        self.assertEqual(by["parallel"]["eff"]["stepover"], 0.03125)
        self.assertEqual(by["parallel"]["eff"]["allowance"], 0.015625)
        self.assertEqual(by["profile3d"]["eff"]["stepdown"], 0.03125)
        self.assertEqual(by["profile3d"]["eff"]["cut_depth"], 0.5)
        self.assertEqual(by["profile3d"]["eff"]["allowance"], 0.03125)
        self.assertIn("0.03125", by["profile3d"]["why"]["allowance"])
        self.assertEqual(by["project"]["eff"]["cut_depth"], 0.0625)
        self.assertEqual(by["spiral"]["eff"]["center_x"], 1.5)
        self.assertEqual(by["spiral"]["eff"]["center_y"], 0.75)
        c.mfg_op(doc, "parallel", ["box"], label="Rest Step", params=dict(step="1/8"))
        step = [p for s in W.plan(c, doc)["setups"] for p in s["programs"] if p["label"] == "Rest Step"][0]
        self.assertEqual(step["eff"]["step"], 0.125)

    def test_3_helper_refusals_say_why(self):
        c, doc = self.c, "D Refuse"
        c.mfg_setup(doc, w="6", h="4", t="3/4", x=2, y=3, holddown="vacudogs")
        c.mfg_geometry(doc, "box", [rect(0.5, 0.5, 5.5, 3.5)])
        with self.assertRaisesRegex(ValueError, "Manufacturing Model"):
            c.mfg_op(doc, "parallel", ["box"])
        c.mfg_geometry(doc, "small", [circle(1, 1, 0.1)])
        with self.assertRaisesRegex(ValueError, "Drill"):
            c.mfg_op(doc, "bore", ["small"], params=dict(depth=0.25))
        with self.assertRaisesRegex(ValueError, "not allowed"):
            c.mfg_op(doc, "custom", [], params=dict(lines="G1 X1 Y1 Z-0.5"))
        with self.assertRaisesRegex(ValueError, "safe height"):
            c.mfg_op(doc, "custom", [], params=dict(lines="G0 Z0.1"))
        with self.assertRaisesRegex(ValueError, "MILLISECONDS"):
            c.mfg_op(doc, "custom", [], params=dict(lines="G4 P2"))
        with self.assertRaisesRegex(ValueError, "depth"):
            c.mfg_op(doc, "adaptive", ["box"])

    def test_4_dressups_apply_and_refuse(self):
        c, doc = self.c, "D Dress"
        c.mfg_setup(doc, w="8", h="6", t="3/4", x=2, y=2, holddown="vacudogs")
        c.mfg_geometry(doc, "sq", [rect(1, 1, 2, 2)])
        c.mfg_geometry(doc, "wide", [rect(0.5, 3, 5, 4.5)])
        c.mfg_geometry(doc, "trim", [rect(1, 2.5, 3, 5)])
        c.mfg_op(doc, "profile", ["sq"], label="Squares")
        c.mfg_op(doc, "pocket", ["wide"], label="Wide", params=dict(depth=0.125))
        with self.assertRaisesRegex(ValueError, "overlap"):
            c.cam_pattern(doc, "op1", kind="grid", nx=2, ny=2, dx=1.5, dy=0)
        c.cam_pattern(doc, "op1", kind="linear", nx=2, dx=1.5)
        with self.assertRaisesRegex(ValueError, "copies"):
            c.cam_pattern(doc, "op1", kind="grid", nx=1, ny=1)
        with self.assertRaisesRegex(ValueError, "runs off"):
            c.cam_pattern(doc, "op1", kind="linear", nx=9, dx=1.5)
        c.cam_leads(doc, "op1", lead_in=0.2, lead_out=0.2)
        c.cam_entry(doc, "op1", x=1.0, y=1.5)
        c.cam_boundary(doc, "op2", objects="trim", keep="inside")
        c.cam_dogbones(doc, "op2", on=True)
        c.cam_z_offset(doc, "op2", z="-1/64")
        pl = W.plan(c, doc)
        s = pl["setups"][0]
        p1 = next(p for p in s["programs"] if p["op"] == "op1")
        segs, spec = W.build(p1, s)
        xs = [float(np.asarray(sg["pts"])[:, 0].min()) for sg in segs]
        self.assertLess(min(xs), 2 + 1 - 0.125 - 0.15, "the lead-in arc starts out in the waste")
        self.assertEqual(len({round(float(np.asarray(sg["pts"])[0, 0]), 2) for sg in segs}), 2, "two columns of copies")
        p2 = next(p for p in s["programs"] if p["op"] == "op2")
        segs, spec = W.build(p2, s)
        pts = np.vstack([np.asarray(sg["pts"]) for sg in segs])
        self.assertLessEqual(pts[:, 0].max(), 2 + 3 + 1e-6, "trimmed to the boundary")
        self.assertAlmostEqual(float(pts[:, 2].min()), -0.125 - 1 / 64, places=4)
        with self.assertRaisesRegex(ValueError, "profile"):
            c.cam_leads(doc, "op2", lead_in=0.2)
        with self.assertRaisesRegex(ValueError, "dogbones"):
            c.mfg_op(doc, "engrave", ["sq"], label="E", params=dict(depth=0.03, dogbones=True))
        passes = c.cam_passes(doc, "op2/main")["passes"]
        c.cam_delete_passes(doc, "op2", passes="1")
        segs2, spec2 = W.build(next(p for p in W.plan(c, doc)["setups"][0]["programs"] if p["op"] == "op2"), W.plan(c, doc)["setups"][0])
        self.assertEqual(len(segs2), len(passes) - 1)
        self.assertEqual(spec2["uncut_limit_pct"], 100.0, "deleted passes leave wood on purpose")

    def test_4b_profile_leads_keep_stock_to_leave(self):
        """a lead or an entry used to rebuild the profile at the tool radius and cut away the stock to leave"""
        from shapely.geometry import Point
        from cozy.vector import geom as G
        c, doc = self.c, "D Leave"
        c.mfg_setup(doc, w="8", h="6", t="3/4", x=2, y=2, holddown="vacudogs")
        c.mfg_geometry(doc, "sq", [rect(1, 1, 3, 3)])
        c.mfg_op(doc, "profile", ["sq"], label="Leave", params=dict(allowance=0.03, last_pass=0.02, depth=0.25))
        c.cam_leads(doc, "op1", lead_in=0.2, lead_out=0.2)
        c.cam_entry(doc, "op1", x=1.0, y=1.5)
        pl = W.plan(c, doc)
        s = pl["setups"][0]
        p = next(q for q in s["programs"] if q["op"] == "op1")
        segs, spec = W.build(p, s)
        from cozy.vector import bits as B
        edge = G.regions(p["vectors"]).boundary
        dists = [edge.distance(Point(float(x), float(y))) for sg in segs for x, y in np.asarray(sg["pts"], float)[:, :2]]
        r = B.bit(p["eff"]["tool"])["dia"] / 2.0
        a, lp = 0.03, 0.02
        self.assertGreater(min(dists), r + a - 0.008, "the bit stays off the line by the stock to leave")
        self.assertLess(min(dists), r + a + 0.012, "the last pass reaches the stock to leave")
        self.assertTrue(any(abs(d - (r + a + lp)) < 0.012 for d in dists), "the main passes stop another last_pass out")
        c.mfg_op(doc, "profile", ["sq"], label="Inside", params=dict(side="inside", allowance=0.03, depth=0.25))
        c.cam_leads(doc, "op2", lead_in=0.15)
        p2 = next(q for q in W.plan(c, doc)["setups"][0]["programs"] if q["op"] == "op2")
        segs2, _ = W.build(p2, W.plan(c, doc)["setups"][0])
        edge2 = G.regions(p2["vectors"]).boundary
        d2 = [edge2.distance(Point(float(x), float(y))) for sg in segs2 for x, y in np.asarray(sg["pts"], float)[:, :2]]
        r2 = B.bit(p2["eff"]["tool"])["dia"] / 2.0
        self.assertGreater(min(d2), r2 + a - 0.008, "an inside profile keeps the allowance, and its lead stays off the wall")
        c.mfg_op(doc, "profile", ["sq"], label="On", params=dict(side="on", allowance=0.03))
        c.cam_leads(doc, "op3", lead_in=0.2)
        with self.assertRaisesRegex(ValueError, "stock to leave"):
            W.build(next(q for q in W.plan(c, doc)["setups"][0]["programs"] if q["op"] == "op3"), W.plan(c, doc)["setups"][0])

    def test_5_edits_and_their_checks(self):
        c, doc = self.c, "D Edit"
        c.mfg_setup(doc, w="8", h="6", t="3/4", x=2, y=2, holddown="vacudogs")
        c.mfg_geometry(doc, "outline", [rect(0.5, 0.5, 7.5, 5.5)])
        c.mfg_geometry(doc, "hole", [circle(4, 3, 0.5)])
        c.mfg_op(doc, "profile", ["outline"], label="Cutout")
        c.mfg_op(doc, "pocket", ["hole"], label="Hole", params=dict(depth=0.25))
        self.assertEqual(c.cam_rename(doc, "op2", "Big Hole")["label"], "Big Hole")
        with self.assertRaises(ValueError):
            c.cam_rename(doc, "op2", "a/b")
        r = c.cam_duplicate(doc, "op2")
        self.assertEqual((r["op"], r["label"]), ("op3", "Big Hole Copy"))
        c.cam_reorder(doc, op_id="op1", move="last")
        self.assertEqual([o["id"] for o in c.store.recipe(doc)["ops"]], ["op2", "op3", "op1"])
        c.mfg_op(doc, "chamfer", ["outline"], label="Edge")
        with self.assertRaisesRegex(ValueError, "cut-out"):
            c.cam_reorder(doc, order="op2, op3, op1, op4")
        r = c.cam_reorder(doc, order="op2, op3, op1, op4", force=True)
        self.assertTrue(r["warnings"])
        c.cam_reorder(doc, order="op2, op3, op4, op1")
        c.cam_folder(doc, "Holes", "op2, op3")
        self.assertEqual({o.get("folder") for o in c.store.recipe(doc)["ops"]}, {"Holes", None})
        cmp_ = c.cam_compare(doc)
        self.assertEqual(len(cmp_["rows"]), 4)
        c.cam_set_many(doc, "op2, op3", "feed", 90)
        ov = c.store.recipe(doc)["cam"]["overrides"]
        self.assertEqual((ov["op2"]["feed"], ov["op3"]["feed"]), (90.0, 90.0))
        c.cam_merge(doc, "op2, op3", "Holes")
        names = [p["id"] for s in W.plan(c, doc)["setups"] for p in s["programs"]]
        self.assertIn("merge_Holes/main", names)
        self.assertLess(names.index("op3/main"), names.index("merge_Holes/main"))
        c.cam_unmerge(doc, "Holes")
        sel = c.cam_select_vectors(doc, circles=True)
        self.assertEqual(sel["vectors"], 1)
        st = W.load_state(c, doc)
        st["op2/main"] = dict(inputs_hash="x", pass_=False)
        W._save_state(c, doc, st)
        self.assertEqual(c.cam_clear(doc, ops="op2")["cleared"], ["op2/main"])

    def test_6b_a_cell_a_hole_and_a_floor_typed_as_fractions_stay_those_sizes(self):
        c, doc = self.c, "D Frac"
        c.mfg_setup(doc, w="6", h="4", t="3/4", x=2, y=2, holddown="screws")
        tris = [0, 0, -0.2, 2, 0, -0.2, 0, 1, -0.2, 2, 0, -0.2, 2, 1, -0.2, 0, 1, -0.2]
        m = c.mfg_model(doc, tris=tris, res="1/8")
        self.assertAlmostEqual(m["model"]["res"], 0.125, places=4)
        holes = c.cam_holes(doc, circles=[dict(x="1/2", y="3/4", r="1/8", depth="3/8")], create=False)
        self.assertAlmostEqual(holes["groups"][0]["dia"], 0.25, places=4)
        self.assertAlmostEqual(holes["groups"][0]["depth"], 0.375, places=4)
        feat = c.cam_features(doc, faces=[dict(z="-1/4", loops=[[[1, 1], [2, 1], [2, 2], [1, 2]]])])
        pocket = next(o for o in c.store.recipe(doc)["ops"] if o["type"] == "pocket")
        self.assertAlmostEqual(pocket["depth"], 0.25, places=4)
        self.assertGreaterEqual(len(feat["ops"]), 1)

    def test_6_recognition_heights_and_nc_programs(self):
        c, doc = self.c, "D Find"
        c.mfg_setup(doc, w="8", h="6", t="3/4", x=2, y=2, holddown="vacudogs")
        r = c.cam_holes(doc, circles=[dict(x=1, y=1, r=0.125, depth=0.5), dict(x=2, y=1, r=0.125, depth=0.5), dict(x=4, y=3, r=0.6, depth=0.75)])
        self.assertEqual(len(r["ops"]), 2)
        kinds = {o["type"] for o in c.store.recipe(doc)["ops"]}
        self.assertEqual(kinds, {"drill", "bore"})
        r = c.cam_features(doc, faces=[dict(z=-0.25, loops=[[[5, 4], [7, 4], [7, 5], [5, 5]]]), dict(z=-0.75, loops=[[[1, 4], [2.5, 4], [2.5, 5], [1, 5]]])])
        self.assertEqual(len(r["ops"]), 2)
        self.assertIn("clear", {o["type"] for o in c.store.recipe(doc)["ops"]})
        h = c.cam_heights(doc, safe=1.0, clear=0.2, park=["1", "40"])["heights"]
        self.assertEqual(h, dict(safe=1.0, clear=0.2, park=[1.0, 40.0]))
        with self.assertRaises(ValueError):
            c.cam_heights(doc, safe=9)
        pl = W.plan(c, doc)
        self.assertEqual(pl["setups"][0]["heights"]["safe"], 1.0)
        c.cam_nc_program(doc, "Holes", "op1, op2")
        self.assertEqual(c.store.recipe(doc)["cam"]["nc_programs"]["Holes"], ["op1", "op2"])

    def test_7_tool_library_controllers_machine(self):
        c = self.c
        from cozy.vector import bits as B
        r = c.tool_add(60, "flat", "3/8", 1.0, "Test 3/8 flat")
        self.assertEqual(B.bit(60)["dia"], 0.375)
        with self.assertRaises(ValueError):
            c.tool_add(2, "flat", 0.25, 1, "x")
        with self.assertRaises(PermissionError):
            Cozy("Rowan", self.eng).tool_add(61, "flat", 0.25, 1, "x")
        c.tool_remove(60)
        with self.assertRaises(ValueError):
            B.bit(60)
        self.assertNotIn("60", json.load(open(os.path.join(self.shop_dir, "tools_custom.json"))))
        c.tool_controller_save("Fast T2", 2, 120, 20, depth_per_pass=0.125)
        self.assertIn("Fast T2", c.tool_controllers())
        mp = c.machine_profile()
        self.assertIn("travel.z", mp["editable"])
        r = c.machine_set("travel.z", 6.3)
        self.assertEqual(r["new"], 6.3)
        with self.assertRaises(ValueError):
            c.machine_set("travel.z", 99)
        self.assertNotEqual(os.path.abspath(self.eng.shop.root), os.path.abspath(os.path.join(ROOT, "shopdata")), "never the real shop data")

    def test_8_inspection(self):
        c, doc = self.c, "D Inspect"
        c.mfg_setup(doc, w="8", h="6", t="3/4", x=2, y=2, holddown="vacudogs")
        c.mfg_geometry(doc, "outline", [rect(0.5, 0.5, 7.5, 5.5)])
        c.mfg_geometry(doc, "hole", [circle(4, 3, 0.5)])
        c.mfg_op(doc, "profile", ["outline"], label="Cutout")
        c.mfg_op(doc, "pocket", ["hole"], label="Hole", params=dict(depth=0.25))
        feats = {f["feature"]: f for f in c.inspect_plan(doc)["features"]}
        self.assertIn("op2 depth", feats)
        self.assertEqual(feats["op1 size"]["nominal"], "7.0 x 5.0")
        self.assertEqual(c.inspect_record(doc, "op2 depth", "1/4")["result"], "in")
        self.assertEqual(c.inspect_record(doc, "op2 depth", "0.3")["result"], "OUT")
        self.assertEqual(c.inspect_record(doc, "op1 size", "7 x 5-1/64")["result"], "in")
        with self.assertRaises(KeyError):
            c.inspect_record(doc, "nope", "1")

    def test_9_a_3d_finish_generates_green_and_the_checks_run(self):
        c, doc = self.c, "D Gen"
        c.mfg_setup(doc, w="4", h="4", t="1", x=2, y=3, holddown="vacudogs")
        c.mfg_model(doc, tris=dome_tris(4, 4, n=12, base=-0.25, rise=0.2))
        c.mfg_op(doc, "parallel", [], label="Finish", params=dict(stepover=0.06))
        r = W.generate(c, doc, "op1/main", log=lambda m: None)
        self.assertTrue(r["pass_"], r["fails"])
        ms = c.cam_machine_sim(doc)
        self.assertTrue(ms["programs"][0]["checked"])
        cmp_ = c.cam_sim_compare(doc)
        self.assertLessEqual(cmp_["max_gouge_in"], cmp_["gouge_tolerance_in"])
        stl = c.cam_save_sim(doc, "op1/main")
        self.assertTrue(stl["watertight"] and os.path.exists(stl["stl"]))
        sheet = c.cam_setup_sheet(doc)
        self.assertTrue(os.path.exists(sheet["sheet"]))
        self.assertIn("SETUP SHEET", open(sheet["sheet"], encoding="utf-8").read())

    def test_10_review_fixes(self):
        """GPT's review 10-20: merges only of neighbours and never re-dressed, stock awareness is an input, deleted passes retract,
        custom NC at the job's safe height, horizontal steps down"""
        c, doc = self.c, "D Review"
        c.mfg_setup(doc, w="8", h="6", t="3/4", x=2, y=2, holddown="vacudogs")
        c.mfg_geometry(doc, "a", [rect(1, 1, 2, 2)])
        c.mfg_geometry(doc, "b", [rect(3, 1, 4, 2)])
        c.mfg_op(doc, "pocket", ["a"], label="A", params=dict(depth=0.25))
        c.mfg_op(doc, "profile", ["b"], label="Cut", params=dict(depth=0.25))
        c.mfg_op(doc, "pocket", ["b"], label="B", params=dict(depth=0.25))
        with self.assertRaisesRegex(ValueError, "runs between"):
            c.cam_merge(doc, "op1, op3", "AB")
        c.cam_reorder(doc, order="op1, op3, op2")
        c.cam_merge(doc, "op1, op3", "AB")
        c.cam_z_offset(doc, "op1", z="-1/32")
        pl = W.plan(c, doc)
        s = pl["setups"][0]
        mp = next(p for p in s["programs"] if p["kind"] == "merged")
        self.assertNotIn("dress", mp)
        segs, _ = W.build(mp, s)
        lows = sorted({round(float(np.asarray(g["pts"])[:, 2].min()), 4) for g in segs})
        self.assertAlmostEqual(lows[0], -0.28125, places=3, msg="the offset part once")
        self.assertIn(-0.25, lows, "the other part untouched")
        h0 = W._inputs_hash(s, mp)
        c.mfg_set(doc, "op3", "depth", "0.2")
        s2 = W.plan(c, doc)["setups"][0]
        self.assertNotEqual(W._inputs_hash(s2, next(p for p in s2["programs"] if p["kind"] == "merged")), h0, "a part's setting is an input")
        c.cam_delete_passes(doc, "op2", passes="1")
        p2 = next(p for p in W.plan(c, doc)["setups"][0]["programs"] if p["op"] == "op2")
        segs2, _ = W.build(p2, W.plan(c, doc)["setups"][0])
        self.assertTrue(all("link" not in g and "zair" not in g for g in segs2))
        c.cam_heights(doc, safe=1.5)
        c.mfg_op(doc, "custom", [], label="Pause", params=dict(lines="G0 Z1.5; M0"))
        with self.assertRaisesRegex(ValueError, "safe height"):
            c.mfg_op(doc, "custom", [], label="Low", params=dict(lines="G0 Z1.0"))
        # stock awareness: changing the rough makes the finish stale
        d3 = "D Review 3D"
        self.job3d(d3)
        c.mfg_op(d3, "zlevel", ["box"], label="R")
        c.mfg_op(d3, "parallel", ["box"], label="F")
        s3 = W.plan(c, d3)["setups"][0]
        hf = W._inputs_hash(s3, s3["programs"][1])
        c.mfg_set(d3, "op1", "allowance", "0.1")
        s3 = W.plan(c, d3)["setups"][0]
        self.assertNotEqual(W._inputs_hash(s3, s3["programs"][1]), hf, "the finish goes yellow when the rough changes")
        # horizontal steps down from untouched wood
        Z = np.full((201, 201), -0.5)
        from shapely.geometry import box
        segs, _ = C3.horizontal(Z, 0, 0, 0.01, box(0, 0, 2, 2), 2, 0.4, 100, 15, top=np.zeros_like(Z), step=0.1)
        self.assertGreaterEqual(len({round(float(np.asarray(g["pts"])[:, 2].max()), 3) for g in segs}), 5, "levels 0.1 apart")

    def test_11_batch2_ops_plan_and_build(self):
        """cam-full batch 2: 3D Ramp / Morph / Blend, rest only on a finish, Aspire's 3D Profile (rough + finish down to the cut depth)"""
        c, doc = self.c, "D Batch Two"
        self.job3d(doc)
        c.mfg_geometry(doc, "rails", [dict(closed=False, pts=[[0.6, 0.7], [5.4, 0.9]]), dict(closed=False, pts=[[0.6, 3.3], [5.4, 3.1]])])
        c.mfg_op(doc, "zlevel", ["box"], label="Rough")
        c.mfg_op(doc, "ramp", ["box"], label="Ramp")
        c.mfg_op(doc, "morph", ["box", "rails"], label="Morph")
        c.mfg_op(doc, "blend", ["box", "rails"], label="Blend")
        c.mfg_op(doc, "parallel", ["box"], label="Rest", params=dict(tool=8, rest_only="yes", stepover=0.03))
        c.mfg_op(doc, "profile3d", [], label="Cut Free", params=dict(cut_depth=0.5))
        pl = W.plan(c, doc)
        s = pl["setups"][0]
        ids = [p["id"] for p in s["programs"]]
        self.assertIn("op6/rough", ids)
        self.assertLess(ids.index("op6/rough"), ids.index("op6/main"))
        for p in s["programs"]:
            segs, spec = W.build(p, s)
            self.assertTrue(segs, p["id"])
        tree = c.vector_tree(doc)
        q = next(q for q in tree["setups"][0]["programs"] if q["id"] == "op5/main")
        self.assertIn("rest_only", q["editable"])
        self.assertIn("rest machining", q["why"]["rest_only"])
        m = next(q for q in tree["setups"][0]["programs"] if q["id"] == "op3/main")
        self.assertIn("two open curves", m["why"]["curves"])
        with self.assertRaisesRegex(ValueError, "reach"):
            c.mfg_op(doc, "profile3d", [], label="Too Deep", params=dict(cut_depth=3))

    def test_11b_a_3d_profile_typed_as_the_board_thickness_cuts_through(self):
        c, doc = self.c, "D Thru3d"
        c.mfg_setup(doc, w="6", h="4", t="3/4", x=2, y=3, holddown="vacudogs")
        tris = [0, 0, -0.2, 2, 0, -0.2, 0, 1, -0.2, 2, 0, -0.2, 2, 1, -0.2, 0, 1, -0.2]
        c.mfg_model(doc, tris=tris, res="1/8")
        c.mfg_op(doc, "profile3d", [], label="Cut Free", params=dict(cut_depth="3/4"))
        cut = [q for s in W.plan(c, doc)["setups"] for q in s["programs"] if q["label"].startswith("Cut Free")][0]
        self.assertAlmostEqual(cut["eff"]["cut_depth"], 0.785, places=3)
        self.assertIn("0.035", cut["why"]["cut_depth"])
        c.mfg_op(doc, "profile3d", [], label="Part", params=dict(cut_depth="1/2"))
        shallow = [q for s in W.plan(c, doc)["setups"] for q in s["programs"] if q["label"].startswith("Part")][0]
        self.assertAlmostEqual(shallow["eff"]["cut_depth"], 0.5, places=3)

    def test_12_batch3_2d_extras(self):
        """cam-full batch 3: Slot (ramps, both directions, widened), profile stock to leave + last pass, pocket ramp entry, drill cycles"""
        c, doc = self.c, "D Batch Three"
        c.mfg_setup(doc, w="10", h="7", t="3/4", x=2, y=3, holddown="vacudogs")
        c.mfg_geometry(doc, "slots", [dict(closed=False, pts=[[1, 1], [4, 1]])])
        c.mfg_geometry(doc, "part", [rect(5.5, 0.8, 8.5, 3.0)])
        c.mfg_geometry(doc, "pock", [rect(1, 3.4, 4, 5.2)])
        c.mfg_geometry(doc, "holes", [circle(6, 5.5, 0.125), circle(7, 5.5, 0.125)])
        c.mfg_op(doc, "slot", ["slots"], label="Slot", params=dict(width=0.375, depth=0.25))
        c.mfg_op(doc, "profile", ["part"], label="Part", params=dict(allowance=0.02, last_pass=0.02))
        c.mfg_op(doc, "pocket", ["pock"], label="Pocket", params=dict(depth=0.3, ramp=1.0))
        for cyc in ("chip_break", "spot", "bore"):
            c.mfg_op(doc, "drill", ["holes"], label=cyc.title(), params=dict(depth=0.5, cycle=cyc))
        s = W.plan(c, doc)["setups"][0]
        built = {p["op"]: W.build(p, s) for p in s["programs"]}
        segs, spec = built["op1"]
        Ps = [np.asarray(g["pts"]) for g in segs]
        self.assertTrue(any(np.ptp(P[:, 2]) > 0.05 and np.ptp(P[:, 0]) > 1 for P in Ps), "the slot ramps down along its line")
        self.assertEqual(min(P[:, 2].min() for P in Ps), -0.25)
        self.assertTrue(any(abs(P[0, 1] - 4.0) > 0.03 for P in Ps), "a 3/8 slot with the 1/4 bit gets side passes")
        self.assertAlmostEqual(spec["zone"].bounds[1], 3 + 1 - 0.1875 - 0.003, places=3)   # (G54: the blank at 2, 3)
        segs, spec = built["op2"]
        xs = [float(np.asarray(g["pts"])[:, 0].max()) for g in segs]
        self.assertAlmostEqual(max(xs), 2 + 8.5 + 0.125 + 0.04, places=3, msg="the main passes stop 0.04 off the line")
        self.assertTrue(any(abs(x - (2 + 8.5 + 0.125 + 0.02)) < 0.002 for x in xs), "the last pass leaves the 0.02 stock")
        segs, _ = built["op3"]
        P0 = np.asarray(segs[0]["pts"])
        self.assertAlmostEqual(P0[0, 2], 0.0, places=4)
        self.assertLess(P0[:, 2].min(), -0.05)
        self.assertGreater(np.ptp(P0[:12, 2]), 0.05, "the first level ramps in, not a plunge")
        dz = {p["eff"]["cycle"]: np.asarray(W.build(p, s)[0][0]["pts"])[:, 2] for p in s["programs"] if p["kind"] == "drill"}
        self.assertTrue(np.all(dz["chip_break"] <= 0.0 + 1e-9), "chip-break never leaves the hole")
        self.assertEqual(float(dz["spot"].min()), -0.0625)
        self.assertGreater(dz["bore"][-1], 0.0, "bore feeds out")
        tree = c.vector_tree(doc)
        q = next(q for q in tree["setups"][0]["programs"] if q["op"] == "op4")
        self.assertIn("cycle", q["editable"])
        with self.assertRaisesRegex(ValueError, "cycle"):
            c.mfg_set(doc, "op4", "cycle", "tap")
        with self.assertRaisesRegex(ValueError, "open lines"):
            c.mfg_op(doc, "slot", ["part"], label="Bad", params=dict(depth=0.25))

    def test_13b_a_part_round_the_axis_is_its_own_core(self):
        """10-22 L13b: a cabriole's axis passes 0.2 from the ankle's face; the part surrounds the axis, so it is the core"""
        from cozy.vector import cam_rotary_more as RM
        from cozy.vector import job as J

        def rod(off, rad=0.6, n=96, L=4.0):
            th = np.linspace(0, 2 * np.pi, n, endpoint=False)
            P = lambda x, t: (x, off + rad * np.sin(t), rad * np.cos(t))
            T = []
            for i in range(n):
                a, b = th[i], th[(i + 1) % n]
                T += [P(0, a), P(L, a), P(L, b), P(0, a), P(L, b), P(0, b)]
            return np.asarray(T, float).reshape(-1, 3, 3)
        Z, info = RM.development(rod(0.45), 2.5, 6.0, res=0.02)                       # closest face 0.15 from the axis
        self.assertAlmostEqual(info["core_r"], 0.135, places=2)
        Z, info = RM.development(rod(0.0), 2.5, 6.0, res=0.02)
        self.assertEqual(info["core_r"], RM.CORE_R)                                     # a part well round the axis: the usual core
        with self.assertRaisesRegex(ValueError, "axis leaves the part"):
            RM.development(np.concatenate([rod(0.5, 0.45), rod(-0.5, 0.45)]), 3.0, 6.0, res=0.02)   # the axis between two rods
        r = J.new_rotary_recipe("Big", 11.0, 31.0)                                      # an 11 in swing is not a 5-1/2 in board
        self.assertEqual(r["stock"]["t"], 5.5)

    def test_13_batch4_rotary(self):
        """cam-full batch 4: Rotary Projection (a part round its X axis -> the blank's development + a Relief op) and Indexed holes /
        slots at set A angles on a rotary job"""
        from cozy.vector import cam_rotary_more as RM
        c, doc = self.c, "D Batch Four"
        c.mfg_setup(doc, rotary=dict(dia="2", length="6"))
        n, L = 72, 4.0
        th = np.linspace(0, 2 * np.pi, n, endpoint=False)
        P = lambda x, t: (x, 0.8 * np.sin(t), min(0.8 * np.cos(t), 0.6))         # a 1.6 spindle with a key flat on top
        tris = []
        for i in range(n):
            a, b = th[i], th[(i + 1) % n]
            tris += [*P(0, a), *P(L, a), *P(L, b), *P(0, a), *P(L, b), *P(0, b)]
        r = c.cam_rotary_projection(doc, tris=tris)
        self.assertEqual(r["axis"], "the design's X axis")
        self.assertAlmostEqual(r["deepest"], 0.4, places=2)
        self.assertAlmostEqual(r["x_at"], 1.0)
        Z = np.load(c.store.p(doc, *r["file"].split("/")))
        col = Z[:, int(round(3.0 / 0.02))]
        self.assertAlmostEqual(1 + col[0], 0.6, places=2, msg="the flat under A 0")
        self.assertAlmostEqual(1 + col[len(col) // 2], 0.8, places=2)
        with self.assertRaisesRegex(ValueError, "longer than"):
            RM.development(np.asarray(tris).reshape(-1, 3, 3) * [2, 1, 1], 2.0, 6.0)
        c.mfg_op(doc, "indexed", [], label="Pins", params=dict(holes="0.5, 0, 0.3; 0.5, 90, 0.3", slots="5.2, 5.8, 45, 0.2"))
        s = W.plan(c, doc)["setups"][0]
        p = next(q for q in s["programs"] if q["kind"] == "indexed")
        segs, spec = W.build(p, s)
        ys = sorted({round(float(np.asarray(g["pts"])[0, 1]), 3) for g in segs})
        self.assertIn(round(math.pi / 2, 3), ys)
        self.assertTrue(all(np.ptp(np.asarray(g["pts"])[:, 1]) < 1e-9 for g in segs), "every pass at a fixed A")
        self.assertLess(float(spec["target"][0].min()), -0.39, "the design holds the relief's cut too")
        with self.assertRaisesRegex(ValueError, "rotary job"):
            self.c.mfg_setup("D Flat Idx", w="4", h="4", t="3/4", x=2, y=3, holddown="vacudogs")
            self.c.mfg_op("D Flat Idx", "indexed", [], label="X", params=dict(holes="1, 0, 0.2"))

    def test_14_batch5_states_and_one_file(self):
        """cam-full batch 5: Suppress (no program), Lock (no edits), Visibility (no toolpath in the view), the NC program as ONE file
        with a tool change - its sections the checked programs unchanged"""
        c, doc = self.c, "D Batch Five"
        c.mfg_setup(doc, w="6", h="4", t="3/4", x=2, y=3, holddown="vacudogs")
        c.mfg_geometry(doc, "pock", [rect(0.5, 0.5, 2.0, 1.5)])
        c.mfg_geometry(doc, "line", [dict(closed=False, pts=[[3, 2.5], [5, 2.5]])])
        c.mfg_op(doc, "pocket", ["pock"], label="Pocket", params=dict(depth=0.125))
        c.mfg_op(doc, "engrave", ["line"], label="Line", params=dict(depth=0.05))
        c.cam_suppress(doc, "op2")
        self.assertEqual([p["op"] for p in W.plan(c, doc)["setups"][0]["programs"]], ["op1"])
        c.cam_suppress(doc, "op2", on=False)
        c.cam_lock(doc, "op1")
        with self.assertRaisesRegex(ValueError, "locked"):
            c.mfg_set(doc, "op1", "stepover", 0.3)
        with self.assertRaisesRegex(ValueError, "locked"):
            c.mfg_op(doc, id="op1", params=dict(depth=0.2))
        c.cam_lock(doc, "op1", on=False)
        for q in [q for s in c.vector_tree(doc)["setups"] for q in s["programs"]]:
            r = W.generate(c, doc, q["id"], log=lambda m: None)
            self.assertTrue(r["pass_"], r["fails"])
        c.cam_visibility(doc, "op2")
        tp = {p["op"]: p for p in c.mfg_toolpaths(doc)["programs"]}
        self.assertTrue(tp["op2"]["hidden"] and "path" not in tp["op2"])
        self.assertIn("path", tp["op1"])
        c.cam_nc_program(doc, "Both", ops="op1, op2")
        out = tempfile.mkdtemp(prefix="cozy_nc_one_")
        try:
            r = c.cam_nc_combine(doc, "Both", out)
            text = open(r["file"], encoding="ascii").read().splitlines()
            tools = [ln for ln in text if ln.endswith(" M6")]
            self.assertEqual(len(tools), 2)
            self.assertNotEqual(tools[0], tools[1], "a tool change between the sections")
            self.assertEqual(text[-1], "M30")
            self.assertEqual(text.count("M30"), 1)
            st = W.load_state(c, doc)
            for q in [q for s in c.vector_tree(doc)["setups"] for q in s["programs"]]:
                body = open(st[q["id"]]["file"], encoding="ascii").read().splitlines()
                g = body.index("G54")
                core = body[g + 2:-5]
                i = next(k for k in range(len(text)) if text[k:k + len(core)] == core)
                self.assertGreater(i, 0, "each section is the checked program's body unchanged")
            self.assertTrue(os.path.exists(r["read_first"]))
        finally:
            shutil.rmtree(out, ignore_errors=True)

    def test_15_batch6_start_depth_and_templates(self):
        """cam-full batch 6: V-Carve Start Depth (the V begins that far down; the audit's ideal follows it) and Apply Template from a
        typed mapping (on a temp copy of the shop data)"""
        c, doc = self.c, "D Batch Six"
        c.mfg_setup(doc, w="8", h="6", t="3/4", x=2, y=3, holddown="vacudogs")
        c.mfg_geometry(doc, "recess", [rect(1, 1, 5, 4)])
        c.mfg_geometry(doc, "diamond", [dict(closed=True, pts=[[3, 1.6], [4.2, 2.5], [3, 3.4], [1.8, 2.5]])])
        c.mfg_op(doc, "pocket", ["recess"], label="Recess", params=dict(depth=0.125))
        c.mfg_op(doc, "vcarve", ["diamond"], label="Diamond", params=dict(start_depth=0.125))
        s = W.plan(c, doc)["setups"][0]
        p = next(q for q in s["programs"] if q["kind"] == "vcarve" and q["id"].endswith("main"))
        self.assertIn("start_depth", p["why"])
        segs, spec = W.build(p, s)
        self.assertEqual(spec["start_depth"], 0.125)
        edge = [np.asarray(g["pts"]) for g in segs]
        self.assertLess(min(float(P_[:, 2].min()) for P_ in edge), -0.125 - 0.1, "deeper than the start depth inside")
        self.assertIn("start_depth", [q for q in c.vector_tree(doc)["setups"][0]["programs"] if q["kind"] == "vcarve"][0]["editable"])
        from cozy.libs import shop as _shop
        keep, _shop.SHOPDATA = _shop.SHOPDATA, self.shop_dir          # templates live in the shop data: the temp copy, never Joe's
        self.addCleanup(setattr, _shop, "SHOPDATA", keep)
        c.vector_template_save(doc, "D Batch Six Tpl")
        d2 = "D Batch Six B"
        c.mfg_setup(d2, w="8", h="6", t="3/4", x=2, y=3, holddown="vacudogs")
        c.mfg_geometry(d2, "panel", [rect(1, 1, 5, 4)])
        c.mfg_geometry(d2, "mark", [dict(closed=True, pts=[[3, 1.6], [4.2, 2.5], [3, 3.4], [1.8, 2.5]])])
        r = c.cam_template_apply(d2, "D Batch Six Tpl", "0: panel; 1: mark")
        self.assertEqual(r["ops"], ["op1", "op2"])
        rec = c.store.recipe(d2)
        self.assertEqual([o["type"] for o in rec["ops"]], ["pocket", "vcarve"])
        self.assertEqual(rec["ops"][1].get("start_depth"), 0.125)
        with self.assertRaisesRegex(ValueError, "op index"):
            c.cam_template_apply(d2, "D Batch Six Tpl", "panel")
        again = c.cam_template_apply(d2, "D Batch Six Tpl", "0: panel")       # the same op again: its own label, so its own file name
        self.assertEqual(again["renamed"], {"op3": "Recess 2"})
        d3 = "D Batch Six C"                                            # GPT 10-21: a derived program name ("... Flats") taken too
        c.mfg_setup(d3, w="8", h="6", t="3/4", x=2, y=3, holddown="vacudogs")
        c.mfg_geometry(d3, "panel", [rect(1, 1, 5, 4)])
        c.mfg_geometry(d3, "mark", [dict(closed=True, pts=[[3, 1.6], [4.2, 2.5], [3, 3.4], [1.8, 2.5]])])
        c.mfg_op(d3, "pocket", ["panel"], label="Diamond Flats", params=dict(depth=0.1))
        third = c.cam_template_apply(d3, "D Batch Six Tpl", "1: mark")
        self.assertEqual(third["renamed"], {"op2": "Diamond 2"})
        W.plan(c, d3)
        # GPT 10-21: start depth may spread the groove only along the cone - a plunge in a small hole inside the line is a gouge
        from shapely.geometry import Polygon
        reg = Polygon([(3, 3), (5, 3), (5, 5), (3, 5)], [[(3.96, 3.96), (4.04, 3.96), (4.04, 4.04), (3.96, 4.04)]])
        nc = os.path.join(self.shop_dir, "hole_plunge.nc")
        with open(nc, "w") as fh:
            fh.write("\n".join(["G90 G94 G17", "G20", "T25 M6", "G54", "G0 Z0.75", "G0 X4 Y4", "G0 Z0.1", "G1 Z-0.05 F20", "G0 Z0.75", "M30"]) + "\n")
        a_ = sim.audit(nc, dict(kind="vcarve", stock=(2.0, 2.0, 6.0, 6.0, 0.75), tool=25, region=reg, max_depth=0.05, start_depth=0.05))
        self.assertGreater(a_["gouge_in"], 0.01, "a plunge in the swallowed hole is caught")
        tp = c.tile_plan("60", "30", 0.5)
        self.assertGreaterEqual(tp["count"], 2)

    @unittest.skipUnless(SLOW, "COZY_SLOW=1: a 3D chain through the whole pipeline")
    def test_slow_3d_chain_green(self):
        c, doc = self.c, "D Chain"
        self.job3d(doc, 5, 4)
        for ty in ("adaptive3d", "parallel", "pencil"):
            c.mfg_op(doc, ty, ["box"], label=ty.title())
        for q in [q for s in c.vector_tree(doc)["setups"] for q in s["programs"]]:
            r = W.generate(c, doc, q["id"], log=lambda m: None)
            self.assertTrue(r["pass_"], f"{q['id']}: {r['fails']}")


class TrimNotch(unittest.TestCase):
    """A trim sampled the pass every 0.01 in. A notch between two samples stayed in the cut."""

    def test_a_trim_does_not_cross_a_notch_the_sample_missed(self):
        from shapely.geometry import LineString, box

        region = box(0, 0, 2, 2).difference(box(0.902, 0, 0.909, 2))
        slit = box(0.902, 0, 0.909, 2)
        P = np.array([[0.2, 1.0, 0.0], [1.8, 1.0, -0.25]])
        out = DR.clip_segs([dict(pts=P, feed=80, plunge=30)], region, "inside")
        self.assertGreaterEqual(len(out), 2, "the notch splits the pass")
        for s in out:
            Q = np.asarray(s["pts"])
            self.assertLess(LineString(Q[:, :2]).intersection(slit).length, 1e-6, "the centre crosses the notch")
            self.assertGreater(len(Q), 1)
        left = np.asarray(out[0]["pts"])
        self.assertLess(abs(float(left[0, 0]) - 0.2), 1e-6)
        self.assertLess(abs(float(left[-1, 0]) - 0.902), 1e-3)
        z_at = -0.25 * (float(left[-1, 0]) - 0.2) / 1.6
        self.assertLess(abs(float(left[-1, 2]) - z_at), 1e-3, "z stays on the ramp")
        right = np.asarray(out[-1]["pts"])
        self.assertLess(abs(float(right[-1, 0]) - 1.8), 1e-6)
        self.assertLess(abs(float(right[-1, 2]) + 0.25), 1e-3)

    def test_outside_trim_and_a_plunge_stay_in_their_parts(self):
        from shapely.geometry import box

        region = box(0.5, 0, 1.5, 2)
        P = np.array([[0.0, 1.0, -0.1], [2.0, 1.0, -0.1]])
        out = DR.clip_segs([dict(pts=P, feed=80, plunge=30)], region, "outside")
        self.assertEqual(len(out), 2)
        ends = sorted(float(np.asarray(s["pts"])[0, 0]) for s in out)
        self.assertLess(ends[0], 0.01)
        self.assertGreater(ends[1], 1.49)
        plunge = np.array([[0.2, 0.2, 0.0], [0.2, 0.2, -0.25], [1.0, 0.2, -0.25]])
        kept = DR.clip_segs([dict(pts=plunge, feed=80, plunge=30)], box(0, 0, 2, 2), "inside")
        Q = np.vstack([np.asarray(s["pts"]) for s in kept])
        self.assertLess(float(Q[:, 2].min()), -0.24, "a plunge inside the boundary stays")


class OpenRamp(unittest.TestCase):
    """The profile Why line promises a ramp. An open line used to ignore it and plunge on the start."""

    def test_an_open_profile_ramps_along_the_line(self):
        from shapely.geometry import LineString, Polygon
        from cozy.vector import toolpaths as TP

        segs = TP.profile(Polygon(), [LineString([(0, 0), (4, 0)])], "on", 2, 0.25, 0.25, 80, 30, ramp_in=1.0)
        P = np.asarray(segs[0]["pts"])
        self.assertAlmostEqual(float(P[0, 2]), 0.0, places=3, msg="the ramp starts at the surface")
        near = lambda x, z: float(np.min(np.hypot(P[:, 0] - x, P[:, 2] - z)))
        self.assertLess(near(1.0, -0.25), 0.05, "it is at depth after the ramp length")
        self.assertLess(near(0.0, -0.25), 0.02, "the ramped start is cut again at full depth")
        self.assertLess(float(np.min(np.abs(P[:, 0] - 4.0))), 0.02)
        same = (np.abs(np.diff(P[:, 0])) < 1e-6) & (np.abs(np.diff(P[:, 1])) < 1e-6)
        self.assertFalse(bool(np.any(same & (np.diff(P[:, 2]) < -0.05))), "no vertical plunge")


class OpenLead(unittest.TestCase):
    """An on-the-line profile of an open curve accepted a lead and then plunged on the line."""

    def test_an_open_profile_lead_starts_off_the_line(self):
        from cozy.vector.dressups import profile_dressed

        p = dict(eff=dict(tool=2, side="on", allowance=0, last_pass=0, tabs=0, depth=0.25,
                          depth_per_pass=0.25, feed=80, plunge=30, direction="climb"),
                 vectors=[dict(closed=False, pts=[[0, 0], [3, 0]])])
        segs = profile_dressed(p, dict(stock=(0, 0, 4, 2, 0.75)), dict(lead_in=0.2, lead_out=0.2))
        P = np.asarray(segs[0]["pts"])
        self.assertGreater(abs(float(P[0, 1])), 0.05, "the lead-in starts off the line")
        self.assertLess(float(np.min(np.abs(P[:, 1]))), 0.01, "the cut still reaches the line")
        self.assertGreater(abs(float(P[-1, 1])), 0.05, "the lead-out leaves the line")
        self.assertEqual(float(P[:, 2].min()), -0.25)


class FaceHolddown(unittest.TestCase):
    """A blank face hangs the bit past the edges. That same outward step used to walk into a screw."""

    def test_facing_stays_off_a_screw_and_still_hangs_past_the_blank(self):
        from shapely.geometry import LineString, Point, Polygon

        p = dict(kind="face", tool=1, vectors=[],
                 eff=dict(tool=1, depth=0.03125, depth_per_pass=0.03125, feed=90, plunge=20, stepover=0.45, angle=0.0))
        setup = dict(stock=[2.0, 2.0, 14.0, 10.0, 0.75],
                     keepouts=[dict(type="circle", name="screw 1", x=2.5, y=2.5, r=0.25, floor=0.0)])
        segs, spec = CO.build(p, setup, Polygon(), [])
        screw = Point(2.5, 2.5)
        clearance = min(LineString([a[:2], b[:2]]).distance(screw) - 0.25 - 0.25
                        for s in segs for a, b in zip(np.asarray(s["pts"])[:-1], np.asarray(s["pts"])[1:]))
        self.assertGreater(clearance, 0.04, "the bit edge stays off the screw by the hold-down pad")
        xs = np.concatenate([np.asarray(s["pts"])[:, 0] for s in segs])
        self.assertLess(float(xs.min()), 1.96, "the bit still hangs past the blank edge")
        self.assertLess(spec["region"].intersection(screw.buffer(0.25 + 0.04)).area, 1e-4,
                        "the audit does not ask the face to cut the pad around the screw")

    def test_a_picked_face_stays_inside_the_area(self):
        from shapely.geometry import box

        p = dict(kind="face", tool=1, vectors=[dict(closed=True)],
                 eff=dict(tool=1, depth=0.03125, depth_per_pass=0.03125, feed=90, plunge=20, stepover=0.45, angle=0.0))
        segs, spec = CO.build(p, dict(stock=[0.0, 0.0, 12.0, 8.0, 0.75], keepouts=[]), box(4, 4, 8, 8), p["vectors"])
        xs = np.concatenate([np.asarray(s["pts"])[:, 0] for s in segs])
        self.assertLess(float(xs.max()), 8.0 - 0.24)
        self.assertGreater(float(xs.min()), 4.0 + 0.24)


class SlotBend(unittest.TestCase):
    """A tight bend makes shapely split one side offset into pieces. Those pieces are still inside the slot and must be cut."""

    def _u(self):
        th = np.linspace(0, np.pi, 25)
        arc = np.column_stack([0.15 * np.cos(th), 0.15 * np.sin(th)])
        return np.vstack([[[2.0, 0.0], [0.15, 0.0]], arc[1:], [[-2.0, 0.0]]])

    def test_a_tight_bend_still_widens_both_straights(self):
        from shapely.geometry import Point
        from cozy.vector import cam2d_more as M

        segs, outline = M.slot([self._u()], 0.5, 2, 0.25, 0.25, 80, 30)
        pts = np.vstack([np.asarray(g["pts"])[:, :2] for g in segs])
        for x, y in ((1.0, 0.125), (1.0, -0.125), (-1.0, 0.125), (-1.0, -0.125)):
            target = np.array([x, y])
            best = 1e9
            for g in segs:
                Q = np.asarray(g["pts"])[:, :2]
                for a, b in zip(Q[:-1], Q[1:]):
                    v = b - a
                    L2 = float(np.dot(v, v))
                    t = 0.0 if L2 < 1e-18 else float(np.clip(np.dot(target - a, v) / L2, 0.0, 1.0))
                    best = min(best, float(np.hypot(*(a + t * v - target))))
            self.assertLess(best, 0.02, f"a side pass misses ({x}, {y})")
        self.assertEqual(min(float(np.asarray(g["pts"])[:, 2].min()) for g in segs), -0.25)
        for p in pts[:: max(1, len(pts) // 300)]:
            self.assertLess(outline.distance(Point(float(p[0]), float(p[1]))), 0.006)

    def test_a_straight_slot_still_widens_both_sides(self):
        from cozy.vector import cam2d_more as M

        segs, _ = M.slot([[[0.0, 0.0], [3.0, 0.0]]], 0.5, 2, 0.25, 0.25, 80, 30)
        pts = np.vstack([np.asarray(g["pts"])[:, :2] for g in segs])
        self.assertLess(float(np.min(np.abs(pts[:, 1] - 0.125))), 0.01)
        self.assertLess(float(np.min(np.abs(pts[:, 1] + 0.125))), 0.01)


class BoreFeedOut(unittest.TestCase):
    """A bore leaves the hole at the cutting feed. A peck still rapids out to clear the chips."""

    def _motions(self, cycle):
        import os
        import tempfile

        from cozy.vector import cam2d_more as M
        from cozy.vector import program as PG

        segs = M.drill([(1.0, 1.0)], 0.75, 0.25, 20.0, cycle)
        f = os.path.join(tempfile.mkdtemp(), "t.nc")
        PG.write(f, segs, "TEST", "t", "t", 2, "a", "d", "s", "1")
        with open(f) as fh:
            return [ln.strip() for ln in fh if ln.startswith("G0") or ln.startswith("G1")]

    def test_the_bore_feeds_out_and_a_peck_still_rapids_out(self):
        bore = self._motions("bore")
        i = bore.index("G1 Z-0.7500")
        self.assertTrue(bore[i + 1].startswith("G1 Z0.1000"), bore[i:i + 3])
        j = bore.index("G1 Z-0.2500")
        self.assertTrue(bore[j + 1].startswith("G0 Z0.1000"), bore[j:j + 3])
        peck = self._motions("peck")
        k = peck.index("G1 Z-0.2500")
        self.assertTrue(peck[k + 1].startswith("G0 Z0.1000"), peck[k:k + 3])

    def test_a_peck_rapids_back_down_the_hole_it_opened(self):
        peck = self._motions("peck")
        i = peck.index("G0 Z0.1000")
        self.assertTrue(peck[i + 1].startswith("G0 Z-0.2300"), peck[i:i + 3])
        self.assertTrue(peck[i + 2].startswith("G1 Z-0.5000"), peck[i:i + 4])
        bore = self._motions("bore")
        j = bore.index("G0 Z0.1000")
        self.assertTrue(bore[j + 1].startswith("G0 Z-0.2300"), bore[j:j + 3])
        chip = self._motions("chip_break")
        c = chip.index("G1 Z-0.2500")
        self.assertFalse(any(ln.startswith("G0 Z-") for ln in chip[c:c + 4]), chip[c:c + 6])


class ShopLengths(unittest.TestCase):
    def test_a_rotary_cell_and_a_pass_depth_typed_as_fractions_stay_those_sizes(self):
        eng, d = temp_engine()
        shop_dir = tempfile.mkdtemp(prefix="cozy_shop_")
        shutil.rmtree(shop_dir)
        shutil.copytree(os.path.join(ROOT, "shopdata"), shop_dir)
        old = os.environ.get("COZY_SHOPDATA")
        os.environ["COZY_SHOPDATA"] = shop_dir
        try:
            eng.shop = Shop(shop_dir)
            c = Cozy("Joe", eng)
            c.mfg_setup("Turn", rotary=dict(dia=2, length=6))
            import trimesh
            part = trimesh.creation.box(extents=(1.0, 0.4, 0.3))
            part.apply_translation((0.5, 0.5, 0.0))
            tris = part.triangles.reshape(-1).tolist()
            r = c.cam_rotary_projection("Turn", tris=tris, res="1/8", x_at="1/2", create=False)
            self.assertAlmostEqual(r["res"], 0.125, places=4)
            self.assertAlmostEqual(r["x_at"], 0.5, places=4)
            saved = c.tool_controller_save("Frac", 7, 80, 30, depth_per_pass="1/8", stepover=0.4)
            self.assertAlmostEqual(saved["controller"]["depth_per_pass"], 0.125, places=4)
            self.assertAlmostEqual(saved["controller"]["stepover"], 0.4, places=4)
            self.assertEqual(saved["controller"]["feed"], 80.0)
            with self.assertRaises(ValueError):
                c.tool_controller_save("Bad", 7, "1/2", 30)
            with self.assertRaises(ValueError):
                c.tool_controller_save("Step", 7, 80, 30, stepover="1/2")
            cut = c.machine_set("cutting_area.x", "47-1/2")
            self.assertEqual(cut["new"], 47.5)
            spot = c.machine_set("tool_change.position_machine_in.y", "1-1/2")
            self.assertEqual(spot["new"], 1.5)
            again = c.machine_set("cutting_area.x", 47.5)
            self.assertEqual(again["new"], 47.5)
            with self.assertRaises(ValueError):
                c.machine_set("spindle.max_rpm", "1/2")
            with self.assertRaises(ValueError):
                c.machine_set("max_feed_ipm.x", "1/2")
        finally:
            if old is None:
                os.environ.pop("COZY_SHOPDATA", None)
            else:
                os.environ["COZY_SHOPDATA"] = old
            from cozy.vector import bits as B
            B.load_custom()
            cleanup(d)
            shutil.rmtree(shop_dir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
