"""Regression tests for Bois D'Arc Design Lane B (Engine UX, Door, Nesting, Quote, Cut List & Release Gates).

Covers all 6 Lane B items:
  1. Nesting sheet-size cap (Cash 47 1/2 x 47 1/2, Tango 49 x 49 3/8, machine profiles)
     + Manufacture nested job tab Refresh (`mfg_state` / `mfg_toolpaths` without KeyError 'objects'/'stock').
  2. Default New Door `Rail Tenons` setup generates 100% GREEN out of the box (no screws on leaf end face
     or on-edge stile/rail cut faces; panel blank screws safely in outer 3/4 in margin).
  3. `cozy.quote` on general non-door woodworking designs (plain shelves/benches/cabinets), nested jobs,
     and vector jobs + clean hours & minutes / fractional shop-day formatting (never ugly decimals like `0.03`).
  4. Published `CUT LIST.md` starts on Line 1 with the mandatory IDC Woodcraft CNC Operations Checklist
     reminder across door, vector, nest, tilted leaf, and combined body publishes + shop fractions in
     `cozy.cut_list`, `CUT LIST.md`, and CAM `Why` lines while keeping numeric JSON fields intact.
  5. `Shop.import_tools()` portability when external Google Drive CSV is absent (bundled `shopdata/tools.json`
     fallback without weakening checks; explicit nonexistent CSV still raises FileNotFoundError).
  6. Open-source privacy & AGPL license gate: zero mandatory `fitz`/`pymupdf` imports in `cozy/`,
     clear optional AGPL-3.0 notice when `pymupdf` is absent, and `scripts/export_public_bd.py` clean export
     verification (0 privacy violations, 0 oversized blobs, 0 AGPL violations, 0 syntax errors).
"""
import ast
import copy
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

import common  # noqa: F401
from common import DOOR, cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.libs import shop as shopmod
from cozy.libs.shop import Shop
from cozy.nest import job as NJ
from cozy.post import hobby as HB
from cozy.units import IDC_CHECKLIST_LINE

TEST_DATE = "10-17-2026"


def _isolated_shop(tmp_dir):
    """Create a fresh isolated temp Shop copy so live shopdata/ is never mutated."""
    sroot = os.path.join(tmp_dir, "shopdata")
    shutil.copytree(os.path.join(shopmod.SHOPDATA, "machines"), os.path.join(sroot, "machines"))
    shutil.copy(os.path.join(shopmod.SHOPDATA, "materials.json"), sroot)
    if os.path.exists(os.path.join(shopmod.SHOPDATA, "tools.json")):
        shutil.copy(os.path.join(shopmod.SHOPDATA, "tools.json"), sroot)
    if os.path.exists(os.path.join(shopmod.SHOPDATA, "feeds.json")):
        shutil.copy(os.path.join(shopmod.SHOPDATA, "feeds.json"), sroot)
    return Shop(sroot)


