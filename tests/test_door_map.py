"""The Welsh dresser door recipe names the carving in the dresser folder. That folder is not on every machine.
The engine ships a byte-identical copy, and the door's CAM tree still builds."""
import copy
import json
import os
import unittest

from common import DOOR, cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.model.relief import SHOP_DOOR_MAP, locate, shipped_door_map


class DoorMap(unittest.TestCase):
    def test_a_missing_dresser_carving_still_builds_the_door_cam(self):
        shipped = shipped_door_map()
        self.assertTrue(os.path.exists(shipped), shipped)
        missing = SHOP_DOOR_MAP + ".missing"
        self.assertEqual(locate(missing), missing)
        got = locate(SHOP_DOOR_MAP)
        if os.path.exists(SHOP_DOOR_MAP):
            self.assertEqual(os.path.normcase(os.path.abspath(got)), os.path.normcase(os.path.abspath(SHOP_DOOR_MAP)))
        else:
            self.assertEqual(os.path.normcase(os.path.abspath(got)), os.path.normcase(os.path.abspath(shipped)))
        eng, folder = temp_engine()
        try:
            doc = os.path.join(folder, "Dresser Door")
            os.makedirs(doc)
            recipe = copy.deepcopy(DOOR)
            recipe["reliefs"] = {"door_field": SHOP_DOOR_MAP}
            recipe["cam"] = {"date": "10-17-2026", "piece": "Dresser Door"}
            with open(os.path.join(doc, "recipe.json"), "w", encoding="utf-8") as f:
                json.dump(recipe, f)
            tree = Cozy("Joe", eng).cam_tree("Dresser Door")
            files = [op["file"] for setup in tree["setups"] for op in setup["ops"]]
            self.assertTrue(files)
            self.assertTrue(any(name.startswith("10-17-2026 Dresser Door Panel ") for name in files))
        finally:
            cleanup(folder)
