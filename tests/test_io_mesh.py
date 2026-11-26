import common  # noqa: F401

from cozy.io import detect, gcode, mesh_out, raster, table

from pathlib import Path
import tempfile
import unittest
import zipfile
from xml.etree import ElementTree as ET

import numpy as np
from PIL import Image
import trimesh


VERTICES = np.array(
    [
        [0, 0, 0],
        [1, 0, 0],
        [1, 1, 0],
        [0, 1, 0],
        [0, 0, 1],
        [1, 0, 1],
        [1, 1, 1],
        [0, 1, 1],
    ],
    dtype=float,
)
FACES = np.array(
    [
        [0, 2, 1], [0, 3, 2],
        [4, 5, 6], [4, 6, 7],
        [0, 1, 5], [0, 5, 4],
        [1, 2, 6], [1, 6, 5],
        [2, 3, 7], [2, 7, 6],
        [3, 0, 4], [3, 4, 7],
    ],
    dtype=int,
)


def make_pdf(path):
    try:
        import pymupdf as fitz
    except ImportError:
        try:
            fitz = None  # optional AGPL backend omitted
        except ImportError:
            fitz = None

    if fitz is not None:
        document = fitz.open()
        try:
            document.new_page(width=72, height=72)
            document.save(str(path))
        finally:
            document.close()
        return

    # Keep the suite runnable when optional-pdf-backend is not installed.
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 72 72] "
        b"/Resources << >> /Contents 4 0 R >>",
        b"<< /Length 0 >>\nstream\nendstream",
    ]
    content = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, 1):
        offsets.append(len(content))
        content.extend(f"{index} 0 obj\n".encode("ascii"))
        content.extend(obj + b"\nendobj\n")
    xref = len(content)
    content.extend(b"xref\n0 5\n0000000000 65535 f \n")
    for offset in offsets[1:]:
        content.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    content.extend(
        f"trailer\n<< /Size 5 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("ascii")
    )
    path.write_bytes(content)


def make_xlsx(path):
    namespace = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    content_types = """<?xml version="1.0"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/xl/workbook.xml"
    ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
  <Override PartName="/xl/sharedStrings.xml"
    ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>
  <Override PartName="/xl/worksheets/sheet1.xml"
    ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
</Types>"""
    workbook = f"""<workbook xmlns="{namespace}"
xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <sheets><sheet name="Parts" sheetId="1" r:id="rId1"/></sheets>
</workbook>"""
    strings = f"""<sst xmlns="{namespace}" count="3" uniqueCount="3">
  <si><t>name</t></si>
  <si><r><t>Oak </t></r><r><t>panel</t></r></si>
  <si><t>notes</t></si>
</sst>"""
    sheet = f"""<worksheet xmlns="{namespace}">
  <sheetData>
    <row r="1">
      <c r="A1" t="s"><v>0</v></c>
      <c r="B1" t="inlineStr"><is><t>count</t></is></c>
      <c r="C1" t="s"><v>2</v></c>
    </row>
    <row r="2">
      <c r="A2" t="s"><v>1</v></c>
      <c r="B2"><v>2.5</v></c>
      <c r="C2" t="inlineStr"><is><t>first</t></is></c>
    </row>
    <row r="3">
      <c r="A3" t="inlineStr"><is><t>Walnut</t></is></c>
      <c r="C3" t="inlineStr"><is><t>third column</t></is></c>
    </row>
  </sheetData>
</worksheet>"""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/sharedStrings.xml", strings)
        archive.writestr("xl/worksheets/sheet1.xml", sheet)


