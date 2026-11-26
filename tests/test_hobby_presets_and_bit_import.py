"""The hobby CNC presets, the maker bit importer and the clean export gate (cozy/post/hobby.py + its commands in cozy/sc/api_r2.py,
11-24) came in with no tests. These are theirs.

What they are and are NOT, so nobody reads more into them:
  * a hobby preset is a record in the machine catalog. It cannot be a job's machine yet: Cash and Tango are the only machines a
    program is posted for (redline.machine_id refuses every other name), so no Masso program can go out under a hobby name;
  * an imported maker bit is a record in the tool library with a number over 100. Vector CAM cuts only with bits whose geometry
    is proven (bits.BITS, T1-T100): an imported bit is refused there until it is measured;
  * every test here works on a COPY of the shop library in a temp folder - never on shopdata/tools.json."""
import json
import os
import shutil
import tempfile
import unittest

from common import ROOT, cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.libs.shop import Shop
from cozy.post import hobby as HB

SHOPDATA = os.path.join(ROOT, "shopdata")
CASH = "onefinity_elite_foreman_masso_g3"
TANGO = "onefinity_elite_foreman_gen2_redline"


def temp_shop():
    """a shop library of its own: the real tools.json and machines, copied"""
    d = tempfile.mkdtemp(prefix="cozy_shop_")
    shutil.copy2(os.path.join(SHOPDATA, "tools.json"), os.path.join(d, "tools.json"))
    shutil.copytree(os.path.join(SHOPDATA, "machines"), os.path.join(d, "machines"))
    return Shop(d), d


def cozy_on(shop):
    eng, d = temp_engine()
    eng.shop = shop
    return Cozy("Joe", eng), d


class Presets(unittest.TestCase):
    def test_every_preset_is_a_whole_machine_record(self):
        self.assertGreaterEqual(len(HB.HOBBY_MACHINES), 7)
        for mid, m in HB.HOBBY_MACHINES.items():
            with self.subTest(mid):
                self.assertEqual(m["id"], mid)
                self.assertEqual(m["units"], "in")
                self.assertIn(m["extension"], (".nc", ".ngc", ".tap"))
                self.assertTrue(m["short"] and m["name"] and m["post"] and m["controller"])
                area = m["cutting_area"]
                self.assertTrue(all(float(area[k]) > 0 for k in "xyz"), area)
                w = m["words"]
                self.assertIn("G54", w["work_offsets"])
                for g in ("G0", "G1", "G20", "G90", "G53"):          # what HobbyPost's header and trailer write
                    self.assertIn(g, w["supported_g"])
                for mm in ("M3", "M5", "M6", "M30"):
                    self.assertIn(mm, w["supported_m"])
                self.assertGreater(m["spindle"]["max_rpm"], 0)

    def test_a_preset_never_takes_cash_or_tangos_name(self):
        shorts = [m["short"] for m in HB.HOBBY_MACHINES.values()]
        self.assertEqual(len(shorts), len(set(shorts)))
        for mid, m in HB.HOBBY_MACHINES.items():
            self.assertNotIn(mid, (CASH, TANGO))
            self.assertNotIn(m["short"].lower(), ("cash", "tango"))

    def test_the_presets_on_disk_are_the_presets_in_the_code(self):
        for mid, m in HB.HOBBY_MACHINES.items():
            with self.subTest(mid):
                with open(os.path.join(SHOPDATA, "machines", mid + ".json"), encoding="utf-8") as f:
                    self.assertEqual(json.load(f), m)

    def test_ensure_writes_what_is_missing_and_never_overwrites(self):
        d = tempfile.mkdtemp(prefix="cozy_shop_")
        try:
            self.assertEqual(sorted(HB.ensure_hobby_machines(d)), sorted(HB.HOBBY_MACHINES))
            mine = os.path.join(d, "machines", "onefinity_woodworker_bb.json")
            with open(mine, "w", encoding="utf-8") as f:
                json.dump({"id": "onefinity_woodworker_bb", "note": "Joe measured the bed"}, f)
            os.remove(os.path.join(d, "machines", "sienci_longmill_mk2_30x30.json"))
            self.assertEqual(HB.ensure_hobby_machines(d), ["sienci_longmill_mk2_30x30"])     # only the one that was gone
            with open(mine, encoding="utf-8") as f:
                self.assertEqual(json.load(f)["note"], "Joe measured the bed")
            self.assertEqual(HB.ensure_hobby_machines(d), [])
        finally:
            cleanup(d)

    def test_the_command_lists_them_and_leaves_cash_and_tango_as_they_are(self):
        shop, d = temp_shop()
        c, p = cozy_on(shop)
        try:
            before = {m: open(os.path.join(d, "machines", m + ".json"), "rb").read() for m in (CASH, TANGO)}
            for mid in HB.HOBBY_MACHINES:
                os.remove(os.path.join(d, "machines", mid + ".json"))
            got = c.hobby_machines()
            self.assertEqual(set(got), set(HB.HOBBY_MACHINES) | {CASH, TANGO})
            for mid, m in HB.HOBBY_MACHINES.items():
                self.assertEqual(got[mid], m)
            for m, raw in before.items():
                self.assertEqual(open(os.path.join(d, "machines", m + ".json"), "rb").read(), raw)
        finally:
            cleanup(d)
            cleanup(p)

    def test_a_hobby_preset_cannot_be_a_jobs_machine_yet(self):
        """no generator posts for one: asked for, it is refused by name before a job is saved - never posted as Cash"""
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            for name in ("OF-Woodworker", "onefinity_woodworker_bb", "Shapeoko"):
                with self.assertRaises(ValueError) as e:
                    c.vector_new("Sign", 12.0, 12.0, 0.75, machine=name)
                self.assertIn("Cash", str(e.exception))
                self.assertFalse(os.path.exists(os.path.join(d, "Sign")), "the refused job was saved")
        finally:
            cleanup(d)


