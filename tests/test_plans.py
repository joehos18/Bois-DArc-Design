"""PLANS -> TRIM (Joe 10-20, cozy/plans/ + cozy/plans_api.py): reading a contractor's plan (vector PDF, DXF, a scan, IFC from the BIM
workspace) into the BIM building, the trim takeoff per room, the cut list on the stock lengths, the quote, the installer sheet and the
MANUFACTURE moulding jobs. COZY_SLOW=1 also generates + CozyChecks a moulding job."""
import json
import math
import os
import tempfile
import unittest

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.plans import bim_link as BL
from cozy.plans import cutlist as C
from cozy.plans import fixes as FX
from cozy.plans import model as M
from cozy.plans import profiles as PF
from cozy.plans import recognize as R
from cozy.plans import samples as S
from cozy.plans import scale as SC
from cozy.plans import sheet as SH
from cozy.plans import takeoff as T

SLOW = os.environ.get("COZY_SLOW") == "1"
_TMP = tempfile.mkdtemp(prefix="cozy_plans_")
COTTAGE = S.to_pdf(S.cottage(), os.path.join(_TMP, "cottage.pdf"))
RANCH = S.to_dxf(S.ranch(), os.path.join(_TMP, "ranch.dxf"))


def tearDownModule():
    cleanup(_TMP)


def _kinds(plan):
    lv = M.level(plan)
    k = {}
    for o in lv["openings"]:
        k[o["kind"]] = k.get(o["kind"], 0) + 1
    return k, lv


class Scale(unittest.TestCase):
    def test_dimension_text(self):
        for t, v in (("12'-6\"", 150), ("12' - 6 1/2\"", 150.5), ("3'-0\"", 36), ("8'", 96), ("36\"", 36), ("2'-11 3/4\"", 35.75),
                     ("14′-0″", 168), ("12'6\"", 150)):
            self.assertAlmostEqual(SC.feet_inches(t), v, msg=t)
        for t in ("101", "D3", "12'-14\"", "LIVING", ""):
            self.assertIsNone(SC.feet_inches(t), t)
        self.assertEqual(SC.feet_inches("14-0*", loose=True), 168)          # OCR: the foot mark lost, the inch mark read as *
        self.assertEqual(SC.show(150.5), "12'-6 1/2\"")

    def test_title_scale_and_typed(self):
        self.assertEqual(SC.title_scale([{"text": "SCALE: 1/4\" = 1'-0\""}])[0], 48)
        self.assertEqual(SC.title_scale([{"text": "3/16\"=1'-0\""}])[0], 64)
        self.assertEqual(SC.title_scale([{"text": "SCALE 1:50"}])[0], 50)
        self.assertEqual(SC.parse_scale("1/8"), 96)
        self.assertEqual(SC.parse_scale("48"), 48)
        self.assertRaises(ValueError, SC.parse_scale, "quarter")

    def test_dimensions_prove_or_overrule_the_title(self):
        sh = SH.read(COTTAGE)
        sc = SC.find_scale(sh["texts"], R.raw_segments(sh["paths"]))
        self.assertEqual(sc["factor"], 48.0)
        self.assertGreaterEqual(sc["dims_agree"], 5)
        self.assertIn("proved", sc["how"])
        # a plan printed "fit to page": the title block lies, the dimensions win and the answer says so
        texts = [dict(t, text="SCALE: 1/8\" = 1'-0\"") if "SCALE" in t["text"] else t for t in sh["texts"]]
        sc2 = SC.find_scale(texts, R.raw_segments(sh["paths"]))
        self.assertAlmostEqual(sc2["factor"], 48.0, delta=0.5)
        self.assertIn("not to its stated scale", sc2["warning"])


