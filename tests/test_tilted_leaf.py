"""Tilted leaf jobs (10-20): the folding leaf at any angle, the joint's axis made plumb, the checks, the programs (own audit on the slanted
wood + CozyCheck), READ FIRST with the leaf angle first, and the two-part pair the joint dialogs use. COZY_SLOW=1 generates every joint kind."""
import math
import os
import tempfile
import unittest

import numpy as np

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.vector import tilted_leaf as TL

SLOW = bool(os.environ.get("COZY_SLOW"))
CFG = TL.leaf_config()
JOINTS = {
    "tenon": ((20, 3, 0.75), dict(kind="tenon", face="end_b", splay=5, thick=0.25, width=2.25, length=1.0, label="Angled Tenon")),
    "mortise": ((14, 14, 1.75), dict(kind="mortise", face="bottom", at=[3, 3], rake=-10, splay=-8, length=1.5, width=0.508, depth=1.0,
                                     label="Leg Mortise")),
    "domino": ((28, 1.75, 1.75), dict(kind="domino", face="front", at=[20, 0.875], splay=12, size="8x22", depth=0.8, label="Domino")),
    "dowel": ((16, 2.5, 1.5), dict(kind="dowel", face="top", at=[2, 1.25], rake=15, dia=0.25, depth=0.75, count=2, spacing=1.0,
                                   label="Dowels")),
    "tails": ((12, 5, 0.5), dict(kind="dovetail_tails", face="top", end="end_b", splay_box=10, pin_t=0.5, count=3, label="Tails")),
    "pins": ((12, 5, 0.5), dict(kind="dovetail_pins", face="end_b", splay_box=10, pin_t=0.5, tail_t=0.5, count=3, label="Pins")),
}


