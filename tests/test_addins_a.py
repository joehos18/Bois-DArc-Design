"""Add-ins A (10-20): routed one-piece doors, Cabinet Maker (part type cozy_cabinet + its window script), leaf holes for dowel ends,
and the importer's round cuts / new cut names (Finger Joint, Dowel Joint, Cut by Part send their cuts through it)."""
import json
import os
import tempfile
import unittest

from common import cleanup, temp_engine
from cozy.addins import flat as FL
from cozy.addins import routed_door as RD
from cozy.core.api import Cozy
from cozy.parts import cozy_cabinet as CC

try:
    from cozy.sc import cli
    cli.find()
    HAS_SC = True
except FileNotFoundError:
    HAS_SC = False
needs_sc = unittest.skipUnless(HAS_SC, "needs solidcraft-cli (the fork's build or the installed copy)")


def _world(built):
    """every use's world stock box (lo, hi)"""
    import numpy as np
    from cozy.sc.part_script import MIR, _world_box
    out = {}
    for o in built["occurrences"]:
        d = built["definitions"][o["component"]]
        lo, sz = _world_box(o.get("at", [0, 0, 0]), MIR[o.get("mirror")], [0, 0, 0, *d["stock"]])
        out[o["name"]] = (np.array(lo), np.array(lo) + np.array(sz))
    return out