class ReadPlans(unittest.TestCase):
    def test_vector_pdf_cottage(self):
        sh = SH.read(COTTAGE)
        plan, rep = R.read_building(sh, 48.0, "Cozy Cottage")
        k, lv = _kinds(plan)
        self.assertEqual(k, {"door": 6, "window": 8, "cased_opening": 1})
        names = sorted(r["name"] for r in lv["rooms"])
        self.assertEqual(names, sorted(["CLOSET", "BEDROOM 1", "BATH", "BEDROOM 2", "LIVING ROOM", "KITCHEN / DINING"]))
        living = next(r for r in lv["rooms"] if r["name"] == "LIVING ROOM")
        self.assertEqual(living["ceiling"], 108)                          # "9'-0" CLG" in the room
        self.assertAlmostEqual(living["area_sqft"], 209.5 * 173.5 / 144, delta=0.5)
        ext = [o for o in lv["openings"] if o["exterior"] and o["kind"] == "door"]
        self.assertEqual(len(ext), 2)
        self.assertEqual(rep["dropped_groups"], 1)                        # the sheet border / title block is not the house

    def test_dxf_ranch_l_shape(self):
        sh = SH.read(RANCH)
        plan, rep = R.read_building(sh, 1.0, "Sample Project")
        k, lv = _kinds(plan)
        self.assertEqual(k, {"door": 7, "window": 11, "cased_opening": 1})
        self.assertEqual(len(lv["rooms"]), 7)
        self.assertIn("DEN", [r["name"] for r in lv["rooms"]])
        self.assertEqual(len(plan["shell"]) - 1, 6)                       # the L: six outside corners

    def test_scan_reads_like_the_vector(self):
        try:
            import rapidocr_onnxruntime  # noqa: F401
        except ImportError:
            self.skipTest("rapidocr not installed on this machine")
        png = S.to_scan(COTTAGE, os.path.join(_TMP, "cottage_scan.png"), 150)
        sh = SH.read(png)
        sc = SC.find_scale(sh["texts"], R.raw_segments(sh["paths"]))
        self.assertEqual(sc["factor"], 48.0)
        plan, _ = R.read_building(sh, sc["factor"], "scan")
        k, lv = _kinds(plan)
        self.assertEqual(k, {"door": 6, "window": 8, "cased_opening": 1})
        self.assertEqual(len(lv["rooms"]), 6)
        self.assertIn("BEDROOM 2", [r["name"] for r in lv["rooms"]])

    def test_revit_goes_through_the_bim_reader_or_says_ask_for_ifc(self):
        import sys
        import types
        from cozy.plans import pipeline as PP
        p = os.path.join(_TMP, "house.rvt")
        open(p, "wb").write(b"x")
        import cozy.bim as bim_pkg
        real = sys.modules.get("cozy.bim.revit")
        had_attr = hasattr(bim_pkg, "revit")
        real_attr = getattr(bim_pkg, "revit", None)

        def install(mod):
            # rvt_open does `from ..bim import revit`, which keeps the package attribute from the
            # first import. Replacing only sys.modules is ignored once the suite has loaded the reader.
            sys.modules["cozy.bim.revit"] = mod
            bim_pkg.revit = mod

        try:
            # no Revit reader on this machine: ask for IFC or a PDF
            install(types.ModuleType("cozy.bim.revit"))
            with self.assertRaises(ValueError) as e:
                PP.read_plan(p)
            self.assertIn("IFC", str(e.exception))
            # the reader refuses (its own words, its own IFC advice): passed on as they are
            fake = types.ModuleType("cozy.bim.revit")
            fake.ASK_FOR_IFC = "ask the architect for an IFC export instead"

            def refuse(path, ifc_path):
                raise ValueError(f"Revit 2012 is not a release the reader knows - {fake.ASK_FOR_IFC}")
            fake.open_revit = refuse
            install(fake)
            with self.assertRaises(ValueError) as e:
                PP.read_plan(p)
            self.assertIn("2012", str(e.exception))
            self.assertIn(fake.ASK_FOR_IFC, str(e.exception))
            # a project it reads: the building + its lines (approximated / omitted, experimental years) on the plan-read page
            from cozy.bim import proof as BP

            def read(path, ifc_path):
                self.assertTrue(ifc_path.endswith(".ifc"))
                b = BP.proof_house("from revit")
                b["revit_import"] = dict(revit_version=2019, mode="geometry", experimental=True,
                                         lines=["approximated / omitted: 2 curtain walls as plain walls", "roofs: not decoded"])
                return b
            fake.open_revit = read
            b, info, sheet, rplan = PP.read_plan(p, name="Revit House")
            self.assertEqual((b["name"], info["format"], sheet), ("Revit House", "rvt", None))
            lines = " ".join(PP._report_lines(info, BL.as_plan(b)["levels"][0]))
            self.assertTrue(lines.startswith("REVIT:"))
            self.assertIn("EXPERIMENTAL", lines)
            self.assertIn("curtain walls", lines)
        finally:
            if real is None:
                sys.modules.pop("cozy.bim.revit", None)
            else:
                sys.modules["cozy.bim.revit"] = real
            if had_attr:
                bim_pkg.revit = real_attr
            elif hasattr(bim_pkg, "revit"):
                delattr(bim_pkg, "revit")
        with self.assertRaises(ValueError) as e:                 # never read as a drawing sheet
            SH.read(p)
        self.assertIn("Revit", str(e.exception))


