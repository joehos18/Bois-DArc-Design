"""3l-5 shop packet from the model: cover, cut list, a drawing sheet per part, assembly order, clamp sheet."""
import copy
import os
import unittest

from common import DOOR, cleanup, temp_engine
from cozy.core.api import Cozy


class Packet(unittest.TestCase):
    def test_packet_pdf(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.create("Door", copy.deepcopy(DOOR))
            r = c.packet("Door")
            self.assertTrue(os.path.getsize(r["path"]) > 20000)
            import re
            raw = open(r["path"], "rb").read()
            pages = len(re.findall(rb"/Type\s*/Page[^s]", raw))
            self.assertEqual(pages, 1 + 1 + 3 + 1 + 1)                    # cover, cut list, 3 part sheets, assembly, clamps (no CAM yet)
            try:
                import pymupdf                                            # Rowan has it; Area51 / GOLF_SIM check the pages only
            except ImportError:
                return
            doc = pymupdf.open(r["path"])
            self.assertEqual(doc.page_count, pages)
            text = " ".join(p.get_text() for p in doc)
            for w in ("DOOR STILE", "DOOR RAIL", "DOOR PANEL", "ASSEMBLY ORDER", "CLAMP SHEET", "17-7/8", "NO glue"):
                self.assertIn(w, text)
            doc.close()
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
