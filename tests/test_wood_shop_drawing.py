"""W02 tests: the 2D shop-drawing SVG exporter (cozy.wood.shop_drawing).

Standalone: no engine imports, no store, no network. Verifies valid SVG,
fractional labels and zero decimal-only dimensions, three views, grain arrows,
joinery callouts and the Our Cozy Shop title block.
"""
import re
import unittest
import xml.etree.ElementTree as ET

from cozy.wood import shop_drawing as sd

DECIMAL = re.compile(r"\d+\.\d+")
SVG_NS = "{http://www.w3.org/2000/svg}"


def _root(svg):
    return ET.fromstring(svg)


def _texts(svg):
    root = _root(svg)
    return [e.text or "" for e in root.iter() if e.tag.endswith("text")]


def _rects(svg):
    root = _root(svg)
    out = []
    for e in root.iter():
        if e.tag.endswith("rect"):
            out.append((float(e.get("x")), float(e.get("y")),
                        float(e.get("width")), float(e.get("height")),
                        e.get("class")))
    return out


def _stool():
    return sd.Part("Stool leg", 17.0, 1.5, 1.5, grain="length",
                   joinery=["1/2\" mortise x2"], qty=4, species="pine")


class TestFraction(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(sd.to_fraction(1.5), "1 1/2")
        self.assertEqual(sd.to_fraction(0.75), "3/4")
        self.assertEqual(sd.to_fraction(12.0), "12")
        self.assertEqual(sd.to_fraction(0.0625), "1/16")
        self.assertEqual(sd.to_fraction(0.03125, denom=32), "1/32")

    def test_never_a_decimal(self):
        for v in [0.5, 1.25, 2.0625, 3.0, 0.9, 12.7, 1.0 / 3.0]:
            for d in (16, 32):
                self.assertNotIn(".", sd.to_fraction(v, d), "value {}".format(v))

    def test_bad_denom(self):
        with self.assertRaises(ValueError):
            sd.to_fraction(1.0, denom=8)

    def test_dim_label_has_inch_mark(self):
        self.assertTrue(sd.dim_label(2.5).endswith('"'))
        self.assertNotIn(".", sd.dim_label(2.5))


class TestSheet(unittest.TestCase):
    def test_svg_is_wellformed(self):
        root = _root(sd.build_svg(_stool()))
        self.assertEqual(root.tag, SVG_NS + "svg")

    def test_letter_size(self):
        root = _root(sd.build_svg(_stool(), sheet="letter"))
        self.assertEqual(root.get("width"), "8.5in")
        self.assertEqual(root.get("height"), "11in")
        self.assertEqual(root.get("viewBox"), "0 0 612 792")

    def test_tabloid_size(self):
        root = _root(sd.build_svg(_stool(), sheet="tabloid"))
        self.assertEqual(root.get("width"), "11in")
        self.assertEqual(root.get("height"), "17in")

    def test_bad_sheet_raises(self):
        with self.assertRaises(ValueError):
            sd.build_svg(_stool(), sheet="a4")

    def test_empty_raises(self):
        with self.assertRaises(ValueError):
            sd.build_svg([])

    def test_three_views_labelled(self):
        t = _texts(sd.build_svg(_stool()))
        for lbl in ("TOP", "FRONT", "SIDE"):
            self.assertIn(lbl, t, "missing {} view".format(lbl))

    def test_no_decimal_dimensions(self):
        for s in _texts(sd.build_svg(_stool())):
            self.assertIsNone(DECIMAL.search(s),
                              "decimal-only dimension label: {!r}".format(s))

    def test_fractional_labels_present(self):
        t = _texts(sd.build_svg(_stool()))
        self.assertTrue(any("/" in s for s in t),
                        "no fractional dimension label found")

    def test_grain_arrow_present(self):
        svg = sd.build_svg(_stool())
        root = _root(svg)
        polys = [e for e in root.iter() if e.tag.endswith("polygon")
                 and "grain" in (e.get("class") or "")]
        self.assertTrue(polys, "no grain arrow polygon")
        self.assertIn("GRAIN", _texts(svg))

    def test_grain_width_axis(self):
        p = sd.Part("Rail", 24.0, 3.0, 0.75, grain="width")
        self.assertIn("GRAIN", _texts(sd.build_svg(p)))

    def test_joinery_callouts(self):
        t = _texts(sd.build_svg(_stool()))
        self.assertIn("JOINERY CALLOUTS", t)
        self.assertTrue(any("mortise x2" in s for s in t), "joinery text missing")
        self.assertIn("1", t)  # the callout number

    def test_title_block(self):
        t = _texts(sd.build_svg(_stool(), title="Shop stool"))
        self.assertIn("OUR COZY SHOP", t)
        self.assertIn("Shop stool", t)
        self.assertTrue(any("SHEET: LETTER" in s for s in t))

    def test_assembly_two_parts(self):
        a = sd.Part("Top", 24.0, 12.0, 1.5, joinery=["biscuit x4"])
        b = sd.Part("Leg", 30.0, 2.0, 2.0, joinery=["dado 3/4\""])
        svg = sd.build_svg([a, b])
        t = _texts(svg)
        self.assertEqual(t.count("TOP"), 2)
        self.assertEqual(t.count("FRONT"), 2)
        self.assertEqual(t.count("SIDE"), 2)
        outlines = [r for r in _rects(svg) if r[4] == "outline"]
        self.assertGreaterEqual(len(outlines), 7)  # border + 3 views x 2 parts

    def test_fits_within_page(self):
        svg = sd.build_svg(_stool(), sheet="letter")
        root = _root(svg)
        W = float(root.get("viewBox").split()[2])
        H = float(root.get("viewBox").split()[3])
        for (x, y, w, h, cls) in _rects(svg):
            self.assertGreaterEqual(x, 0.0)
            self.assertGreaterEqual(y, 0.0)
            self.assertLessEqual(x + w, W + 0.01, "rect past right edge")
            self.assertLessEqual(y + h, H + 0.01, "rect past bottom edge")


if __name__ == "__main__":
    unittest.main()