class Item1NestingCapAndRefreshObjects(unittest.TestCase):
    def setUp(self):
        self.eng, self.d = temp_engine()
        self.eng.shop = _isolated_shop(self.d)
        self.c = Cozy("Joe", self.eng)

    def tearDown(self):
        cleanup(self.d)

    def test_cash_and_tango_allow_real_bed_envelopes_and_reject_oversize(self):
        # Cash: 47 1/2 x 47 1/2 in real bed envelope (formerly rejected > 45 1/2)
        self.c.nest_new("CashFull", "pine", "3/4", date=TEST_DATE)
        self.c.nest_parts_from("CashFull", "rect", name="shelf", w="12", l="24", qty=2)
        b_46 = self.c.nest_boards("CashFull", sheet=dict(w=46, l=46))
        self.assertEqual(b_46["boards"]["sheet"], dict(w=46.0, l=46.0))
        b_full = self.c.nest_boards("CashFull", sheet=dict(w="47-1/2", l="47-1/2"))
        self.assertEqual(b_full["boards"]["sheet"], dict(w=47.5, l=47.5))
        # Full-envelope sheet pulls placement flush to fence (0, 0) so sheet stays inside 47 1/2 x 47 1/2
        rec = self.c.store.recipe("CashFull")
        self.assertEqual(rec["place"], dict(x=0.0, y=0.0))
        s = self.c.nest_run("CashFull")
        self.assertEqual(s["parts_placed"], 2)
        with self.assertRaisesRegex(ValueError, "47-1/2 x 47-1/2 in"):
            self.c.nest_boards("CashFull", sheet=dict(w=48, l=47.5))

        # Tango: 49 x 49 3/8 in real bed envelope
        self.c.nest_new("TangoFull", "pine", "3/4", date=TEST_DATE, machine="Tango")
        self.c.nest_parts_from("TangoFull", "rect", name="panel", w="18", l="48", qty=1)
        bt = self.c.nest_boards("TangoFull", sheet=dict(w="49-3/8", l="49"))
        self.assertEqual(bt["boards"]["sheet"], dict(w=49.375, l=49.0))
        st = self.c.nest_run("TangoFull")
        self.assertEqual(st["parts_placed"], 1)
        with self.assertRaisesRegex(ValueError, "49 x 49-3/8 in"):
            self.c.nest_boards("TangoFull", sheet=dict(w=49, l=50))

    def test_mfg_state_and_toolpaths_refresh_nested_job_without_objects_error(self):
        # Before nest_run (no layout yet)
        self.c.nest_new("ShelfNest", "pine", "3/4", date=TEST_DATE)
        self.c.nest_parts_from("ShelfNest", "rect", name="side", w="11-1/4", l="20", qty=2)
        st_pre = self.c.mfg_state("ShelfNest")
        self.assertEqual(st_pre["kind"], "nest_job")
        self.assertIsInstance(st_pre["objects"], list)
        self.assertGreaterEqual(len(st_pre["objects"]), 1)
        self.assertIn("stock", st_pre)
        self.assertIn("tree_error", st_pre)  # not nested yet, cleanly reported, no KeyError('objects')

        # After nest_run (nested sheets ready for Manufacture refresh + Generate)
        self.c.nest_boards("ShelfNest", sheet=dict(w=46, l=46))
        self.c.nest_run("ShelfNest")
        st_post = self.c.mfg_state("ShelfNest")
        self.assertEqual(st_post["kind"], "nest_job")
        self.assertNotIn("tree_error", st_post)
        self.assertIn("tree", st_post)
        self.assertGreaterEqual(len(st_post["tree"]["setups"]), 1)
        self.assertTrue(all(o["type"] == "nest_sheet" for o in st_post["objects"]))
        tp = self.c.mfg_toolpaths("ShelfNest")
        self.assertEqual(tp["doc"], "ShelfNest")
        self.assertIn("stock", tp)
        self.assertGreaterEqual(len(tp["programs"]), 1)

        # Also via mfg_nest end-to-end
        res = self.c.mfg_nest(
            "Bookcase",
            parts=[dict(name="shelf", w="10", l="24", qty=2)],
            material="pine",
            thickness="3/4",
            sheet=dict(w="47-1/2", l="47-1/2"),
        )
        st_mfg = self.c.mfg_state(res["doc"])
        self.assertEqual(st_mfg["kind"], "nest_job")
        self.assertNotIn("tree_error", st_mfg)
        self.assertGreaterEqual(len(st_mfg["tree"]["setups"]), 1)


class Item2DefaultNewDoorRailTenonsGreen(unittest.TestCase):
    def test_default_new_door_rail_tenons_generates_green_and_keepouts_are_safe(self):
        from cozy.cam import door_cam

        eng, d = temp_engine()
        try:
            eng.shop = _isolated_shop(d)
            c = Cozy("Joe", eng)
            r = copy.deepcopy(DOOR)
            r["cam"] = {"date": TEST_DATE}
            c.create("NewDoor", r)
            # Generate default Rail Tenons setup (S-tenons) -> MUST be 100% GREEN out of the box
            st = c.wait(c.cam_generate("NewDoor", "S-tenons"), 600)
            self.assertEqual(st["status"], "done", st.get("error"))
            self.assertTrue(st["result"]["ops"]["S-tenons/1"]["pass_"], st["result"])
            self.assertEqual(st["result"]["ops"]["S-tenons/1"]["fails"], [])
            t = c.cam_tree("NewDoor")
            self.assertEqual(t["setups"][0]["id"], "S-tenons")
            self.assertEqual(t["setups"][0]["light"], "green")

            # Verify Stile Left (on-edge joinery) ALSO generates GREEN with zero screw-on-edge collisions
            st2 = c.wait(c.cam_generate("NewDoor", "S-stile-L"), 600)
            self.assertEqual(st2["status"], "done", st2.get("error"))
            self.assertTrue(st2["result"]["ops"]["S-stile-L/1"]["pass_"], st2["result"])

            # Verify panel blank corner screws sit strictly inside the 3/4 in outer margin clear of T5 cutout (0.50 in)
            keep = door_cam._door_keepouts("screws", 14.0, 20.0, 0.6875)
            self.assertEqual(len(keep), 4)
            for k in keep:
                self.assertLessEqual(k["r"], 0.20)
                # Every screw edge stays strictly outside the panel outline + T5 bit outer edge (0.50 in)
                dist_x = min(k["x"], 14.0 - k["x"])
                dist_y = min(k["y"], 20.0 - k["y"])
                self.assertLess(dist_x + k["r"], 0.50, k)
                self.assertLess(dist_y + k["r"], 0.50, k)
        finally:
            cleanup(d)


