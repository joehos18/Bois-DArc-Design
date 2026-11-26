"""TASK_020 (11-23-2026): the curved V-inlay (3 setups) and the T10 dovetail-bit tails on both machines.

  curved inlay  one curved inlay (a barrel, a diamond, glue gap 0.02) generated through the workspace on Cash and on Tango: Cash posts
                "<date> ... .nc" (recipe unchanged - no "machine" key); Tango posts every program of all three setups as
                "Tango - ... .ngc" that passes the Redline gate (redline.check_file), our own audit and CozyCheck GREEN; the seat proof
                from the WRITTEN Tango programs passes. curved_fit_test(machine="Tango") makes a Tango coupon (it was Cash-only: it
                called vector_new with no machine)
  dovetail_bit  dovetail_joint(method="dovetail_bit") on Cash: both jobs (Tails - T2 slots + the one T10 pass; Pins) stand END UP and
                go green as .nc (own audit + CozyCheck). On Tango it CANNOT be cut: the tails and the pins stand END UP in the folding
                leaf, which is Cash only (Tango has a fixed table - workspace.plan already refused such a job, but only after it was
                saved, and dovetail_joint(machine=...) was a bare TypeError). Now dovetail_joint / vector_new_vertical with
                machine="Tango" are refused at once with that reason and leave no job; a dovetail_bit op on a flat Tango job is refused"""
import os
import tempfile
import unittest

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.post import redline as RL
from cozy.vector import workspace as W

DATE = "11-23-2026"
DIAMOND = [[2.5, 2.0], [3.0, 1.625], [3.5, 2.0], [3.0, 2.375]]          # 1 x 3/4 diamond, blank coordinates


def progs(c, name):
    return [q for s in c.vector_tree(name)["setups"] for q in s["programs"]]


def generate(tc, c, name):
    r = c.wait(c.vector_generate(name), 7200)
    tc.assertEqual(r["status"], "done", r.get("error"))
    ps = progs(c, name)
    tc.assertTrue(ps, name)
    tc.assertTrue(all(q["light"] == "green" for q in ps), [(q["id"], q["status"]) for q in ps])
    return ps


def assert_cash(tc, c, name, ps):
    tc.assertNotIn("machine", c.store.recipe(name))
    st = W.load_state(c, name)
    for q in ps:
        tc.assertTrue(q["file"].endswith(".nc") and not q["file"].startswith("Tango"), q["file"])
        rec = st[q["id"]]
        tc.assertEqual(rec["fails"], [], q["id"])
        tc.assertIs(rec["cozycheck"]["pass_"], True, (q["id"], rec["cozycheck"]))
        tc.assertTrue(rec["file"].endswith(".nc") and os.path.exists(rec["file"]), rec["file"])


def assert_tango(tc, c, name, ps):
    tc.assertEqual(c.store.recipe(name)["machine"], RL.TANGO_ID)
    st = W.load_state(c, name)
    mach = c.shop.machine(RL.TANGO_ID)
    for q in ps:
        tc.assertTrue(q["file"].startswith("Tango - ") and q["file"].endswith(".ngc"), q["file"])
        rec = st[q["id"]]
        tc.assertEqual(rec["fails"], [], q["id"])
        tc.assertTrue(rec["audit"].get("pass_", rec["pass"]), (q["id"], rec["audit"]))
        tc.assertIs(rec["cozycheck"]["pass_"], True, (q["id"], rec["cozycheck"]))
        tc.assertTrue(rec["file"].endswith(".ngc") and os.path.exists(rec["file"]), rec["file"])
        tc.assertEqual(RL.check_file(rec["file"], mach), [], rec["file"])


# ------------------------------------------------------------------------------------------------------------ curved inlay
def curved_job(c, doc, machine=None):
    c.vector_new(doc, 6, 4, 0.75, date=DATE, **({"machine": machine} if machine else {}))
    c.curved_surface(doc, "barrel", x=0.75, y=0.75, w=4.5, h=2.5, rise=0.1875, plug_t=0.5)
    c.vector_add_shape(doc, "vectors", id="d", vectors=[dict(closed=True, pts=DIAMOND)])
    return c.vector_add_op(doc, "inlay", ["d"], label="Inlay", curved=True, glue_gap=0.02)["op"]


