"""Send to Masso (10-19): only a PUBLISHED, all-green set, every file re-hashed; the stick rehearsed on a FAKE stick folder (backup ->
old root files to 'Old Files <date>' -> copy + verify); the live gate ships OFF and a real send is Joe's click only; the MASSO Link
outbox. Never touches a real stick or the Masso."""
import hashlib
import json
import os
import tempfile
import unittest

from common import cleanup, temp_engine
from cozy import masso_send as MS
from cozy.core.api import Cozy

HEAD = ("(COZY CAD - TEST)\n(TOOL T2: EANOSIC E218 1/4 upcut - SHOP-026)\n(DATUM: X0 Y0 = the front-left FENCE corner, Z0 = the blank TOP)\n"
        "(SETUP: blank 8 x 6 x 3/4 pine, 2 in off both fences)\n(RUN: 1 run)\nG90\nM30\n")


def _published(root):
    nc = os.path.join(root, "River", "Job", "NC")
    os.makedirs(nc)
    progs = []
    for n in ("10-19-2026 Test Pocket.nc", "10-19-2026 Test Cutout.nc"):
        p = os.path.join(nc, n)
        with open(p, "w", newline="\n") as f:
            f.write(HEAD.replace("TEST", n))
        progs.append(dict(file=n, sha256=hashlib.sha256(open(p, "rb").read()).hexdigest(), bytes=os.path.getsize(p)))
    with open(os.path.join(os.path.dirname(nc), "PUBLISHED.json"), "w") as f:
        json.dump(dict(doc="Job", programs=progs, checks="own audit PASS + CozyCheck PASS for every program"), f)
    return nc


class SendToMasso(unittest.TestCase):
    def setUp(self):
        self.eng, self.d = temp_engine()
        self.c = Cozy("Rowan", self.eng)
        self.nc = _published(self.d)
        self.stick = os.path.join(self.d, "FAKE STICK")
        os.makedirs(os.path.join(self.stick, "MASSO"))
        for n in ("Flatten.nc", "10-17-2026 Old Door.nc"):
            with open(os.path.join(self.stick, n), "w") as f:
                f.write("G0\n")

    def tearDown(self):
        cleanup(self.d)

    def test_plan_and_rehearsal(self):
        pl = self.c.masso_send_plan(self.nc, fake_stick=self.stick)
        self.assertEqual(sorted(pl["move_to_old"]), ["10-17-2026 Old Door.nc", "Flatten.nc"])
        self.assertIn("TOOL T2", pl["say"])
        self.assertFalse(pl["live_enabled"])                                   # the live gate ships OFF
        out = self.c.masso_send(self.nc, fake_stick=self.stick)
        self.assertEqual(sorted(out["root"]), sorted(p["file"] for p in out["sent"]))   # the root holds only what Joe runs now
        old = os.listdir(os.path.join(self.stick, out["old_folder"]))
        self.assertEqual(sorted(old), ["10-17-2026 Old Door.nc", "Flatten.nc"])        # moved aside, never deleted
        self.assertTrue(os.path.isdir(os.path.join(self.stick, "MASSO")))
        self.assertEqual(out["backed_up"], 2)
        self.assertTrue(os.path.exists(os.path.join(out["backup"], "Flatten.nc")))
        for s in out["sent"]:
            self.assertEqual(hashlib.sha256(open(os.path.join(self.stick, s["file"]), "rb").read()).hexdigest(), s["sha256"])
        again = self.c.masso_send(self.nc, fake_stick=self.stick)             # the same set again: nothing else moves
        self.assertEqual(again["moved"], [])

    def test_gates(self):
        with open(os.path.join(self.nc, "10-19-2026 Test Pocket.nc"), "a") as f:
            f.write("G1 Z-5\n")                                                 # changed after it was checked
        with self.assertRaises(PermissionError):
            self.c.masso_send(self.nc, fake_stick=self.stick)
        with self.assertRaises(PermissionError):
            self.c.masso_send(self.nc, live=True)                              # the live gate is off
        with self.assertRaises(PermissionError):
            MS.published(self.d)                                               # not a published folder
        with self.assertRaises(ValueError):
            self.c.masso_send(_published(os.path.join(self.d, "b")))           # not live and no fake stick: refused

    def test_names_sandbox_and_engine_record(self):
        for bad in ("..\\evil.nc", "C:\\x.nc", "sub/x.nc", "x.exe", "con.nc"):
            with self.assertRaises(PermissionError):
                MS.plain_name(bad)
        man_p = os.path.join(os.path.dirname(self.nc), "PUBLISHED.json")
        man = json.load(open(man_p))
        man["programs"][0]["file"] = "..\\..\\escape.nc"                          # a hand-made manifest that walks out of the folder
        json.dump(man, open(man_p, "w"))
        with self.assertRaises(PermissionError):
            self.c.masso_send_plan(self.nc, fake_stick=self.stick)
        with self.assertRaises(PermissionError):
            self.c.masso_send(_published(os.path.join(self.d, "c")), fake_stick="C:\\")        # a drive root is never a rehearsal
        with self.assertRaises(PermissionError):
            self.c.masso_send(_published(os.path.join(self.d, "e")), fake_stick=os.path.expanduser("~\\Documents\\stick"))  # outside the sandbox
        progs, man2 = MS.published(_published(os.path.join(self.d, "f")))
        self.assertIsNone(MS.verify_state(self.c, man2, progs))                # not this engine's job: no green record -> no live send

    def test_snapshot_is_what_goes_out(self):
        progs, _ = MS.published(self.nc)
        snap, d = MS.snapshot(progs)
        with open(os.path.join(self.nc, progs[0][0]), "a") as f:
            f.write("G1 Z-5\n")                                                 # changed AFTER the check / Joe's Yes
        with self.assertRaises(PermissionError):
            MS.send_stick(self.nc, self.stick, os.path.join(self.d, "bk"), progs=snap)   # the set no longer matches what was approved
        bad = [(n, p, "0" * 64) for n, p, _ in snap]
        with self.assertRaises(PermissionError):
            MS.snapshot([(n, p, h) for n, p, h in progs], approved={n: "0" * 64 for n, _, _ in progs})
        import shutil
        shutil.rmtree(d, ignore_errors=True)
        self.assertTrue(bad)

    def test_live_is_joes_click_only(self):
        orig = MS.live_enabled
        MS.live_enabled = lambda shopdata=None: True                           # pretend Joe turned the gate on
        try:
            with self.assertRaises(PermissionError):
                self.c.masso_send(self.nc, live=True)                          # caller Rowan: refused even with the gate on
        finally:
            MS.live_enabled = orig

    def test_masso_link_outbox(self):
        out = self.c.masso_send(self.nc, target="masso_link")
        try:
            self.assertEqual(sorted(os.listdir(out["outbox"])), ["10-19-2026 Test Cutout.nc", "10-19-2026 Test Pocket.nc",
                                                                  "READ FIRST - MASSO Link.txt"])
            self.assertIn("Send File", out["note"])
        finally:
            import shutil
            shutil.rmtree(out["outbox"], ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