class BimAndTakeoff(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from shapely.geometry import Polygon
        sh = SH.read(COTTAGE)
        cls.plan, _ = R.read_building(sh, 48.0, "Cozy Cottage")
        cls.b, _ = BL.to_bim("Cozy Cottage", cls.plan, Polygon(cls.plan["shell"]))

    def test_the_plan_lands_in_the_bim_model(self):
        from cozy.bim import model as BM
        self.assertEqual(self.b["kind"], "bim")
        self.assertEqual(BM.validate(self.b), [])
        self.assertEqual(len([w for w in self.b["walls"] if w["line"] == "exterior"]), 4)
        self.assertTrue(any(k.startswith("plan_ext") for k in self.b["wall_types"]))      # 6-1/2 outside walls: a type of their own
        co = BM.find(self.b, "openings", "CO1")
        self.assertTrue(co.get("cased"))
        areas = {r["name"]: BM.room_info(self.b, r)["area_ft2"] for r in self.b["rooms"]}
        self.assertAlmostEqual(areas["LIVING ROOM"], 252.4, delta=0.2)

    def test_bim_round_trip_gives_the_same_trim(self):
        o = T.options()
        a = T.takeoff(self.plan, o)
        b = T.takeoff(BL.as_plan(self.b), o)
        self.assertEqual([(r["id"], r["pieces"]) for r in a["rooms"]], [(r["id"], r["pieces"]) for r in b["rooms"]])
        for x, y in zip(sorted(a["pieces"], key=lambda q: q["id"]), sorted(b["pieces"], key=lambda q: q["id"])):
            self.assertAlmostEqual(x["length"], y["length"], places=2, msg=x["id"])

    def test_carpenter_rules(self):
        o = T.options(chair_rail="chair_classic", casing_style="mitred")
        t = T.takeoff(BL.as_plan(self.b), o)
        P = {q["id"]: q for q in t["pieces"]}
        closet = [q for q in t["pieces"] if q["room_name"] == "CLOSET"]
        self.assertTrue(closet and all(q["kind"] in ("base", "casing", "head") for q in closet))      # closets: base + casing only
        # inside corners: cope one end, square into the corner at the other
        base = [q for q in t["pieces"] if q["kind"] == "base"]
        self.assertTrue(any(q["ends"][0] == "cope" for q in base))
        # bedroom 2's closet corner sticks into the room: outside mitres, long point = wall + the base's thickness
        out = [q for q in t["pieces"] if q["room_name"] == "BEDROOM 2" and q["kind"] == "base" and any("outside" in e for e in q["ends"])]
        self.assertEqual(len(out), 2)
        # base stops at casings: never across a door
        doors = [o_ for o_ in M.level(BL.as_plan(self.b))["openings"] if o_["kind"] == "door"]
        self.assertTrue(any("casing" in q["ends"][1] for q in base))
        # a mitred door casing: 2 legs + head per face; head = width + 2 reveals + 2 casing widths
        d2 = [q for q in t["pieces"] if q.get("opening") == "D2"]
        self.assertEqual(len(d2), 6)                                    # both faces of an inside door
        head = [q for q in d2 if q["kind"] == "head"][0]
        self.assertAlmostEqual(head["length"], 32 + 2 * 0.1875 + 2 * 3.25, places=3)
        ext = [q for q in t["pieces"] if q.get("opening") == "D1"]
        self.assertEqual(len(ext), 3)                                   # an outside door: the room face only
        # a 17 ft wall on 16 ft stock: scarfed
        self.assertTrue(any("scarf" in e for q in t["pieces"] for e in q["ends"]))
        self.assertTrue(all(q["length"] <= 16 * 12 - 1 + 1e-6 for q in t["pieces"]))

    def test_plinth_rosette_and_picture_frame(self):
        t = T.takeoff(BL.as_plan(self.b), T.options(casing_style="plinth_rosette", window_style="picture_frame", crown=""))
        kinds = {q["kind"] for q in t["pieces"]}
        self.assertTrue({"plinth", "rosette"} <= kinds)
        self.assertNotIn("crown", kinds)
        self.assertNotIn("stool", kinds)
        w = [q for q in t["pieces"] if q.get("opening") == "WN1"]
        self.assertEqual(len(w), 4)

    def test_wall_frames_fit_between_base_and_rail(self):
        t = T.takeoff(BL.as_plan(self.b), T.options(chair_rail="chair_classic", frames="frame_stick", frame_max=48))
        fr = [q for q in t["pieces"] if q["kind"] == "frame"]
        self.assertTrue(fr)
        self.assertTrue(all(q["length"] <= 48 + 1e-6 for q in fr))
        self.assertEqual(len(fr) % 4, 0)

    def test_cut_list_packs_stock_and_counts_waste(self):
        o = T.options(stock_ft="8, 10, 12, 16")
        t = T.takeoff(BL.as_plan(self.b), o)
        cl = C.cut_list(t, o)
        placed = sorted(pid for g in cl["mouldings"] for b in g["boards"] for pid in b["pieces"])
        expect = sorted(q["id"] + (f"#{k + 1}" if q["qty"] > 1 else "") for q in t["pieces"] for k in range(q["qty"]))
        self.assertEqual(placed, expect)                                  # every piece on exactly one board
        for g in cl["mouldings"]:
            for b in g["boards"]:
                self.assertIn(b["stock"], [96.0, 120.0, 144.0, 192.0, 48.0])
                self.assertGreaterEqual(b["offcut"], -1e-6)
            self.assertLess(g["waste_pct"], 30)
        self.assertGreater(cl["total"]["board_feet"], 0)
        # only 8 ft stock: longer runs must split to fit
        o8 = T.options(stock_ft=[8])
        t8 = T.takeoff(BL.as_plan(self.b), o8)
        cl8 = C.cut_list(t8, o8)
        self.assertTrue(all(b["stock"] in (96.0, 48.0) for g in cl8["mouldings"] for b in g["boards"]))

    def test_one_wood_for_the_job(self):
        o = T.options(wood="walnut")
        lib = PF.with_wood(PF.library(), "walnut")
        t = T.takeoff(BL.as_plan(self.b), o, lib=lib)
        cl = C.cut_list(t, o, lib)
        self.assertTrue(all(g["species"] == "walnut" for g in cl["mouldings"]))
        self.assertTrue(all(g["price_bf"] == lib["prices"]["walnut"] for g in cl["mouldings"]))
        lib0 = PF.library()
        self.assertIs(PF.with_wood(lib0, ""), lib0)                   # blank: each profile keeps its own wood
        self.assertRaises(ValueError, PF.with_wood, PF.library(), "mdf")

    def test_quote_keeps_cozy_quote_lines(self):
        o = T.options()
        t = T.takeoff(BL.as_plan(self.b), o)
        cl = C.cut_list(t, o)
        q = C.quote(t, cl, [dict(file="x.nc", setup="flat", setup_id="a", bit=7, runs=3, masso_min=100.0)])
        for k in ("total_h", "shop_days", "done_by", "machine_min", "air_min", "hand_min", "lumber_cost", "total_cost", "sentence"):
            self.assertIn(k, q)
        self.assertAlmostEqual(q["machine_min"], 300.0, places=1)
        self.assertIn("18-hour", q["sentence"])

    def test_fixes(self):
        import copy
        b = copy.deepcopy(self.b)
        res = FX.apply(b, "rename R2 Owner Bedroom\nD2 width 36\nskip R1\nCO1 kind door\nadd window W4 at 6' width 30\nR5 ceiling 10'\nnonsense here")
        self.assertTrue(all(r.startswith("done") for _, r in res[:-1]), res)
        self.assertTrue(res[-1][1].startswith("NOT done"))
        from cozy.bim import model as BM
        self.assertEqual(BM.find(b, "rooms", "R2")["name"], "Owner Bedroom")
        self.assertEqual(BM.find(b, "openings", "D2")["width"], 36)
        t = T.takeoff(BL.as_plan(b), T.options())
        self.assertFalse(any(q["room"] == "R1" for q in t["pieces"]))
        self.assertEqual(FX.scale_of("D2 width 3'\nscale 1/8"), "1/8")


class Library(unittest.TestCase):
    def test_profiles_have_no_inside_vertical_walls(self):
        import numpy as np
        for k, p in PF.library()["profiles"].items():
            if "profile" not in p:
                continue
            a = np.asarray(p["profile"])
            self.assertTrue((np.diff(a[:, 0]) >= -1e-9).all(), k)
            self.assertLessEqual(a[:, 1].max(), 1e-9, k)
            self.assertAlmostEqual(a[-1, 0], p["face"], places=3, msg=k)
            pr, pad = PF.padded(p)
            self.assertGreater(pad, 0.125)


class Engine(unittest.TestCase):
    def test_plans_to_trim_end_to_end(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            r = c.plans_to_trim(plan=COTTAGE, name="Cozy Cottage", generate=False, fixes="rename R2 Front Bedroom")
            self.assertIn("6 rooms", "6 rooms" if len(r["rooms"]) == 6 else str(r["rooms"]))
            self.assertEqual(c.store.recipe("Cozy Cottage")["kind"], "bim")
            for k in ("installer", "plan_read", "takeoff", "cut_list"):
                self.assertTrue(os.path.isfile(r["files"][k]), k)
            import pymupdf
            with pymupdf.open(r["files"]["installer"]) as doc:
                self.assertGreaterEqual(len(doc), 8)
                spans = [s for b in doc[1].get_text("dict")["blocks"] for l in b.get("lines", []) for s in l["spans"]]
                self.assertGreaterEqual(min(s["size"] for s in spans), 9.99)          # 10 pt and up
                self.assertTrue(all(s["color"] == 0 for s in spans))                  # labels black
            self.assertTrue(r["jobs"])
            self.assertIn("Front Bedroom", r["why"]["2 rooms"])
            self.assertTrue(r["cut_list"])
            # the moulding jobs are MANUFACTURE vector jobs with the moulding op
            rec = c.store.recipe(r["jobs"][0])
            self.assertEqual(rec["kind"], "vector_job")
            self.assertEqual(rec["ops"][0]["type"], "moulding")
            # a re-read replaces its own building and jobs; a hand-made building of that name is refused
            r2 = c.plans_to_trim(plan=COTTAGE, name="Cozy Cottage", generate=False, cnc=False)
            self.assertEqual(r2["building"], "Cozy Cottage")
            c.bim_new("Joe House")
            with self.assertRaises(ValueError):
                c.plans_to_trim(plan=COTTAGE, name="Joe House", generate=False, cnc=False)
            # an IFC from the BIM workspace
            c.bim_proof("BIM Proof House")
            ifc = os.path.join(d, "proof.ifc")
            c.bim_ifc_save("BIM Proof House", path=ifc)
            r3 = c.plans_to_trim(plan=ifc, name="Proof From IFC", generate=False, cnc=False)
            self.assertEqual(len(r3["rooms"]), 1)
            self.assertGreater(r3["totals"]["pieces"], 8)
            lib = c.plans_library()
            self.assertIn("base_ogee", lib["profiles"])
        finally:
            cleanup(d)

    @unittest.skipUnless(SLOW, "COZY_SLOW=1: generates + CozyChecks a moulding job (about 2 minutes)")
    def test_moulding_job_generates_green(self):
        from cozy.plans import cnc as CN
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            CN.moulding_job(c, "T Base", PF.library()["profiles"]["base_ogee"], 4, 192.0)
            j = c.vector_generate("T Base")
            r = c.wait(j["job"] if isinstance(j, dict) else j, 1800)
            self.assertEqual(r["status"], "done", r.get("error"))
            lights = [q["light"] for s in c.vector_tree("T Base")["setups"] for q in s["programs"]]
            self.assertEqual(lights, ["green"])
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
