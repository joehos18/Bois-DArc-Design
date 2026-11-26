"""L19 (Rowan 10-29, ruling a + the Flat Layout skip): Send on the SianB box makes 5 jobs - the plain Bottom (named route, no cuts of
its own) gets a flat profile Cutout job like a body part's; Flat Layout then skips every part Send made a job for and says so. The
fixture is the real "Grok SianB Box copy 10-29" project (export + its body analysis, cam/ left out)."""
import os
import shutil
import unittest

from common import cleanup, temp_engine
from cozy.cam import body_jobs as BJ
from cozy.core.api import Cozy

DOC = "Grok SianB Box copy 10-29"
FX = os.path.join(os.path.dirname(__file__), "fixtures", "l19_box", DOC)


def _box():
    eng, d = temp_engine()
    shutil.copytree(FX, os.path.join(d, DOC))
    return Cozy("Rowan", eng), d


class SendThenFlatLayout(unittest.TestCase):
    def test_send_gives_five_jobs_and_the_bottom_a_tabbed_cutout(self):
        c, d = _box()
        try:
            BJ.sync(c, DOC, log=lambda *a: None)
            idx = BJ.index(c, DOC)
            self.assertEqual(sorted(idx["parts"]), ["Back", "Bottom", "Front", "Side_L", "Side_R"])
            self.assertEqual(len(idx["jobs"]), 5)
            self.assertEqual(idx["parts"]["Bottom"]["route"], "named")
            jd = idx["parts"]["Bottom"]["jobs"][0]
            t = c.vector_tree(jd)
            progs = [p for s in t["setups"] for p in s["programs"]]
            cut = [p for p in progs if p["label"] == "Cutout"]
            self.assertEqual(len(cut), 1)
            self.assertGreater(cut[0]["settings"]["tabs"], 0)                   # held by tabs, like the body parts' cut-outs
            self.assertAlmostEqual(cut[0]["settings"]["depth"], 0.25 + 0.035, 6)    # through + 0.035
        finally:
            cleanup(d)

    def test_flat_layout_on_the_sent_box_skips_what_send_made(self):
        c, d = _box()
        try:
            BJ.sync(c, DOC, log=lambda *a: None)
            lay = c.flat_layout(DOC, date="10-29-2026")
            self.assertEqual(lay["jobs"], [])
            self.assertEqual(lay["skipped"], ["Front", "Back", "Side L", "Side R", "Bottom"])
            self.assertIn("skipped: Front, Back, Side L, Side R, Bottom - Send made their jobs", lay["note"])
        finally:
            cleanup(d)

    def test_flat_layout_before_send_is_unchanged(self):
        c, d = _box()
        try:
            lay = c.flat_layout(DOC, date="10-29-2026")
            self.assertEqual(len(lay["jobs"]), 2)
            self.assertNotIn("skipped", lay)
            self.assertNotIn("Send made", lay["note"])
        finally:
            cleanup(d)


class SharedFixture(unittest.TestCase):
    def test_l19_plain_part_fixture_matches_rust(self):
        import json
        with open(os.path.join(os.path.dirname(__file__), "fixtures", "l19_plain_part.json"), encoding="utf-8") as f:
            fx = json.load(f)
        for case in fx["cases"]:
            self.assertEqual(BJ.plain_part(case["definition"]), case["plain"], case["name"])


if __name__ == "__main__":
    unittest.main()