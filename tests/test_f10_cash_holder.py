import json, os, unittest
from cozy.vector import holder_profile as HP
from cozy.vector import rotary3d as R3

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MACH_PATH = os.path.join(ROOT, "shopdata", "machines", "onefinity_elite_foreman_masso_g3.json")

def cash_machine():
    with open(MACH_PATH, encoding="utf-8") as f:
        return json.load(f)

class CashColletNut(unittest.TestCase):
    def setUp(self):
        self.cash = cash_machine()

    def test_cash_machine_records_the_measured_nut(self):
        self.assertAlmostEqual(self.cash["holder"]["collet_nut_dia_in"], 1.336)
        self.assertTrue(self.cash["holder"]["measured"])

    def test_cash_resolves_to_1336_668_measured(self):
        p = HP.machine_holder(self.cash)
        self.assertAlmostEqual(p["nut_dia"], 1.336)
        self.assertAlmostEqual(p["nut_r"], 0.668)
        self.assertTrue(p["measured"])
        self.assertFalse(p["standin"])

    def test_unmeasured_machine_is_flagged_standin(self):
        p = HP.machine_holder({"id": "tango_blank"})
        self.assertAlmostEqual(p["nut_dia"], 1.378)
        self.assertAlmostEqual(p["nut_r"], 0.69)
        self.assertTrue(p["standin"])
        self.assertFalse(p["measured"])
        self.assertIn("stand-in", p["source"].lower())

    def test_no_machine_is_standin(self):
        self.assertTrue(HP.machine_holder(None)["standin"])

    def test_cam_sim_resolver_uses_measured_then_override(self):
        from cozy import cam_more_api as CM
        hd = CM.resolved_holder(self.cash)
        self.assertAlmostEqual(hd["nut_dia"], 1.336)
        self.assertFalse(hd["nut_standin"])
        hd2 = CM.resolved_holder(self.cash, {"nut_dia": 2.0})
        self.assertAlmostEqual(hd2["nut_dia"], 2.0)

    def test_rotary_applies_measured_then_reverts_to_standin(self):
        try:
            R3.apply_machine_holder(self.cash)
            self.assertAlmostEqual(R3.HOLDERS["nut"]["r"], 0.668)
            self.assertFalse(R3.HOLDERS["nut"]["standin"])
            R3.apply_machine_holder({"id": "tango_blank"})
            self.assertAlmostEqual(R3.HOLDERS["nut"]["r"], 0.69)
            self.assertTrue(R3.HOLDERS["nut"]["standin"])
        finally:
            R3.apply_machine_holder(self.cash)

if __name__ == "__main__":
    unittest.main()