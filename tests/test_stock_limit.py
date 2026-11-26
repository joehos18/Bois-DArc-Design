"""Stock thickness limit for a flat vector job: 1/16 .. 10 in (Joe 11-03 11:56: 'Max stock thickness is 10"')."""
import unittest

from cozy.vector import job as J


class StockLimit(unittest.TestCase):
    def test_ten_inches_is_a_job(self):
        self.assertEqual(J.new_recipe("Deep", 12, 12, 10.0)["stock"]["t"], 10.0)
        self.assertEqual(J.new_recipe("Bowl", 12, 12, 6.0)["stock"]["t"], 6.0)
        self.assertEqual(J.new_recipe("Thin", 12, 12, 0.0625)["stock"]["t"], 0.0625)

    def test_just_over_ten_and_under_a_sixteenth_are_refused(self):
        for t in (10.0001, 0.0624):
            with self.assertRaises(ValueError) as e:
                J.new_recipe("Over", 12, 12, t)
            self.assertEqual(str(e.exception), f"stock thickness {t} in is outside 1/16 .. 10 in")


if __name__ == "__main__":
    unittest.main()
