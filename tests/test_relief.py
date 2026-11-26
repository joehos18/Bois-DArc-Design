"""3h reliefs: the library is read in place, designs carry their own copies, every tool makes a new version, CAM sees the change,
Cozy Create shows the cost first and never spends Hi3D credits against Joe's budget."""
import copy
import hashlib
import os
import unittest

from common import DOOR, MAP, cleanup, needs_shop_map, temp_engine
from cozy.core.api import Cozy


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


class Reliefs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng, cls.dir = temp_engine()
        cls.c = Cozy("Joe", cls.eng)
        r = copy.deepcopy(DOOR); r["cam"] = {"date": "10-17-2026"}
        cls.c.create("Door", r)
        cls.map_sha = sha(MAP)

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.dir)

    def test_1_design_owns_an_exact_copy(self):
        rec = self.c.store.recipe("Door")
        self.assertEqual(rec["reliefs"]["door_field"], "assets/door_field_v1.png")
        self.assertEqual(sha(os.path.join(self.c.store.dir("Door"), "assets", "door_field_v1.png")), self.map_sha)
        s = self.c.relief_slots("Door")[0]
        self.assertEqual((s["w_in"], s["h_in"], s["depth_in"]), (3.6365, 11.25, 0.1875))

    def test_2_tools_make_new_versions_and_cam_sees_it(self):
        h0 = self.c.cam_tree("Door")["setups"][-1]["ops"][0]["inputs_hash"]
        a = self.c.relief_edit("Door", "door_field", "flatten", power=0.7)
        b = self.c.relief_edit("Door", "door_field", "mirror", axis="y")
        self.assertEqual((a["asset"], b["asset"]), ("assets/door_field_v2.png", "assets/door_field_v3.png"))
        self.assertTrue(os.path.exists(os.path.join(self.c.store.dir("Door"), "assets", "door_field_v1.png")))   # old versions kept
        self.assertNotEqual(self.c.cam_tree("Door")["setups"][-1]["ops"][0]["inputs_hash"], h0)
        self.assertEqual([h["op"] for h in self.c.relief_slots("Door")[0]["history"]], ["adopt", "flatten", "mirror"])
        self.assertEqual(sha(MAP), self.map_sha)                                                                  # the library file untouched
        with self.assertRaises(ValueError):
            self.c.relief_edit("Door", "door_field", "flatten", power=3)
        with self.assertRaises(ValueError):
            self.c.relief_edit("Door", "door_field", "melt")

    def test_3_preview(self):
        p = self.c.relief_preview("Door", "door_field")
        self.assertTrue(os.path.getsize(p) > 1000)

    @needs_shop_map
    def test_4_library_in_place(self):
        hits = self.c.relief_library("door")
        self.assertTrue(any(e["path"] == MAP for e in hits))
        e = next(e for e in hits if e["path"] == MAP)
        self.assertAlmostEqual(e["w_in"], 99.0 / 25.4, 3)                      # from the Hi3D receipt next to it
        self.assertTrue(os.path.exists(self.c.relief_thumb(e["id"])))
        r = self.c.relief_place("Door", e["id"], "door_field")
        self.assertEqual(sha(os.path.join(self.c.store.dir("Door"), r["asset"])), self.map_sha)

    def test_5_create_shows_cost_and_respects_budget(self):
        o = {x["engine"]: x for x in self.c.create_options()}
        self.assertEqual(o["marigold"]["cost_text"], "free")
        self.assertEqual(o["hi3d"]["cost_text"], "1 Hi3D credit")
        self.assertFalse(o["hi3d"]["allowed"])
        with self.assertRaises(PermissionError):
            self.c.cozy_create(MAP, "hi3d", 3.0, 0.2)

    def test_5b_a_create_size_typed_as_a_fraction_is_a_size(self):
        with self.assertRaises(FileNotFoundError):
            self.c.cozy_create(os.path.join(self.dir, "missing.png"), "marigold", width_in="6", depth_in="1/4")

    def test_6_a_slot_tool_typed_as_a_fraction_stays_that_size(self):
        smooth = self.c.relief_edit("Door", "door_field", "smooth", sigma_in="1/8")
        self.assertTrue(smooth["asset"].endswith(".png"))
        lift = self.c.relief_edit("Door", "door_field", "lift_background", amount="1/16")
        self.assertTrue(lift["asset"].endswith(".png"))
        feather = self.c.relief_edit("Door", "door_field", "feather", width_in="1/4")
        self.assertTrue(feather["asset"].endswith(".png"))
        crop = self.c.relief_edit("Door", "door_field", "crop", x0="1/4", y0="1/4", x1="3/4", y1="3/4")
        self.assertTrue(crop["asset"].endswith(".png"))
        again = self.c.relief_edit("Door", "door_field", "smooth", sigma_in=0.02)
        self.assertTrue(again["asset"].endswith(".png"))
        with self.assertRaises(ValueError):
            self.c.relief_edit("Door", "door_field", "scale_depth", factor="1/2")
        with self.assertRaises(ValueError):
            self.c.relief_edit("Door", "door_field", "flatten", power="1/2")