class TestMeshIO(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_stl_binary_and_ascii(self):
        for binary in (True, False):
            with self.subTest(binary=binary):
                path = self.root / f"cube_{binary}.stl"
                result = mesh_out.write_stl(path, VERTICES, FACES, binary=binary)
                self.assertEqual(result["path"], str(path))
                self.assertEqual(result["triangles"], 12)
                self.assertEqual(result["bytes"], path.stat().st_size)
                self.assertEqual(result["bbox"], [0, 0, 0, 1, 1, 1])
                if binary:
                    self.assertEqual(path.stat().st_size, 84 + 50 * 12)

                loaded = trimesh.load(str(path), force="mesh")
                self.assertTrue(loaded.is_watertight)
                self.assertTrue(loaded.is_winding_consistent)
                self.assertAlmostEqual(loaded.volume, 1.0)

                result = mesh_out.read_mesh(path)
                self.assertEqual(result["units_guess"], "inches")
                self.assertTrue(result["watertight"])
                self.assertEqual(result["triangles"], 12)

    def test_3mf(self):
        path = self.root / "cube.3mf"
        result = mesh_out.write_3mf(
            path, VERTICES, FACES, name="Oak & walnut", color="#12AB34"
        )
        self.assertEqual(result["triangles"], 12)
        self.assertEqual(result["bytes"], path.stat().st_size)
        namespace = {"m": mesh_out.CORE_NS}
        with zipfile.ZipFile(path) as archive:
            self.assertEqual(
                set(archive.namelist()),
                {"[Content_Types].xml", "_rels/.rels", "3D/3dmodel.model"},
            )
            xml = archive.read("3D/3dmodel.model")
            self.assertIn(b'unit="inch"', xml)
            model = ET.fromstring(xml)

        vertices = model.findall(".//m:vertices/m:vertex", namespace)
        triangles = model.findall(".//m:triangles/m:triangle", namespace)
        self.assertEqual(len(vertices), 8)
        self.assertEqual(len(triangles), 12)
        material = model.find(".//m:basematerials/m:base", namespace)
        self.assertEqual(material.get("displaycolor"), "#12AB34FF")

        # Only dependency/importer availability permits the XML fallback.
        try:
            import lxml.etree  # noqa: F401
            import networkx  # noqa: F401
        except ImportError:
            return
        if "3mf" not in trimesh.available_formats():
            return
        try:
            loaded = mesh_out.read_mesh(path)
        except (ImportError, ModuleNotFoundError):
            return

        mesh = trimesh.Trimesh(
            loaded["vertices"], loaded["faces"], process=False
        )
        self.assertTrue(mesh.is_watertight)
        self.assertAlmostEqual(mesh.volume, 1.0)

    def test_heightmap_volume_and_winding(self):
        z = np.random.default_rng(42).random((20, 30))
        resolution = 0.125
        base = 0.25
        vertices, faces = mesh_out.heightmap_to_mesh(z, resolution, base)
        mesh = trimesh.Trimesh(vertices, faces, process=False)
        self.assertTrue(mesh.is_watertight)
        self.assertTrue(mesh.is_winding_consistent)
        self.assertGreater(mesh.volume, 0)

        a = z[:-1, :-1]
        b = z[:-1, 1:]
        c = z[1:, :-1]
        d = z[1:, 1:]
        cell_heights = (a + b + c + d) / 4
        expected = float(np.sum(cell_heights + base) * resolution**2)
        self.assertLess(abs(mesh.volume - expected) / expected, 0.01)

        # Exact integral of the two linear triangles in every cell.
        exact = float(
            np.sum((2 * a + b + c + 2 * d) / 6 + base) * resolution**2
        )
        self.assertAlmostEqual(mesh.volume, exact, places=10)
        np.testing.assert_allclose(
            mesh.bounds,
            [[0, 0, -base], [29 * resolution, 19 * resolution, z.max()]],
        )

    def test_negative_heightmap_bottom(self):
        z = np.full((3, 4), -0.5)
        vertices, faces = mesh_out.heightmap_to_mesh(z, 0.25, 0.2)
        mesh = trimesh.Trimesh(vertices, faces, process=False)
        self.assertTrue(mesh.is_watertight)
        self.assertTrue(mesh.is_winding_consistent)
        self.assertAlmostEqual(mesh.bounds[0, 2], -0.7)
        self.assertAlmostEqual(mesh.volume, 3 * 2 * 0.25**2 * 0.2)

    def test_mesh_units_guess(self):
        path = self.root / "large.stl"
        mesh_out.write_stl(path, VERTICES * 201, FACES)
        result = mesh_out.read_mesh(path)
        self.assertEqual(result["units_guess"], "mm")
        self.assertTrue(result["warnings"])

    def test_invalid_mesh_inputs(self):
        with self.assertRaises(ValueError):
            mesh_out.write_stl(self.root / "bad.stl", VERTICES, [[0, 1, 99]])
        with self.assertRaises(ValueError):
            mesh_out.heightmap_to_mesh(np.zeros((2, 2)), 1)
        with self.assertRaises(ValueError):
            mesh_out.heightmap_to_mesh(np.ones((2, 2)), 0)


class TestOtherReaders(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_detect(self):
        Image.new("RGB", (3, 2), "white").save(self.root / "eight.png")
        Image.fromarray(
            np.array([[0, 40000], [65535, 12345]], dtype=np.uint16)
        ).save(self.root / "sixteen.png")
        (self.root / "tiny.dxf").write_text(
            "0\nSECTION\n2\nENTITIES\n0\nENDSEC\n0\nEOF\n", encoding="ascii"
        )
        (self.root / "tiny.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>',
            encoding="utf-8",
        )
        make_pdf(self.root / "tiny.pdf")
        (self.root / "compatible.ai").write_bytes(
            (self.root / "tiny.pdf").read_bytes()
        )
        (self.root / "legacy.ai").write_bytes(b"%!PS-Adobe-3.0\n")
        (self.root / "closed.rlf").write_bytes(b"opaque")
        (self.root / "program.nc").write_text("G20\nG0 X1\n", encoding="ascii")
        (self.root / "parts.csv").write_text("name,count\nleg,4\n", encoding="utf-8")
        mesh_out.write_stl(self.root / "cube.stl", VERTICES, FACES)

        cases = [
            ("eight.png", "picture", "io.raster.read_picture"),
            ("sixteen.png", "heightmap", "io.raster.read_picture"),
            ("tiny.dxf", "vector", "io.dxf.read_dxf"),
            ("tiny.svg", "vector", "io.svg.read_svg"),
            ("tiny.pdf", "vector", "io.pdfvec.read_pdf"),
            ("compatible.ai", "vector", "io.pdfvec.read_pdf"),
            ("legacy.ai", "vector", "save as PDF-compatible AI or SVG"),
            ("closed.rlf", "closed", "export from its own app"),
            ("program.nc", "gcode", "io.gcode.read_gcode"),
            ("parts.csv", "table", "io.table.read_table"),
            ("cube.stl", "mesh", "io.mesh_out.read_mesh"),
        ]
        for filename, kind, route in cases:
            with self.subTest(filename=filename):
                result = detect.detect(self.root / filename)
                self.assertEqual(result["kind"], kind)
                self.assertEqual(result["route"], route)

        disguised = self.root / "actually_png.dat"
        disguised.write_bytes((self.root / "eight.png").read_bytes())
        result = detect.detect(disguised)
        self.assertEqual(result["format"], "png")
        self.assertEqual(result["kind"], "picture")

        unknown = self.root / "unknown.bin"
        unknown.write_bytes(b"\x13\x17opaque")
        self.assertEqual(detect.detect(unknown)["kind"], "unknown")
        self.assertIsNone(detect.detect(unknown)["route"])

    def test_picture_precision(self):
        values = np.array([[0, 40000], [65535, 12345]], dtype=np.uint16)
        for extension in ("png", "tif"):
            with self.subTest(extension=extension):
                path = self.root / f"precise.{extension}"
                Image.fromarray(values).save(path)
                result = raster.read_picture(path)
                self.assertEqual(result["width_px"], 2)
                self.assertEqual(result["height_px"], 2)
                self.assertEqual(result["bits"], 16)
                self.assertTrue(np.issubdtype(result["array"].dtype, np.floating))
                np.testing.assert_allclose(
                    result["array"], values.astype(float) / 65535, atol=1e-12
                )
                self.assertAlmostEqual(result["array"][0, 1], 40000 / 65535)

    def test_picture_orientation_and_resampling(self):
        path = self.root / "orientation.png"
        Image.fromarray(
            np.array([[255, 0], [0, 0]], dtype=np.uint8)
        ).save(path)
        result = raster.picture_to_heightmap(path, width_in=2, depth_in=0.5)
        self.assertEqual(result["res_in"], 1)
        self.assertEqual(result["height_in"], 2)
        np.testing.assert_allclose(result["z"], [[0, 0], [0.5, 0]])

        inverted = raster.picture_to_heightmap(path, 2, 0.5, invert=True)
        np.testing.assert_allclose(inverted["z"], 0.5 - result["z"])

        resized = raster.picture_to_heightmap(path, 2, 0.5, res_in=0.5)
        self.assertEqual(resized["z"].shape, (4, 4))
        self.assertGreater(resized["z"][-1, 0], resized["z"][0, 0])

    def test_rgb_picture(self):
        path = self.root / "rgb.png"
        Image.new("RGB", (4, 3), (20, 40, 60)).save(path, dpi=(150, 150))
        result = raster.read_picture(path)
        self.assertEqual(result["array"].dtype, np.uint8)
        self.assertEqual(result["array"].shape, (3, 4, 3))
        self.assertAlmostEqual(result["dpi"][0], 150, delta=0.1)

    def test_gcode(self):
        path = self.root / "program.nc"
        program = """(Cozy test)
G20 G90
T3 M6
G0 X0 Y0 Z0.5
G1 X2 Y1 Z-0.25 F12
G2 X3 Y2 I0 J1 F24 ; arc
G91
G1 X100 Y100
G90
G0 X4 Y3 Z0.75
T7
M06
"""
        path.write_text(program, encoding="ascii")
        result = gcode.read_gcode(path)
        self.assertEqual(result["lines"], len(program.splitlines()))
        self.assertEqual(result["tools"], [3, 7])
        self.assertEqual(result["units"], "in")
        self.assertEqual(result["bbox"], [0, 0, -0.25, 4, 3, 0.75])
        self.assertEqual(result["feed_range"], [12, 24])
        self.assertTrue(result["has_arcs"])
        self.assertEqual(result["comments"], ["Cozy test", "arc"])

    def test_gcode_modal_and_mixed_units(self):
        path = self.root / "modal.ngc"
        path.write_text(
            "G20 G90\nG1 X1 F10\nY2\nG21\nX50.8 F508\n",
            encoding="ascii",
        )
        result = gcode.read_gcode(path)
        self.assertEqual(result["units"], "mm")
        np.testing.assert_allclose(result["bbox"], [25.4, 0, 0, 50.8, 50.8, 0])
        np.testing.assert_allclose(result["feed_range"], [254, 508])

        path.write_text("G1 X2\n", encoding="ascii")
        self.assertIsNone(gcode.read_gcode(path)["units"])

    def test_tables(self):
        csv_path = self.root / "parts.csv"
        csv_path.write_text(
            'name,count,notes\n"Oak, panel",2,test\n',
            encoding="utf-8-sig",
        )
        self.assertEqual(
            table.read_table(csv_path),
            [{"name": "Oak, panel", "count": "2", "notes": "test"}],
        )

        xlsx_path = self.root / "parts.xlsx"
        make_xlsx(xlsx_path)
        self.assertEqual(
            table.read_table(xlsx_path),
            [
                {"name": "Oak panel", "count": 2.5, "notes": "first"},
                {"name": "Walnut", "count": None, "notes": "third column"},
            ],
        )
        self.assertEqual(detect.detect(xlsx_path)["kind"], "table")


if __name__ == "__main__":
    unittest.main()
