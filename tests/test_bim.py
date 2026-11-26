"""Cozy CAD BIM (10-20): the building model, the wall framing + lumber list, built-ins in rooms and the commands the window calls.
IFC (test_bim_ifc.py) and the drawings / schedules (test_bim_views.py) have their own files."""
import collections
import itertools
import os
import unittest

from common import cleanup, temp_engine
from cozy.bim import builtins as BI
from cozy.bim import framing as FR
from cozy.bim import geometry as G
from cozy.bim import lumber as LB
from cozy.bim import model as M
from cozy.bim import proof
from cozy.bim import script as SC
from cozy.core.api import Cozy


class Model(unittest.TestCase):
    def test_feet_inches(self):
        self.assertEqual(M.length("12'-6\""), 150.0)
        self.assertEqual(M.length("3'6"), 42.0)
        self.assertEqual(M.length("14 ft"), 168.0)
        self.assertEqual(M.length("92-5/8"), 92.625)
        self.assertEqual(M.length(12), 12.0)
        self.assertEqual(M.feet_inches(150.5), "12'-6 1/2\"")
        self.assertEqual(M.feet_inches(6.25), "6 1/4\"")

    def test_corners_long_walls_run_through_and_layers_never_overlap(self):
        b = proof.proof_house(builtins=False)
        kinds = {w["id"]: (M.ends(b, w)["start"]["kind"], M.ends(b, w)["end"]["kind"]) for w in b["walls"]}
        self.assertEqual(kinds, {"W1": ("through", "through"), "W2": ("butt", "butt"), "W3": ("through", "through"), "W4": ("butt", "butt")})
        fp = M.wall_footprints(b, "L1")
        for a, c in itertools.combinations(fp.values(), 2):
            self.assertLess(a.intersection(c).area, 1e-6)
        # the inside faces make the room: (168 - 2 x 6) x (144 - 2 x 6) = 143 ft2
        self.assertAlmostEqual(M.room_info(b, b["rooms"][0])["area_ft2"], 143.0, places=2)

    def test_rough_openings(self):
        b = proof.proof_house(builtins=False)
        d = M.find(b, "openings", "D1")
        s0, s1, z0, z1 = M.opening_rough(b, d)
        self.assertAlmostEqual(s1 - s0, 38.0)
        self.assertAlmostEqual(z1, 82.5)
        w = M.find(b, "openings", "WN1")
        s0, s1, z0, z1 = M.opening_rough(b, w)
        self.assertAlmostEqual(z0, 41.75)
        self.assertAlmostEqual(z1, 78.25)
        self.assertEqual(M.validate(b), [])

    def test_an_opening_too_close_to_the_corner_is_a_problem(self):
        b = proof.proof_house(builtins=False)
        M.add_opening(b, "W2", "window", 8, 30, 36, sill=42)
        self.assertTrue(any("king + jack" in p for p in M.validate(b)))

    def test_stairs_to_code(self):
        s = M.stair_calc(108)
        self.assertLessEqual(s["riser"], 7.75)
        self.assertGreaterEqual(s["tread"], 10)
        self.assertAlmostEqual(s["risers"] * s["riser"], 108, places=2)
        self.assertTrue(s["ok"])
        self.assertFalse(M.stair_calc(108, width=30)["ok"])

    def test_roofs_ridge_heights(self):
        b = proof.proof_house(builtins=False)
        r = b["roofs"][0]
        # plate 97-1/8 + 6/12 x 6 ft run + the 6-1/4 roof (rafter 5-1/2, sheathing 1/2, shingles 1/4) measured plumb
        self.assertAlmostEqual(M.ridge_height(b, r), 97.125 + 36 + 6.25 / (12 / 13.416407864998739), places=3)
        for kind in ("hip", "shed"):
            b2 = proof.proof_house(builtins=False)
            b2["roofs"] = []
            M.add_roof(b2, kind, pitch=4)
            self.assertGreater(M.ridge_height(b2, b2["roofs"][0]), 97.125)

    def test_partition_tee(self):
        b = proof.proof_house(builtins=False)
        # a partition from the front wall's inside framing face to the back wall's, at x = 6 ft
        M.add_wall(b, (72, 5.5), (72, 138.5), "int_2x4")
        e = M.ends(b, b["walls"][-1])
        self.assertEqual((e["start"]["kind"], e["end"]["kind"]), ("tee", "tee"))
        fr = FR.frame_building(b)
        tees = [m for m in fr["members"] if m["role"] == "tee"]
        self.assertEqual(len(tees), 4)                            # two flanking studs in each host wall