TOOL = ("SHOP-1", "Test 1/4 upcut", "1/4 flat", 0.25, 1.0, 18000)


def program(post, offset="G54"):
    return (post.header("Job", "Pocket", "a pocket", "12 x 12 x 3/4", 2, TOOL, "front left corner, top", "on the bed", "1 of 1", offset=offset)
            + ["G0 X1.0000 Y1.0000", "G1 Z-0.1250 F30.0", "G1 X2.0000 F100.0"] + post.trailer())


class Post(unittest.TestCase):
    def test_every_presets_own_program_passes_its_own_check(self):
        for mid, m in HB.HOBBY_MACHINES.items():
            with self.subTest(mid):
                post = HB.HobbyPost(m)
                lines = program(post)
                self.assertEqual(post.check(lines), [])
                named = [s for s in lines[:5] if s.startswith("(MACHINE: ")]            # the machine, by name, at the top
                self.assertEqual(len(named), 1)
                self.assertIn(m["short"], named[0])
                self.assertIn(m["extension"], named[0])
                self.assertNotIn("Cash", named[0])
                self.assertNotIn("Tango", named[0])
                self.assertLess(lines.index("G54"), lines.index("G0 X1.0000 Y1.0000"))     # the offset before the first XY move
                self.assertEqual(lines[-1], "M30")
                self.assertEqual(lines[-2], "G53 G0 Z0.")                                    # parked at the machine top
                self.assertIn("G4 P2.0", lines)                                              # the spin-up dwell, in seconds

    def test_no_work_offset_or_one_the_machine_has_not_is_refused(self):
        post = HB.HobbyPost(HB.HOBBY_MACHINES["carbide3d_shapeoko_5_pro"])
        for off in (None, "", "G59.1", "G10"):
            with self.assertRaises(ValueError):
                program(post, offset=off)

    def test_the_check_names_what_is_wrong(self):
        post = HB.HobbyPost(HB.HOBBY_MACHINES["onefinity_woodworker_bb"])
        good = program(post)
        no_offset = [s for s in good if s != "G54"]
        self.assertTrue(any("before explicit work offset" in b for b in post.check(no_offset)))
        canned = good[:-4] + ["G81 X1.0 Y1.0 Z-0.5 R0.1 F20."] + good[-4:]
        self.assertTrue(any("G81 not supported" in b for b in post.check(canned)))
        nested = good[:3] + ["(a (nested) comment)"] + good[3:]
        self.assertTrue(any("comment" in b for b in post.check(nested)))


