"""Lane A regression tests — Engine Safety, CAM & Audit Fixes:
  1. Not-cut-free tabs / through-cut guard (W409 / W425 flat & body routes;
     W416 / W434 relief_nc door panel cut-out; W422 door summary why;
     W427 publish refusal text; W435 / W441 door READ FIRST.md & publish_run).
  2. Rotary clamp / screw-head keep-out guard (W428, cozycheck_m4.run_rotary).
  3. Large-relief CozyCheck same-side wood chaining (cozycheck_m4.load_initial / Wood).
  4. Flat-bed 4-Sided Turn automatic finish bit selection on a 2 in square blank (four_turn.py).
  5. Two-sided check RED-light naming both program ID and failure reason (W420, two_sided_api).
"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np
from shapely.geometry import box

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
if TESTS_DIR not in sys.path:
    sys.path.insert(0, TESTS_DIR)

from common import cleanup, temp_engine
from cozy import publish as PUB
from cozy.cam import cozycheck_m4 as CC4
from cozy.cam import read_first as RF_DOOR
from cozy.cam import relief_nc as RN
from cozy.core.api import Cozy
from cozy.libs.shop import Shop
from cozy.vector import four_turn as FT
from cozy.vector import program as PG
from cozy.vector import sim
from cozy.vector import workspace as W

DATE = "11-26-2026"


def _iso_engine():
    """Create an isolated temp engine + isolated temp Shop so live shopdata is never mutated."""
    eng, d = temp_engine()
    shop_dir = os.path.join(d, "shopdata")
    os.makedirs(shop_dir, exist_ok=True)
    eng.shop = Shop(shop_dir)
    return eng, d


# ==============================================================================
# 1A. W409 / W425 — Flat & Body profile through-cut whose tabs run together
# ==============================================================================
class TestNotCutFreeFlatAndBodyRoute(unittest.TestCase):
    def setUp(self):
        self.eng, self.d = _iso_engine()
        self.c = Cozy("Joe", self.eng)

    def tearDown(self):
        cleanup(self.d)

    def test_body_route_overlapping_tabs_refused_by_name_and_blocked_from_publish(self):
        """A small part cut through with tabs so wide they run together leaves a skin all round:
        own audit refuses BY NAME ('NOT cut free'), tree goes RED, Publish refuses."""
        doc = "BodySkinCutout"
        self.c.vector_new(doc, 6.0, 6.0, 0.75, date=DATE)
        # 1/2 in square -> offset perimeter with T5 (1/4 bit) is ~2.79 in; 4 tabs of 3/4 in run together
        self.c.vector_add_shape(doc, "rect", id="outline", x0=2.0, y0=2.0, x1=2.5, y1=2.5)
        self.c.vector_add_op(
            doc, "profile", ["outline"], label="Cut-out",
            side="outside", tool=5, tabs=4, tab_width="3/4", tab_height="1/8",
        )
        r = self.c.wait(self.c.vector_generate(doc), 600)
        self.assertEqual(r["status"], "done", r.get("error"))
        res = r["result"][0] if isinstance(r["result"], list) else r["result"]
        self.assertFalse(res["pass_"], "overlapping-tab skin cut-out must NOT pass")
        joined = " | ".join(res["fails"])
        self.assertIn("TABS DO NOT HOLD", joined)
        self.assertIn("NOT cut free", joined)
        self.assertIn("does not go through the blank", joined)

        tree = self.c.vector_tree(doc)
        self.assertFalse(tree["all_green"])
        prog = tree["setups"][0]["programs"][0]
        self.assertEqual(prog["light"], "red")
        self.assertIn("NOT cut free", prog["status"])

        pub_dest = os.path.join(self.d, "pub_skin", "NC")
        with self.assertRaisesRegex(RuntimeError, "not every program is green"):
            self.c.vector_publish(doc, pub_dest)
        self.assertFalse(os.path.exists(pub_dest))

    def test_controls_sound_through_cutout_passes_and_shallow_profile_not_failed(self):
        """Control 1: normal through cut-out with valid tabs passes GREEN.
        Control 2: shallow (non-through) profile with tabs typed is not refused for not going through."""
        doc_ok = "BodyGoodCutout"
        self.c.vector_new(doc_ok, 8.0, 6.0, 0.75, date=DATE)
        self.c.vector_add_shape(doc_ok, "rect", id="plate", x0=2.0, y0=2.0, x1=6.0, y1=4.0)
        self.c.vector_add_op(doc_ok, "profile", ["plate"], label="Cut-out", side="outside", tool=5, tabs=4, tab_width="3/8", tab_height="1/8")
        r = self.c.wait(self.c.vector_generate(doc_ok), 600)
        self.assertEqual(r["status"], "done", r.get("error"))
        self.assertTrue(self.c.vector_tree(doc_ok)["all_green"])

        doc_sh = "ShallowProfile"
        self.c.vector_new(doc_sh, 8.0, 6.0, 0.75, date=DATE)
        self.c.vector_add_shape(doc_sh, "rect", id="plate", x0=2.0, y0=2.0, x1=6.0, y1=4.0)
        self.c.vector_add_op(doc_sh, "profile", ["plate"], label="Rabbet", side="outside", tool=5, depth="1/4", tabs=4, tab_width="3/8", tab_height="1/8")
        r2 = self.c.wait(self.c.vector_generate(doc_sh), 600)
        self.assertEqual(r2["status"], "done", r2.get("error"))
        self.assertTrue(self.c.vector_tree(doc_sh)["all_green"])


# ==============================================================================
# 1B-1E. W416 / W434 / W422 / W427 / W435 / W441 — Door / relief_nc route
# ==============================================================================
class TestNotCutFreeDoorReliefRoute(unittest.TestCase):
    def setUp(self):
        self.eng, self.d = _iso_engine()
        self.c = Cozy("Joe", self.eng)

    def tearDown(self):
        cleanup(self.d)

    def _write_cutout_nc(self, path, z_cut, w=4.0, l=3.0, M=2.0):
        """Write a minimal T5 outside ring around a w x l part (margin M) at z = z_cut."""
        off = 0.125
        x0, y0, x1, y1 = M - off, M - off, M + w + off, M + l + off
        lines = [
            "(TEST T5 CUTOUT)",
            "G90 G94 G17", "G20", "T5 M6", "S18000 M3", "G4 P2000", "G54",
            f"G0 X{x0:.4f} Y{y0:.4f} Z0.5000",
            f"G1 Z{z_cut:.4f} F20",
            f"G1 X{x1:.4f} Y{y0:.4f} F90",
            f"G1 X{x1:.4f} Y{y1:.4f}",
            f"G1 X{x0:.4f} Y{y1:.4f}",
            f"G1 X{x0:.4f} Y{y0:.4f}",
            "G0 Z0.5000", "M5", "M30",
        ]
        with open(path, "w", encoding="ascii", newline="\n") as fh:
            fh.write("\n".join(lines) + "\n")
        return path

    def test_w416_w434_relief_nc_audit_refuses_skin_cutout_by_name_and_passes_through(self):
        w, l, T = 4.0, 3.0, 0.75
        ztop = np.zeros((int(round(l / 0.01)) + 1, int(round(w / 0.01)) + 1), dtype=np.float64)
        part = RN.Part("DoorPanel", ztop, w, l, T, res=0.01, outline=box(0, 0, w, l))
        skin_nc = self._write_cutout_nc(os.path.join(self.d, "Panel Cutout.nc"), -(T - 0.15))
        rep_skin = RN.audit(part, [skin_nc], floor=0.0)
        self.assertFalse(rep_skin["pass"], "skin cut-out at -(T-0.15) must fail relief_nc.audit")
        self.assertTrue(rep_skin.get("fails"), "failing audit must carry named fails")
        msg = " | ".join(rep_skin["fails"])
        self.assertIn("Panel Cutout.nc", msg)
        self.assertIn("NOT cut free", msg)

        # Control: real through cut-out at -(T + 0.02) passes cleanly
        thru_nc = self._write_cutout_nc(os.path.join(self.d, "Panel Cutout OK.nc"), -(T + 0.02))
        rep_ok = RN.audit(part, [thru_nc], floor=0.0)
        self.assertTrue(rep_ok["pass"], rep_ok)
        self.assertFalse(rep_ok.get("fails"))

    def test_w422_relief_nc_plugin_surfaces_why_only_on_failure(self):
        import plugins.relief_nc.plugin as rplug

        class _Ctx:
            def __init__(self, inputs, out_dir):
                self.inputs = inputs
                self.out_dir = out_dir

            def progress(self, pct, msg):
                pass

            def path(self, name):
                return os.path.join(self.out_dir, name)

        hf_path = os.path.join(self.d, "hf.npz")
        np.savez(hf_path, z=np.zeros((21, 21), dtype=np.float32), res=0.1)
        out_dir = os.path.join(self.d, "plug_out")
        os.makedirs(out_dir, exist_ok=True)
        nc_path = self._write_cutout_nc(os.path.join(out_dir, "PC.nc"), -0.60, w=2.0, l=2.0)

        inputs = dict(
            hf=hf_path, name="Panel", w=2.0, l=2.0, T=0.75, prefix="P", job="J",
            runs="1", setup_note="test", detail=False, cut_out=True,
        )
        fake_fail_rep = dict(
            gouge={5: 0}, zmin=-0.6, T=0.75, floor=0.0, uncut_gt_0p02_pct=0.0,
            uncut_max=0.0, mean_left=0.0, pass_=False,
            fails=["PC.nc: the cut does not go through the blank - the part is NOT cut free"],
        )
        fake_fail_rep["pass"] = False
        with mock.patch.object(RN, "make_part_programs", return_value=([nc_path], fake_fail_rep)):
            res = rplug.run(_Ctx(inputs, out_dir))
        self.assertFalse(res["audit"]["pass"])
        self.assertIn("NOT cut free", res["audit"].get("why", ""))
        self.assertIn("PC.nc", res["audit"]["why"])

        # Control: passing audit must NOT invent a `why` key
        nc_ok = self._write_cutout_nc(os.path.join(out_dir, "PC_ok.nc"), -0.77, w=2.0, l=2.0)
        fake_ok_rep = dict(
            gouge={5: 0}, zmin=-0.77, T=0.75, floor=0.0, uncut_gt_0p02_pct=0.0,
            uncut_max=0.0, mean_left=0.0,
        )
        fake_ok_rep["pass"] = True
        with mock.patch.object(RN, "make_part_programs", return_value=([nc_ok], fake_ok_rep)):
            res_ok = rplug.run(_Ctx(inputs, out_dir))
        self.assertTrue(res_ok["audit"]["pass"])
        self.assertNotIn("why", res_ok["audit"])

    def _door_summary(self, relief_pass=False, relief_why=None, joinery_pass=True, cc_pass=True):
        names = [
            "Rail Tenons", "Stile Left", "Stile Right", "Rail Bottom", "Rail Top",
            "Panel Rough", "Panel Finish", "Panel Detail", "Panel Fine Detail", "Panel Cutout",
        ]
        progs = [{"program": f"{DATE} Test Door {n}.nc", "pass_": cc_pass, "masso_est_min": 2.0, "tool": 5} for n in names]
        ra = {"pass": relief_pass}
        if relief_why is not None:
            ra["why"] = relief_why
        return {
            "doc": "Test Door",
            "date": DATE,
            "piece": "Test Door",
            "nc_dir": os.path.join(self.d, "NC"),
            "files": [p["program"] for p in progs],
            "all_pass": bool(relief_pass and joinery_pass and cc_pass),
            "joinery": {"programs": [{"file": progs[0]["program"], "audit": {"pass": joinery_pass}}]},
            "relief": {"audit": ra, "files": [{"file": progs[-1]["program"]}]},
            "cozycheck": {"jobs": [{"programs": progs}]},
            "meta": {
                "S": 2.0, "DT": 0.875, "blank": (13.25, 19.25, 0.75),
                "tenon": {"tw": 1.25, "tt": 0.3125, "tl": 0.875},
                "rail_len": 12.75, "stile_len": 21.0, "panel": (11.75, 17.75),
            },
        }

    def test_w427_publish_check_refusal_names_relief_why_and_failing_subsystem(self):
        class _FakeWin:
            def volume_path(self, p): return "C:\\"
            def volume_label(self, r): return "OS"
            def drive_type(self, r): return PUB.FIXED
            def bus_type(self, r): return 11

        dest = os.path.join(self.d, "dest", "NC")
        reason = "Panel Cutout.nc: the cut does not go through the blank - the part is NOT cut free"
        s_fail = self._door_summary(relief_pass=False, relief_why=reason)
        with self.assertRaises(RuntimeError) as e1:
            PUB.check(s_fail, dest, win=_FakeWin())
        self.assertIn("relief audit did not pass", str(e1.exception))
        self.assertIn(reason, str(e1.exception))

        s_no_why = self._door_summary(relief_pass=False, relief_why=None)
        with self.assertRaises(RuntimeError) as e2:
            PUB.check(s_no_why, dest, win=_FakeWin())
        self.assertIn("relief audit did not pass", str(e2.exception))
        self.assertNotIn("joinery", str(e2.exception))

        s_join = self._door_summary(relief_pass=True, joinery_pass=False)
        with self.assertRaises(RuntimeError) as e3:
            PUB.check(s_join, dest, win=_FakeWin())
        self.assertIn("joinery did not pass", str(e3.exception))
        self.assertNotIn("relief audit", str(e3.exception))

    def test_w435_w441_read_first_and_publish_run_surface_not_cut_free_reason(self):
        cut_list = [{"part": "Door stile", "qty": 2, "T": 0.875, "W": 2.0, "L": 21.0, "uses": ["door/stile"]}]
        reason = "Panel Cutout.nc: the cut does not go through the blank - the part is NOT cut free"

        # 1. Failing relief audit with why -> prominent NOT cut free banner, NO false green line
        out_bad = os.path.join(self.d, "rf_bad")
        os.makedirs(out_bad, exist_ok=True)
        RF_DOOR.write(self._door_summary(relief_pass=False, relief_why=reason), cut_list, out_bad, doc_title="Test Door")
        txt_bad = open(os.path.join(out_bad, "READ FIRST.md"), encoding="utf-8").read()
        self.assertIn("**NOT cut free - do not cut:**", txt_bad)
        self.assertIn(reason, txt_bad)
        self.assertNotIn("**Every program passed:**", txt_bad)

        # 2. Failing relief audit with NO why -> refuses to write silent page
        out_silent = os.path.join(self.d, "rf_silent")
        os.makedirs(out_silent, exist_ok=True)
        with self.assertRaisesRegex(RuntimeError, "relief audit"):
            RF_DOOR.write(self._door_summary(relief_pass=False, relief_why=None), cut_list, out_silent, doc_title="Test Door")

        # 3. Passing control -> normal green READ FIRST
        out_ok = os.path.join(self.d, "rf_ok")
        os.makedirs(out_ok, exist_ok=True)
        RF_DOOR.write(self._door_summary(relief_pass=True), cut_list, out_ok, doc_title="Test Door")
        txt_ok = open(os.path.join(out_ok, "READ FIRST.md"), encoding="utf-8").read()
        self.assertIn("**Every program passed:**", txt_ok)
        self.assertNotIn("NOT cut free", txt_ok)

        # 4. W441 end-to-end Cozy.publish_run route
        doc = "DoorPub"
        run_id = "run_001"
        run_dir = self.c.store.p(doc, "cam", run_id)
        os.makedirs(run_dir, exist_ok=True)
        self.c.store.lock(doc, "Joe")
        with open(os.path.join(run_dir, "cam_summary.json"), "w", encoding="utf-8") as fh:
            json.dump(self._door_summary(relief_pass=False, relief_why=reason), fh)
        fake_design = mock.MagicMock()
        fake_design.cut_list.return_value = cut_list
        dest_nc = os.path.join(self.d, "published_door", "NC")
        with mock.patch.object(self.eng, "design", return_value=fake_design):
            with self.assertRaises(RuntimeError) as ep:
                self.c.publish_run(doc, run_id, dest_nc)
        self.assertIn("relief audit did not pass", str(ep.exception))
        self.assertIn(reason, str(ep.exception))
        self.assertFalse(os.path.exists(dest_nc))
        staged_rf = open(os.path.join(run_dir, "READ FIRST.md"), encoding="utf-8").read()
        self.assertIn("**NOT cut free - do not cut:**", staged_rf)
        self.assertIn(reason, staged_rf)
        self.assertNotIn("**Every program passed:**", staged_rf)


# ==============================================================================
# 2. W428 — Rotary clamp / screw-head keep-out guard
# ==============================================================================
class TestRotaryKeepoutGuard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="lane_a_w428_")

    def tearDown(self):
        cleanup(self.tmp)

    def _rot_nc(self, name, z_tip=0.75):
        p = os.path.join(self.tmp, name + ".nc")
        lines = [
            f"(W428 {name})",
            "G90 G94 G17", "G20", "G28 G91 Z0.", "G90",
            "T1 M6", "S18000 M3", "G4 P2000", "G54",
            "G0 Z2.5000", "G93 G1 A0.0000 F1200.0", "G94",
            "G0 X0.5000", "G0 Z1.0500", f"G1 Z{z_tip:.4f} F30",
            "G1 X3.5000 F150", "G0 Z2.5000", "M5", "G28 G91 Z0.", "G90", "M30",
        ]
        with open(p, "w", encoding="ascii", newline="\n") as fh:
            fh.write("\n".join(lines) + "\n")
        return p

    def _run(self, name, keepouts=None, z_tip=0.75):
        nc = self._rot_nc(name, z_tip=z_tip)
        job = dict(
            name=name,
            out=os.path.join(self.tmp, "out_" + name),
            rotary=dict(dia=2.0, x0=0.0, x1=4.0, res_x=0.02, res_a=1.0, core_r=0.25),
            programs=[dict(file=nc)],
        )
        if keepouts is not None:
            job["keepouts"] = keepouts
        return CC4.run_rotary(job)

    def test_clamp_and_screw_keepouts_are_refused_by_name(self):
        # Clamp circle right in the X=0.5..3.5 cut band
        r_clamp = self._run("clamp", [dict(type="circle", name="clamp 1", x=2.0, y=0.0, r=0.5, floor=2.0)])
        self.assertFalse(r_clamp["pass_all"])
        self.assertFalse(r_clamp["programs"][0]["pass_"])
        self.assertTrue(any("cuts into keep-out 'clamp 1'" in f for f in r_clamp["programs"][0]["fails"]), r_clamp["programs"][0]["fails"])

        # Screw head circle in the cut band
        r_screw = self._run("screw", [dict(type="circle", name="screw head 1", x=2.0, y=0.0, r=0.2, floor=2.0)])
        self.assertFalse(r_screw["pass_all"])
        self.assertTrue(any("cuts into keep-out 'screw head 1'" in f for f in r_screw["programs"][0]["fails"]), r_screw["programs"][0]["fails"])

        # Rectangular clamp keep-out in the cut band
        r_rect = self._run("rect", [dict(type="rect", name="end clamp", rect=[1.5, -1.0, 2.5, 1.0], floor=2.0)])
        self.assertFalse(r_rect["pass_all"])
        self.assertTrue(any("cuts into keep-out 'end clamp'" in f for f in r_rect["programs"][0]["fails"]), r_rect["programs"][0]["fails"])

    def test_controls_clear_keepouts_and_no_keepouts_pass(self):
        # Far outside X cut band
        r_far = self._run("far", [dict(type="circle", name="clamp 1", x=9.0, y=0.0, r=0.5, floor=2.0)])
        self.assertTrue(r_far["pass_all"], r_far["programs"][0]["fails"])

        # Cut Z (0.75) stays above keep-out floor (0.50)
        r_high = self._run("high", [dict(type="circle", name="low jig", x=2.0, y=0.0, r=0.5, floor=0.5)])
        self.assertTrue(r_high["pass_all"], r_high["programs"][0]["fails"])

        # No keepouts key at all
        r_none = self._run("none", None)
        self.assertTrue(r_none["pass_all"], r_none["programs"][0]["fails"])


# ==============================================================================
# 3. Large-relief CozyCheck chaining (same-side after_wood.npz vs flip_initial)
# ==============================================================================
class TestLargeReliefCozyCheckChaining(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="lane_a_chain_")

    def tearDown(self):
        cleanup(self.tmp)

    def test_same_side_initial_from_loads_real_roughed_wood_not_uncut_blank(self):
        """A rough pass cleared a pocket to Z=-0.50 in a 1 in blank (not through).
        flip_initial turns that into an uncut blank (0.0); load_initial(same_side=True)
        and run_job(stock.initial_from) MUST carry the real -0.50 wood forward."""
        res = 0.05
        xs = np.arange(0.0, 4.0 + 1e-9, res)
        ys = np.arange(0.0, 4.0 + 1e-9, res)
        X, Y = np.meshgrid(xs, ys)
        z_rough = np.where((X >= 0.5) & (X <= 3.5) & (Y >= 0.5) & (Y <= 3.5), -0.50, 0.0).astype(np.float32)
        npz_path = os.path.join(self.tmp, "after_wood.npz")
        np.savez_compressed(npz_path, z=z_rough, x0=0.0, y0=0.0, res=res)

        # Confirm flip_initial sees an all-0 blank (nothing went through -1.0), whereas load_initial(same_side=True) keeps -0.50
        flipped = CC4.flip_initial(npz_path, [0.0, 0.0, 4.0, 4.0], 1.0)
        self.assertAlmostEqual(float(flipped["z"].min()), 0.0, places=5)
        same = CC4.load_initial(dict(npz=npz_path, rect=[0.0, 0.0, 4.0, 4.0], T=1.0, same_side=True))
        self.assertAlmostEqual(float(same["z"].min()), -0.50, places=5)

        # Finish program: rapids at Z=-0.30 across the -0.50 roughed pocket and plunges 0.15 (to -0.65; T7 peck limit 0.20)
        fin_nc = os.path.join(self.tmp, "finish.nc")
        lines = [
            "(CHAINED FINISH)",
            "G90 G94 G17", "G20", "G28 G91 Z0.", "G90",
            "T7 M6", "S18000 M3", "G4 P2000", "G54",
            "G0 X1.0000 Y2.0000 Z0.2500",
            "G0 Z-0.3000",
            "G0 X2.5000 Y2.0000",
            "G1 Z-0.6500 F30",
            "G1 X3.0000 F150",
            "G0 Z0.2500", "M5", "G28 G91 Z0.", "G90", "M30",
        ]
        with open(fin_nc, "w", encoding="ascii", newline="\n") as fh:
            fh.write("\n".join(lines) + "\n")

        # With same_side=True via stock["initial_from"]: PASSES (rapid at -0.30 is in air over -0.50; plunge is 0.15 <= 0.20)
        job_chained = dict(
            name="chained_ok",
            out=os.path.join(self.tmp, "cc_ok"),
            res=res,
            domain=[-0.5, -0.5, 4.5, 4.5],
            stock=dict(
                rect=[0.0, 0.0, 4.0, 4.0], top=0.0, bottom=-1.0,
                initial_from=dict(npz=npz_path, rect=[0.0, 0.0, 4.0, 4.0], T=1.0, same_side=True),
            ),
            floor=-1.035,
            programs=[dict(file=fin_nc, expect_offset="G54")],
        )
        rep_ok = CC4.run_job(job_chained)
        self.assertTrue(rep_ok["pass_all"], rep_ok["programs"][0]["fails"])

        # Without same_side (wrongly flipped -> uncut blank): FAILS rapid into wood & deep plunge
        job_flipped = dict(
            name="flipped_fail",
            out=os.path.join(self.tmp, "cc_fail"),
            res=res,
            domain=[-0.5, -0.5, 4.5, 4.5],
            stock=dict(
                rect=[0.0, 0.0, 4.0, 4.0], top=0.0, bottom=-1.0,
                initial_from=dict(npz=npz_path, rect=[0.0, 0.0, 4.0, 4.0], T=1.0, same_side=False),
            ),
            floor=-1.035,
            programs=[dict(file=fin_nc, expect_offset="G54")],
        )
        rep_fail = CC4.run_job(job_flipped)
        self.assertFalse(rep_fail["pass_all"])
        self.assertTrue(any("RAPID" in f for f in rep_fail["programs"][0]["fails"]), rep_fail["programs"][0]["fails"])


# ==============================================================================
# 4. Flat-bed 4-Sided Turn (2 in square) — GREEN out of the box, no tool override
# ==============================================================================
class TestFourTurnTwoInchAutoBit(unittest.TestCase):
    def setUp(self):
        self.eng, self.d = _iso_engine()
        self.c = Cozy("Joe", self.eng)

    def tearDown(self):
        cleanup(self.d)

    def test_two_inch_square_auto_selects_t29_and_generates_green_without_override(self):
        import test_four_turn_flat_bed as FT_TEST

        stl = FT_TEST.leg(os.path.join(self.d, "leg_2in.stl"), length=3.0, r0=0.8, r1=0.55)
        self.c.vector_new("Auto2In", 6.0, 2.0, 2.0, date=DATE)
        # No `tool=` passed — must auto-pick a finish bit that passes GREEN!
        self.c.vector_add_op("Auto2In", "four_turn", [], label="Leg", stl=stl)

        plan = W.plan(self.c, "Auto2In")
        mains = [q for s in plan["setups"] for q in s["programs"] if q["part"] == "main"]
        self.assertEqual(len(mains), 4)
        self.assertEqual({q["tool"] for q in mains}, {29})

        W.generate_all(self.c, "Auto2In", log=lambda *a: None)
        tree = self.c.vector_tree("Auto2In")
        progs = {q["id"]: q for s in tree["setups"] for q in s["programs"]}
        self.assertTrue(
            tree["all_green"],
            " || ".join(f"{k}: {v['light']} {v['status']}" for k, v in progs.items()),
        )
        st = W.load_state(self.c, "Auto2In")
        for pid in progs:
            self.assertTrue(st[pid]["pass"], (pid, st[pid]["fails"]))
            self.assertTrue(st[pid]["cozycheck"]["pass_"], pid)
            self.assertLessEqual(st[pid]["audit"]["gouge_in"], 0.006, pid)

    def test_manual_tool_override_is_still_respected(self):
        import test_four_turn_flat_bed as FT_TEST

        stl = FT_TEST.leg(os.path.join(self.d, "leg_ovr.stl"), length=3.0, r0=0.8, r1=0.55)
        self.c.vector_new("Manual2In", 6.0, 2.0, 2.0, date=DATE)
        self.c.vector_add_op("Manual2In", "four_turn", [], label="Leg", stl=stl, tool=7)
        mains = [q for s in W.plan(self.c, "Manual2In")["setups"] for q in s["programs"] if q["part"] == "main"]
        self.assertEqual({q["tool"] for q in mains}, {7})


# ==============================================================================
# 5. W420 — Two-sided check RED-light names BOTH program ID AND failure reason
# ==============================================================================
class TestTwoSidedCheckRedLightNaming(unittest.TestCase):
    def setUp(self):
        self.eng, self.d = _iso_engine()
        self.c = Cozy("Joe", self.eng)

    def tearDown(self):
        cleanup(self.d)

    def _seed_two_sided_job(self, doc, red_id=None, red_fails=None):
        import test_two_sided as TS_TEST

        T, _ = TS_TEST.posed(TS_TEST.box_tris(1.5, 4.0, 1.0))
        self.c.mfg_setup(doc, w="5.5", h="8", t="1.25", x=2, y=2, holddown="screws")
        self.c.mfg_lay(doc, tris=T.reshape(-1).tolist())
        pl = W.plan(self.c, doc)
        st = {}
        for s in pl["setups"]:
            for q in s["programs"]:
                h = W._inputs_hash(s, q)
                f = os.path.join(self.d, doc + "_" + q["id"].replace("/", "_") + ".nc")
                with open(f, "w", encoding="ascii", newline="\n") as fh:
                    fh.write("(SEED)\nM30\n")
                is_red = (q["id"] == red_id)
                st[q["id"]] = dict(
                    inputs_hash=h,
                    file=f,
                    sha=W._file_hash(f),
                    tool=q["tool"],
                    pass_=not is_red,
                    fails=list(red_fails or []) if is_red else [],
                    **{"pass": not is_red},
                )
        W._save_state(self.c, doc, st)
        return pl

    def test_red_side_a_and_side_b_programs_name_id_and_failure_reason(self):
        pl_a = self._seed_two_sided_job(
            "RedSideA",
            red_id="op1/main",
            red_fails=["own audit: GOUGE 0.0450 in where the wood must stay"],
        )
        with self.assertRaises(RuntimeError) as e_a:
            self.c.mfg_two_sided_check("RedSideA")
        msg_a = str(e_a.exception)
        self.assertIn("op1/main", msg_a)
        self.assertIn("red", msg_a)
        self.assertIn("GOUGE 0.0450", msg_a)

        side_b_first = pl_a["setups"][1]["programs"][0]["id"]
        self._seed_two_sided_job(
            "RedSideB",
            red_id=side_b_first,
            red_fails=["CozyCheck: 2 RAPID(S) INTO WOOD - first at line 42"],
        )
        with self.assertRaises(RuntimeError) as e_b:
            self.c.mfg_two_sided_check("RedSideB")
        msg_b = str(e_b.exception)
        self.assertIn(side_b_first, msg_b)
        self.assertIn("red", msg_b)
        self.assertIn("2 RAPID(S) INTO WOOD", msg_b)

    def test_red_without_fails_and_yellow_keep_clean_fallback(self):
        self._seed_two_sided_job("RedNoFails", red_id="op1/main", red_fails=[])
        with self.assertRaises(RuntimeError) as e_r:
            self.c.mfg_two_sided_check("RedNoFails")
        self.assertIn("op1/main is red - generate both sides green first", str(e_r.exception))

        import test_two_sided as TS_TEST
        T, _ = TS_TEST.posed(TS_TEST.box_tris(1.5, 4.0, 1.0))
        self.c.mfg_setup("YellowJob", w="5.5", h="8", t="1.25", x=2, y=2, holddown="screws")
        self.c.mfg_lay("YellowJob", tris=T.reshape(-1).tolist())
        with self.assertRaises(RuntimeError) as e_y:
            self.c.mfg_two_sided_check("YellowJob")
        self.assertIn("is yellow - generate both sides green first", str(e_y.exception))


if __name__ == "__main__":
    unittest.main()
