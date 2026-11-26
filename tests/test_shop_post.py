import json
import os
import shutil
import tempfile
import unittest

import common  # noqa: F401
from cozy.core.api import Cozy
from cozy.libs import shop as shopmod
from cozy.libs.shop import Shop
from cozy.post import masso


class ShopLibraries(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="cozy_shop_")
        shutil.copytree(os.path.join(shopmod.SHOPDATA, "machines"), os.path.join(self.d, "machines"))
        shutil.copy(os.path.join(shopmod.SHOPDATA, "materials.json"), self.d)
        self.s = Shop(self.d)

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_catalog_import_numbers(self):
        t = self.s.import_tools()
        self.assertEqual(len(t), 144)                                 # SHOP-144 EANOSIC E251, added to the catalog 10-26-2026
        added = next(x for x in t if x["shop_id"] == "SHOP-144")
        self.assertEqual((added["brand"], added["model"], added["dia_in"], added["flute_in"], added["cnc_ok"]),
                         ("EANOSIC", "E251", 0.25, 2.0, True))
        self.assertTrue(added.get("number"))
        nums = [x["number"] for x in t if x.get("number")]
        self.assertEqual(len(nums), len(set(nums)), "tool numbers collide")
        by = {x["number"]: x for x in t if x.get("number")}
        self.assertEqual(by[1]["shop_id"], "SHOP-010"); self.assertEqual(by[2]["shop_id"], "SHOP-026")
        self.assertEqual(by[7]["shop_id"], "SHOP-027"); self.assertEqual(by[9]["shop_id"], "SHOP-014")
        self.assertEqual(by[8]["taper_deg"], 3.58)
        self.assertTrue(all(x["cnc_ok"] for x in t if x.get("number") and x["number"] > 10))

    def test_reimport_keeps_numbers_and_joes_edits(self):
        a = {x["shop_id"]: x.get("number") for x in self.s.import_tools()}
        self.s.set_tool(26, flute_in=0.875, note="measured with calipers")
        b = self.s.import_tools()
        self.assertEqual(a, {x["shop_id"]: x.get("number") for x in b})
        self.assertEqual(self.s.tool(26).get("flute_in"), 0.875)

    def test_feeds_joe_always_wins(self):
        self.assertEqual(self.s.seed_feeds(), len(shopmod.SHOP_FEEDS))
        self.s.set_feed(2, "pine", "pocket", feed=90, plunge=12)               # Joe's hand edit
        self.assertEqual(self.s.seed_feeds(), 0)                                # seeding never overwrites
        self.assertEqual(self.s.feed(2, "pine", "pocket")["feed"], 90)
        with self.assertRaises(PermissionError):
            self.s.set_feed(2, "pine", "pocket", source="import", feed=250)
        with open(self.s.feeds_path) as f:
            before = json.load(f)
        a = self.s.assign("pocket", 2)
        self.assertEqual(a["feeds"]["feed"], 90)
        with open(self.s.feeds_path) as f:
            self.assertEqual(before, json.load(f), "assigning a tool wrote the feeds file")

    def test_channels_rule(self):
        self.s.seed_feeds()
        f = self.s.feed(2, "pine", "pocket")
        self.assertEqual((f["depth_per_pass"], f["feed"]), (0.125, 100))      # Joe 10-14: 1/8 per pass ~100 IPM

    def test_machine_profile(self):
        m = self.s.machine()
        self.assertEqual(m["cutting_area"]["x"], 47.5)
        self.assertEqual(m["fixtures"]["revolution_rotary"]["chuck_side"], "LEFT")
        self.assertEqual(m["fixtures"]["vertical_leaf"]["area_with_leaf"], [33.5, 47.5])
        self.assertEqual(m["fixtures"]["do_it_all_bed"]["setup_block"]["offset_in"], 2.0)
        self.assertIn("G43", m["words"]["unsupported"])
        self.assertEqual(self.s.material("pine")["movement_tangential"], 0.0022)


class FeedApi(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="cozy_shop_")
        self.eng, self.proj = common.temp_engine()
        self.eng.shop = Shop(self.d)
        self.c = Cozy("Joe", self.eng)

    def tearDown(self):
        common.cleanup(self.proj)
        shutil.rmtree(self.d, ignore_errors=True)

    def test_a_pass_depth_typed_as_a_fraction_stays_that_deep(self):
        r = self.c.set_feed(2, "pine", "pocket", feed=100, plunge=15, depth_per_pass="1/8")
        self.assertEqual(r["depth_per_pass"], 0.125)
        self.assertEqual(r["feed"], 100)
        again = self.c.set_feed(2, "pine", "pocket", depth_per_pass=0.125)
        self.assertEqual(again["depth_per_pass"], 0.125)
        self.assertEqual(self.c.shop.root, self.d)
        with self.assertRaises(ValueError):
            self.c.set_feed(2, "pine", "pocket", feed="1/2")
        with self.assertRaises(ValueError):
            self.c.set_feed(2, "pine", "pocket", plunge="1/2")
        with self.assertRaises(ValueError):
            self.c.set_feed(2, "pine", "pocket", stepover="1/2")


