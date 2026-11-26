"""A MIXED DOOR (10-23, build ladder #142): Sawyer's arched L11 door - the panel and the top rail come as their exact bodies, the stiles
and the bottom rail by the named route. Cozy CAM cuts the joinery with the door's own programs (one leaf program for BOTH rails'
tenons, the stiles and the bottom rail on edge) and the arched shapes with body jobs; what no program cuts is said once, with its size.
(tests/data/l11_arched_door.json = Sawyer's export, rail_top's mirror_of cleared.)"""
import json
import os
import shutil
import tempfile
import unittest

import numpy as np

from common import cleanup, temp_engine

try:
    from cozy.sc import body_route as BR
    HAS_BODY_CLI = BR.cli_has_body()
except Exception:
    HAS_BODY_CLI = False

HERE = os.path.dirname(os.path.abspath(__file__))
EXPORT = os.path.join(HERE, "data", "l11_arched_door.json")
MAP = os.path.join(HERE, "data", "WD_door_hm16.png")
DOC = "L11 Door"


@unittest.skipUnless(HAS_BODY_CLI, "needs a solidcraft-cli with the body route (eval --then, cozy.mfg.native_body)")
class L11ArchedDoor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from cozy.core.api import Cozy
        cls.src = tempfile.mkdtemp(prefix="cozy_l11_")
        shutil.copy2(EXPORT, os.path.join(cls.src, "L11_Door.json"))     # its analysis is made beside it, never in tests/data
        cls.eng, cls.pd = temp_engine()
        cls.c = Cozy("Rowan", cls.eng)
        cls.imp = cls.c.import_solidcraft(DOC, os.path.join(cls.src, "L11_Door.json"), reliefs={"door_field": MAP}, name=DOC)
        cls.tree = cls.c.cam_tree(DOC)

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.pd)
        shutil.rmtree(cls.src, ignore_errors=True)

    def test_routes_and_the_cut_list_has_both_rails(self):
        """the arched top rail, its mirror_of cleared, used to overwrite the bottom rail's definition: both came out 4 in arched"""
        self.assertEqual({k: v["route"] for k, v in self.imp["routes"].items()},
                         dict(stile_R="named", stile_L="named", rail_bot="named", rail_top="body", panel="body"))
        from cozy.core.api import FC_LOCK
        with FC_LOCK:
            cl = self.c.engine.design(DOC).cut_list()
        rails = {u: (r["W"], r["L"]) for r in cl for u in r["uses"] if "rail" in u}
        self.assertEqual(rails, {"door/rail_bot": (2.0, 15.75), "door/rail_top": (4.0, 15.75)})

    def test_one_tree_covers_every_part_in_cutting_order(self):
        t = self.tree
        ids = [s["id"] for s in t["setups"]]
        self.assertEqual(t["uncovered"], [])
        self.assertTrue(ids[0].endswith(" :: S-blank") and t["setups"][0]["parts"] == ["rail_top"], "the arched rail's blank before the leaf")
        self.assertEqual(ids[1:5], ["S-tenons", "S-stile-L", "S-stile-R", "S-rail-bot"])
        self.assertEqual(t["setups"][5]["parts"], ["panel"])
        self.assertEqual(len(ids), 6)
        rail = [op["label"] for op in t["setups"][0]["ops"]]
        self.assertFalse(any("0.219" in x for x in rail), "no tenon cheek is cut from the face: the leaf cuts the tenons")
        self.assertIn("Cutout", rail)
        panel = {op["label"]: op["tool"] for op in t["setups"][5]["ops"]}
        self.assertEqual((panel["Bottom Shape Detail"], panel["Bottom Shape Fine"]), (8, 9), "the carving gets the New Door's detail balls")

    def test_what_no_program_cuts_is_said_once_with_its_size(self):
        t = self.tree
        self.assertEqual(len(t["blocked"]), 1)
        b = t["blocked"][0]
        self.assertEqual(b["part"], "rail_top")
        self.assertIn("closed slot in the curved", b["op"])
        self.assertIn("runs 0.4375 into that edge", b["why"])
        self.assertEqual(len(t["hand_work"]), 1, t["hand_work"])                      # the rabbet's stopped ends, as on every door
        self.assertIn("0.500 deep pocket", t["hand_work"][0])
        self.assertFalse(any("no setup reaches" in h for h in t["hand_work"]), "no grid noise as hand work")
        self.assertTrue(any("single grid cells" in n for n in t["notes"]))

    def test_the_top_rails_tenons_are_the_bottom_rails_on_its_exact_body(self):
        from cozy.cam import body_jobs, from_model as fm, mixed_door as MD
        from cozy.core.api import FC_LOCK
        export, pt = body_jobs._source(self.c, DOC)
        top = MD.body_tenons(export, MD._defn(pt.data, "rail_top"))
        with FC_LOCK:
            bot = fm.tenons(self.c.engine.design(DOC), "door/rail_bot")
        key = lambda t: (t["end"], t["W"], t["t"], t["tw"], t["tt"], t["tl"], t["centred"])
        self.assertEqual([key(t) for t in top], [key(t) for t in bot])
        self.assertEqual(key(top[0])[1:], (2.0, 0.75, 1.25, 0.3125, 0.875, True))

    def test_the_carving_is_in_the_panels_seat(self):
        """never the seat cut as an empty 0.25 in pocket: the relief map rises from its floor (fm.heightfield's composite)"""
        from cozy.cam import body_jobs
        from cozy.sc import body_route
        export, _ = body_jobs._source(self.c, DOC)
        an = body_route.load_analysis(export)
        dm = next(d for d in an["parts"]["panel"]["depths"] if d["view"] == "bottom")
        art = body_route.art_dir(export)
        carved = [f for f in os.listdir(art) if f.startswith("panel_bottom_carved_") and f.endswith(".f32")]
        self.assertEqual(len(carved), 1)
        raw = np.fromfile(os.path.join(art, dm["file"]), dtype="<f4").reshape(dm["ny"], dm["nx"])
        z = np.fromfile(os.path.join(art, carved[0]), dtype="<f4").reshape(dm["ny"], dm["nx"])
        seat = np.abs(raw - 6.35) < 0.01                                   # the seat (and the tongue face) at 0.25 in
        moved = seat & (np.abs(z - raw) > 1e-3)
        self.assertGreater(moved.sum(), 0.9 * 3.6365 * 11.25 / 0.01 ** 2 * 0.5, "the carving rises in the seat")
        self.assertTrue((z[moved] >= -1e-3).all() and (z[moved] <= 6.35 + 1e-3).all(), "between the field and the seat floor")
        changed = np.argwhere(np.isfinite(raw) & (z != raw))                # every changed cell lies in the seat, nowhere else
        rows, cols = np.argwhere(moved)[:, 0], np.argwhere(moved)[:, 1]
        self.assertTrue((changed[:, 0] >= rows.min() - 2).all() and (changed[:, 0] <= rows.max() + 2).all()
                        and (changed[:, 1] >= cols.min() - 2).all() and (changed[:, 1] <= cols.max() + 2).all(), "nothing else changes")
        span = ((cols.max() - cols.min()) * dm["spacing_mm"] / 25.4, (rows.max() - rows.min()) * dm["spacing_mm"] / 25.4)
        self.assertAlmostEqual(max(span), 11.25, delta=0.03)                   # the seat: 11.25 long (CarvingHeight) ...
        self.assertLessEqual(min(span), 3.6365 + 0.03)                         # ... and at most 3.6365 wide (CarvingWidth)

    def test_the_arched_rail_and_the_leaf_generate_green(self):
        """one piece at a time: the arched rail's blank (horns, rabbet, outline - tenon ends left full) then the leaf for all 4 tenons"""
        from cozy.cam import workspace as W
        for sid in [s["id"] for s in self.tree["setups"][:2]]:
            W.generate(self.c, DOC, sid, lambda *a: None)
        t = self.c.cam_tree(DOC)
        self.assertEqual([s["light"] for s in t["setups"][:2]], ["green", "green"],
                         [(o["label"], o["status"]) for s in t["setups"][:2] for o in s["ops"]])
        self.assertEqual(t["setups"][2]["light"], "yellow")
        with self.assertRaises(RuntimeError):                               # the panel waits for every setup before it
            W.generate(self.c, DOC, t["setups"][5]["id"], lambda *a: None)


if __name__ == "__main__":
    unittest.main()
