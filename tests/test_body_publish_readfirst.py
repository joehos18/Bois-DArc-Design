"""A body publish writes ONE READ FIRST.md and ONE CUT LIST.md beside its job folders (11-11, Esme's ruling).

Every body job's vector publish put its own READ FIRST.md and CUT LIST.md into the SAME folder (one up from its NC). Until the publish
guard (never overwrite different content) the last job's sheets silently replaced the others'; with the guard the second job is refused
and a design of two or more body jobs cannot be published at all. The ruling: one combined sheet, a section per job in tree order, at
the same path and name; pictures stay under their per-job names; the same content again is a no-op; different content stays refused.
Designs: tests/body_publish_design.py."""
import hashlib
import os
import shutil
import tempfile
import time
import unittest

from common import cleanup, temp_engine
from test_body_route import needs_body_cli


def _sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def _next_second():
    """a job's vector publish stages into a folder named to the second: a second publish of the same job waits for the next one"""
    time.sleep(1.1)


def _files(dest):
    """every published file but PUBLISHED.json (it carries the time of day): {relative path: sha256}"""
    out = {}
    for root, _, fs in os.walk(dest):
        for f in fs:
            if f != "PUBLISHED.json":
                out[os.path.relpath(os.path.join(root, f), dest).replace(os.sep, "/")] = _sha(os.path.join(root, f))
    return out


class _Published(unittest.TestCase):
    DOC = PARTS = NAME = None

    @classmethod
    def setUpClass(cls):
        import body_publish_design as D
        from cozy.cam import workspace as W
        from cozy.core.api import Cozy
        cls.dir = tempfile.mkdtemp(prefix="cozy_pubrf_")
        cls.eng, cls.pd = temp_engine()
        cls.c = Cozy("Rowan", cls.eng)
        cls.c.import_solidcraft(cls.DOC, D.build(cls.dir, cls.NAME, getattr(D, cls.PARTS)), name=cls.DOC)
        cls.out = W.generate_all(cls.c, cls.DOC, lambda *a: None)
        cls.tree = cls.c.cam_tree(cls.DOC)
        cls.jobs = list(dict.fromkeys(s["job"] for s in cls.tree["setups"]))          # the tree's order
        cls.dest = tempfile.mkdtemp(prefix="cozy_pubrf_dest_")
        cls.man, cls.err = None, None
        try:
            cls.man = W.publish(cls.c, cls.DOC, cls.dest)
        except Exception as e:                                                        # the tests say what went wrong
            cls.err = e

    @classmethod
    def tearDownClass(cls):
        for d in (cls.dir, cls.pd, cls.dest):
            cleanup(d)

    def staged(self, job, name):
        """the sheet the job's own vector publish wrote in its store folder (the latest): bytes"""
        d = os.path.join(self.pd, job, "cam", "vector")
        last = sorted(x for x in os.listdir(d) if x.startswith("publish-"))[-1]
        with open(os.path.join(d, last, name), "rb") as f:
            return f.read()

    def published(self, name):
        with open(os.path.join(self.dest, name), "rb") as f:
            return f.read()


@needs_body_cli
class TwoJobs(_Published):
    DOC, PARTS, NAME = "Pub2", "TWO", "pub2"

    def test_a_design_of_two_body_jobs_publishes(self):
        self.assertTrue(self.tree["all_green"], self.out)
        self.assertEqual(self.jobs, ["Pub2 Rail", "Pub2 Stile"])
        self.assertIsNone(self.err, repr(self.err))
        self.assertEqual(len(self.man["jobs"]), 2)

    def test_one_read_first_holds_every_jobs_sheet_whole_in_tree_order(self):
        self.assertIsNone(self.err, repr(self.err))
        txt = self.published("READ FIRST.md")
        at = []
        for job in self.jobs:
            sheet = self.staged(job, "READ FIRST.md")
            self.assertTrue(sheet.startswith(f"# {job} - READ FIRST".encode()), sheet[:80])
            self.assertEqual(txt.count(sheet), 1, f"{job}: its sheet is in the combined one, whole, once")
            at.append(txt.index(sheet))
        self.assertEqual(at, sorted(at), "a section per job in tree order")
        for s in self.tree["setups"]:                                                # every program of every job is named in it
            for o in s["ops"]:
                self.assertIn(o["file"].encode(), txt)

    def test_one_cut_list_holds_every_jobs_blank_in_tree_order(self):
        self.assertIsNone(self.err, repr(self.err))
        txt = self.published("CUT LIST.md")
        at = []
        for job in self.jobs:
            sheet = self.staged(job, "CUT LIST.md")
            self.assertEqual(txt.count(sheet), 1, job)
            at.append(txt.index(sheet))
        self.assertEqual(at, sorted(at))

    def test_every_jobs_picture_and_programs_are_published_and_the_layout_is_as_before(self):
        self.assertIsNone(self.err, repr(self.err))
        date = self.tree["date"]
        self.assertEqual(sorted(_files(self.dest)), sorted([
            "CUT LIST.md", "HAND WORK.md", "READ FIRST.md", "Pub2 Rail - simulated wood.png", "Pub2 Stile - simulated wood.png",
            f"Pub2 Rail/{date} Pub2 Rail Cutout.nc", f"Pub2 Rail/{date} Pub2 Rail Windows.nc",
            f"Pub2 Stile/{date} Pub2 Stile Cutout.nc", f"Pub2 Stile/{date} Pub2 Stile Windows.nc"]))

    def test_publishing_the_same_again_changes_nothing(self):
        from cozy.cam import workspace as W
        self.assertIsNone(self.err, repr(self.err))
        before = _files(self.dest)
        _next_second()
        W.publish(self.c, self.DOC, self.dest)
        self.assertEqual(_files(self.dest), before)

    def test_a_different_read_first_already_there_is_refused_and_left_alone(self):
        from cozy.cam import workspace as W
        dest = tempfile.mkdtemp(prefix="cozy_pubrf_other_")
        try:
            with open(os.path.join(dest, "READ FIRST.md"), "w", encoding="utf-8") as f:
                f.write("# another job's sheet\n")
            _next_second()
            with self.assertRaises(FileExistsError) as cm:
                W.publish(self.c, self.DOC, dest)
            self.assertIn("exists with DIFFERENT content - not overwritten", str(cm.exception))
            with open(os.path.join(dest, "READ FIRST.md"), encoding="utf-8") as f:
                self.assertEqual(f.read(), "# another job's sheet\n")
        finally:
            shutil.rmtree(dest, ignore_errors=True)


@needs_body_cli
class OneJob(_Published):
    DOC, PARTS, NAME = "Pub1", "ONE", "pub1"

    def test_a_single_job_publish_keeps_the_jobs_own_sheets_byte_for_byte(self):
        """the control: one body job - its READ FIRST.md and CUT LIST.md are published exactly as its vector publish wrote them"""
        self.assertIsNone(self.err, repr(self.err))
        self.assertEqual(self.jobs, ["Pub1 Rail"])
        self.assertEqual(self.published("READ FIRST.md"), self.staged("Pub1 Rail", "READ FIRST.md"))
        self.assertEqual(self.published("CUT LIST.md"), self.staged("Pub1 Rail", "CUT LIST.md"))
        self.assertEqual(sorted(_files(self.dest)), sorted([
            "CUT LIST.md", "HAND WORK.md", "READ FIRST.md", "Pub1 Rail - simulated wood.png",
            f"Pub1 Rail/{self.tree['date']} Pub1 Rail Cutout.nc", f"Pub1 Rail/{self.tree['date']} Pub1 Rail Windows.nc"]))


if __name__ == "__main__":
    unittest.main()