CSV_HEAD = "label,dia,flute,shape,rpm,angle\n1/4 Downcut,1/4,1,flat,18000,\n60 V,1/2,7/16,v,16000,60\n"


class PastedTools(unittest.TestCase):
    def test_a_table_with_a_header(self):
        t = HB.parse_pasted_tools(CSV_HEAD)
        self.assertEqual([x["label"] for x in t], ["1/4 Downcut", "60 V"])
        self.assertEqual((t[0]["dia_in"], t[0]["flute_in"], t[0]["shape"], t[0]["rpm"]), (0.25, 1.0, "flat", 18000))
        self.assertNotIn("angle", t[0])
        self.assertEqual((t[1]["dia_in"], t[1]["flute_in"], t[1]["shape"], t[1]["rpm"], t[1]["angle"]), (0.5, 0.4375, "v", 16000, 60.0))

    def test_tabs_and_semicolons_read_the_same(self):
        want = HB.parse_pasted_tools(CSV_HEAD)
        self.assertEqual(HB.parse_pasted_tools(CSV_HEAD.replace(",", "\t")), want)
        self.assertEqual(HB.parse_pasted_tools(CSV_HEAD.replace(",", ";")), want)

    def test_an_empty_cell_in_the_middle_of_a_row_does_not_shift_the_rest(self):
        """a V bit pasted with its flute left blank: the shape, rpm and angle stay under their own headings"""
        t = HB.parse_pasted_tools("label,dia,flute,shape,rpm,angle\n90 V,1/2,,v,16000,90\n")
        self.assertEqual(len(t), 1)
        self.assertEqual((t[0]["dia_in"], t[0]["shape"], t[0]["rpm"], t[0]["angle"]), (0.5, "v", 16000, 90.0))
        self.assertEqual(t[0]["flute_in"], 1.0)                 # the importer's stated default for a flute not given

    def test_plain_lines_without_a_header(self):
        t = HB.parse_pasted_tools("1/4 Ball Nose, 1/4, 1-1/8, ball, 18000\n90 V-Bit, 1/2, 1/4, v\n1/8 Downcut, 1/8\n")
        self.assertEqual([(x["label"], x["dia_in"], x["flute_in"], x["shape"], x["rpm"]) for x in t],
                         [("1/4 Ball Nose", 0.25, 1.125, "ball", 18000), ("90 V-Bit", 0.5, 0.25, "v", 18000), ("1/8 Downcut", 0.125, 0.5, "flat", 18000)])
        self.assertEqual(t[1]["angle"], 90.0)                   # a V bit with no angle given: 90
        self.assertNotIn("angle", t[0])

    def test_a_json_list_and_a_tools_object(self):
        rows = [dict(label="1/4 Upcut", dia="1/4", flute="1", shape="Flat", rpm=18000), dict(name="60 V", dia_in=0.5, flute_in=0.433, shape="v", angle=60)]
        a = HB.parse_pasted_tools(json.dumps(rows))
        self.assertEqual(HB.parse_pasted_tools(json.dumps(dict(tools=rows))), a)
        self.assertEqual([(x["label"], x["dia_in"], x["flute_in"], x["shape"]) for x in a], [("1/4 Upcut", 0.25, 1.0, "flat"), ("60 V", 0.5, 0.433, "v")])
        self.assertEqual(a[1]["angle"], 60.0)

    def test_a_fusion_tools_file_in_millimetres_comes_in_as_inches(self):
        lib = dict(data=[dict(description="6 mm ball", unit="millimeters", type="ball end mill", geometry=dict(DC=6.35, LCF=25.4),
                              **{"start-values": dict(presets=[dict(n=16000)])}),
                         dict(description="1/2 flat", unit="inches", type="flat end mill", geometry=dict(DC=0.5, LCF=1.25))])
        t = HB.parse_pasted_tools(json.dumps(lib))
        self.assertEqual((t[0]["dia_in"], t[0]["flute_in"], t[0]["shape"], t[0]["rpm"]), (0.25, 1.0, "ball", 16000))
        self.assertEqual((t[1]["dia_in"], t[1]["flute_in"], t[1]["shape"], t[1]["rpm"]), (0.5, 1.25, "flat", 18000))

    def test_nothing_pasted_or_no_rows_is_refused(self):
        for text in (None, "", "   \n  ", "label,dia,flute\n"):
            with self.assertRaises(ValueError):
                HB.parse_pasted_tools(text)

    def test_a_bit_with_no_size_is_refused_by_its_row(self):
        """a diameter or flute of nothing (or less) is not a bit: refused, never written into the library as one"""
        for text in ("label,dia,flute\nGhost,0,1\n", "Ghost, 1/4, 0\n", json.dumps([dict(label="Ghost", dia_in=-0.25, flute_in=1)]),
                     json.dumps([dict(label="Ghost", dia_in=0, flute_in=1)]),            # a 0 that was given is a 0, not "use 1/4"
                     json.dumps(dict(data=[dict(description="Ghost", unit="inches", type="flat end mill", geometry=dict(DC=0, LCF=1))]))):
            with self.assertRaises(ValueError) as e:
                HB.parse_pasted_tools(text)
            self.assertIn("Ghost", str(e.exception))