class Geometry(unittest.TestCase):
    def test_axis_made_plumb(self):
        """every joint kind: the cut axis stands plumb in the machine within what the gauges set"""
        for k, (dims, j) in JOINTS.items():
            sol = TL.solve(dims, dict(j), CFG, k)
            o_m = sol["pose"].Rm @ np.array(sol["o_cut"])
            self.assertLess(np.linalg.norm(o_m - np.array([0, 0, 1])), 1e-9, k)
            self.assertLess(sol["axis_err"], 0.3, k)
            self.assertTrue(0.0 <= sol["A"] <= 90.0, k)
            self.assertAlmostEqual(sol["A"], round(sol["A"], 1), 9)

    def test_known_angles(self):
        self.assertAlmostEqual(TL.solve(*JOINTS["tenon"], CFG)["A"], 85.0)          # a 5 deg angled tenon: leaf 85 (5 from plumb)
        sq = dict(JOINTS["tenon"][1], splay=0)
        self.assertAlmostEqual(TL.solve(JOINTS["tenon"][0], sq, CFG)["A"], 90.0)     # square tenon: end up, leaf plumb
        sol = TL.solve(*JOINTS["mortise"], CFG)                                      # compound rake 10 / splay 8: the resultant angle
        want = math.degrees(math.atan(math.hypot(math.tan(math.radians(10)), math.tan(math.radians(8)))))
        self.assertAlmostEqual(sol["A"], round(want, 1), 6)
        self.assertEqual(sol["down"], "top")                                         # the seat's show face on the leaf, the bottom up

    def test_pose_round_trip_and_down_face(self):
        sol = TL.solve(*JOINTS["mortise"], CFG)
        P = sol["pose"]
        q = np.random.default_rng(3).uniform([0, 0, 0], [14, 14, 1.75], (50, 3))
        self.assertLess(np.abs(P.to_part(P.to_m(q)) - q).max(), 1e-9)
        lz = P.to_leaf(P.to_m(P.verts_part()))[:, 2]
        self.assertAlmostEqual(lz.min(), 0.0, 9)                                     # the down face lies ON the leaf (no spoil here)

    def test_bevels_close_at_90(self):
        """folded to 90 the leaf's bevelled edge lies on the bed's bevel: no point of the leaf is inside the bed"""
        P = TL.Pose((10, 3, 0.75), np.eye(3), 90.0, 2.0, 20.0, CFG, 0.0)
        lx, ly, lz = np.meshgrid(np.linspace(CFG["gap"], CFG["gap"] + CFG["leaf_w"], 40), [20.0], np.linspace(-CFG["leaf_t"], 0, 20))
        pts = P.hinge + np.c_[lx.ravel(), ly.ravel(), lz.ravel()] @ P.M.T
        inleaf = TL.in_leaf(P, pts)
        self.assertTrue(inleaf.any())
        shrink = pts[inleaf] + (P.M @ np.array([1e-3, 0, 1e-3]))
        self.assertFalse(TL.in_bed(CFG, shrink - np.array([0, 0, 0])).any())

    def test_refuses_with_reasons(self):
        with self.assertRaises(ValueError) as e:                                     # past every bit's flute
            TL.solve((14, 14, 2.75), dict(kind="mortise", face="bottom", length=1.0, width=0.3, depth=2.4), CFG)   # T3 cuts 2 (TASK_008)
        self.assertIn("flute", str(e.exception))
        with self.assertRaises(ValueError):                                          # a tenon off an end face
            TL.solve((20, 3, 0.75), dict(kind="tenon", face="top", thick=0.25, width=2, length=1), CFG)
        tall = dict(CFG, gantry_z=0.5, table_drop=0)                                 # a gantry too low for the part standing up (table not lowered)
        with self.assertRaises(ValueError) as e:
            TL.solve(*JOINTS["tenon"], tall)
        self.assertIn("gantry", str(e.exception))

    def test_ramp_floor_never_above_the_plane(self):
        """the splayed pins' stepped floor: every cutting point stays at or below the slanted baseline only by r x slope at most"""
        sol = TL.solve(*JOINTS["pins"], CFG)
        c = sol["cuts"][0]
        self.assertEqual(c["kind"], "ramp")
        segs = TL.ramp_pocket(c["region"], 2, c["ramp"], c["z_top"], 0.125, 100, 15)
        P = np.vstack([s["pts"] for s in segs])
        fl = TL.ramp_floor(c["ramp"], P[:, 0], P[:, 1])
        self.assertGreaterEqual((P[:, 2] - fl).min(), -0.125 * abs(c["ramp"]["slope"]) - 1e-6)

    TT22 = ((14.0, 6.0, 0.75), dict(kind="dovetail_pins", face="end_a", at=[3.0, 0.375], splay_box=10.0, pin_t=0.75, tail_t=0.75, count=3,
                                    label="Pins"))

    def test_thick_splayed_pins_wall_ring_follows_the_floor_on_every_level(self):
        """TT22 (Area51 suite 7-8): a 3/4 pin board at 10 deg - the floor runs -0.762 .. -0.894, so the 1/8 level at -0.875 lands INSIDE
        it; the last level's wall ring was clamped to that level (min(ring, previous level)) and dragged the shallow side 0.11 below the
        slanted floor. Every point - raster and ring - stays at or above the floor under the bit's centre."""
        sol = TL.solve(*self.TT22, CFG)
        c = sol["cuts"][0]
        self.assertEqual(c["kind"], "ramp")
        segs = TL.ramp_pocket(c["region"], c["tool"], c["ramp"], c["z_top"], 0.125, 100, 15)
        P = np.vstack([s["pts"] for s in segs])
        fl = TL.ramp_floor(c["ramp"], P[:, 0], P[:, 1])
        self.assertGreaterEqual((P[:, 2] - fl).min(), -1e-6)
        self.assertAlmostEqual(P[:, 2].min(), c["floor"], 3)                       # still all the way down on the deep side

    def test_a_row_of_holes_each_from_its_own_mouth(self):
        """dowels in a row along a raked face: every hole is its depth below where ITS axis enters (they step down the slope)"""
        j = dict(kind="dowel", face="top", at=[2, 1.25], rake=15, dia=0.25, depth=0.6, count=3, spacing=0.75)
        sol = TL.solve((16, 2.5, 1.5), j, CFG)
        c = sol["cuts"][0]
        self.assertEqual(len(c["parts"]), 3)
        steps = np.diff(sorted(p["floor"] for p in c["parts"]))
        self.assertTrue(np.all(steps > 0.15), steps)                                # 0.75 x sin 15 apart                                 # not one shared floor
        for p in c["parts"]:
            self.assertLessEqual(p["z_top"] - p["floor"], 0.6 + 0.25 * math.tan(math.radians(15)) + 0.01)   # its own mouth + the bit's reach

    def test_words(self):
        sol = TL.solve(*JOINTS["tenon"], CFG)
        q0, P0 = TL.zero_of(sol["pose"])
        sol.update(zero_corner=q0, zero_m=P0)
        w = TL.setup_words(sol, (20, 3, 0.75), CFG, "Rail")
        self.assertTrue(w[0].startswith("LEAF at 85.0 deg DOWN from flat"))
        self.assertIn("Huepar", w[0])
        self.assertTrue(all(ord(ch) < 127 for ln in w for ch in ln))               # they go into program headers (Masso: ASCII)


