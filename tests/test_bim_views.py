"""Cozy CAD BIM drawings + schedules (10-20): plan / elevations / section of the proof house -> SVG + PNG + PDF + line JSON, and the
door / window / room / material schedules -> CSV + PDF."""
import csv
import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from cozy.bim import model as M  # noqa: E402
from cozy.bim import proof  # noqa: E402
from cozy.bim import schedules as S  # noqa: E402
from cozy.bim import views as V  # noqa: E402

DATE = "10-20-2026"


def _has(mod):
    try:
        __import__(f"cozy.bim.{mod}")
        return True
    except ImportError:
        return False


class BimViews(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = tempfile.mkdtemp(prefix="cozy_bim_views_")
        cls.b = proof.proof_house(builtins=False)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)

    def files(self, r):
        for key in ("svg", "png", "pdf", "json"):
            self.assertTrue(os.path.exists(r[key]), r[key])
            self.assertGreater(os.path.getsize(r[key]), 500, r[key])
        self.assertTrue(os.path.basename(r["png"]).startswith(DATE + " "), r["png"])
        with open(r["json"], encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["units"], "in")
        self.assertIn("frame", data)
        self.assertGreater(len(data["items"]), 10)
        return data

    @staticmethod
    def texts(data):
        return [it["text"] for it in data["items"] if it["type"] in ("text", "dim")]

    def test_plan(self):
        r = V.plan(self.b, out_dir=self.d, date=DATE)
        data = self.files(r)
        self.assertEqual(r["scale"], '1/4" = 1\'-0"')
        arcs = [it for it in data["items"] if it["type"] == "arc" and it["layer"] == "door"]
        self.assertEqual(len(arcs), 1)
        self.assertAlmostEqual(arcs[0]["r"], 36.0, places=3)                       # radius = the door width
        self.assertAlmostEqual(abs(arcs[0]["a1"] - arcs[0]["a0"]), 90.0, places=3)
        # in-left on the front wall (start -> end = +x, inside = +y): swings into the room, hinged at the +x jamb (x = 54)
        self.assertAlmostEqual(arcs[0]["center"][0], 54.0, places=3)
        self.assertGreater(arcs[0]["center"][1], 0.0)
        tx = self.texts(data)
        self.assertTrue(any("143.0" in t for t in tx), tx)
        self.assertIn("BATH", tx)
        self.assertTrue(any(t.startswith("Ceiling 8'-1 1/8") for t in tx))
        self.assertIn("14'-0\"", tx)                                                # overall, outside of the framing
        self.assertIn("12'-0\"", tx)
        self.assertIn("3'-0\"", tx)                                                 # to the door's centre
        self.assertIn("7'-0\"", tx)                                                 # to the window's centre
        self.assertTrue(any(it["layer"] == "wall:Studs" and it["type"] == "polygon" for it in data["items"]))
        self.assertTrue(any(it["layer"] == "window" for it in data["items"]))
        self.assertIn("D1", tx)
        self.assertIn("WN1", tx)

    def test_elevations(self):
        seen = {}
        for side in ("front", "back", "left", "right"):
            r = V.elevation(self.b, side, out_dir=self.d, date=DATE)
            data = self.files(r)
            seen[side] = data
            self.assertAlmostEqual(r["ridge_height"], 140.11, delta=0.05)
            self.assertTrue(any(it["layer"] == "ground" for it in data["items"]))
            self.assertTrue(any(it["layer"] == "visible" for it in data["items"]))
            tx = self.texts(data)
            self.assertIn("Level 1", tx)
        f = seen["front"]
        self.assertTrue(any(it["layer"] == "door" and it["type"] == "polyline" for it in f["items"]))
        self.assertIn("D1", self.texts(f))
        self.assertNotIn("WN1", self.texts(f))
        self.assertIn("WN1", self.texts(seen["back"]))
        self.assertNotIn("D1", self.texts(seen["back"]))
        self.assertTrue(V.TECHDRAW["ok"] is not None)

    def test_section(self):
        r = V.section(self.b, out_dir=self.d, axis="x", date=DATE)
        data = self.files(r)
        self.assertAlmostEqual(r["ridge_height"], 140.11, delta=0.05)
        self.assertEqual(r["ridge_label"], "Ridge")
        self.assertAlmostEqual(r["plate_height"], 97.125, places=3)
        self.assertEqual(r["pitch"], "6/12")
        self.assertEqual(r["overhangs"], [12.0, 12.0])
        self.assertAlmostEqual(r["at"], 84.0)
        dims = [it for it in data["items"] if it["type"] == "dim" and it["text"].startswith("Ridge")]
        self.assertEqual(len(dims), 1)
        self.assertAlmostEqual(dims[0]["value"], 140.11, delta=0.05)
        layers = {it["layer"] for it in data["items"]}
        for lay in ("roof:Roofing", "roof:Roof sheathing", "roof:Rafters", "wall:Studs", "floor:Joists", "beyond"):
            self.assertIn(lay, layers)
        r2 = V.section(self.b, out_dir=self.d, axis="y", label="B", date=DATE)
        self.files(r2)
        self.assertEqual(r2["ridge_label"], "Ridge")                              # through the gable end: the ridge is cut too

    def test_schedules(self):
        d = S.doors(self.b)
        self.assertEqual(len(d), 1)
        self.assertEqual(d[0]["mark"], "D1")
        self.assertEqual(d[0]["unit"], "3'-0\" x 6'-8\"")
        self.assertEqual(d[0]["rough_opening"], "3'-2\" x 6'-10 1/2\"")
        self.assertEqual(d[0]["swing"], "in-left")
        w = S.windows(self.b)
        self.assertEqual(len(w), 1)
        self.assertEqual(w[0]["sill_height"], "3'-6\"")
        self.assertEqual(w[0]["rough_opening"], "2'-6 1/2\" x 3'-0 1/2\"")
        self.assertEqual(w[0]["egress"], "PASS")
        rm = S.rooms(self.b)
        self.assertEqual(len(rm), 1)
        self.assertEqual(rm[0]["area_ft2"], 143.0)
        mats = {r["material"]: r for r in S.materials(self.b)}
        self.assertGreater(mats["Gypsum board 1/2"]["qty"], 0)
        self.assertEqual(mats["Gypsum board 1/2"]["unit"], "4x8 sheets")
        self.assertGreater(mats["OSB 7/16"]["qty"], 0)
        self.assertGreater(mats["OSB 1/2"]["qty"], 0)
        self.assertGreater(mats["Plywood 3/4 T&G"]["qty"], 0)
        self.assertEqual(mats["Plywood 3/4 T&G"]["qty"], 6)                        # 168 sq ft / 32 x 1.10 = 5.8 -> 6
        self.assertEqual(mats["Fiber cement lap siding"]["unit"], "squares")
        self.assertEqual(mats["Asphalt shingles + underlayment"]["unit"], "squares")
        self.assertFalse(any("2x6" in m for m in mats))                            # framing lumber is the lumber list's job
        out = S.all_schedules(self.b, self.d, date=DATE)
        for key in ("doors", "windows", "rooms", "materials"):
            self.assertTrue(os.path.basename(out[key]["csv"]).startswith(f"{DATE} BIM Proof House "))
            with open(out[key]["csv"], encoding="utf-8-sig") as f:
                self.assertEqual(len(list(csv.DictReader(f))), len(out[key]["rows"]))
        self.assertTrue(out["doors"]["csv"].endswith("Door Schedule.csv"))
        self.assertGreater(os.path.getsize(out["pdf"]), 1000)
        self.assertTrue(out["pdf"].endswith(f"{DATE} BIM Proof House Schedules.pdf"))

    def test_slab_concrete(self):
        b = proof.proof_house(builtins=False)
        b["floors"] = []
        M.add_floor(b, ftype="slab_4")
        mats = {r["material"]: r for r in S.materials(b)}
        c = mats["Concrete 3000 psi"]
        self.assertEqual(c["unit"], "cu yd")
        self.assertAlmostEqual(c["qty"], 2.25)                                     # 14 x 12 x 4 in = 2.07 cu yd -> 2-1/4

    def test_roof_variants(self):
        for kind, pitch in (("hip", 6), ("shed", 3)):
            b = proof.proof_house(builtins=False)
            b["roofs"] = []
            M.add_roof(b, kind, pitch=pitch, overhang=12)
            r0 = b["roofs"][0]
            rh = M.ridge_height(b, r0)
            if kind == "shed":                          # the top of a shed is its high eave: + the overhang's rise
                rh += r0["pitch"] / 12.0 * r0["overhang"]
            e = V.elevation(b, "front", out_dir=self.d, name=f"{kind} front", date=DATE)
            self.files(e)
            self.assertAlmostEqual(e["ridge_height"], rh, delta=0.05)
            self.assertEqual(e["ridge_label"], "Ridge" if kind == "hip" else "Top of roof")
            s = V.section(b, out_dir=self.d, axis="x", name=f"{kind} section", date=DATE)
            self.files(s)
            self.assertAlmostEqual(s["ridge_height"], rh, delta=0.05)
            self.assertEqual(s["pitch"], f"{pitch}/12")
            p = V.plan(b, out_dir=self.d, name=f"{kind} plan", date=DATE)
            self.files(p)
            mats = {r["material"]: r for r in S.materials(b)}
            self.assertGreater(mats["Asphalt shingles + underlayment"]["qty"], 0)

    def test_sheet(self):
        r = V.sheet(self.b, out_dir=self.d, date=DATE)
        self.assertTrue(os.path.exists(r["pdf"]))
        self.assertGreater(os.path.getsize(r["pdf"]), 5000)
        self.assertEqual(r["pages"], ["Level 1 plan", "Front elevation", "Right elevation", "Back elevation", "Left elevation", "Section A-A"])
        self.assertEqual(r["scale"], '1/4" = 1\'-0"')

    def test_lines_json(self):
        r = V.plan(self.b, out_dir=self.d, name="plan for json", date=DATE)
        data = V.lines_json(r, os.path.join(self.d, "copy.json"))
        self.assertEqual(data["kind"], "plan")
        self.assertEqual(data["frame"]["h"], [1, 0, 0])
        self.assertTrue(os.path.exists(os.path.join(self.d, "copy.json")))

    @unittest.skipUnless(_has("builtins"), "cozy/bim/builtins.py not written yet")
    def test_builtins_on_plan(self):
        b = proof.proof_house(builtins=True)
        r = V.plan(b, out_dir=self.d, name="plan with built-ins", date=DATE)
        data = self.files(r)
        self.assertIn("Vanity", self.texts(data))
        self.assertTrue(any(it["layer"].startswith("builtin:") and it["type"] == "polyline" for it in data["items"]))

    @unittest.skipUnless(_has("framing"), "cozy/bim/framing.py not written yet")
    def test_framed_section(self):
        r = V.section(self.b, out_dir=self.d, framed=True, name="framed section", date=DATE)
        data = self.files(r)
        self.assertTrue(r["framed"])
        self.assertTrue(any(it["layer"] == "member" and it["type"] == "polygon" for it in data["items"]))
        self.assertFalse(any(it["layer"] == "wall:Studs" for it in data["items"]))
        self.assertAlmostEqual(r["ridge_height"], 140.11, delta=0.05)


if __name__ == "__main__":
    unittest.main()