class Importer(unittest.TestCase):
    def setUp(self):
        self.shop, self.d = temp_shop()
        self.c, self.p = cozy_on(self.shop)
        self.before = json.load(open(self.shop.tools_path, encoding="utf-8"))["tools"]
        self.live = open(os.path.join(SHOPDATA, "tools.json"), "rb").read()

    def tearDown(self):
        self.assertEqual(open(os.path.join(SHOPDATA, "tools.json"), "rb").read(), self.live, "the shop's own tool library was written to")
        cleanup(self.d)
        cleanup(self.p)

    def test_every_pack_is_whole(self):
        packs = self.c.maker_bit_packs()
        self.assertEqual(packs, HB.MAKER_BIT_PACKS)
        nums = [t["number"] for p in packs.values() for t in p["tools"]]
        self.assertEqual(len(nums), len(set(nums)))
        self.assertTrue(all(n > 100 for n in nums))             # never one of the Masso's spindle tools T1-T100
        for key, p in packs.items():
            self.assertTrue(p["name"] and p["description"] and p["tools"], key)
            for t in p["tools"]:
                self.assertGreater(t["dia_in"], 0)
                self.assertGreater(t["flute_in"], 0)
                self.assertIn(t["shape"], ("flat", "ball", "v", "tapered_ball"))
                if t["shape"] == "v":
                    self.assertIn("angle", t)

    def test_a_pack_goes_in_beside_the_shops_tools_and_changes_none_of_them(self):
        out = self.c.import_pasted_tools(pack="idc_essential_starter")
        want = HB.MAKER_BIT_PACKS["idc_essential_starter"]["tools"]
        self.assertEqual(out["added"], len(want))
        after = self.shop.tools()
        self.assertEqual(after[:len(self.before)], self.before)
        added = after[len(self.before):]
        taken = {t["number"] for t in self.before if t.get("number")}
        self.assertTrue(taken & {t["number"] for t in want}, "this test wants a library that already uses some of the pack's numbers")
        for t, w in zip(added, want):                           # a pack number the shop already uses is NOT taken over: the next free one
            self.assertNotIn(t["number"], taken)
            self.assertGreater(t["number"], 100)
            if w["number"] not in taken:
                self.assertEqual(t["number"], w["number"])
        for t, w in zip(added, want):
            self.assertEqual(self.shop.tool(t["number"])["label"], w["label"])
            self.assertEqual(t["source"], "pack:idc_essential_starter")
            self.assertTrue(t["shop_id"].startswith("MAKER-"))
        nums = [t["number"] for t in after if t.get("number")]
        ids = [t["shop_id"] for t in after]
        self.assertEqual(len(nums), len(set(nums)))
        self.assertEqual(len(ids), len(set(ids)))

    def test_the_same_pack_twice_gets_new_numbers_and_overwrites_nothing(self):
        self.c.import_pasted_tools(pack="spetool_3d_relief_pack")
        first = self.shop.tools()
        again = self.c.import_pasted_tools(pack="spetool_3d_relief_pack")
        after = self.shop.tools()
        self.assertEqual(after[:len(first)], first)
        nums = [t["number"] for t in after if t.get("number")]
        ids = [t["shop_id"] for t in after]
        self.assertEqual(len(nums), len(set(nums)))
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(t["number"] > 100 for t in again["tools"]))

    def test_pasted_rows_get_the_next_free_numbers_over_100(self):
        out = self.c.import_pasted_tools(text="My 3/8 Upcut, 3/8, 1-1/4, flat, 16000\nMy 30 V, 1/4, 1/2, v, 18000, 30\n")
        self.assertEqual(out["added"], 2)
        a, b = out["tools"]
        self.assertGreater(a["number"], 100)
        self.assertEqual(b["number"], a["number"] + 1)
        self.assertEqual((a["dia_in"], a["flute_in"], a["source"]), (0.375, 1.25, "pasted-import"))
        self.assertEqual(self.shop.tool(b["number"])["angle"], 30.0)

    def test_an_unknown_pack_or_a_bad_paste_writes_nothing(self):
        raw = open(self.shop.tools_path, "rb").read()
        with self.assertRaises(KeyError):
            self.c.import_pasted_tools(pack="no_such_pack")
        with self.assertRaises(ValueError):
            self.c.import_pasted_tools(text="Ghost, 0, 1\n")
        with self.assertRaises(ValueError):
            self.c.import_pasted_tools()
        self.assertEqual(open(self.shop.tools_path, "rb").read(), raw)

    def test_an_imported_bit_is_not_a_bit_vector_cam_will_cut_with(self):
        """its geometry is not proven (bits.BITS) and its number is past the Masso's T100: refused by name, never guessed at"""
        from cozy.vector import bits as B
        n = self.c.import_pasted_tools(pack="cic_basic_shop_pack")["tools"][0]["number"]
        with self.assertRaises(ValueError):
            B.bit(n)

    def test_imported_bits_survive_a_catalog_re_import(self):
        """Shop.import_tools rebuilds the library from the catalog: the bits a maker pasted in are not in the catalog - they are kept,
        with their numbers, and a new catalog bit never takes one of those numbers. (The catalog here is the library's own rows plus one
        new CNC bit: the CSV lives on Joe's Drive.)"""
        from unittest import mock
        from cozy.libs import shop as SH
        added = self.c.import_pasted_tools(pack="idc_essential_starter")["tools"]
        catalog = [{k: v for k, v in t.items() if k not in ("number", "joe", "catalog")} for t in self.before]
        catalog.append(dict(self.before[0], shop_id="SHOP-NEW", model="New bit", cnc_ok=True))
        with mock.patch.object(SH.tool_import, "import_catalog", return_value=catalog):
            self.shop.import_tools("a catalog.csv")
        tools = self.shop.tools()
        after = {t["shop_id"]: t for t in tools}
        for t in added:
            self.assertEqual(after[t["shop_id"]], t)
        for t in self.before:                                   # every shop tool still there, under its own number
            self.assertEqual(after[t["shop_id"]].get("number"), t.get("number"))
        nums = [t["number"] for t in tools if t.get("number")]
        self.assertEqual(len(nums), len(set(nums)))
        self.assertNotIn(after["SHOP-NEW"]["number"], {t["number"] for t in added})
        self.assertEqual(len(tools), len(self.before) + 1 + len(added))


