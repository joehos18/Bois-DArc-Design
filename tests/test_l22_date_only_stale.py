"""L22 (Rowan review): a program made yesterday, with nothing changed but the job date, says so instead of "the vectors, the stock
or a choice changed". The light stays yellow (STALE) either way: only the reason changes. Wording is a PLACEHOLDER for Joe's
naming pass. Red/green pending: Windows gate (shapely)."""
import unittest

import common  # noqa: F401  (puts the repo on sys.path, as every test here)
from cozy.vector import workspace as W

OLD = "STALE - the vectors, the stock or a choice changed since it was generated"


def job(date, stock=(0.0, 0.0, 12.0, 8.0, 0.75)):
    setup = {"date": date, "job": "L22 Sign", "stock": list(stock), "keepouts": []}
    p = {"id": "S1/1", "kind": "profile", "file": "11-01-2026 L22 Sign Profile.nc", "tool": "endmill_250", "eff": {"depth": 0.25},
         "geo": "g", "prov": "p"}
    return setup, p


class DateOnlyStale(unittest.TestCase):
    def test_only_the_date_moved_says_so(self):
        then, p = job("10-31-2026")
        rec = {"inputs_hash": W._inputs_hash(then, p), "time": "2026-10-31 23:50:00"}
        now, _ = job("11-01-2026")
        self.assertNotEqual(W._inputs_hash(now, p), rec["inputs_hash"])
        self.assertEqual(W._stale_why(now, p, rec),
                         "STALE - [PLACEHOLDER L22: Joe names this] only the job date changed (10-31-2026 -> 11-01-2026) since it was generated")

    def test_a_real_change_keeps_the_old_reason(self):
        then, p = job("10-31-2026")
        rec = {"inputs_hash": W._inputs_hash(then, p), "time": "2026-10-31 23:50:00"}
        now, _ = job("11-01-2026", stock=(0.0, 0.0, 12.0, 8.0, 1.0))         # the stock changed too
        self.assertEqual(W._stale_why(now, p, rec), OLD)

    def test_a_record_without_its_day_keeps_the_old_reason(self):
        then, p = job("10-31-2026")
        now, _ = job("11-01-2026")
        self.assertEqual(W._stale_why(now, p, {"inputs_hash": W._inputs_hash(then, p)}), OLD)


if __name__ == "__main__":
    unittest.main()