class ToolApi(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="cozy_shop_")
        self.eng, self.proj = common.temp_engine()
        self.eng.shop = Shop(self.d)
        self.c = Cozy("Joe", self.eng)

    def tearDown(self):
        common.cleanup(self.proj)
        shutil.rmtree(self.d, ignore_errors=True)

    def test_a_measured_length_typed_as_a_fraction_stays_that_size(self):
        t = self.c.set_tool(26, flute_in="1-1/4", dia_in="1/2", oal_in="2-1/2", note="measured 1/2")
        self.assertEqual(t["flute_in"], 1.25)
        self.assertEqual(t["dia_in"], 0.5)
        self.assertEqual(t["oal_in"], 2.5)
        self.assertEqual(t["note"], "measured 1/2")
        again = self.c.set_tool(26, flute_in=0.875)
        self.assertEqual(again["flute_in"], 0.875)
        self.assertEqual(again["note"], "measured 1/2")
        self.assertEqual(self.c.shop.root, self.d)
        with self.assertRaises(ValueError):
            self.c.set_tool(26, flute_in="about yea long")


class Post(unittest.TestCase):
    def setUp(self):
        self.p = masso.MassoPost(Shop().machine())

    def test_plain_names(self):
        self.assertEqual(masso.program_name("Dresser Door Stile Left", "10-17-2026"), "10-17-2026 Dresser Door Stile Left.nc")
        # codes are dropped, never refused (#179) and never kept (Joe 10-14)
        for name, want in (("MT-A1 rail", "rail"), ("Door T2 mortise", "Door mortise"), ("L14 Arm Scroll R", "Arm Scroll R"),
                           ("L14 Arm Scroll R Side A Rough", "Arm Scroll R Side A Rough")):
            self.assertEqual(masso.program_name(name, "10-17-2026"), f"10-17-2026 {want}.nc")
        with self.assertRaises(ValueError):
            masso.program_name("L14 T2", "10-17-2026")
        for bad in ("Door/Rail", 'Door:Rail', 'Door\x00Rail'):
            with self.assertRaises(ValueError):
                masso.program_name(bad, "10-17-2026")
        with self.assertRaises(ValueError):
            masso.program_name("x", "2026-10-17")

    def test_comment_cannot_nest(self):
        self.assertEqual(masso.comment("a (b) c; d"), "(a - b c, d)")

    def test_header_matches_shop_programs(self):
        h = self.p.header("JOB", "n", "t", "area", 2, ("SHOP-026", "EANOSIC E218", "1/4 upcut, 1 in flute", 0.25, 1.0, 18000), "d", "s", "r")
        self.assertEqual(h[2], "(MACHINE: Cash - OneFinity Gen 1, Masso G3 - .nc program, NOT for Tango)")   # TASK_006
        self.assertEqual(h[9:], ["G90 G94 G17", "G20", "G28 G91 Z0.", "G90", "T2 M6", "S18000 M3", "G4 P2000", "G54", "G0 Z0.7500"])
        self.assertEqual(self.p.trailer(), ["G0 Z0.7500", "M5", "G28 G91 Z0.", "G90", "M30"])

    def test_check_catches_what_the_masso_skips(self):
        bad = self.p.check(["G43 H1", "(a (b))", "G4 P8.", "G0 X1"])
        self.assertTrue(any("G43" in b for b in bad))
        self.assertTrue(any("nested" in b for b in bad))
        self.assertTrue(any("MILLISECONDS" in b for b in bad))
        self.assertTrue(any("M30" in b for b in bad))
        self.assertEqual(self.p.check(self.p.header("J", "n", "t", "a", 1, ("S", "M", "D", 0.5, 3, 15000), "d", "s", "r") + ["G1 X1 F100"] + self.p.trailer()), [])

    def test_rotary_inverse_time(self):
        self.assertEqual(masso.MassoPost.rotary_step(90.0), ["G93 G1 A90.0000 F1200.0", "G94"])


if __name__ == "__main__":
    unittest.main()