def _private():
    """the strings the gate looks for, put together here so this file does not hold one itself"""
    user = "C:\\Users\\" + "jhos1" + "\\Claude"
    drive = "G:\\My" + " Drive\\Shop"
    lan = "192.168." + "50.48"
    tail = "100." + "96.117.62"
    mail = "someone" + "@" + "gmail.com"
    return dict(local_user_path=user, google_drive_path=drive, lan_ip=lan, tailscale_ip=tail, personal_email=mail,
                shop_private_list="josephs" + "_list")


class CleanExport(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="cozy_export_")

    def tearDown(self):
        cleanup(self.d)

    def put(self, rel, text):
        p = os.path.join(self.d, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return p

    def test_a_clean_folder_passes(self):
        self.put("src/a.py", "x = 1\n")
        self.put("README.md", "A CAM program. Server at 10.0.0.5, mail team@example.com.\n")
        r = HB.audit_public_export(self.d)
        self.assertTrue(r["pass"])
        self.assertEqual((r["light"], r["files_scanned"], r["privacy_violations"]), ("green", 2, 0))
        self.assertTrue(r["summary"].startswith("PASS"))

    def test_each_private_thing_is_found_with_its_file_and_line(self):
        for kind, text in _private().items():
            with self.subTest(kind):
                p = self.put(f"{kind}/notes.md", f"line one\nline two\nsee {text} for it\n")
                r = HB.audit_public_export(os.path.dirname(p))
                self.assertFalse(r["pass"])
                self.assertEqual(r["light"], "red")
                self.assertEqual([(h["file"], h["line"], h["kind"]) for h in r["privacy_hits"]], [("notes.md", 3, kind)])
                self.assertTrue(r["summary"].startswith("BLOCKED"))

    def test_every_kind_in_one_file_is_reported_not_just_the_first(self):
        self.put("all.md", "\n".join(_private().values()) + "\n")
        r = HB.audit_public_export(self.d)
        self.assertEqual({h["kind"] for h in r["privacy_hits"]}, set(_private()))
        self.assertEqual(r["privacy_violations"], len(_private()))

    def test_a_single_file_can_be_checked(self):
        p = self.put("one.json", json.dumps(dict(path=_private()["local_user_path"])))
        r = HB.audit_public_export(p)
        self.assertFalse(r["pass"])
        self.assertEqual(r["files_scanned"], 1)
        self.assertEqual(r["privacy_hits"][0]["file"], "one.json")

    def test_a_blob_over_the_limit_blocks_and_build_folders_are_skipped(self):
        self.put("ok.py", "x = 1\n")
        with open(os.path.join(self.d, "model.bin"), "wb") as f:
            f.write(b"\0" * (2 * 1024 * 1024))
        self.put("target/debug/leak.md", _private()["local_user_path"])        # a build folder: not shipped, not read
        self.put(".git/config", _private()["personal_email"])
        r = HB.audit_public_export(self.d, max_blob_mb=1.0)
        self.assertFalse(r["pass"])
        self.assertEqual(r["oversized_blobs"], [dict(file="model.bin", size_mb=2.0)])
        self.assertEqual(r["privacy_violations"], 0)
        self.assertEqual(r["files_scanned"], 2)
        self.assertTrue(HB.audit_public_export(self.d, max_blob_mb=25.0)["pass"])

    def test_pymupdf_is_noted_and_does_not_block(self):
        self.put("pdf.py", "x = 1\nimport " + "fitz\n")
        r = HB.audit_public_export(self.d)
        self.assertTrue(r["pass"])
        self.assertEqual([(n["file"], n["line"]) for n in r["agpl_optional_notices"]], [("pdf.py", 2)])

    def test_a_path_that_is_not_there_is_an_error_not_a_pass(self):
        with self.assertRaises(FileNotFoundError):
            HB.audit_public_export(os.path.join(self.d, "nope"))

    def test_the_command_checks_the_path_it_is_given(self):
        eng, p = temp_engine()
        try:
            self.put("a.md", _private()["lan_ip"])
            r = Cozy("Joe", eng).clean_export_check(self.d)
            self.assertFalse(r["pass"])
            self.assertEqual(r["target"], self.d)
        finally:
            cleanup(p)


if __name__ == "__main__":
    unittest.main()
