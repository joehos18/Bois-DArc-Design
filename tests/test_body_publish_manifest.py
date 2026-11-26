"""A body publish writes ONE PUBLISHED.json with an entry per job, and checks every collision before it writes anything
(11-11, Esme's 1058 rulings 2 and 3).

PUBLISHED.json: every body job's vector publish wrote its own manifest to the SAME file beside the job folders, so it held the last
job's programs only; masso_send reads that file for whichever job folder it is asked about. The ruling: one file, one entry per job
keyed by the job's tree name, in tree order; masso_send verifies its own job's entry, refuses when the entry is missing or a hash
does not match, and never falls back to another job's entry. One body job keeps today's manifest, field for field.
Guard order: a refusal (a sheet, a picture, a program or a manifest already there with different content) leaves the folder untouched.
Nothing here goes near a Masso: masso_send.published only reads a folder and re-hashes it.
Designs: tests/body_publish_design.py."""
import json
import os
import shutil
import tempfile
import unittest

from test_body_publish_readfirst import _Published, _files, _next_second, _sha
from test_body_route import needs_body_cli


def _but_the_time(m):
    """a manifest without the time of publishing - its own and each job entry's (every entry carries the time it was written)"""
    out = {k: v for k, v in m.items() if k != "published"}
    if isinstance(out.get("jobs"), dict):
        out["jobs"] = [(k, _but_the_time(v)) for k, v in out["jobs"].items()]       # a list: the order of the jobs counts
    return out


def _same_but_the_time(a, b):
    """two manifests equal in everything but the time of publishing"""
    return _but_the_time(a) == _but_the_time(b)