class CurvedInlayOnBothMachines(unittest.TestCase):
    def test_cash_posts_nc(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            curved_job(c, "CICash")
            ps = generate(self, c, "CICash")
            self.assertEqual(len(c.vector_tree("CICash")["setups"]), 3)
            assert_cash(self, c, "CICash", ps)
        finally:
            cleanup(d)

    def test_tango_posts_ngc_redline_clean_audit_cozycheck_green_and_seats(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            curved_job(c, "CITango", machine="Tango")
            ps = generate(self, c, "CITango")
            self.assertEqual(len(c.vector_tree("CITango")["setups"]), 3)
            assert_tango(self, c, "CITango", ps)
            st = W.load_state(c, "CITango")
            for q in ps:
                if q["kind"] == "inlay" and "flatten" not in q["id"]:
                    self.assertLessEqual(st[q["id"]]["audit"]["stats"]["removed_outside_in"], 0.003, q["id"])
                    self.assertLessEqual(st[q["id"]]["audit"]["stats"]["below_floor_in"], 0.003, q["id"])
            pv = c.curved_inlay_preview("CITango", source="programs", out_dir=tempfile.mkdtemp(dir=d))
            self.assertEqual(pv["source"], "programs")                             # read back from the written .ngc files
            self.assertTrue(pv["pass_"], pv["verdict"])
        finally:
            cleanup(d)

    def test_fit_test_coupon_keeps_the_machine(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            r = c.curved_fit_test("FitT", date=DATE, machine="Tango")
            self.assertEqual(c.store.recipe("FitT")["machine"], RL.TANGO_ID)
            files = [f for s in r["setups"] for f in s["programs"]]
            self.assertTrue(files and all(f.startswith("Tango - ") and f.endswith(".ngc") for f in files), files)
            c.curved_fit_test("FitC", date=DATE)                                     # no machine = Cash, as before
            self.assertNotIn("machine", c.store.recipe("FitC"))
            self.assertTrue(all(q["file"].endswith(".nc") and not q["file"].startswith("Tango") for q in progs(c, "FitC")))
            with self.assertRaises(ValueError):
                c.curved_fit_test("FitX", date=DATE, machine="Tangoo")
            self.assertFalse(c.store.exists("FitX"))
        finally:
            cleanup(d)


# ------------------------------------------------------------------------------------------------------------ dovetail bit
class DovetailBit(unittest.TestCase):
    def test_cash_posts_nc_green(self):
        """dovetail_bit on 3/8 stock (its home: tails no longer than the 1/2 T10 cuts): both jobs green as Cash .nc"""
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            r = c.dovetail_joint("DB", 3, "3/8", "3/8", kind="through", method="dovetail_bit", date=DATE, machine="Cash")
            self.assertEqual(r["jobs"], ["DB Tails", "DB Pins"])
            self.assertEqual([q["tool"] for q in progs(c, "DB Tails")], [2, 10])     # T2 slots, then the one T10 pass
            for j in r["jobs"]:
                self.assertIn("vertical", c.store.recipe(j))
                assert_cash(self, c, j, generate(self, c, j))
        finally:
            cleanup(d)

    def test_tango_refused_plainly_before_any_job(self):
        """the tails (dovetail_bit) and the pins (always) stand END UP in the folding leaf - Cash only; Tango has a fixed table. Before
        TASK_020 dovetail_joint(machine="Tango") was a bare TypeError; a vertical job made for Tango was saved and only the planner
        refused it. Now it is refused at once, said, and nothing is left behind"""
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            for method in ("dovetail_bit", "flat"):
                with self.assertRaises(ValueError) as cm:
                    c.dovetail_joint("DT", 3, "3/8", "3/8", method=method, date=DATE, machine="Tango")
                self.assertIn("folding leaf", str(cm.exception))
                self.assertIn("Cash only", str(cm.exception))
                self.assertFalse(c.store.exists("DT Tails") or c.store.exists("DT Pins"), method)
            with self.assertRaises(ValueError):
                c.dovetail_joint("DX", 3, "3/8", "3/8", method="dovetail_bit", date=DATE, machine="Tangoo")   # unknown machine
            self.assertFalse(c.store.exists("DX Tails") or c.store.exists("DX Pins"))
            with self.assertRaises(ValueError) as cm:
                c.vector_new_vertical("VT", 3, 0.5, date=DATE, machine="Tango")
            self.assertIn("fixed table", str(cm.exception))
            self.assertFalse(c.store.exists("VT"))
            c.vector_new_vertical("VC", 3, 0.5, date=DATE)                              # Cash, the recipe as before
            self.assertNotIn("machine", c.store.recipe("VC"))
        finally:
            cleanup(d)

    def test_dovetail_bit_op_on_a_flat_tango_job_is_refused(self):
        """the only other road to a Tango dovetail_bit - the op on a flat Tango job - is refused by the helper (END UP only)"""
        from cozy.vector import job as J
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new("FT", 6, 4, "3/8", date=DATE, machine="Tango")
            from cozy.vector import dovetails as DV
            r = J.add_op(c.store.recipe("FT"), dict(type="dovetail_bit", objects=[], label="Tails",
                                                    layout=DV.layout(3, 0.375, method="dovetail_bit"), tail_t=0.375))
            c.store.save_recipe("FT", r)
            with self.assertRaises(ValueError) as cm:
                c.vector_tree("FT")
            self.assertIn("END UP", str(cm.exception))
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
