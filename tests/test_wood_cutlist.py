"""Red->green tests for the fractional cut-list / board-feet engine (W01).

Run: python -m unittest tests.test_wood_cutlist -v
"""
import unittest

from cozy.wood.cutlist import (
    Part, cut_list, to_fraction, GRAIN_LENGTH, GRAIN_WIDTH,
)


def table():
    return [
        Part("top", 48, 30, 1.5, qty=1, species="red oak"),
        Part("leg", 29, 1.5, 1.5, qty=4, species="red oak"),
        Part("apron long", 42, 4, 0.75, qty=2, species="red oak"),
        Part("apron short", 21, 4, 0.75, qty=2, species="red oak"),
    ]


def chair():
    return [
        Part("leg", 17, 1.5, 1.5, qty=4, species="walnut"),
        Part("seat", 18, 17, 0.75, qty=1, species="walnut"),
        Part("stretcher front", 16, 1.5, 0.75, qty=1, species="walnut"),
        Part("stretcher side", 15, 1.5, 0.75, qty=2, species="walnut"),
        Part("back rail", 16, 3, 0.75, qty=1, species="walnut"),
        Part("slat", 2, 14, 0.5, qty=3, species="walnut"),
    ]


def cabinet():
    return [
        Part("side", 30, 24, 0.75, qty=2, species="ply", sheet=True),
        Part("top", 24, 36, 0.75, qty=1, species="ply", sheet=True),
        Part("bottom", 24, 36, 0.75, qty=1, species="ply", sheet=True),
        Part("back", 30, 36, 0.25, qty=1, species="ply", sheet=True),
        Part("shelf", 22.5, 34, 0.75, qty=2, species="ply", sheet=True),
    ]


class Fractions(unittest.TestCase):
    def test_known_fractions(self):
        self.assertEqual(to_fraction(0.75), "3/4")
        self.assertEqual(to_fraction(1.5), "1 1/2")
        self.assertEqual(to_fraction(2), "2")
        self.assertEqual(to_fraction(0.0625), "1/16")
        self.assertEqual(to_fraction(3.25), "3 1/4")
        self.assertEqual(to_fraction(0.03125, denom=32), "1/32")

    def test_never_a_decimal(self):
        for v in (0.0625, 0.09375, 0.125, 1.234, 48.0, 22.5):
            self.assertNotIn(".", to_fraction(v, denom=32), f"{v} produced a decimal")


class Assemblies(unittest.TestCase):
    def _no_decimals(self, res):
        for r in res["rows"]:
            for k in ("length", "width", "thickness"):
                self.assertNotIn(".", r.as_dict()[k],
                                 f'{r.name} {k}={r.as_dict()[k]} is a decimal')

    def test_table(self):
        res = cut_list(table())
        self._no_decimals(res)
        row = {r.name: r for r in res["rows"]}
        self.assertEqual(row["top"].length, "48")
        self.assertEqual(row["top"].thickness, "1 1/2")
        self.assertEqual(row["leg"].length, "29")
        self.assertAlmostEqual(res["net_board_feet"], 19.4375, places=3)
        self.assertAlmostEqual(res["total_board_feet"], 22.3531, places=3)
        self.assertEqual(res["sheet_count"], 0)

    def test_chair(self):
        res = cut_list(chair())
        self._no_decimals(res)
        self.assertAlmostEqual(res["net_board_feet"], 3.5573, places=3)

    def test_cabinet_sheets(self):
        res = cut_list(cabinet())
        self._no_decimals(res)
        self.assertEqual(res["sheet_count"], 2)
        # waste allowance is 15% of net
        self.assertAlmostEqual(res["waste_board_feet"], res["net_board_feet"] * 0.15, places=3)

    def test_grain_and_species(self):
        res = cut_list([Part("rail", 20, 2, 0.75, qty=1, species="maple", grain=GRAIN_WIDTH)])
        r = res["rows"][0]
        self.assertEqual(r.grain, GRAIN_WIDTH)
        self.assertEqual(r.species, "maple")

    def test_html_shop_sheet(self):
        res = cut_list(table())
        h = res["html"]
        self.assertIn("Our Cozy Shop", h)
        self.assertIn("<!doctype html>", h.lower())
        self.assertNotIn("1.500", h)  # dimension columns stay fractional


if __name__ == "__main__":
    unittest.main()