@unittest.skipUnless(os.environ.get("COZY_SLOW"), "set COZY_SLOW=1 to run Marigold on Area51 (free, about 15 s)")
class CreateOnArea51(unittest.TestCase):
    def test_marigold_and_gate(self):
        import shutil
        c = Cozy("Joe")
        pic = r"/path/to/workspace\Claude\designs\welsh_dresser\carvings\WD_plaque_rosette_firefly.png"
        st = c.wait(c.cozy_create(pic, "marigold", 2.0, 0.25, "cozy_selftest"), 1800)
        self.assertEqual(st["status"], "done", st.get("error"))
        self.assertIn("verdict", st["result"]["gate"])
        shutil.rmtree(os.path.dirname(st["result"]["path"]), ignore_errors=True)


if __name__ == "__main__":
    unittest.main()


class SlotNames(unittest.TestCase):
    @needs_shop_map
    def test_slot_names_cannot_escape(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            r = copy.deepcopy(DOOR); c.create("Door", r)
            e = next(x for x in c.relief_library("door") if x["path"] == MAP)
            for bad in ("../../evil", "a/b", "door field", ""):
                with self.assertRaises((ValueError, KeyError)):
                    c.relief_place("Door", e["id"], bad)
            with self.assertRaises(KeyError):
                c.relief_place("Door", e["id"], "not_a_slot")
            bad = copy.deepcopy(DOOR); bad["reliefs"] = {"../x": MAP}
            with self.assertRaises(ValueError):
                c.create("Bad", bad)
        finally:
            cleanup(d)


class CircularMedallion(unittest.TestCase):
    def test_tt25_seven_inch_round_medallion_t7_finish_reaches_the_rim(self):
        """TT25 (Area51 suite 7-8): a 7 in round relief on a 10 x 10 x 1 walnut blank - T2 rough, T7 1/4 ball finish. Live it was red,
        3.69 % uncut (limit 3 %) - the finish clip pulled in 0.08 past the bit's radius all round the rim; since d65cc4854 the pad is
        one cell. Both programs green, no gouge, the rim left under 3 %."""
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new("TT25", 10, 10, 1, material="walnut", date="11-23-2026")
            c.vector_add_shape("TT25", "circle", id="med", x=5, y=5, d=7)
            r = c.relief_from_vectors("TT25", profile="round", height=0.5, res=0.04, out=os.path.join(d, "med.npy"))
            c.vector_add_op("TT25", "relief", ["med"], file=r["npy"], x=r["origin_in"][0], y=r["origin_in"][1])
            res = c.wait(c.vector_generate("TT25"), 1800)
            self.assertEqual(res["status"], "done", res.get("error"))
            progs = {q["id"]: q for s in c.vector_tree("TT25")["setups"] for q in s["programs"]}
            self.assertEqual(sorted(progs), ["op1/main", "op1/rough"])
            self.assertEqual(progs["op1/rough"]["tool"], 2)
            self.assertEqual(progs["op1/main"]["tool"], 7)
            for q in progs.values():
                self.assertEqual(q["light"], "green", (q["id"], q["status"]))
            a = progs["op1/main"]["audit"]
            self.assertLess(a["uncut_pct"], 3.0)
            self.assertLessEqual(a["gouge_in"], 0.003)
        finally:
            cleanup(d)