class Geometry(unittest.TestCase):
    def test_every_element_is_a_valid_solid_in_freecad(self):
        for kind in ("gable", "hip", "shed"):
            b = proof.proof_house()
            b["roofs"] = []
            M.add_roof(b, kind, pitch=6, overhang=12)
            for el in G.elements(b):
                sh = G.to_part(el)
                self.assertTrue(sh.isValid(), el["id"])
                self.assertGreater(sh.Volume, 0, el["id"])
                if len(el["solids"]) == 1:
                    self.assertAlmostEqual(sh.Volume, G.volume(el["solids"][0]["prism"]), delta=1e-6 * sh.Volume + 1e-6)

    def test_gable_end_walls_have_infill_eave_walls_do_not(self):
        b = proof.proof_house(builtins=False)
        ids = {e["of"] for e in G.elements(b) if e["kind"] == "gable_infill"}
        self.assertEqual(ids, {"W2", "W4"})


class Framing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = proof.proof_house()
        cls.fr = FR.frame_building(cls.b)

    def test_no_two_members_in_one_place(self):
        for w in self.b["walls"]:
            ms = [m for m in self.fr["members"] if m["wall"] == w["id"]]
            for a, c in itertools.combinations(ms, 2):
                A, B = a["box"], c["box"]
                self.assertFalse(all(min(A[i + 1], B[i + 1]) - max(A[i], B[i]) > 1e-6 for i in (0, 2, 4)), f"{a['name']} / {c['name']}")

    def test_studs_precut_and_on_layout(self):
        studs = [m for m in self.fr["members"] if m["wall"] == "W3" and m["role"] == "stud"]
        self.assertTrue(all(abs(m["length"] - 92.625) < 1e-9 for m in studs))
        centres = sorted(m["s"] for m in studs)
        commons = [c for c in centres if 2 < c < 166]
        self.assertTrue(all(abs(c / 16 - round(c / 16)) < 1e-9 for c in commons), commons)

    def test_double_top_plate_laps_the_corners(self):
        caps = {m["wall"]: m["length"] for m in self.fr["members"] if m["role"] == "plate_cap"}
        self.assertAlmostEqual(caps["W1"], 168 - 11)         # the through wall's cap stops short ...
        self.assertAlmostEqual(caps["W2"], 144)              # ... the butting wall's cap runs over it

    def test_door_king_jack_header(self):
        ms = [m for m in self.fr["members"] if m["wall"] == "W1"]
        roles = collections.Counter(m["role"] for m in ms if "D1" in m["name"])
        self.assertEqual(roles["king"], 2)
        self.assertEqual(roles["jack"], 2)
        self.assertEqual(roles["header"], 2)
        jacks = [m for m in ms if m["role"] == "jack"]
        self.assertTrue(all(abs(m["length"] - 81.0) < 1e-9 for m in jacks))        # 82-1/2 RO - 1-1/2 bottom plate
        self.assertEqual(FR.header_for(38.0)[0], "2x6")
        self.assertEqual(FR.header_for(60.0)[0:3], ("2x8", 2, 2))
        with self.assertRaises(ValueError):
            FR.header_for(120)

    def test_window_sill_and_cripples(self):
        ms = [m for m in self.fr["members"] if m["wall"] == "W3" and "WN1" in m["name"]]
        roles = collections.Counter(m["role"] for m in ms)
        self.assertEqual(roles["sill"], 1)
        self.assertGreaterEqual(roles["cripple"], 2)

    def test_vanity_blocking_in_the_back_wall(self):
        blocks = [m for m in self.fr["members"] if m["role"] == "block"]
        self.assertTrue(blocks)
        self.assertTrue(all(m["wall"] == "W3" and "Vanity" in m["name"] for m in blocks))
        self.assertTrue(all(m["length"] >= 3.0 for m in blocks))

    def test_gable_studs_and_rafters(self):
        roles = collections.Counter(m["role"] for m in self.fr["members"])
        self.assertGreater(roles["gable_stud"], 0)
        self.assertEqual(roles["rafter"], 16)
        self.assertEqual(roles["ridge"], 1)
        self.assertEqual(roles["joist"], 10)

    def test_24_in_on_centre_uses_fewer_studs(self):
        a = sum(m["role"] == "stud" for m in self.fr["members"])
        b = sum(m["role"] == "stud" for m in FR.frame_building(self.b, spacing=24)["members"])
        self.assertLess(b, a)
        with self.assertRaises(ValueError):
            FR.frame_building(self.b, spacing=17)