class Item3GeneralQuoteAndCleanTimeFormatting(unittest.TestCase):
    def setUp(self):
        self.eng, self.d = temp_engine()
        self.eng.shop = _isolated_shop(self.d)
        self.c = Cozy("Joe", self.eng)

    def tearDown(self):
        cleanup(self.d)

    def test_quote_works_on_non_door_general_woodworking_design(self):
        # Non-door parametric woodworking case/cabinet (previously raised NotImplementedError
        # "the decision helper knows the frame-and-panel door so far")
        recipe = {
            "name": "Shop Case",
            "units": "in",
            "params": {},
            "components": {"case": {"type": "cozy_case"}},
            "root": "case",
        }
        self.c.create("ShopCase", recipe)
        q = self.c.quote("ShopCase")
        self.assertGreater(q["total_h"], 0)
        self.assertGreater(q["machine_min"], 0)
        self.assertIn("material", q)
        self.assertGreaterEqual(q["material"]["parts_count"], 3)
        self.assertGreater(q["material"]["total_board_feet"], 0)
        self.assertIn("18-hour shop days", q["sentence"])
        # Never ugly decimal shop-day formatting like "0.03 of your 18-hour shop days"
        self.assertNotRegex(q["sentence"], r"\b0\.\d+\s+of your 18-hour shop days")
        self.assertNotRegex(q["sentence"], r"\b\d+\.\d+\s+h\b")
        self.assertIn("time_display", q)
        self.assertIn("shop_days_display", q)

        # Also test a nested job quote
        self.c.nest_new("QuoteNest", "pine", "3/4", date=TEST_DATE)
        self.c.nest_parts_from("QuoteNest", "rect", name="shelf", w="10", l="24", qty=2)
        self.c.nest_boards("QuoteNest", sheet=dict(w=45, l=45))
        self.c.nest_run("QuoteNest")
        qn = self.c.quote("QuoteNest")
        self.assertGreater(qn["total_h"], 0)
        self.assertIn("material", qn)
        self.assertGreaterEqual(qn["material"]["sheets"], 1)
        self.assertNotRegex(qn["sentence"], r"\b0\.\d+\s+of your 18-hour shop days")

    def test_quote_time_formatters_never_emit_ugly_decimals(self):
        from cozy import quote as Q

        self.assertEqual(Q.fmt_hm(32), "32 min")
        self.assertEqual(Q.fmt_hm(60), "1 h")
        self.assertEqual(Q.fmt_hm(95), "1 h 35 min")
        self.assertEqual(Q.fmt_shop_days(32), "under 1/16 of your 18-hour shop days")
        self.assertEqual(Q.fmt_shop_days(270), "1/4 of your 18-hour shop days")
        self.assertEqual(Q.fmt_shop_days(540), "1/2 of your 18-hour shop days")
        self.assertEqual(Q.fmt_shop_days(1080), "1 of your 18-hour shop days")
        self.assertEqual(Q.fmt_shop_days(1350), "1 1/4 of your 18-hour shop days")


