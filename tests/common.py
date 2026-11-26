import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

MAP_SHOP = r"/path/to/workspace\Claude\designs\welsh_dresser\carvings\hi3d\WD_door_hm16.png"
# a byte-identical copy ships with the tests, so the suite runs on every machine (Area51 / GOLF_SIM have no dresser carvings folder)
MAP = MAP_SHOP if os.path.exists(MAP_SHOP) else os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "WD_door_hm16.png")
LAYOUT = r"/path/to/workspace\Claude\designs\welsh_dresser\layout.json"
DOOR = {"name": "Door", "units": "in", "params": {}, "components": {"door": {"type": "frame_panel_door"}}, "root": "door",
        "reliefs": {"door_field": MAP}}
DOOR_X = (3.0625, 15.5625, 28.0625, 40.5625)          # dresser doors 1-4: x0 (layout.py DOOR_OPEN + GAP), z0 = 7.0625
FOUR = {"name": "Four doors", "params": {}, "reliefs": {"door_field": MAP},
        "components": {"door": {"type": "frame_panel_door"},
                       "doors": {"children": [{"name": f"door_{i + 1}", "component": "door", "at": [x, 0, 7.0625]} for i, x in enumerate(DOOR_X)]}},
        "root": "doors"}


import unittest  # noqa: E402

HAS_G = os.path.isdir(r"/path/to/shop-drive")
needs_g = unittest.skipUnless(HAS_G, "needs Joe's Google Drive (G:) - River / the tool catalog")
needs_layout = unittest.skipUnless(os.path.exists(LAYOUT), "needs the Welsh dresser layout.json")
needs_shop_map = unittest.skipUnless(os.path.exists(MAP_SHOP), "needs the dresser carvings folder (relief library test)")


def temp_engine():
    from cozy.core.api import Engine
    d = tempfile.mkdtemp(prefix="cozy_test_")
    return Engine(projects=d), d


def cleanup(d):
    shutil.rmtree(d, ignore_errors=True)
