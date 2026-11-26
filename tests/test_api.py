"""M0 done-when: the dresser door's parts can be built and listed THROUGH THE API; locks, read/write split, change log, versions."""
import copy
import os
import unittest

from common import DOOR, FOUR, cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.core.store import Locked


class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng, cls.dir = temp_engine()
        cls.rowan = Cozy("Rowan", cls.eng)
        cls.gpt = Cozy("GPT", cls.eng)
        cls.rowan.create("Door", copy.deepcopy(DOOR))

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.dir)

    def test_door_parts_listed_through_api(self):
        parts = {p["name"]: p for p in self.rowan.parts("Door")}
        self.assertEqual(sorted(parts), ["panel", "rail_bot", "rail_top", "stile_L", "stile_R"])
        self.assertEqual(parts["stile_L"]["side"], "LEFT")
        self.assertTrue(parts["stile_L"]["linked"] and parts["stile_L"]["mirrored"] == "x")
        self.assertEqual(parts["rail_top"]["mirrored"], "z")
        self.assertEqual(parts["stile_L"]["world_box"], [0.0, 0.0, 0.0, 2.0, 0.875, 17.875])
        self.assertEqual(parts["stile_R"]["world_box"], [8.375, 0.0, 0.0, 10.375, 0.875, 17.875])
        self.assertAlmostEqual(parts["stile_L"]["volume"], parts["stile_R"]["volume"], 6)

    def test_tree_has_bodies_shop_data_and_proofs(self):
        t = self.rowan.tree("Door")
        self.assertEqual(t["kind"], "assembly")
        self.assertEqual(len(t["joints"]), 5)
        for n in t["children"]:
            self.assertEqual(n["bodies"]["wood"], 1)
            self.assertEqual(n["proof"]["solids"], 1)
            self.assertEqual(n["shop"]["species"], "pine")
            self.assertIn("local_box", n)
        tools = {n["name"]: n["bodies"]["tool"] for n in t["children"]}
        self.assertEqual(tools, dict(stile_R=3, stile_L=3, rail_bot=9, rail_top=9, panel=1))

    def test_cut_list(self):
        rows = {r["part"]: r for r in self.rowan.cut_list("Door")}
        self.assertEqual(rows["Door stile"]["qty"], 2)
        self.assertEqual((rows["Door stile"]["T"], rows["Door stile"]["W"], rows["Door stile"]["L"]), (0.875, 2.0, 17.875))
        self.assertEqual(rows["Door rail"]["L"], 8.125)
        self.assertEqual(rows["Door panel"]["T"], 0.6875)

    def test_lock_owner_message(self):
        with self.assertRaises(Locked) as e:
            self.gpt.lock("Door")
        self.assertRegex(str(e.exception), r"locked by Rowan since \d\d:\d\d")

    def test_write_needs_lock(self):
        with self.assertRaises(Locked):
            self.gpt.set_parameter("Door", "DoorWidth", 11.0)

    def test_reads_change_nothing(self):
        before = (self.eng.store.recipe_hash("Door"), len(self.eng.store.history("Door")), len(self.eng.store.versions("Door")))
        self.gpt.tree("Door"); self.gpt.parts("Door"); self.gpt.cut_list("Door"); self.gpt.parameters("Door"); self.gpt.documents()
        after = (self.eng.store.recipe_hash("Door"), len(self.eng.store.history("Door")), len(self.eng.store.versions("Door")))
        self.assertEqual(before, after)

    def test_set_parameter_moves_model_and_logs(self):
        r = self.rowan.set_parameter("Door", "DoorHeight", 18.5)
        self.assertIn("door/stile_L", r["moved"])
        self.assertIn("door/panel", r["moved"])
        last = self.eng.store.history("Door", 1)[0]
        self.assertEqual((last["caller"], last["command"]), ("Rowan", "set_parameter"))
        self.assertNotEqual(last["before"]["recipe"], last["after"]["recipe"])
        boxes = {p["name"]: p["world_box"] for p in self.rowan.parts("Door")}
        self.assertEqual(boxes["stile_R"][5], 18.5)
        v = self.eng.store.versions("Door")[-1]["version"]
        self.rowan.restore_version("Door", 1)                     # undo by version = a NEW version
        self.assertEqual(self.eng.store.versions("Door")[-1]["version"], v + 1)
        self.assertEqual({p["name"]: p["world_box"] for p in self.rowan.parts("Door")}["stile_R"][5], 17.875)

    def test_unknown_parameter_refused(self):
        with self.assertRaises(KeyError):
            self.rowan.set_parameter("Door", "LegLength", 3.0)

    def test_create_idempotent(self):
        r = self.rowan.create("Door", copy.deepcopy(self.eng.store.recipe("Door")))
        self.assertFalse(r["created"])
        with self.assertRaises(FileExistsError):
            self.rowan.create("Door", dict(copy.deepcopy(DOOR), name="other"))

    def test_api_describes_itself_and_never_masso(self):
        a = self.gpt.api()
        self.assertEqual(a["commands"]["tree"]["kind"], "read")
        self.assertEqual(a["commands"]["set_parameter"]["kind"], "write")
        # 10-19 (Joe: send files to the Masso): the ONLY machine commands are the gated Send to Masso pair - live ships off, Joe's click
        self.assertEqual({n for n in a["commands"] if "masso" in n.lower() or "REMOVABLE_USB_DRIVE" in n.lower()}, {"masso_send", "masso_send_plan"})
        with self.assertRaises(PermissionError):
            self.gpt.masso_send(".", live=True)                    # an agent never sends live

    def test_health_computes(self):
        h = self.gpt.health()
        self.assertTrue(h["ok"])
        self.assertEqual(h["boolean_volume"], 7.0)

    def test_save_fcstd(self):
        p = self.rowan.save_fcstd("Door")["path"]
        self.assertTrue(os.path.getsize(p) > 10000)


class Instances(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng, cls.dir = temp_engine()
        cls.c = Cozy("Rowan", cls.eng)
        cls.c.create("Four", copy.deepcopy(FOUR))

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.dir)

    def test_qty_from_instances(self):
        rows = {r["part"]: r["qty"] for r in self.c.cut_list("Four")}
        self.assertEqual(rows, {"Door stile": 8, "Door rail": 8, "Door panel": 4})

    def test_linked_copies_follow_the_definition(self):
        self.c.set_parameter("Four", "FrameWidth", 2.25)
        vols = {p["path"]: p["volume"] for p in self.c.parts("Four")}
        stiles = [v for k, v in vols.items() if k.endswith("stile_L") or k.endswith("stile_R")]
        self.assertEqual(len(set(stiles)), 1)
        self.c.set_parameter("Four", "FrameWidth", 2.0)

    def test_make_independent(self):
        r = self.c.make_independent("Four", "doors/door_3")
        self.assertEqual(r["component"], "door_door_3")
        tree = self.c.tree("Four")
        comps = {n["name"]: n["component"] for n in tree["children"]}
        self.assertEqual(comps["door_3"], "door_door_3")
        self.assertEqual(comps["door_1"], "door")
        rows = {r["part"]: r["qty"] for r in self.c.cut_list("Four")}      # two definitions of each part now: 6 + 2
        self.assertEqual(sorted(r["qty"] for r in self.c.cut_list("Four") if r["part"] == "Door stile"), [2, 6])
        self.assertTrue(rows)
        self.c.restore_version("Four", 1)


if __name__ == "__main__":
    unittest.main()