class Item4CutListChecklistAndFractions(unittest.TestCase):
    def setUp(self):
        self.eng, self.d = temp_engine()
        self.eng.shop = _isolated_shop(self.d)
        self.c = Cozy("Joe", self.eng)

    def tearDown(self):
        cleanup(self.d)

    def test_cozy_cut_list_keeps_numbers_and_adds_fractional_display(self):
        r = copy.deepcopy(DOOR)
        r["cam"] = {"date": TEST_DATE}
        self.c.create("FracDoor", r)
        rows = self.c.cut_list("FracDoor")
        self.assertGreaterEqual(len(rows), 3)
        for row in rows:
            self.assertIsInstance(row["T"], (int, float))
            self.assertIsInstance(row["W"], (int, float))
            self.assertIsInstance(row["L"], (int, float))
            self.assertTrue(row["T_frac"].endswith(" in"))
            self.assertTrue(row["W_frac"].endswith(" in"))
            self.assertTrue(row["L_frac"].endswith(" in"))
            self.assertNotRegex(row["size"], r"\d+\.\d+")

    def test_all_published_cut_lists_start_with_idc_checklist_and_use_fractions(self):
        from cozy.cam import body_jobs, read_first as door_rf
        from cozy.vector import readfirst as vec_rf

        # 1. Door CUT LIST.md
        out_door = os.path.join(self.d, "door_out")
        os.makedirs(out_door)
        names = ["Rail Tenons", "Stile Left", "Stile Right", "Rail Bottom", "Rail Top",
                 "Panel Rough", "Panel Finish", "Panel Detail", "Panel Fine Detail", "Panel Cutout"]
        progs = [{"program": f"{TEST_DATE} Door {n}.nc", "pass_": True, "masso_est_min": 3.0, "tool": 2} for n in names]
        meta = {"S": 2.0, "DT": 0.875, "blank": (13.25, 19.25, 0.6875), "tenon": {"tw": 1.25, "tt": 0.3125, "tl": 0.875},
                "rail_len": 12.75, "stile_len": 21.0, "panel": (11.75, 17.75)}
        door_rf.write({"cozycheck": {"jobs": [{"programs": progs}]}, "meta": meta, "date": TEST_DATE, "piece": "Door"},
                      [{"part": "Door stile", "qty": 2, "T": 0.875, "W": 2.0, "L": 21.0, "uses": ["door/stile_R"]}],
                      out_door, None, doc_title="Door")
        door_cl = open(os.path.join(out_door, "CUT LIST.md"), encoding="utf-8").read()
        self.assertEqual(door_cl.splitlines()[0], IDC_CHECKLIST_LINE)
        self.assertIn("7/8 in", door_cl)
        self.assertNotRegex(door_cl, r"\d+\.\d{3,}")

        # 2. Vector job CUT LIST.md + Why lines in fractions
        self.c.vector_new("Plaque", "17-7/8", "10-1/2", "3/4", material="pine", date=TEST_DATE)
        self.c.vector_add_shape("Plaque", "rect", id="outer", x0=1, y0=1, x1=16, y1=9)
        self.c.vector_add_op("Plaque", "profile", ["outer"], label="Cutout")
        self.c.vector_add_op("Plaque", "pocket", ["outer"], depth="3/8", label="Recess")
        tree = self.c.vector_tree("Plaque")
        progs_v = [p for s in tree["setups"] for p in s["programs"]]
        why_cut = next(p["why"] for p in progs_v if p["label"] == "Cutout")
        why_pock = next(p["why"] for p in progs_v if p["label"] == "Recess")
        self.assertIn("3/4 in", why_cut["depth"])
        self.assertIn("3/8 in", why_cut["tabs"])
        self.assertIn("1/8 in", why_cut["tabs"])
        self.assertIn("3/8 in", why_pock["depth"])
        out_vec = os.path.join(self.d, "vec_out")
        os.makedirs(out_vec)
        state_v = {p["id"]: dict(masso_min=2.0, audit=dict(gouge_in=0.0, uncut_pct=0.0)) for p in progs_v}
        vec_rf.write(self.c, "Plaque", tree, state_v, out_vec)
        vec_cl = open(os.path.join(out_vec, "CUT LIST.md"), encoding="utf-8").read()
        self.assertEqual(vec_cl.splitlines()[0], IDC_CHECKLIST_LINE)
        self.assertIn("3/4 in", vec_cl)
        self.assertIn("17 7/8 in", vec_cl)

        # 3. Nest job CUT LIST.md
        self.c.nest_new("NestCL", "pine", "3/4", date=TEST_DATE)
        self.c.nest_parts_from("NestCL", "rect", name="divider", w="6-1/2", l="17-7/8", qty=2)
        self.c.nest_boards("NestCL", sheet=dict(w=45, l=45))
        self.c.nest_run("NestCL")
        ntree = self.c.vector_tree("NestCL")
        nstate = {p["id"]: dict(masso_min=2.0) for s in ntree["setups"] for p in s["programs"]}
        out_nest = os.path.join(self.d, "nest_out")
        os.makedirs(out_nest)
        NJ.readfirst(self.c, "NestCL", ntree, nstate, out_nest)
        nest_cl = open(os.path.join(out_nest, "CUT LIST.md"), encoding="utf-8").read()
        self.assertEqual(nest_cl.splitlines()[0], IDC_CHECKLIST_LINE)
        self.assertIn("3/4 in", nest_cl)

        # 4. Multi-job body publish combined CUT LIST.md (_one_sheet)
        stage = os.path.join(self.d, "body_stage")
        os.makedirs(stage)
        combined = body_jobs._one_sheet(
            "Cabinet",
            stage,
            "CUT LIST.md",
            "Cut List",
            [("Job A", {"CUT LIST.md": os.path.join(out_vec, "CUT LIST.md")}),
             ("Job B", {"CUT LIST.md": os.path.join(out_nest, "CUT LIST.md")})],
        )
        comb_txt = open(combined, encoding="utf-8").read()
        self.assertEqual(comb_txt.splitlines()[0], IDC_CHECKLIST_LINE)