class LiftTableAndDeepJoints(unittest.TestCase):
    """TASK_008: Cash's adjustable-height lift table and the deep / thick joints of tall laminated beams and thick splayed boxes"""
    TALL = dict(kind="mortise", face="top", face_down="bottom", at=[7, 4], length=3, width=0.508, depth=1.75, label="Beam Mortise")

    def test_a_job_that_fits_needs_no_table_move_and_keeps_its_hash_inputs(self):
        self.assertNotIn("table_drop", CFG)                      # the lift keys stay out of the cfg a job hashes
        self.assertNotIn("table_drop", TL.LEAF_DEFAULTS)
        for k, (dims, j) in JOINTS.items():
            sol = TL.solve(dims, dict(j), CFG, k)
            self.assertEqual(sol["table_drop"], 0.0, k)

    def test_the_drop_is_the_least_eighth_that_clears_gantry_and_travel(self):
        self.assertEqual(TL.table_drop(CFG, 2.0, [3]), 0.0)
        so = TL.stickout(3, CFG)                                  # T3: 2 + 1/4
        want = 6.0 + TL.SAFE - (CFG["nose_min"] + CFG["z_travel"] - so)
        self.assertAlmostEqual(TL.table_drop(CFG, 6.0, [3]), math.ceil(want * 8 - 1e-6) / 8)
        self.assertEqual(TL.table_drop(TL.leaf_config(None, {"table_drop": 3.25}), 6.0, [3]), 3.25)   # Joe's own number wins

    def test_a_ten_inch_block_flat_on_the_leaf_is_cut_with_the_table_down(self):
        dims = (14, 8, 10)
        sol = TL.solve(dims, dict(self.TALL), CFG, "beam")
        self.assertEqual(sol["A"], 0.0)
        self.assertAlmostEqual(sol["ztop"], 10.0, 6)
        drop = sol["table_drop"]
        self.assertGreater(drop, 0.0)
        self.assertAlmostEqual(drop * 8, round(drop * 8), 9)       # an 1/8 the table can be set to
        so = TL.stickout(sol["cuts"][0]["tool"], CFG)
        self.assertLessEqual(sol["ztop"] + TL.SAFE, CFG["nose_min"] + drop + CFG["z_travel"] - so + 1e-6)
        self.assertGreaterEqual(sol["cuts"][0]["floor"], CFG["nose_min"] + drop - so + TL.REACH_MARGIN - 1e-6)
        sol["zero_corner"], sol["zero_m"] = TL.zero_of(sol["pose"])
        words = TL.setup_words(sol, dims, CFG, "beam")
        self.assertTrue(words[0].startswith("LIFT TABLE ") and "DOWN" in words[0], words[0])
        self.assertTrue(all(ord(ch) < 128 for ch in words[0]))    # it goes into the program header

    def test_a_table_that_does_not_lower_refuses_with_the_numbers(self):
        for over, phrase in (({"table_drop_max": 0}, "needs the lift table"), ({"table_drop": 0}, "the gantry clears")):
            with self.assertRaises(ValueError) as e:
                TL.solve((14, 8, 10), dict(self.TALL), TL.leaf_config(None, over), "beam")
            self.assertIn(phrase, str(e.exception), over)
        with self.assertRaises(ValueError) as e:                   # past the table's whole travel
            TL.solve((14, 8, 23), dict(self.TALL), CFG, "beam")
        self.assertIn("it lowers 16.500", str(e.exception))

    def test_thick_splayed_box_pins_go_to_the_long_quarter_bit(self):
        sol = TL.solve((16, 8, 1.0), dict(kind="dovetail_pins", face="end_b", splay_box=10, pin_t=1.0, tail_t=1.0, count=3, label="P"),
                       CFG, "pins")
        self.assertEqual([c["tool"] for c in sol["cuts"]], [3])
        self.assertIn("T3", sol["cuts"][0]["why"]["tool"])
        thin = TL.solve(*JOINTS["pins"], CFG)                       # a 1/2 board keeps T2, as before
        self.assertEqual([c["tool"] for c in thin["cuts"]], [2])

    def test_slot_bits_by_width_and_depth(self):
        self.assertEqual(TL._bit_for_width(0.3, 0.9)[0], 2)
        self.assertEqual(TL._bit_for_width(0.3, 1.75)[0], 3)        # was refused: T3 is a 1/4 bit with a 2 in cut, not a 3/8
        self.assertEqual(TL._bit_for_width(0.508, 1.75)[0], 3)
        self.assertEqual(TL._bit_for_width(0.508, 2.5)[0], 1)
        self.assertEqual(TL._bit_for_width(0.75, 3.5)[0], 47)       # past T1's 3 in flute: the 7 in long 1/2
        with self.assertRaises(ValueError):
            TL._bit_for_width(0.3, 2.5)

    def test_a_deep_mortise_in_a_tall_beam_solves_with_t47(self):
        sol = TL.solve((30, 6, 6), dict(kind="mortise", face="top", at=[10, 3], length=3, width=0.75, depth=3.5, label="M"), CFG, "beam")
        self.assertEqual([c["tool"] for c in sol["cuts"]], [47])