class Lumber(unittest.TestCase):
    def test_list_counts_board_feet_and_price(self):
        b = proof.proof_house()
        fr = FR.frame_building(b)
        ll = LB.lumber_list(fr["members"])
        rows = {(r["lumber"], r["stock"]): r for r in ll["rows"]}
        self.assertIn(("2x6", "92-5/8 precut"), rows)
        self.assertGreater(ll["board_feet"], 500)
        self.assertGreater(ll["cost"], 0)
        self.assertGreaterEqual(ll["buy_sticks"], ll["total_sticks"])
        # every cut is in exactly one stick
        packed = sum(len(s["cuts"]) for s in ll["sticks"]) + sum(r["count"] for r in ll["rows"] if "precut" in r["stock"])
        self.assertEqual(packed, sum(1 for m in fr["members"] if m["length"] > 1e-6))
        self.assertAlmostEqual(LB.board_feet("2x6", 168), 14.0)
        self.assertIn("SEED prices", LB.sentence(ll))


class Builtins(unittest.TestCase):
    def test_vanity_under_the_window_clear_of_the_door(self):
        b = proof.proof_house()
        cs = BI.check(b)
        self.assertTrue(all(c["ok"] for c in cs), [c for c in cs if not c["ok"]])
        names = {c["check"] for c in cs}
        self.assertIn("under WN1", names)
        self.assertIn("clear of D1's swing", names)
        self.assertIn("room in front", names)

    def test_a_vanity_in_the_door_swing_is_refused(self):
        b = proof.proof_house()
        BI.add_builtin(b, "cabinet", "W1", room="RM1", from_corner=0, side="start", w=24)     # in the corner the door swings into
        bad = [c for c in BI.check(b, b["builtins"][-1]) if not c["ok"]]
        self.assertTrue(any("swing" in c["check"] or "D1" in c["check"] for c in bad), bad)

    def test_a_tall_vanity_covering_the_window_is_refused(self):
        b = proof.proof_house()
        b["builtins"][0]["h"] = 48
        bad = [c for c in BI.check(b) if not c["ok"]]
        self.assertTrue(any("WN1" in c["check"] for c in bad))

    def test_toilet_side_room(self):
        b = proof.proof_house()
        BI.add_builtin(b, "toilet", "W2", room="RM1", from_corner=4, side="end")
        bad = [c for c in BI.check(b, b["builtins"][-1]) if not c["ok"]]
        self.assertTrue(any("toilet centre" in c["check"] for c in bad))

    def test_routed_door_order(self):
        b = proof.proof_house()
        self.assertTrue(BI.door_orders(b, b["builtins"][0]).startswith("2 x "))


class Script(unittest.TestCase):
    def test_commands_name_every_body_once(self):
        b = proof.proof_house()
        for framed, detail in ((False, False), (True, True)):
            out = SC.commands(b, framed=framed, detail=detail)
            ids = [c["command"] for c in out["commands"]]
            self.assertEqual(ids[0], "document.units")
            bodies = [c["params"]["body_name"] for c in out["commands"] if c["params"].get("body_name")]
            self.assertEqual(len(bodies), len(set(bodies)))
            feats = [c["params"]["name"] for c in out["commands"] if c["params"].get("name") and c["command"] not in ("timeline.group",)]
            self.assertEqual(len(feats), len(set(feats)))
            self.assertTrue(all(c.split(".")[0] in ("document", "solid", "sketch", "appearance", "timeline") for c in ids))


