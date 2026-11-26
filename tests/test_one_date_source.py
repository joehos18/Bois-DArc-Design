"""DATE-1b (11-18-2026): ONE date source the whole engine reads.

THE CAUSE (Dory's map at bb7c9f29, and the search here): COZY_JOB_DATE was honoured in one place (the vector plan); everywhere else the
engine read the day itself - cam.date, program and sheet names, packets, pictures, R2 rules, the tool library's stamp, timing and the
cut list - so a pinned or a running date reached some days and not others.
THE RULES:
  * Every DAY the engine reads (MM-DD-YYYY, or a date to count from) comes from cozy.rundate: COZY_JOB_DATE when set, else the run's
    date, else today. No engine module reads the day from the clock itself.
  * Moments are not days: H:M:S stamps on run folders, job ids, "published at" times and lock times keep reading the clock."""
import os
import re
import unittest
from unittest import mock

from common import cleanup, temp_engine
from cozy.core.api import Cozy

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "cozy")
DAY = re.compile(r"""date\.today\(\)|time\.strftime\(\s*['"]%m-%d-%Y['"]\s*\)|time\.strftime\(\s*['"]%Y-%m-%d['"]\s*\)""")


class OneSource(unittest.TestCase):
    def test_no_engine_module_reads_the_day_itself(self):
        found = []
        for d, _, fs in os.walk(ROOT):
            for f in fs:
                if f.endswith(".py"):
                    p = os.path.join(d, f)
                    if os.path.relpath(p, ROOT) == "rundate.py":
                        continue
                    for n, line in enumerate(open(p, encoding="utf-8", errors="replace"), 1):
                        if DAY.search(line) and not line.lstrip().startswith("#"):
                            found.append(f"{os.path.relpath(p, ROOT)}:{n}")
        self.assertEqual(found, [], f"{len(found)} places read the day from the clock themselves")

    def test_the_pin_reaches_the_days_the_engine_writes(self):
        eng, d = temp_engine()
        self.addCleanup(cleanup, d)
        c = Cozy("Rowan", eng)
        with mock.patch.dict(os.environ, {"COZY_JOB_DATE": "10-25-2026"}):
            c.vector_new("Pinned REVIEW ONLY NOT FOR MACHINE", 8, 6, 0.75)          # no date given: the job record's day
            self.assertEqual(c.store.recipe("Pinned REVIEW ONLY NOT FOR MACHINE")["cam"]["date"], "10-25-2026")
            c.vector_add_shape("Pinned REVIEW ONLY NOT FOR MACHINE", "rect", id="b", x0=2, y0=2, x1=6, y1=4)
            c.vector_add_op("Pinned REVIEW ONLY NOT FOR MACHINE", "profile", ["b"], label="Cut")
            t = c.vector_tree("Pinned REVIEW ONLY NOT FOR MACHINE")
            self.assertEqual(t["date"], "10-25-2026")
            self.assertTrue(all(q["file"].startswith("10-25-2026 ") for s in t["setups"] for q in s["programs"]))
            from cozy.post import masso
            self.assertTrue(masso.program_name("Test").startswith("10-25-2026 "))


if __name__ == "__main__":
    unittest.main()