class Jobs(unittest.TestCase):
    def _gen(self, c, name, dims, j):
        c.tilted_leaf_job(name, *dims, [dict(j)], date="10-20-2026")
        res = c.wait(c.vector_generate(name), 1800)
        self.assertEqual(res["status"], "done", res.get("error"))
        t = c.vector_tree(name)
        bad = [(q["id"], q["status"]) for s in t["setups"] for q in s["programs"] if q["light"] != "green"]
        self.assertFalse(bad, bad)
        return t

    def test_tenon_end_to_end(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            t = self._gen(c, "TL Rail", *JOINTS["tenon"])
            files = [q["file"] for s in t["setups"] for q in s["programs"]]
            self.assertEqual(files, ["10-20-2026 TL Rail Angled Tenon End.nc", "10-20-2026 TL Rail Angled Tenon Shoulders.nc"])
            dest = tempfile.mkdtemp(prefix="tl_pub_")
            try:
                man = c.vector_publish("TL Rail", os.path.join(dest, "NC"))
                self.assertEqual(len(man["programs"]), 2)
                rf = open(os.path.join(dest, "READ FIRST.md"), encoding="utf-8").read()
                self.assertIn("LEAF at 85.0 deg DOWN from flat", rf)
                self.assertIn("Joe to confirm", rf)
                self.assertTrue(os.path.exists(os.path.join(dest, "Setup 1 - leaf at 85.0 deg.png")))
                nc = open(os.path.join(dest, "NC", files[1]), encoding="ascii").read()
                self.assertIn("(SETUP: LEAF at 85.0 deg", nc)
                self.assertIn("G54", nc)
            finally:
                cleanup(dest)
            q = c.quote("TL Rail")                                                    # the quote reads the tilted job too
            self.assertGreater(q["machine_min"], 0)
        finally:
            cleanup(d)

    def test_tt22_thick_splayed_pins_pass_their_own_audit(self):
        """TT22 end to end: the 10 deg splayed-box pins in 3/4 walnut were red - 'own audit: cuts 0.1134 below the floor'"""
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.tilted_leaf_joint("TT22", 14.0, 6.0, 0.75, kind="dovetail_pins", face="end_a", a=3.0, b=0.375, splay_box=10.0, pin_t=0.75,
                                tail_t=0.75, count=3, material="walnut", date="11-23-2026")
            res = c.wait(c.vector_generate("TT22"), 1800)
            self.assertEqual(res["status"], "done", res.get("error"))
            q = c.vector_tree("TT22")["setups"][0]["programs"][0]
            self.assertEqual(q["light"], "green", q["status"])
            self.assertAlmostEqual(q["audit"]["lowest_z"], -0.8938, 3)              # the deep side still reaches the tail board's face
        finally:
            cleanup(d)

    @unittest.skipUnless(SLOW, "COZY_SLOW=1: every joint kind generated (about 3 min)")
    def test_every_kind_generates_green(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            for k, (dims, j) in JOINTS.items():
                if k != "tenon":
                    self._gen(c, f"TL {k}", dims, j)
        finally:
            cleanup(d)

    def test_pair_from_two_parts(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            leg, apron = [0, 0, 0, 1.75, 1.75, 28], [1.75, 0.4375, 22, 19.75, 1.3125, 26]
            out = c.tilted_leaf_pair("P", leg, apron, "mortise_tenon", splay=6, a_name="Leg", b_name="Apron", date="10-20-2026")
            self.assertEqual(out["jobs"], ["P Leg Mortise", "P Apron Tenon"])
            ten = c.store.recipe("P Apron Tenon")["tilted"]["joints"][0]
            mor = c.store.recipe("P Leg Mortise")["tilted"]["joints"][0]
            self.assertAlmostEqual(abs(ten["splay"]), 6.0, 6)                       # the angle goes on the tenon ...
            self.assertAlmostEqual(mor["rake"], 0.0, 6)                             # ... the mortise stays square
            self.assertAlmostEqual(mor["splay"], 0.0, 6)
            self.assertEqual(out["setups"]["P Apron Tenon"][0]["leaf_deg"], 84.0)
            out = c.tilted_leaf_pair("Q", leg, apron, "mortise_tenon", splay=6, angle_on="mortise", a_name="Leg", b_name="Apron")
            self.assertEqual(out["setups"]["Q Leg Mortise"][0]["leaf_deg"], 6.0)
            self.assertEqual(out["setups"]["Q Apron Tenon"][0]["leaf_deg"], 90.0)
            with self.assertRaises(ValueError):
                c.tilted_leaf_pair("R", leg, [5, 0.4375, 22, 19.75, 1.3125, 26])
        finally:
            cleanup(d)

    def test_solve_command_and_refusals(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            r = c.tilted_leaf_solve(20, 3, "3/4", kind="tenon", face="end_b", splay=5, thick="1/4", width="2-1/4", length=1)
            self.assertEqual(r["leaf_deg"], 85.0)
            self.assertEqual(r["checks"], "PASS")
            self.assertTrue(r["to_confirm"])
            with self.assertRaises(ValueError):
                c.tilted_leaf_joint("Ply", 20, 3, 0.75, kind="tenon", thick=0.25, width=2, length=1, material="plywood")
            with self.assertRaises(ValueError):
                c.tilted_leaf_job("None", 10, 3, 0.75, [])
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