class Commands(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng, cls.d = temp_engine()
        cls.c = Cozy("Rowan", cls.eng)

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.d)

    def test_build_a_house_by_commands(self):
        c = self.c
        c.bim_new("Shed 1020", width="14'", depth="12'")
        c.bim_opening("Shed 1020", "W1", "door", at="3'", width="3'", height="6'-8\"", swing="in-left")
        c.bim_opening("Shed 1020", "W3", "window", at="7'", width="2'-6\"", height="3'", sill="3'-6\"")
        c.bim_roof("Shed 1020", "gable", pitch=6, overhang=12)
        r = c.bim_room("Shed 1020", "Bath", seed="7', 6'")
        self.assertAlmostEqual(r["area_ft2"], 143.0)
        c.bim_builtin("Shed 1020", "vanity", wall="W3", at="7'")
        st = c.bim_state("Shed 1020")
        self.assertEqual(st["summary"]["problems"], [])
        self.assertTrue(st["builtins"][0]["ok"])
        ll = c.bim_lumber_list("Shed 1020")
        self.assertGreater(ll["total_sticks"], 50)
        q = c.bim_quote("Shed 1020")
        self.assertGreater(q["framing_lumber"], 0)
        c.bim_set("Shed 1020", "roof", "R1", "pitch", 8)
        self.assertEqual(c.bim_state("Shed 1020")["recipe"]["roofs"][0]["pitch"], 8.0)
        with self.assertRaises(ValueError):
            c.bim_set("Shed 1020", "opening", "D1", "at", 1)            # into the corner: no room for the king + jack
        sc = c.bim_script("Shed 1020")
        self.assertGreater(sc["bodies"], 30)
        fr = c.bim_frame("Shed 1020")
        self.assertIn("W1", fr["walls"])
        self.assertIn("Shed 1020", [d["doc"] for d in c.bim_documents()["buildings"]])
        c.bim_remove("Shed 1020", "builtin", "B1")
        self.assertEqual(c.bim_state("Shed 1020")["recipe"]["builtins"], [])

    def test_proof_and_refusals(self):
        c = self.c
        out = c.bim_proof("Proof 1020")
        self.assertEqual(out["summary"]["doors"], 1)
        with self.assertRaises(ValueError):
            c.bim_new("Proof 1020")
        with self.assertRaises(ValueError):
            c.bim_builtin("Proof 1020", "vanity", wall="W3", material="mdf")
        with self.assertRaises(ValueError):
            c.bim_roof("Proof 1020", "dome")
        with self.assertRaises(ValueError):
            c.bim_state("nope nope")


if __name__ == "__main__":
    unittest.main()


