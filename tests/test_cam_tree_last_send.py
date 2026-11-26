"""T3c (11-18-2026), causes 2 and 3: the CAM tree's words follow the LAST Send.

THE CAUSE: only a Send the shop's CAM default refused left a record (cam/body_jobs_refused.json), and only a GOOD Send took it away.
A later Send that failed for another reason left the old refusal standing, so the CAM tree named the wrong cause ("... got 'maybe'")
after Joe had fixed the file. And a Send that failed for another reason after an earlier good Send left the old jobs on show as
current.
THE RULES:
  * Every Send of a body design writes ONE record of its own outcome (cam/body_jobs_last_send.json), whatever that outcome is: it made
    its jobs, the shop's CAM default refused it, or it failed for another reason.
  * The CAM tree reads that record first. A Send that made no jobs is said with ITS reason - the shop default's words when the shop
    default refused it, the Send's own error otherwise - and the jobs of an earlier Send are NOT shown as current. Publish is refused
    with the same words.
  * The next good Send clears it.
  * (cause 3) A broken cam_defaults.json is said in the tree, in the file's own words; and a refusal after an earlier good Send does not
    show the old jobs as current."""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from common import cleanup
from cozy.cam import body_jobs as BJ
from cozy.core.api import Cozy
from test_body_route import needs_body_cli
from test_cam_defaults_strict import shop_copy

KEY = "cut_out_tabs_leave_wood"
FILE = "cam_defaults.json"
PLANTED = "planted for the test: the seat's body cannot be laid flat"


@needs_body_cli
class TheTreeFollowsTheLastSend(unittest.TestCase):
    def setUp(self):
        import body_route_design as D
        self.eng, d, self.root = shop_copy()
        self.addCleanup(cleanup, d)
        dd = tempfile.mkdtemp(prefix="t3c_body_")
        self.addCleanup(cleanup, dd)
        self.export = D.build(dd)
        self.c = Cozy("Rowan", self.eng)

    def default(self, raw):
        p = os.path.join(self.root, FILE)
        if raw is None:
            if os.path.exists(p):
                os.remove(p)
            return
        with open(p, "wb") as f:
            f.write(raw if isinstance(raw, bytes) else json.dumps(raw).encode())

    def send(self, raw=None, fail=None):
        self.default(raw)
        if fail:
            with mock.patch.object(BJ, "part_specs", side_effect=ValueError(fail)):
                return self.c.import_solidcraft("Stool", self.export, name="Stool")
        return self.c.import_solidcraft("Stool", self.export, name="Stool")

    def tree_refuses(self):
        with self.assertRaises(RuntimeError) as cm:
            self.c.cam_tree("Stool")
        msg = str(cm.exception)
        dest = tempfile.mkdtemp(prefix="t3c_pub_")
        self.addCleanup(shutil.rmtree, dest, True)
        with self.assertRaises(RuntimeError) as pm:
            self.c.cam_publish("Stool", dest)
        self.assertEqual(str(pm.exception), msg)                        # publish says the same and publishes nothing
        self.assertEqual([f for _, _, fs in os.walk(dest) for f in fs], [])
        self.assertNotIn("no body jobs yet", msg)
        return msg

    def good(self):
        t = self.c.cam_tree("Stool")
        self.assertTrue(t["setups"])
        return t

    def test_a_refusal_after_an_earlier_good_send_does_not_show_the_old_jobs(self):
        r = self.send()
        self.assertNotIn("error", r["body_jobs"])
        self.good()
        r = self.send({KEY: "maybe"})
        self.assertIn("must be true or false", r["body_jobs"]["error"])
        msg = self.tree_refuses()
        self.assertIn("the SHOP'S CAM DEFAULT refused it", msg)
        self.assertIn("(got 'maybe')", msg)
        self.send({KEY: False})
        self.good()

    def test_a_broken_file_is_said_in_the_tree_in_the_files_own_words(self):
        self.send()
        self.good()
        for what, raw, words in (("a list", b"[true]", "must hold one {...} of settings"),
                                 ("a byte-order mark", b'\xef\xbb\xbf{"cut_out_tabs_leave_wood": true}', "byte-order mark"),
                                 ("not JSON", b"{oops", "cannot be read"),
                                 ("a misspelled name", b'{"cut_out_tab_leave_wood": true}', "names a setting this engine does not know")):
            with self.subTest(file=what):
                self.send(raw)
                msg = self.tree_refuses()
                self.assertIn("the SHOP'S CAM DEFAULT refused it", msg)
                self.assertIn("the shop's CAM defaults file", msg)
                self.assertIn(os.path.join(self.root, FILE), msg)
                self.assertIn(words, msg)
        self.send(None)
        self.good()

    def test_after_the_file_is_fixed_a_send_that_fails_for_another_reason_is_said_with_its_own_reason(self):
        self.send({KEY: "maybe"})
        self.assertIn("(got 'maybe')", self.tree_refuses())
        r = self.send({KEY: False}, fail=PLANTED)                        # Joe fixed the file; this Send fails for another reason
        self.assertIn(PLANTED, r["body_jobs"]["error"])
        msg = self.tree_refuses()
        self.assertIn(PLANTED, msg)
        self.assertIn("the last Send made no body jobs", msg)
        self.assertNotIn("maybe", msg)
        self.assertNotIn("SHOP'S CAM DEFAULT", msg)
        self.send({KEY: False})
        self.good()

    def test_a_send_that_fails_after_an_earlier_good_send_does_not_show_the_old_jobs(self):
        self.send()
        jobs = [j["doc"] for j in BJ.index(self.c, "Stool")["jobs"]]
        self.assertTrue(jobs)
        self.good()
        self.send(fail=PLANTED)
        msg = self.tree_refuses()
        self.assertIn(PLANTED, msg)
        self.assertIn("the last Send made no body jobs", msg)
        self.send()
        t = self.good()
        self.assertEqual(sorted({s["job"] for s in t["setups"]}), sorted(set(jobs)))


if __name__ == "__main__":
    unittest.main()
