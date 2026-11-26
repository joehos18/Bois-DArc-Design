"""REVIT IMPORT (cozy/bim/revit.py + bim_revit_open, 10-20): an architect's .rvt becomes a building through rvt-rs (Apache-2.0) ->
IFC4 -> our IFC reader; the answer carries rvt's own "approximated / omitted" list; files it cannot read say to ask for an IFC.
Also the two model rules the first real Revit file needed: walls drawn in pieces along one line (inline joints) and rooms whose
walls do not close round them (the space's own outline). The real-file test uses the MIT sample from magnetar-io/revit-test-datasets
(COZY_RVT_SAMPLE or /path/to/workspace/Claude/test-data/revit/2024_Core_Interior.rvt) and skips where it is not on the machine."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import common  # noqa: E402
from cozy.bim import model as M  # noqa: E402
from cozy.bim import revit as RV  # noqa: E402

SAMPLE = os.environ.get("COZY_RVT_SAMPLE", r"/path/to/workspace\Claude\test-data\revit\2024_Core_Interior.rvt")


def _have_rvt():
    try:
        import rvt  # noqa: F401
        return True
    except ImportError:
        return False


class ModelRules(unittest.TestCase):
    def test_inline_walls_are_not_corners(self):
        b = M.new_building("Inline")
        M.add_rect_walls(b, 0, 0, 240, 144, "ext_2x6")
        w = b["walls"][0]                                   # split the long front wall in two along its own line
        mid = [(w["start"][0] + w["end"][0]) / 2, (w["start"][1] + w["end"][1]) / 2]
        end = w["end"]
        w["end"] = mid
        M.add_wall(b, mid, end, "ext_2x6")
        e = M.ends(b, w)["end"]
        self.assertEqual(e["kind"], "inline")
        self.assertEqual(e["angle"], 0.0)
        self.assertFalse([p for p in M.validate(b) if "square" in p], M.validate(b))

    def test_angled_corner_is_listed(self):
        b = M.new_building("Angled")
        M.add_wall(b, [0, 0], [120, 0], "ext_2x6")
        M.add_wall(b, [120, 0], [180, 60], "ext_2x6")
        self.assertEqual(M.ends(b, b["walls"][0])["end"]["kind"], "angled")
        self.assertTrue(any("angled" in p for p in M.validate(b)), M.validate(b))

    def test_room_uses_its_own_outline_when_the_walls_do_not_close(self):
        b = M.new_building("Open plan")
        M.add_wall(b, [0, 0], [240, 0], "int_2x4", line="center")
        b["rooms"].append(dict(id="RM1", level="L1", name="Nook", seed=[60, 60],
                               footprint=[[10, 10], [130, 10], [130, 130], [10, 130]]))
        info = M.room_info(b, b["rooms"][0])
        self.assertAlmostEqual(info["area_ft2"], 100.0, places=2)

    def test_room_outline_beats_a_hole_that_is_another_room(self):
        b = M.new_building("Big hole")
        M.add_rect_walls(b, 0, 0, 480, 480, "ext_2x6")      # one big room: the walls' hole is ~1,500 ft2
        b["rooms"].append(dict(id="RM1", level="L1", name="Closet", seed=[60, 60],
                               footprint=[[10, 10], [70, 10], [70, 70], [10, 70]]))
        self.assertAlmostEqual(M.room_info(b, b["rooms"][0])["area_ft2"], 25.0, places=2)
        b["rooms"][0]["footprint"] = [[6.5, 6.5], [473.5, 6.5], [473.5, 473.5], [6.5, 473.5]]   # matches the hole: drywall exact
        info = M.room_info(b, b["rooms"][0])
        self.assertAlmostEqual(info["area_ft2"], (480 - 2 * (5.5 + 0.5)) ** 2 / 144.0, places=1)   # studs + drywall in from the line


class Report(unittest.TestCase):
    def test_lines_name_what_to_check(self):
        rep = dict(rvt="0.6.1", revit_version=2019, mode="typed-no-geometry", experimental=True,
                   by_ifc_type={"IFCWALL": 3, "IFCDOOR": 1}, confidence=dict(score=0.4, level="typed"),
                   coverage=dict(geometry_element_fraction=0.0), unsupported_features=["partial_revit_element_parameters", "new_thing"],
                   skipped=["Roof 1"], warnings=["x" * 900], missing_streams=["PartAtom"])
        lines = RV.report_lines(rep)
        text = "\n".join(lines)
        self.assertIn("EXPERIMENTAL", lines[0])
        self.assertIn("3 wall", text)
        self.assertIn("approximated / omitted: most Revit parameters", text)
        self.assertIn("approximated / omitted: new thing", text)
        self.assertIn("left out: 1 element(s) - Roof 1", text)
        self.assertIn("PartAtom", text)
        self.assertTrue(all(len(x) < 400 for x in lines))
        self.assertIn("roof", lines[-1])

    def test_refusals_say_what_to_do(self):
        d = tempfile.mkdtemp()
        try:
            with self.assertRaisesRegex(ValueError, "no Revit file"):
                RV.convert(os.path.join(d, "nope.rvt"), os.path.join(d, "o.ifc"))
            p = os.path.join(d, "plans.ifc")
            open(p, "w").write("ISO-10303-21;")
            with self.assertRaisesRegex(ValueError, "not a Revit file"):
                RV.convert(p, os.path.join(d, "o.ifc"))
            if _have_rvt():
                junk = os.path.join(d, "junk.rvt")
                open(junk, "wb").write(b"not a compound file" * 50)
                with self.assertRaisesRegex(ValueError, "IFC export"):
                    RV.convert(junk, os.path.join(d, "o.ifc"))
        finally:
            common.cleanup(d)


@unittest.skipUnless(_have_rvt() and os.path.isfile(SAMPLE), "rvt-rs or the sample .rvt not on this machine")
class RealRevitFile(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from cozy.core.api import Cozy
        cls.engine, cls.dir = common.temp_engine()
        cls.c = Cozy("Rowan", cls.engine)
        cls.r = cls.c.bim_revit_open(SAMPLE, name="Core Interior")

    @classmethod
    def tearDownClass(cls):
        common.cleanup(cls.dir)

    def test_building_came_in(self):
        s = self.r["summary"]
        self.assertEqual(self.r["doc"], "Core Interior")
        self.assertGreaterEqual(s["walls"], 300)
        self.assertGreaterEqual(s["doors"], 100)
        self.assertGreaterEqual(s["levels"], 10)
        self.assertGreaterEqual(len(s["rooms"]) if isinstance(s["rooms"], list) else s["rooms"], 100)
        self.assertTrue(os.path.isfile(self.r["ifc"]))
        self.assertTrue(os.path.isfile(os.path.splitext(self.r["ifc"])[0] + " rvt diagnostics.json"))

    def test_diagnostics_shown(self):
        rep = self.r["report"]
        self.assertEqual(rep["revit_version"], 2024)
        self.assertEqual(rep["mode"], "geometry")
        self.assertTrue(any(n.startswith("approximated / omitted") for n in self.r["notes"]))
        self.assertTrue(any(n.startswith("IFC reader") for n in self.r["notes"]))

    def test_rooms_have_their_own_areas(self):
        rooms = self.c.bim_state("Core Interior")["rooms"]
        self.assertFalse([x for x in rooms if "error" in x])
        areas = sorted({round(x["area_ft2"]) for x in rooms})
        self.assertGreater(len(areas), 20)                  # not one shared hole

    def test_no_replace_without_asking(self):
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.c.bim_revit_open(SAMPLE, name="Core Interior")


if __name__ == "__main__":
    unittest.main()