class ReviewFixes(unittest.TestCase):
    """GPT's review of 10-20 (each finding checked, then fixed): its failing inputs, now right"""

    def test_roof_spacing_must_be_a_spacing(self):
        b = proof.proof_house(builtins=False)
        b["framing"]["roof_spacing"] = 0
        with self.assertRaises(ValueError):
            FR.frame_building(b)

    def test_rafter_stick_covers_its_whole_cut_profile(self):
        b = proof.proof_house(builtins=False)
        raf = [m for m in FR.frame_building(b)["members"] if m["role"] == "rafter"]
        lo, hi = G.bounds(raf[0]["prism"])
        th = __import__("math").atan(0.5)
        # the board's length along the slope >= its run / cos plus the plumb cuts' depth across it
        self.assertGreater(raf[0]["length"], (hi[1] - lo[1]) / __import__("math").cos(th) - 1e-6)

    def test_cap_splices_stagger_every_top_splice_and_stay_under_16_ft(self):
        b = M.new_building("Long")
        M.add_wall(b, (0, 0), (600, 0))
        fr = FR.frame_building(b)
        tops = sorted(m["box"][0] for m in fr["members"] if m["role"] == "plate_top")[1:]
        caps = sorted(m["box"][0] for m in fr["members"] if m["role"] == "plate_cap")[1:]
        self.assertTrue(all(abs(c - t) >= 24 - 1e-6 for c in caps for t in tops), (tops, caps))
        for role in ("plate_top", "plate_cap", "plate_bottom"):
            self.assertTrue(all(m["box"][1] - m["box"][0] <= 192 + 1e-6 for m in fr["members"] if m["role"] == role))

    def test_an_overlapping_opening_is_refused(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.bim_new("Overlap", width="14'", depth="12'")
            c.bim_opening("Overlap", "W1", "door", at=60)
            with self.assertRaises(ValueError):
                c.bim_opening("Overlap", "W1", "door", at=60)
            with self.assertRaises(ValueError):
                c.bim_set("Overlap", "framing", None, "roof_spacing", 0)
        finally:
            cleanup(d)

    def test_no_blocking_across_a_door(self):
        b = proof.proof_house(builtins=False)
        b["framing"]["blocking"] = [dict(wall="W1", z=48)]
        d0, d1, _, _ = M.opening_rough(b, M.find(b, "openings", "D1"))
        blocks = [m for m in FR.frame_building(b)["members"] if m["role"] == "block" and m["wall"] == "W1"]
        self.assertTrue(blocks)
        self.assertFalse(any(m["box"][0] < d1 and m["box"][1] > d0 for m in blocks))

    def test_an_inside_corner_frames_closed(self):
        from shapely.ops import unary_union
        from shapely.geometry import Polygon
        b = M.new_building("L house")
        pts = [(0, 0), (240, 0), (240, 120), (120, 120), (120, 240), (0, 240)]
        for i in range(6):
            M.add_wall(b, pts[i], pts[(i + 1) % 6])
        fp = M.wall_footprints(b, "L1")
        for a, c in itertools.combinations(fp.values(), 2):
            self.assertLess(a.intersection(c).area, 1e-6)
        bands = []
        for w in b["walls"]:
            fr = M.frame(b, w)
            fi, _ = M.framing_layer(b, w)
            s0, s1, d0, d1 = M.layer_spans(b, w)[fi]
            bands.append(Polygon([M.to_world(fr, s0, d0), M.to_world(fr, s1, d0), M.to_world(fr, s1, d1), M.to_world(fr, s0, d1)]))
        ring = unary_union([p.buffer(0.01) for p in bands])
        self.assertEqual(ring.geom_type, "Polygon")                  # one closed ring of studs: every corner meets
        self.assertEqual(len(ring.interiors), 1)

    def test_a_toilet_beside_a_cabinet_on_the_next_wall(self):
        b = M.new_building("Half bath")
        M.add_rect_walls(b, 0, 0, 84, 72)
        M.add_room(b, "Half bath", seed=(42, 36))
        BI.add_builtin(b, "toilet", "W1", room="RM1", at=42)          # front wall, its centre 42 in along
        BI.add_builtin(b, "cabinet", "W2", room="RM1", at=36, w=30, d=24)   # right wall: its side 12 in from the toilet's centre
        bad = [c for c in BI.check(b, b["builtins"][0]) if not c["ok"]]
        self.assertTrue(any("toilet centre" in c["check"] for c in bad), BI.check(b, b["builtins"][0]))

    def test_a_built_in_measures_the_room_it_stands_in(self):
        b = proof.proof_house(builtins=False)
        M.add_wall(b, (84, 5.5), (84, 138.5), "int_2x4")
        M.add_room(b, "Left", seed=(40, 70))
        M.add_room(b, "Right", seed=(120, 70))
        BI.add_builtin(b, "cabinet", "W2", at=72, d=50, w=30)       # no room given: it stands in Right
        front = [c for c in BI.check(b, b["builtins"][0]) if c["check"] == "room in front"][0]
        self.assertLess(M.length(front["value"].replace(" ", "-") if "'" in front["value"] else front["value"]), 30)

    def test_floor_joists_follow_the_floor_and_miss_the_rims(self):
        b = M.new_building("Floor")
        M.add_rect_walls(b, 0, 0, 162, 120)
        M.add_floor(b)
        ms = [m for m in FR.frame_building(b)["members"] if m["system"] == "floor"]
        boxes = [G.bounds(m["prism"]) for m in ms]
        for (a0, a1), (c0, c1) in itertools.combinations(boxes, 2):
            self.assertFalse(all(min(a1[i], c1[i]) - max(a0[i], c0[i]) > 1e-6 for i in range(3)))
        b2 = M.new_building("Small floor")
        M.add_rect_walls(b2, 0, 0, 168, 144)
        M.add_floor(b2, boundary=[(12, 12), (84, 12), (84, 84), (12, 84)])
        lo = min(G.bounds(m["prism"])[0][0] for m in FR.frame_building(b2)["members"] if m["system"] == "floor")
        self.assertAlmostEqual(lo, 12.0)

    def test_no_rake_no_doubled_rafters(self):
        b = proof.proof_house(builtins=False)
        b["roofs"] = []
        M.add_roof(b, "gable", rake=0)
        roles = collections.Counter(m["role"] for m in FR.frame_building(b)["members"])
        self.assertEqual(roles["barge"], 0)
        self.assertEqual(roles["rafter"], 16)

    def test_built_ins_on_an_angled_wall_are_refused_and_floors_do_not_collide(self):
        b = M.new_building("Angled")
        M.add_wall(b, (0, 0), (100, 100))
        with self.assertRaises(ValueError):
            BI.add_builtin(b, "cabinet", "W1", at=50)
        b2 = proof.proof_house(builtins=False)
        M.add_level(b2, "Up")
        M.add_rect_walls(b2, 0, 0, "14'", "12'", lev="L2")
        BI.add_builtin(b2, "cabinet", "W1", at=100)
        BI.add_builtin(b2, "cabinet", "W5", at=100)
        self.assertFalse(any("clear of B" in c["check"] and not c["ok"] for c in BI.check(b2)))