class Doors(unittest.TestCase):
    def test_order_list(self):
        d = RD.parse_orders("2 x 15 x 30 Upper | 1 x 12-1/2 x 24 Small; 1,18,30,Wide\n# a note\n3X10x20")
        self.assertEqual([(x["name"], x["qty"], x["w"], x["h"]) for x in d],
                         [("Upper", 2, 15.0, 30.0), ("Small", 1, 12.5, 24.0), ("Wide", 1, 18.0, 30.0), ("Door 4", 3, 10.0, 20.0)])
        with self.assertRaises(ValueError):
            RD.parse_orders("two doors please")
        with self.assertRaises(ValueError):
            RD.parse_orders("")

    def test_rules(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            doors = RD.parse_orders("1 x 26 x 30 Too wide | 1 x 15 x 48 Too long | 1 x 20 x 30 Wide")
            bad, notes, move = RD.check(doors, 0.75, 2.25, "shaker", c.shop, "pine")
            self.assertTrue(any("cups" in b for b in bad) and any("43-1/2" in b for b in bad))
            self.assertTrue(any("battens" in n for n in notes))
            self.assertGreater(move["Wide"], 0.05)
            bad, _, _ = RD.check(RD.parse_orders("1 x 15 x 30"), 0.75, 2.25, "shaker", c.shop, "plywood")
            self.assertTrue(bad, "solid wood only")
            with self.assertRaises(ValueError):
                c.routed_doors("Bad", "1 x 15 x 30", profile="raised_mdf")
        finally:
            cleanup(d)

    def test_hinge_cups_on_the_hinge_edge(self):
        it = dict(x0=1.0, y0=1.0, x1=31.0, y1=16.0, w=15.0, h=30.0, angle=0)
        left = RD.hinge_cups(it, "left")
        self.assertEqual(len(left), 2)
        self.assertAlmostEqual(left[0][1], 16.0 - RD.CUP_IN, 4)                 # face up, top at +X: the left edge is +Y
        self.assertAlmostEqual(RD.hinge_cups(dict(it, angle=180), "left")[0][1], 1.0 + RD.CUP_IN, 4)
        self.assertEqual(len(RD.hinge_cups(dict(it, h=50.0, x1=51.0), "right")), 3)
        self.assertEqual(RD.hinge_cups(it, "none"), [])

    def test_doors_nested_into_jobs_and_green(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            r = c.routed_doors("Bath", "2 x 10 x 16 Vanity", profile="v_groove", boards="43.5 x 24", hinges="left", date="10-20-2026")
            self.assertEqual(r["jobs"], ["Bath Board 1 Back", "Bath Board 1"])   # both doors on one board; the cups first, their own job
            self.assertEqual(len(r["doors"]), 2)
            t = c.vector_tree("Bath Board 1")
            labels = {s["id"]: [p["label"] for p in s["programs"]] for s in t["setups"]}
            self.assertEqual(labels, {"S-blank": ["V Grooves", "Edge Chamfer", "Cutout"]})
            back = eng.store.recipe("Bath Board 1 Back")
            front = eng.store.recipe("Bath Board 1")
            cups = {o["id"]: o for o in back["objects"]}
            for o in front["objects"]:
                if o["id"] in cups:                                            # the board turned end over end: x -> L - x
                    self.assertAlmostEqual(cups[o["id"]]["x"], 43.5 - o["x"], 4)
            self.assertIn("FIRST", back["routed_doors"]["read_first"])
            rec = eng.store.recipe("Bath Board 1")
            self.assertEqual(rec["routed_doors"]["profile"], "v_groove")
            for jd in r["jobs"]:
                jid = c.vector_generate(jd)
                for _ in range(60):
                    st = c.wait(jid, 60)
                    if st["status"] != "running":
                        break
                self.assertEqual(st["status"], "done", st.get("error") or st.get("log", "")[-2000:])
                t = c.vector_tree(jd)
                self.assertEqual({p["light"] for s in t["setups"] for p in s["programs"]}, {"green"}, (jd, t))
        finally:
            cleanup(d)


class Cabinet(unittest.TestCase):
    def test_every_kind_builds_without_overlap(self):
        for kind in (0, 1, 2):
            for ff in (1, 0):
                for fj in (0, 1):
                    p = dict(CabKind=kind, FaceFrame=ff, FrameJoint=fj, CabHeight=[34.5, 30, 84][kind], CabDepth=[24, 12.75, 24][kind],
                             FixedShelves=1 if kind == 2 else 0)
                    b = CC.build(p)
                    w = _world(b)
                    for name, (lo, hi) in w.items():
                        self.assertTrue(all(lo >= -1e-9) and hi[0] <= p.get("CabWidth", 30) + 1e-9, (kind, name, lo, hi))
                    rows = CC.cut_list(b)
                    back = next(r for r in rows if r["part"] == "Cabinet back board")
                    self.assertLessEqual(back["W"], CC.DEFAULTS["BackBoardMax"] + 1e-9)       # solid boards, never a ply sheet
                    self.assertEqual(sum(r["qty"] for r in rows), len(b["occurrences"]))

    def test_refusals(self):
        self.assertTrue(CC.check({**CC.DEFAULTS, "CabWidth": 6}))
        self.assertTrue(CC.check({**CC.DEFAULTS, "StileWidth": 0.75}))
        self.assertTrue(CC.check({**CC.DEFAULTS, "CabHeight": 100}))
        self.assertEqual(CC.check(dict(CC.DEFAULTS)), [])

    def test_engine_design_preflight_cut_list_and_layout(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            with self.assertRaises(ValueError):
                c.cabinet_make("Ply", 30, material="plywood", layout=False)
            r = c.cabinet_make("Base 30", 30, kind="base", layout=True, date="10-20-2026")
            self.assertTrue(c.preflight("Base 30")["pass_"])
            parts = {x["part"]: x for x in r["cut_list"]}
            self.assertEqual(parts["Cabinet side"]["qty"], 2)
            self.assertEqual(parts["Face frame rail"]["qty"], 2)
            self.assertEqual({x["part"] for x in c.cut_list("Base 30")}, set(parts))
            side = next(p for p in c.flat_parts("Base 30") if p["part"] == "Cabinet side")
            feats = {f["name"]: f for f in side["features"]}
            self.assertEqual(feats["notch_toe"]["where"], "outline")
            self.assertEqual(feats["dado_bottom"]["face"], "top")
            self.assertTrue(any(f["kind"] == "hole" for f in side["features"]))
            self.assertTrue(r["layout"]["jobs"])
            self.assertTrue(any("mortise" in e for e in r["layout"]["edge_work"]))   # the stiles' mortises: folding leaf
            w = c.cabinet_make("Wall Lap", 24, kind="wall", frame_joint="half_lap", layout=False)
            self.assertTrue(c.preflight("Wall Lap")["pass_"])
            self.assertNotIn("Toe kick", {x["part"] for x in w["cut_list"]})
            stile = next(p for p in c.flat_parts("Wall Lap") if p["part"] == "Face frame stile")
            self.assertEqual(stile["edge_work"], [], "half laps are all flat work")
        finally:
            cleanup(d)

    @unittest.skipUnless(HAS_SC, "needs solidcraft-cli")
    def test_window_script_proves_back(self):
        """the cabinet as window commands -> SolidCraft builds it -> file.export -> the importer PROVES every body (round pin holes
        included) and reads the same parts the part type makes"""
        from cozy.sc import importer
        d = tempfile.mkdtemp(prefix="cozy_cab_")
        eng, pd = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            s = c.cabinet_script("Cab", 24, kind="wall", h=24, d=12)
            cmds = s["commands"] + [{"command": "file.export", "params": {"path": "cab.json", "format": "json"}}]
            json.dump({"commands": cmds}, open(os.path.join(d, "s.json"), "w"))
            cli.run_script(os.path.join(d, "s.json"))
            r = importer.read_design(os.path.join(d, "cab.json"))
            b = CC.build(dict(CabKind=1, CabWidth=24, CabHeight=24, CabDepth=12))
            # 57569bf keeps non-mirror parts of one role separate: an arched top rail
            # had overwritten the straight bottom rail. Compare every use, not shared keys.
            components = {o["name"]: o["component"] for o in b["occurrences"]}
            components.update(back_2="cab_back_back_2", back_3="cab_back_back_3", back_4="cab_back_back_4",
                              rail_top="ff_rail_rail_top")
            self.assertEqual({o["name"]: o["component"] for o in r["occurrences"]}, components)
            self.assertEqual(set(r["definitions"]), set(components.values()))
            self.assertEqual(len(r["occurrences"]), len(b["occurrences"]))
            occurrences = {o["name"]: o for o in r["occurrences"]}
            for o in b["occurrences"]:
                k = o["name"]
                dd = b["definitions"][o["component"]]
                mine = r["definitions"][components[k]]
                self.assertEqual([round(v, 5) for v in mine["stock"]], [round(v, 5) for v in dd["stock"]], k)
                self.assertEqual(sorted(x["name"] for x in mine["cuts"]), sorted(x["name"] for x in dd["cuts"]), k)
                for actual, expected in zip(occurrences[k]["at"], o["at"]):
                    self.assertAlmostEqual(actual, expected, delta=1e-6, msg=k)  # part_script writes six decimal inches
                self.assertEqual(occurrences[k].get("mirror"), o.get("mirror"), k)
            side = r["definitions"]["cab_side"]
            pins = [x for x in side["cuts"] if x.get("cyl")]
            self.assertTrue(pins and all(x["kind"] == "hole" for x in pins))
            self.assertEqual(len(r["proof"]), len(b["occurrences"]))
            self.assertEqual(set(r["proof"]), set(components))
            c.import_solidcraft("Cab", os.path.join(d, "cab.json"))
            self.assertTrue(c.preflight("Cab")["pass_"])
            flat = {p["part"]: p for p in c.flat_parts("Cab")}
            self.assertTrue(any(f["round"] if "round" in f else f["kind"] == "hole" for f in flat["Cabinet side"]["features"]))
        finally:
            cleanup(d)
            cleanup(pd)


class Importer(unittest.TestCase):
    def test_new_cut_names(self):
        from cozy.sc import importer
        for name, kind in (("finger_b_1", "finger"), ("socket_a", "socket"), ("dowel_rail_2", "dowel"), ("pin_1f1", "hole"),
                           ("notch_toe", "notch"), ("lap_top", "housing"), ("mortise_x", "mortise"), ("slot_q", "pocket")):
            self.assertEqual(importer.cut_kind(name), kind)
        with self.assertRaises(importer.ImportRefused):
            importer.cut_kind("fillet_1")

    @unittest.skipUnless(HAS_SC, "needs solidcraft-cli")
    def test_dowel_holes_and_leaf_jobs(self):
        """a rail butting a stile with dowel holes cut by solid.cylinder: the importer reads them as round cuts, Flat Layout drills the
        face holes, Leaf Holes makes the folding-leaf job for the end holes"""
        from cozy.sc import importer
        d = tempfile.mkdtemp(prefix="cozy_dow_")
        eng, pd = temp_engine()
        try:
            box = lambda n, c, l, w, h: {"command": "solid.box", "params": {"corner": c, "length": l, "width": w, "height": h, "body_name": n,
                                                                            "name": f"{n}:stock"}}
            cyl = lambda n, base, axis, dia, h: {"command": "solid.cylinder", "params": {"diameter": dia, "height": h, "base": base, "axis": axis,
                                                                                       "operation": "cut", "targets": [n.split(":")[0]], "name": n}}
            shop = {"schema": 1, "assembly": "frame", "order": ["stile", "rail"], "components": {
                "stile": {"role": "stile", "cutlist": "Stile", "grain": "z", "setup": "flat"},
                "rail": {"role": "rail", "cutlist": "Rail", "grain": "x", "setup": "flat"}}, "joints": [{"a": "rail", "b": "stile", "kind": "dowels"}]}
            cmds = [{"command": "document.units", "params": {"units": "in"}},
                    box("stile", ["0 in", "0 in", "0 in"], "3 in", "0.75 in", "20 in"),
                    box("rail", ["3 in", "0 in", "8 in"], "12 in", "0.75 in", "3 in"),
                    # two 3/8 dowels: 5/8 into the stile's FACE... here its edge face x = 3 (the stile lies flat: its edge) -> along X
                    cyl("stile:dowel_rail_1", ["3 in", "0.375 in", "9 in"], [-1.0, 0.0, 0.0], "0.375 in", "0.8125 in"),
                    cyl("stile:dowel_rail_2", ["3 in", "0.375 in", "10 in"], [-1.0, 0.0, 0.0], "0.375 in", "0.8125 in"),
                    cyl("rail:dowel_stile_1", ["3 in", "0.375 in", "9 in"], "X", "0.375 in", "0.8125 in"),
                    cyl("rail:dowel_stile_2", ["3 in", "0.375 in", "10 in"], "X", "0.375 in", "0.8125 in"),
                    {"command": "component.from_bodies", "params": {"bodies": ["stile", "rail"]}},
                    {"command": "document.metadata.set", "params": {"values": {"com.ourcozyshop.cozy": shop}}},
                    {"command": "file.export", "params": {"path": "frame.json", "format": "json"}}]
            json.dump({"commands": cmds}, open(os.path.join(d, "s.json"), "w"))
            cli.run_script(os.path.join(d, "s.json"))
            r = importer.read_design(os.path.join(d, "frame.json"))
            rail = r["definitions"]["rail"]
            self.assertEqual(sorted(x["kind"] for x in rail["cuts"]), ["dowel", "dowel"])
            self.assertTrue(all(x["cyl"][3] == 0.1875 for x in rail["cuts"]))
            c = Cozy("Rowan", eng)
            c.import_solidcraft("Frame", os.path.join(d, "frame.json"))
            flat = {p["part"]: p for p in c.flat_parts("Frame")}
            self.assertEqual(len(flat["Rail"]["edge_work"]), 2, "the rail's end holes are edge work")
            lh = c.leaf_holes("Frame", date="10-20-2026")
            self.assertEqual(lh["jobs"], ["Frame Rail End A"])
            t = c.vector_tree("Frame Rail End A")
            self.assertTrue(t["setups"][0]["programs"])
            self.assertEqual(eng.store.recipe("Frame Rail End A")["vertical"]["runs"], "1 run(s): one per Rail")
        finally:
            cleanup(d)
            cleanup(pd)


class LooseTenons(unittest.TestCase):
    """the Domino Joint's supply side: the shelf, Joseph's List, Cozy Dominos, the publish hook and the quote line"""

    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="cozy_lt_")
        os.environ["COZY_LOOSE_TENONS_DIR"] = self.d

    def tearDown(self):
        os.environ.pop("COZY_LOOSE_TENONS_DIR", None)
        cleanup(self.d)

    def test_sizes_and_the_seeded_shelf(self):
        from cozy.addins import loose_tenons as LT
        self.assertEqual(LT.parse_size("8x22x50")["name"], "8x22x50")
        self.assertAlmostEqual(LT.parse_size("CD-12 x 2 x 1.08")["t"], 0.495)
        with self.assertRaises(ValueError):
            LT.parse_size("7x7x7")
        self.assertEqual(LT.in_stock("5x19x30"), 600)
        self.assertEqual(LT.in_stock("8x22x50"), 120)
        self.assertEqual({i["part_no"] for i in LT.buy_list()["items"]}, {"Festool 498216", "Festool 498218"})

    def test_a_shop_made_tenon_length_typed_as_a_fraction_stays_that_long(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            m = c.loose_tenon_supply("Frac Door", "rail+stile", "CD-12", 2, supply="make", length="2-1/2", date="10-26-2026")
            self.assertIn("2.5", m["make"]["why"]["length"])
        finally:
            cleanup(d)

    def test_stock_order_make_publish_and_quote(self):
        from cozy.addins import loose_tenons as LT
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            r = c.loose_tenon_supply("Hall Bench", "shelf+side", "5x19x30", 6)
            self.assertEqual((r["short"], r["free"]), (0, 600))
            self.assertIn("Joe to confirm", r["price_note"])
            r = c.loose_tenon_supply("Big Door", "rail+stile", "12x26x100", 8)
            self.assertEqual(r["short"], 8)
            self.assertIn("ORDER", r["choice"])
            r = c.loose_tenon_supply("Big Door", "rail+stile", "12x26x100", 8, supply="order")
            line = r["shop_shopping_list"]
            self.assertEqual((line["part_no"], line["qty"], line["price"], line["for_"]), ("Festool 498216", 8, None, "Big Door"))
            self.assertEqual(sum(1 for i in LT.buy_list()["items"] if i.get("for_") == "Big Door"), 1, "one line per design + size")
            with self.assertRaises(ValueError):
                c.loose_tenon_supply("Big Door", "x", "CD-12 x 2", 4, supply="order")
            m = c.loose_tenon_supply("Front Door", "rail+stile", "CD-12 x 2", 10, supply="make", length=3.0, date="10-20-2026")
            self.assertEqual(m["make"]["jobs"], ["Front Door Cozy Dominos Top", "Front Door Cozy Dominos Bottom"])
            self.assertGreaterEqual(m["make"]["tenons"], 10)
            self.assertGreater(m["make"]["board_feet"], 0)
            self.assertIn("Joe to confirm", m["cost_note"])
            t = c.vector_tree("Front Door Cozy Dominos Top")
            self.assertEqual(t["setups"][0]["programs"][0]["label"], "Bullnose Top")
            # a job of the bench is published: its 6 tenons come off the shelf (once)
            used = LT.published("Hall Bench")
            self.assertEqual(used, [dict(size="5x19x30", qty=6, supply="stock")])
            self.assertEqual(LT.in_stock("5x19x30"), 594)
            self.assertEqual(LT.published("Hall Bench"), [], "only once")
            # the quote's hardware line
            c.vector_new("Big Door 0.75 pine", 10, 6, 0.75, date="10-20-2026")
            rec = eng.store.recipe("Big Door 0.75 pine")
            rec["flat_from"] = dict(design="Big Door", parts=[])
            eng.store.save_recipe("Big Door 0.75 pine", rec)
            c.vector_add_shape("Big Door 0.75 pine", "rect", id="r", x0=1, y0=1, x1=5, y1=4)
            c.vector_add_op("Big Door 0.75 pine", "profile", ["r"], label="Cutout")
            q = c.quote("Big Door 0.75 pine")
            self.assertEqual(q["hardware"][0]["qty"], 8)
            self.assertIn("12x26x100", q["sentence"])
            self.assertIn("price not set", q["sentence"])
        finally:
            cleanup(d)

    def test_bullnose_profile_reaches_half_the_thickness(self):
        from cozy.addins import loose_tenons as LT
        p = LT.bullnose_profile(0.5, 0.3)
        self.assertEqual(p[0], [0.0, -0.25])
        self.assertAlmostEqual(p[-1][1], 0.0, 6)
        lay = LT.strip_layout(0.495, 2.0, 3.0, 40)
        self.assertEqual(lay["per_strip"], 10)                         # 40 tenons on 4 strips, each strip only as long as 10 need
        self.assertEqual(lay["blank"][0], 34.125)
        self.assertEqual(LT.strip_layout(0.495, 3.0, 1.86, 1)["blank"], (12.0, 6.0), "one tenon: a 12 in strip, not a whole board")
        self.assertEqual(len(lay["strips"]), 4)

    @unittest.skipUnless(HAS_SC, "needs solidcraft-cli")
    def test_domino_slots_send_flat_and_leaf(self):
        """a shelf ending against a side with two round-ended 5 mm slots each: the importer reads box + cylinders, Flat Layout pockets
        the side's slots with the long 1/8 (T6), Leaf Holes makes the shelf end's job"""
        from cozy.sc import importer
        d = tempfile.mkdtemp(prefix="cozy_dom_")
        eng, pd = temp_engine()
        try:
            ws, sl = 5 / 25.4 + 0.006, 19 / 25.4 + 0.006
            st = sl - ws
            box = lambda n, c, l, w, h: {"command": "solid.box", "params": {"corner": c, "length": l, "width": w, "height": h, "body_name": n,
                                                                            "name": f"{n}:stock"}}
            cmds = [{"command": "document.units", "params": {"units": "in"}},
                    box("side", ["0 in", "0 in", "0 in"], "0.75 in", "10 in", "30 in"),
                    box("shelf", ["0.75 in", "0 in", "12 in"], "20 in", "10 in", "0.75 in")]
            for i, yc in enumerate((3.0, 7.0)):
                for part, x0, dep, ax in (("side", 0.25, 0.5, [-1.0, 0.0, 0.0]), ("shelf", 0.75, 0.6, [1.0, 0.0, 0.0])):
                    other = "shelf" if part == "side" else "side"
                    nm = f"{part}:slot_domino_{other}_{i + 1}"
                    cx = 0.75 - dep if part == "side" else 0.75
                    cmds.append({"command": "solid.box", "params": {"corner": [f"{cx} in", f"{yc - st / 2} in", f"{12.375 - ws / 2} in"],
                                 "length": f"{dep} in", "width": f"{st} in", "height": f"{ws} in", "operation": "cut", "targets": [part], "name": nm}})
                    for e, dy in (("e1", -st / 2), ("e2", st / 2)):
                        cmds.append({"command": "solid.cylinder", "params": {"diameter": f"{ws} in", "height": f"{dep} in",
                                     "base": ["0.75 in", f"{yc + dy} in", "12.375 in"], "axis": ax, "operation": "cut", "targets": [part],
                                     "name": f"{nm}_{e}"}})
            shop = {"schema": 1, "assembly": "shelf", "order": ["side", "shelf"], "components": {
                "side": {"role": "side", "cutlist": "Side", "grain": "z", "setup": "flat"},
                "shelf": {"role": "shelf", "cutlist": "Shelf", "grain": "x", "setup": "flat"}}, "joints": []}
            cmds += [{"command": "component.from_bodies", "params": {"bodies": ["side", "shelf"]}},
                     {"command": "document.metadata.set", "params": {"values": {"com.ourcozyshop.cozy": shop}}},
                     {"command": "file.export", "params": {"path": "dom.json", "format": "json"}}]
            json.dump({"commands": cmds}, open(os.path.join(d, "s.json"), "w"))
            cli.run_script(os.path.join(d, "s.json"))
            r = importer.read_design(os.path.join(d, "dom.json"))
            self.assertEqual(sorted(k["kind"] for k in r["definitions"]["side"]["cuts"]), ["pocket"] * 6)
            c = Cozy("Rowan", eng)
            c.import_solidcraft("Dom", os.path.join(d, "dom.json"))
            lay = c.flat_layout("Dom", date="10-20-2026")
            side_job = next(j for j in lay["jobs"] if "0.75" in j)
            t = c.vector_tree(side_job)
            tools = {p["label"]: p["tool"] for s in t["setups"] for p in s["programs"]}
            self.assertIn(6, tools.values(), tools)                            # the slots: the long 1/8
            lh = c.leaf_holes("Dom", date="10-20-2026")
            self.assertEqual(lh["jobs"], ["Dom Shelf End A"])
            rec = eng.store.recipe("Dom Shelf End A")
            self.assertEqual(rec["leaf_from"]["design"], "Dom")
            labels = [p["label"] for s in c.vector_tree("Dom Shelf End A")["setups"] for p in s["programs"]]
            self.assertTrue(all(l.startswith("Domino Slots") for l in labels), labels)
        finally:
            cleanup(d)
            cleanup(pd)


if __name__ == "__main__":
    unittest.main()
