"""Rowan 10-28: tile_plan passes `waste` (an optional size, default 1.5 in) through to tile.plan, as the Rust
dialog / native tile_plan do. Expected values are what tile.plan returns at 98e568df (recorded, not invented):
a 47.244 x 14.961 part with 5.236 in of waste gets tile 2 PINNED on the dog row at Y 21.5; at the 1.5 in
default there is no dog row in the waste strip, so tile 2 is not pinned."""
import unittest

from common import cleanup, temp_engine
from cozy.core.api import Cozy

PINNED = ("Tile 2: slide the board LEFT 36 in (9 x 4 in) until the 2 registration holes drilled in tile 1 sit over the dog holes "
          "at G54 [(4.25, 21.5), (8.25, 21.5)]; drop two 20 mm dog pins through them into the bed; front edge on the front fence. "
          "The zero does not change (X0 Y0 = the front-left fence corner).")
NOT_PINNED = ("Tile 2: slide the board LEFT 36 in, front edge on the front fence - NOT pinned: there is no dog row in the waste strip "
              "(make the waste 5.2 in wide and re-plan for pinned registration).")


class TileWaste(unittest.TestCase):
    def setUp(self):
        self.eng, self.d = temp_engine()
        self.addCleanup(cleanup, self.d)
        self.c = Cozy("Rowan", self.eng)

    def test_waste_5_236_pins_tile_2(self):
        p = self.c.tile_plan("47.244", "14.961", waste="5.236")
        self.assertEqual(p["count"], 2)
        self.assertAlmostEqual(p["board"][1], 20.197, places=9)
        self.assertEqual([list(x) for x in p["tiles"][0]["registration_drill_g54"]], [[40.25, 21.5], [44.25, 21.5]])
        self.assertEqual(p["tiles"][1]["read_first"], PINNED)
        self.assertEqual(p["note"], "slide 36 in = 9 dog pitches; registration on the dog row Y 21.5")

    def test_waste_defaults_to_1_5_in(self):
        p = self.c.tile_plan("47.244", "14.961")
        self.assertAlmostEqual(p["board"][1], 16.461, places=9)
        self.assertEqual(p["tiles"][0]["registration_drill_g54"], [])
        self.assertEqual(p["tiles"][1]["read_first"], NOT_PINNED)


if __name__ == "__main__":
    unittest.main()