class Item5ShopPostPortability(unittest.TestCase):
    def test_import_tools_falls_back_to_bundled_catalog_when_drive_csv_missing(self):
        d = tempfile.mkdtemp(prefix="cozy_shop_port_")
        try:
            shutil.copytree(os.path.join(shopmod.SHOPDATA, "machines"), os.path.join(d, "machines"))
            shutil.copy(os.path.join(shopmod.SHOPDATA, "materials.json"), d)
            s = Shop(d)
            missing_default = os.path.join(d, "nonexistent_drive_catalog.csv")
            with mock.patch.object(shopmod, "CATALOG", missing_default):
                tools = s.import_tools(missing_default)
                self.assertGreaterEqual(len(tools), 10)
                self.assertTrue(os.path.exists(os.path.join(d, "tools.json")))
                self.assertTrue(any(t["shop_id"] == "SHOP-144" for t in tools))
                # Explicit bad path (not default CATALOG) still fails loudly
                with self.assertRaises(FileNotFoundError):
                    s.import_tools(os.path.join(d, "some_other_missing.csv"))
        finally:
            shutil.rmtree(d, ignore_errors=True)


class Item6OpenSourcePrivacyAndAGPLGate(unittest.TestCase):
    def test_zero_mandatory_agpl_imports_in_cozy_and_clean_optional_notice(self):
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        cozy_dir = os.path.join(repo_root, "cozy")
        mandatory = []
        for root, dirs, files in os.walk(cozy_dir):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for fn in files:
                if not fn.endswith(".py"):
                    continue
                full = os.path.join(root, fn)
                tree = ast.parse(open(full, encoding="utf-8").read(), filename=full)
                for node in tree.body:
                    if isinstance(node, ast.Import):
                        for a in node.names:
                            if a.name.split(".")[0].lower() in ("fitz", "pymupdf"):
                                mandatory.append((full, node.lineno, a.name))
                    elif isinstance(node, ast.ImportFrom):
                        if (node.module or "").split(".")[0].lower() in ("fitz", "pymupdf"):
                            mandatory.append((full, node.lineno, node.module))
        self.assertEqual(mandatory, [], f"Mandatory AGPL imports found in cozy/: {mandatory}")

        # Verify clear optional AGPL-3.0 notice when pymupdf is absent
        from cozy.io import pdfvec

        with mock.patch("importlib.import_module", side_effect=ImportError("no pymupdf")):
            with self.assertRaisesRegex(ImportError, "AGPL-3.0"):
                pdfvec.optional_pymupdf("PDF import")

    def test_export_public_bd_stages_clean_tree_with_zero_violations(self):
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        scripts_dir = os.path.join(repo_root, "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        import export_public_bd as EXP

        tmp_dest = tempfile.mkdtemp(prefix="bd_public_stage_")
        try:
            rep = EXP.stage_public_export(repo_root, tmp_dest)
            self.assertTrue(rep["pass"], rep)
            self.assertEqual(rep["privacy_violations"], 0, rep["privacy_hits"])
            self.assertEqual(rep["oversized_blobs"], [])
            self.assertEqual(rep["agpl_violations"], 0, rep)
            self.assertEqual(rep["syntax_errors"], [], rep["syntax_errors"])
            self.assertTrue(os.path.exists(os.path.join(tmp_dest, "pyproject.toml")))
            self.assertTrue(os.path.exists(os.path.join(tmp_dest, "requirements.txt")))
            self.assertFalse(os.path.exists(os.path.join(tmp_dest, "shopdata", "shop_shopping_list.json")))
            # Double-check via hobby.audit_public_export directly
            direct = HB.audit_public_export(tmp_dest)
            self.assertTrue(direct["pass"], direct)
            self.assertEqual(direct["privacy_violations"], 0)
            self.assertEqual(direct["agpl_optional_notices"], [])
        finally:
            shutil.rmtree(tmp_dest, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