@needs_body_cli
class TwoJobsManifest(_Published):
    DOC, PARTS, NAME = "Pub2", "TWO", "pub2"

    def manifest(self, dest=None):
        with open(os.path.join(dest or self.dest, "PUBLISHED.json"), encoding="utf-8") as f:
            return json.load(f)

    def programs(self, job):
        """the job's program names the way a manifest lists them: sorted by name (publish.py has always written them so)"""
        return sorted(o["file"] for s in self.tree["setups"] if s["job"] == job for o in s["ops"])

    def test_one_published_json_has_an_entry_per_job_in_tree_order(self):
        self.assertIsNone(self.err, repr(self.err))
        man = self.manifest()
        self.assertEqual(list(man.get("jobs") or {}), self.jobs)
        self.assertNotIn("programs", man, "no programs at the top: a reader that knows one job only finds none and refuses")
        self.assertEqual(man["doc"], self.DOC)
        for job in self.jobs:
            e = man["jobs"][job]
            self.assertEqual(e["doc"], job)
            self.assertIn("PASS", e["checks"])
            self.assertEqual([p["file"] for p in e["programs"]], self.programs(job))
            for p in e["programs"]:
                self.assertEqual(p["sha256"], _sha(os.path.join(self.dest, job, p["file"])))

    def test_the_combined_sheets_are_listed_at_the_top_and_each_job_lists_its_own_files(self):
        """Esme 1146: the sheets written once for all the jobs are no one job's - they are named at the top"""
        self.assertIsNone(self.err, repr(self.err))
        man = self.manifest()
        self.assertEqual(man.get("extra"), ["READ FIRST.md", "CUT LIST.md", "HAND WORK.md"])
        for name in man["extra"]:
            self.assertTrue(os.path.exists(os.path.join(self.dest, name)), name)
        for job in self.jobs:
            self.assertEqual(man["jobs"][job]["extra"], [f"{job} - simulated wood.png"])
        self.assertEqual(list(man), ["published", "by", "doc", "checks", "extra", "jobs"])

    def test_masso_send_verifies_each_job_against_its_own_entry(self):
        from cozy import masso_send as MS
        self.assertIsNone(self.err, repr(self.err))
        for job in self.jobs:
            progs, man = MS.published(os.path.join(self.dest, job))
            self.assertEqual([n for n, _, _ in progs], self.programs(job))
            self.assertEqual(man["doc"], job)

    def test_a_tampered_program_is_refused_and_the_other_job_still_verifies(self):
        from cozy import masso_send as MS
        self.assertIsNone(self.err, repr(self.err))
        d = tempfile.mkdtemp(prefix="cozy_pubman_tamper_")
        try:
            copy = os.path.join(d, "published")
            shutil.copytree(self.dest, copy)
            first, second = self.jobs
            with open(os.path.join(copy, first, self.programs(first)[0]), "ab") as f:
                f.write(b"(tampered)\n")
            with self.assertRaises(PermissionError) as cm:
                MS.published(os.path.join(copy, first))
            self.assertIn("changed after it was checked", str(cm.exception))
            progs, _ = MS.published(os.path.join(copy, second))
            self.assertEqual([n for n, _, _ in progs], self.programs(second))
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_a_job_with_no_entry_is_refused_never_given_another_jobs(self):
        from cozy import masso_send as MS
        self.assertIsNone(self.err, repr(self.err))
        d = tempfile.mkdtemp(prefix="cozy_pubman_noentry_")
        try:
            copy = os.path.join(d, "published")
            shutil.copytree(self.dest, copy)
            man = self.manifest(copy)
            first = self.jobs[0]
            self.assertIn(first, man.get("jobs") or {})
            del man["jobs"][first]
            with open(os.path.join(copy, "PUBLISHED.json"), "w", encoding="utf-8") as f:
                json.dump(man, f, indent=1)
            with self.assertRaises(PermissionError) as cm:
                MS.published(os.path.join(copy, first))
            self.assertIn("no entry", str(cm.exception))
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_publishing_the_same_again_keeps_the_manifest_but_for_the_time(self):
        from cozy.cam import workspace as W
        self.assertIsNone(self.err, repr(self.err))
        before, files = self.manifest(), _files(self.dest)
        _next_second()
        W.publish(self.c, self.DOC, self.dest)
        after = self.manifest()
        self.assertTrue(_same_but_the_time(before, after))
        self.assertEqual(list(after["jobs"]), self.jobs)
        for job in self.jobs:
            self.assertTrue(_same_but_the_time(before["jobs"][job], after["jobs"][job]), job)
        self.assertEqual(_files(self.dest), files)

    # ---------------------------------------------------------------- a refusal leaves the folder untouched
    def refused_untouched(self, rel, content=b"something else\n"):
        """a folder holding only `rel` (different content): the publish is refused and the folder is exactly as it was"""
        from cozy.cam import workspace as W
        self.assertIsNone(self.err, repr(self.err))
        dest = tempfile.mkdtemp(prefix="cozy_pubman_other_")
        try:
            p = os.path.join(dest, *rel.split("/"))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.write(content)
            before = sorted(os.path.relpath(os.path.join(r, x), dest).replace(os.sep, "/") for r, ds, fs in os.walk(dest) for x in ds + fs)
            _next_second()
            with self.assertRaises(FileExistsError) as cm:
                W.publish(self.c, self.DOC, dest)
            self.assertIn("exists with DIFFERENT content - not overwritten", str(cm.exception))
            after = sorted(os.path.relpath(os.path.join(r, x), dest).replace(os.sep, "/") for r, ds, fs in os.walk(dest) for x in ds + fs)
            self.assertEqual(after, before, "nothing was written before the refusal")
            with open(p, "rb") as f:
                self.assertEqual(f.read(), content)
        finally:
            shutil.rmtree(dest, ignore_errors=True)

    def test_a_different_sheet_there_refuses_before_anything_is_written(self):
        self.refused_untouched("READ FIRST.md")

    def test_a_different_picture_of_the_last_job_refuses_before_anything_is_written(self):
        self.refused_untouched(f"{self.jobs[-1]} - simulated wood.png")

    def test_a_different_program_of_the_last_job_refuses_before_anything_is_written(self):
        self.refused_untouched(f"{self.jobs[-1]}/{self.programs(self.jobs[-1])[-1]}")

    def test_a_different_hand_work_sheet_refuses_before_anything_is_written(self):
        self.refused_untouched("HAND WORK.md")

    def test_another_designs_manifest_there_refuses_before_anything_is_written(self):
        self.refused_untouched("PUBLISHED.json", json.dumps({"doc": "Another design", "checks": "own audit PASS", "programs": []}).encode())


@needs_body_cli
class OneJobManifest(_Published):
    DOC, PARTS, NAME = "Pub1", "ONE", "pub1"

    def test_a_single_job_keeps_todays_manifest_and_masso_send_reads_it(self):
        """one body job: PUBLISHED.json is the job's vector publish manifest as it always was - the same fields, the sheets and the
        picture in `extra`, no `jobs`"""
        from cozy import masso_send as MS
        self.assertIsNone(self.err, repr(self.err))
        with open(os.path.join(self.dest, "PUBLISHED.json"), encoding="utf-8") as f:
            raw = f.read()
        man = json.loads(raw)
        self.assertEqual(list(man), ["published", "by", "doc", "nc", "programs", "extra", "checks"])
        self.assertEqual(man["doc"], "Pub1 Rail")
        self.assertEqual(man["nc"], os.path.join(self.dest, "Pub1 Rail"))
        self.assertEqual(man["extra"], ["READ FIRST.md", "CUT LIST.md", "Pub1 Rail - simulated wood.png"])
        self.assertEqual(raw, json.dumps(man, indent=1))                 # written the way the vector publish writes it
        progs, m = MS.published(os.path.join(self.dest, "Pub1 Rail"))
        self.assertEqual([n for n, _, _ in progs], [p["file"] for p in man["programs"]])
        self.assertEqual(m["doc"], "Pub1 Rail")


if __name__ == "__main__":
    unittest.main()
