import common  # noqa: F401
from cozy.io import dxf, svg, pdfvec

import json
import math
from pathlib import Path
import tempfile
import unittest

try:
    import pymupdf
except ImportError:      # Area51 / GOLF_SIM: no pymupdf (no download)
    pymupdf = None

from cozy.io._vec import (
    finish,
    flatten_bulge,
    flatten_cubic,
    flatten_quad,
    join_chains,
)


def _bounds(points):
    return [
        min(point[0] for point in points),
        min(point[1] for point in points),
        max(point[0] for point in points),
        max(point[1] for point in points),
    ]


def _area(points):
    return abs(sum(
        first[0] * second[1] - second[0] * first[1]
        for first, second in zip(points, points[1:] + points[:1])
    )) / 2.0


def _line(layer, x1, y1, x2, y2):
    return [
        (0, "LINE"), (8, layer),
        (10, x1), (20, y1), (11, x2), (21, y2),
    ]


def _segment_distance(point, start, end):
    dx, dy = end[0] - start[0], end[1] - start[1]
    denominator = dx * dx + dy * dy
    if denominator == 0:
        return math.dist(point, start)
    t = max(0.0, min(1.0, (
        (point[0] - start[0]) * dx + (point[1] - start[1]) * dy
    ) / denominator))
    return math.dist(point, [start[0] + t * dx, start[1] + t * dy])


class VectorImportTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)

    def tearDown(self):
        self.temporary.cleanup()

    def write_text(self, name, text):
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        return path

    def write_dxf(self, entities, blocks=(), units=1, name="sample.dxf"):
        header = [] if units is None else [(9, "$INSUNITS"), (70, units)]
        pairs = [
            (0, "SECTION"), (2, "HEADER"), *header, (0, "ENDSEC"),
            (0, "SECTION"), (2, "BLOCKS"), *blocks, (0, "ENDSEC"),
            (0, "SECTION"), (2, "ENTITIES"), *entities, (0, "ENDSEC"),
            (0, "EOF"),
        ]
        return self.write_text(
            name, "".join(f"{code}\n{value}\n" for code, value in pairs)
        )

    def assert_point(self, actual, expected, places=8):
        self.assertAlmostEqual(actual[0], expected[0], places=places)
        self.assertAlmostEqual(actual[1], expected[1], places=places)

    def assert_common(self, result, fmt):
        self.assertEqual(set(result), {
            "source", "format", "units", "paths",
            "bbox", "warnings", "source_units",
        })
        self.assertEqual(result["format"], fmt)
        self.assertEqual(result["units"], "in")
        json.dumps(result, allow_nan=False)
        for path in result["paths"]:
            self.assertEqual(set(path), {"layer", "closed", "pts"})
            self.assertIsInstance(path["closed"], bool)
            self.assertIsInstance(path["layer"], str)
            self.assertGreaterEqual(len(path["pts"]), 2)
            for first, second in zip(path["pts"], path["pts"][1:]):
                self.assertGreater(math.dist(first, second), 1e-12)
            if path["closed"]:
                self.assertGreater(
                    math.dist(path["pts"][0], path["pts"][-1]), 1e-6
                )

    def test_dxf_mm_rectangle_circle_bulge_and_insert(self):
        entities = (
            _line("Rectangle", 0, 0, 100, 0)
            + _line("Rectangle", 100, 50, 100, 0)
            + _line("Rectangle", 0, 50, 100, 50)
            + _line("Rectangle", 0, 0, 0, 50)
            + [
                (0, "CIRCLE"), (8, "Circle"),
                (10, 150), (20, 100), (40, 10),
                (0, "LWPOLYLINE"), (8, "Bulge"), (90, 2), (70, 0),
                (10, 0), (20, 100), (42, 1),
                (10, 20), (20, 100),
                (0, "INSERT"), (8, "Inserted"), (2, "TestBlock"),
                (10, 200), (20, 20), (41, 2), (42, 2), (50, 90),
            ]
        )
        blocks = (
            [(0, "BLOCK"), (2, "TestBlock"), (10, 5), (20, 5)]
            + _line("0", 5, 5, 15, 5)
            + [(0, "ENDBLK")]
        )
        result = dxf.read_dxf(self.write_dxf(entities, blocks, units=4))
        self.assert_common(result, "dxf")
        self.assertEqual(result["source_units"], "mm")
        self.assertEqual(result["warnings"], [])
        self.assertEqual(len(result["paths"]), 4)
        by_layer = {path["layer"]: path for path in result["paths"]}

        rectangle = by_layer["Rectangle"]
        self.assertTrue(rectangle["closed"])
        box = _bounds(rectangle["pts"])
        self.assert_point(box[:2], [0, 0])
        self.assert_point(box[2:], [100 / 25.4, 50 / 25.4])

        circle = by_layer["Circle"]
        self.assertTrue(circle["closed"])
        expected_area = math.pi * (10 / 25.4) ** 2
        self.assertLess(abs(_area(circle["pts"]) / expected_area - 1), 0.005)

        bulge = by_layer["Bulge"]
        self.assertFalse(bulge["closed"])
        self.assertAlmostEqual(
            max(abs(point[1] - 100 / 25.4) for point in bulge["pts"]),
            10 / 25.4,
            places=8,
        )

        inserted = by_layer["Inserted"]
        self.assertFalse(inserted["closed"])
        self.assert_point(inserted["pts"][0], [200 / 25.4, 20 / 25.4])
        self.assert_point(inserted["pts"][-1], [200 / 25.4, 40 / 25.4])

    def test_dxf_legacy_polyline_arc_ocs_and_warnings(self):
        entities = [
            (0, "POLYLINE"), (8, "Legacy"), (70, 1),
            (0, "VERTEX"), (10, 0), (20, 0),
            (0, "VERTEX"), (10, 2), (20, 0),
            (0, "VERTEX"), (10, 2), (20, 1),
            (0, "SEQEND"),
            (0, "ARC"), (8, "Mirrored"),
            (10, 2), (20, 3), (40, 1), (50, 0), (51, 90),
            (210, 0), (220, 0), (230, -1),
            (0, "HATCH"), (0, "HATCH"), (0, "POINT"),
        ]
        result = dxf.read_dxf(self.write_dxf(entities, units=None))
        self.assert_common(result, "dxf")
        self.assertIn("no $INSUNITS - assumed inches", result["warnings"])
        self.assertIn("skipped 2 HATCH", result["warnings"])
        self.assertIn("skipped 1 POINT", result["warnings"])
        by_layer = {path["layer"]: path for path in result["paths"]}
        self.assertTrue(by_layer["Legacy"]["closed"])
        self.assert_point(by_layer["Mirrored"]["pts"][0], [-3, 3])
        self.assert_point(by_layer["Mirrored"]["pts"][-1], [-2, 4])

    def test_dxf_rational_spline_and_fit_points(self):
        entities = [
            (0, "SPLINE"), (8, "Rational"), (70, 4), (71, 2),
            (40, 0), (40, 0), (40, 0), (40, 1), (40, 1), (40, 1),
            (10, 1), (20, 0), (10, 1), (20, 1), (10, 0), (20, 1),
            (41, 1), (41, math.sqrt(0.5)), (41, 1),
            (0, "SPLINE"), (8, "Fit"), (71, 3),
            (11, 10), (21, 0), (11, 11), (21, 1), (11, 12), (21, 0),
        ]
        result = dxf.read_dxf(self.write_dxf(entities), tol=0.001)
        by_layer = {path["layer"]: path for path in result["paths"]}
        points = by_layer["Rational"]["pts"]
        self.assert_point(points[0], [1, 0])
        self.assert_point(points[-1], [0, 1])
        for point in points:
            self.assertAlmostEqual(math.hypot(*point), 1, places=10)
        for first, second in zip(points, points[1:]):
            midpoint = [(a + b) / 2 for a, b in zip(first, second)]
            self.assertLessEqual(1 - math.hypot(*midpoint), 0.001 + 1e-12)
        self.assertEqual(len(by_layer["Fit"]["pts"]), 3)
        self.assertTrue(any("only fit points" in w for w in result["warnings"]))

    def test_dxf_nested_inserts_layers_and_cycle(self):
        blocks = (
            [(0, "BLOCK"), (2, "Inner"), (10, 1), (20, 0)]
            + _line("0", 1, 0, 2, 0)
            + _line("Explicit", 1, 1, 2, 1)
            + [
                (0, "ENDBLK"),
                (0, "BLOCK"), (2, "Outer"), (10, 0), (20, 0),
                (0, "INSERT"), (8, "0"), (2, "Inner"),
                (10, 3), (20, 0),
                (0, "ENDBLK"),
                (0, "BLOCK"), (2, "Loop"),
                (0, "INSERT"), (2, "Loop"),
                (0, "ENDBLK"),
            ]
        )
        entities = [
            (0, "INSERT"), (8, "Inherited"), (2, "Outer"),
            (10, 10), (20, 0), (41, 2), (42, 2),
            (0, "INSERT"), (2, "Loop"),
        ]
        result = dxf.read_dxf(self.write_dxf(entities, blocks))
        by_layer = {path["layer"]: path for path in result["paths"]}
        self.assert_point(by_layer["Inherited"]["pts"][0], [16, 0])
        self.assert_point(by_layer["Inherited"]["pts"][-1], [18, 0])
        self.assert_point(by_layer["Explicit"]["pts"][0], [16, 2])
        self.assertTrue(any("recursive INSERT" in w for w in result["warnings"]))

    def test_svg_inches_y_up_layers_curves_and_arc_error(self):
        path = self.write_text("sample.svg", """
        <svg xmlns="http://www.w3.org/2000/svg"
             xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"
             width="4in" height="2in" viewBox="0 0 400 200">
          <rect x="0" y="0" width="100" height="50"/>
          <g inkscape:label="Letters" transform="translate(10,10)">
            <path d="M20 20 C40 0 60 0 80 20
                     Q100 40 120 20 A20 20 0 0 1 160 20 L160 100 Z"/>
          </g>
          <g id="Arc"><path d="M100 100 A50 50 0 0 1 200 100"/></g>
          <text x="0" y="100">Convert me</text>
        </svg>
        """)
        tolerance = 0.002
        result = svg.read_svg(path, tol=tolerance)
        self.assert_common(result, "svg")
        self.assertEqual(result["source_units"], "in")
        by_layer = {item["layer"]: item for item in result["paths"]}
        self.assertEqual(set(by_layer), {"0", "Letters", "Arc"})
        self.assertTrue(by_layer["0"]["closed"])
        self.assert_point(by_layer["0"]["pts"][0], [0, 2])
        self.assertEqual(_bounds(by_layer["0"]["pts"]), [0, 1.5, 1, 2])
        self.assertTrue(by_layer["Letters"]["closed"])
        self.assert_point(by_layer["Letters"]["pts"][0], [0.3, 1.7])
        self.assertFalse(by_layer["Arc"]["closed"])
        self.assertIn(
            "text not imported - convert to paths", result["warnings"]
        )

        arc = by_layer["Arc"]["pts"]
        center, radius = [1.5, 1.0], 0.5
        for point in arc:
            self.assertAlmostEqual(math.dist(point, center), radius, places=10)
        for first, second in zip(arc, arc[1:]):
            midpoint = [(a + b) / 2 for a, b in zip(first, second)]
            self.assertLessEqual(
                radius - math.dist(midpoint, center), tolerance + 1e-12
            )

    def test_svg_use_nested_svg_hidden_and_transform_order(self):
        path = self.write_text("references.svg", """
        <svg xmlns="http://www.w3.org/2000/svg"
             xmlns:xlink="http://www.w3.org/1999/xlink"
             xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"
             width="2in" height="1in" viewBox="0 0 200 100">
          <defs>
            <path id="segment" d="M0 0 L10 0"/>
            <rect width="9999" height="9999"/>
          </defs>
          <g inkscape:label="Parts" transform="translate(10,20)">
            <use xlink:href="#segment" x="5" y="6" transform="scale(2)"/>
          </g>
          <g style="display: none"><circle cx="0" cy="0" r="500"/></g>
          <svg x="100" y="0" width="100" height="100" viewBox="0 0 10 10">
            <line x1="0" y1="0" x2="10" y2="10"/>
          </svg>
        </svg>
        """)
        result = svg.read_svg(path)
        self.assert_common(result, "svg")
        self.assertEqual(len(result["paths"]), 2)
        by_layer = {item["layer"]: item for item in result["paths"]}
        self.assert_point(by_layer["Parts"]["pts"][0], [0.2, 0.68])
        self.assert_point(by_layer["Parts"]["pts"][-1], [0.4, 0.68])
        self.assert_point(by_layer["0"]["pts"][0], [1, 1])
        self.assert_point(by_layer["0"]["pts"][-1], [2, 0])

    def test_svg_relative_smooth_implicit_and_adjacent_arc_flags(self):
        path = self.write_text("commands.svg", """
        <svg xmlns="http://www.w3.org/2000/svg"
             width="96px" height="96px" viewBox="0 0 96 96">
          <g id="Closed">
            <path d="m 1 1 10 0 h 5 v 10 l -15 0 z"/>
          </g>
          <g id="Smooth">
            <path d="M30 30 c5 -10 10 -10 15 0
                     s10 10 15 0 q5 -5 10 0 t10 0 a5 5 0 0110 0"/>
          </g>
        </svg>
        """)
        result = svg.read_svg(path)
        self.assertEqual(result["warnings"], [])
        by_layer = {item["layer"]: item for item in result["paths"]}
        self.assertTrue(by_layer["Closed"]["closed"])
        self.assertFalse(by_layer["Smooth"]["closed"])
        self.assert_point(by_layer["Smooth"]["pts"][-1], [90 / 96, 66 / 96])

    def test_svg_rounded_rect_ellipse_polygon_and_missing_dimensions(self):
        path = self.write_text("shapes.svg", """
        <svg xmlns="http://www.w3.org/2000/svg" viewBox="10 20 192 96">
          <g id="Rounded"><rect x="10" y="20" width="96" height="48" rx="12"/></g>
          <g id="Ellipse"><ellipse cx="150" cy="60" rx="20" ry="10"/></g>
          <g id="Polygon"><polygon points="150,90 160,90 155,100"/></g>
          <g id="Polyline"><polyline points="20,90 30,90 40,100"/></g>
          <unrecognized/>
        </svg>
        """)
        result = svg.read_svg(path)
        self.assert_common(result, "svg")
        by_layer = {item["layer"]: item for item in result["paths"]}
        self.assertTrue(by_layer["Rounded"]["closed"])
        self.assertTrue(by_layer["Ellipse"]["closed"])
        self.assertTrue(by_layer["Polygon"]["closed"])
        self.assertFalse(by_layer["Polyline"]["closed"])
        box = _bounds(by_layer["Rounded"]["pts"])
        self.assert_point(box[:2], [0, 0.5])
        self.assert_point(box[2:], [1, 1])
        self.assertIn(
            "no width/height - assumed 96 user units per inch",
            result["warnings"],
        )
        self.assertIn("skipped 1 unrecognized", result["warnings"])

    @unittest.skipIf(pymupdf is None, "no pymupdf on this machine")
    def test_pdf_generated_rectangle_circle_and_line(self):
        path = self.root / "vectors.pdf"
        with pymupdf.open() as document:
            page = document.new_page(width=288, height=144)
            page.draw_rect(pymupdf.Rect(0, 0, 72, 36))
            page.draw_circle(pymupdf.Point(144, 72), 18)
            page.draw_line(pymupdf.Point(216, 100), pymupdf.Point(252, 100))
            document.save(path)

        result = pdfvec.read_pdf(path, tol=0.0005)      # Rowan: at tol 0.002 an r 1/4 circle may lose up to 1 % of its area (4/3 s/r)
        self.assert_common(result, "pdf")
        self.assertEqual(result["source_units"], "pt")
        self.assertEqual(len(result["paths"]), 3)

        rectangle = next(
            item for item in result["paths"]
            if item["closed"] and len(item["pts"]) == 4
        )
        box = _bounds(rectangle["pts"])
        self.assert_point(box[:2], [0, 1.5])
        self.assert_point(box[2:], [1, 2])

        circle = next(
            item for item in result["paths"]
            if item["closed"] and len(item["pts"]) > 4
        )
        expected = math.pi * 0.25 ** 2
        self.assertLess(abs(_area(circle["pts"]) / expected - 1), 0.005)

        line = next(item for item in result["paths"] if not item["closed"])
        self.assert_point(line["pts"][0], [3, 44 / 72])
        self.assert_point(line["pts"][-1], [3.5, 44 / 72])

    def test_joining_layers_near_endpoints_and_normalization(self):
        paths = [
            {"layer": "A", "closed": False, "pts": [[0, 0], [1, 0]]},
            {"layer": "A", "closed": False, "pts": [[2, 0], [1.0005, 0]]},
            {"layer": "B", "closed": False, "pts": [[2, 0], [3, 0]]},
            {"layer": "A", "closed": False, "pts": [[8, 8], [8, 8]]},
        ]
        result = finish(join_chains(paths, 0.001), "test", "svg", [], "px")
        self.assert_common(result, "svg")
        self.assertEqual(len(result["paths"]), 2)
        chain = next(item for item in result["paths"] if item["layer"] == "A")
        self.assertEqual({tuple(chain["pts"][0]), tuple(chain["pts"][-1])},
                         {(0, 0), (2, 0)})

        closed = finish([{
            "layer": "A", "closed": False,
            "pts": [[0, 0], [1, 0], [1, 1], [0, 0.0000005]],
        }], "test", "svg", [], "px")
        self.assertTrue(closed["paths"][0]["closed"])
        self.assertEqual(len(closed["paths"][0]["pts"]), 3)

    def test_bezier_flattening_error_and_negative_bulge(self):
        tol = 0.001
        cubic_controls = [[0, 0], [0, 3], [3, -3], [3, 0]]
        quad_controls = [[0, 0], [1, 3], [3, 0]]
        cases = [
            (cubic_controls, flatten_cubic(*cubic_controls, tol)),
            (quad_controls, flatten_quad(*quad_controls, tol)),
        ]
        for controls, polyline in cases:
            for index in range(1001):
                t = index / 1000
                level = [list(point) for point in controls]
                while len(level) > 1:
                    level = [
                        [(1 - t) * a + t * b for a, b in zip(first, second)]
                        for first, second in zip(level, level[1:])
                    ]
                error = min(
                    _segment_distance(level[0], first, second)
                    for first, second in zip(polyline, polyline[1:])
                )
                self.assertLessEqual(error, tol + 1e-12)

        bulge = flatten_bulge([0, 0], [2, 0], -1, tol)
        self.assertAlmostEqual(max(point[1] for point in bulge), 1, places=10)

    def test_unreadable_and_binary_files(self):
        for reader in (dxf.read_dxf, svg.read_svg, pdfvec.read_pdf):
            with self.subTest(reader=reader.__name__):
                with self.assertRaises(ValueError):
                    reader(self.root / "does-not-exist")

        binary = self.root / "binary.dxf"
        binary.write_bytes(b"AutoCAD Binary DXF\r\n\x1a\x00")
        with self.assertRaisesRegex(ValueError, "binary DXF: save as ASCII"):
            dxf.read_dxf(binary)

    def test_empty_drawing(self):
        result = dxf.read_dxf(self.write_dxf([]))
        self.assertEqual(result["paths"], [])
        self.assertEqual(result["bbox"], [0.0, 0.0, 0.0, 0.0])


if __name__ == "__main__":
    unittest.main()
