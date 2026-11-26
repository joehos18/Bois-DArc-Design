"""Checklist E 10-20: a vector job's artwork out as EPS / PDF / AI (+ SVG / DXF), all or only the objects picked."""
import os
import re
import unittest

from common import cleanup, temp_engine
from cozy.core.api import Cozy


class VectorFormats(unittest.TestCase):
    def test_selected_vectors_to_eps_pdf_ai(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new("Sign", 14, 10, 0.75, "pine", date="10-20-2026")
            c.vector_add_shape("Sign", "rect", id="frame", x0=1, y0=1, x1=13, y1=9)
            c.vector_add_shape("Sign", "circle", id="dot", x=7, y=5, d=2)
            c.vector_add_op("Sign", "profile", ["frame"], side="outside")
            c.vector_add_op("Sign", "pocket", ["dot"], depth=0.25)
            out = os.path.join(d, "art", "sign")
            eps = c.export_vectors("Sign", out + ".eps")
            t = open(eps["file"], encoding="ascii").read()
            self.assertTrue(t.startswith("%!PS-Adobe-3.0 EPSF-3.0"))
            self.assertIn("%%BoundingBox: 0 0 1008 720", t)                  # 14 x 10 in, 72 pt an inch
            self.assertIn("eofill", t)
            pdf = c.export_vectors("Sign", out, fmt="pdf")
            b = open(pdf["file"], "rb").read()
            self.assertTrue(b.startswith(b"%PDF-1.4"))
            start = int(re.search(rb"startxref\s+(\d+)", b).group(1))
            self.assertEqual(b[start:start + 4], b"xref")
            self.assertIn(b"/MediaBox [0 0 1008.000 720.000]", b)
            ai = c.export_vectors("Sign", out + ".ai", objects=["dot"])
            self.assertEqual(ai["objects"], ["dot"])
            self.assertTrue(ai["file"].endswith(".ai"))
            self.assertTrue(open(ai["file"], "rb").read().startswith(b"%PDF"))
            dxf = c.export_vectors("Sign", out + ".dxf", objects="frame")
            self.assertIn("OUTSIDE", open(dxf["file"]).read())
            with self.assertRaises(ValueError):
                c.export_vectors("Sign", out + ".eps", objects=["nope"])
            with self.assertRaises(ValueError):
                c.export_vectors("Sign", r"D:\x.eps")
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
