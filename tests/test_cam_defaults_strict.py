"""T3b (11-17-2026), on top of T3: the shop's CAM default cut_out_tabs_leave_wood, fixed at its CAUSES.

THE RULES:
  * The body route does not need a shop to make jobs. With no shop (the plain-part file's stand-in engine) the default is nothing
    set, which is off, and sync calls part_specs exactly as before T3 (no new argument) when the default is off.
  * The default is checked where it is WRITTEN (Shop.set_cam_default) as strictly as where it is read: a known name only; a yes / no
    value is stored as true or false - the text "false" is stored as false - and a value it does not know is refused with nothing
    written. An empty value takes it away.
  * cam_defaults.json is read strictly: no file is nothing set. A file that is not JSON, empty, a list, null, a text, or starts with a
    byte-order mark is REFUSED in a woodworker's words that name the file. A name in it this engine does not know (a typo, capitals)
    is SAID - refused with the names it knows - never silently off. A Drawer Bins or a body-route Send then makes nothing.
  * When the shop default refuses a Send, the CAM tree says the shop default is the reason, not "Send the design"; the next good Send
    clears it."""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from common import cleanup, temp_engine
from cozy.cam import body_jobs as BJ
from cozy.core.api import Cozy
from cozy.libs.shop import Shop
from test_body_route import needs_body_cli

KEY = "cut_out_tabs_leave_wood"
FILE = "cam_defaults.json"
ARGS = dict(cols=2, rows=2, bins="1x1:2, 2x1:1", date="11-17-2026")


def shop_copy():
    """a throwaway copy of the shop data, with no CAM defaults file in it"""
    eng, d = temp_engine()
    root = os.path.join(d, "_shopdata")
    shutil.copytree(eng.shop.root, root, ignore=shutil.ignore_patterns("freelib", "pictures"))
    if os.path.exists(os.path.join(root, FILE)):
        os.remove(os.path.join(root, FILE))
    eng.shop = Shop(root)
    return eng, d, root


class NoShop(unittest.TestCase):
    def test_no_shop_is_nothing_set(self):
        self.assertIs(BJ.tabs_leave_wood(None), False)
        self.assertIs(BJ.tabs_leave_wood(object()), False)          # a stand-in shop without CAM defaults

    def test_sync_without_a_shop_makes_its_jobs_and_calls_part_specs_as_before(self):
        """a stand-in engine with a store and no shop (like tests/test_body_plain_part.py): sync makes the jobs, and part_specs is
        called without the T3 argument when the default is off"""
        class Store:
            def __init__(self, d):
                self.d = d

            def p(self, doc, *parts):
                return os.path.join(self.d, doc, *parts)

        class Stand:
            def __init__(self, d):
                self.store = Store(d)

        seen = []

        def specs(design, part, a, art, species, title=None, joints=(), cut_elsewhere=None, notes=None):     # T2's signature
            seen.append(part)
            return [dict(doc=f"{design} {title}", kind="flat", view="top")], [], []
        data = {"meta": {"components": {}}, "species": "pine", "occurrences": [{"name": "leg", "component": "leg"}],
                "routes": {"leg": {"route": "body", "why": []}}, "definitions": {"leg": {"cutlist": "leg"}}}
        an = {"export_sha256": "x", "parts": {"leg": {"body": "leg"}}}
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(BJ, "_source", return_value=("e.json", mock.Mock(data=data))), \
                mock.patch("cozy.sc.body_route.load_analysis", return_value=an), \
                mock.patch("cozy.sc.body_route.art_dir", return_value=d), \
                mock.patch("cozy.vector.sliding_dovetail.from_export", return_value={}), \
                mock.patch("builtins.open", mock.mock_open(read_data="{}")), \
                mock.patch.object(BJ, "part_specs", side_effect=specs), \
                mock.patch.object(BJ, "_materialize", return_value=("made", [])), \
                mock.patch("os.replace"), mock.patch("os.makedirs"):
            idx = BJ.sync(Stand(d), "Stool", log=lambda *_: None)
        self.assertEqual(seen, ["leg"])
        self.assertEqual(len(idx["jobs"]), 1)


class WrittenStrictly(unittest.TestCase):
    def setUp(self):
        self.eng, self.d, self.root = shop_copy()
        self.addCleanup(cleanup, self.d)
        self.shop = self.eng.shop
        self.path = os.path.join(self.root, FILE)

    def stored(self):
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)

    def test_yes_and_no_are_stored_as_true_and_false(self):
        for v, want in ((True, True), ("true", True), ("Yes", True), (1, True), (" on ", True),
                        (False, False), ("false", False), ("FALSE", False), ("off", False), (0, False), ("0", False)):
            with self.subTest(value=v):
                self.shop.set_cam_default(KEY, v)
                self.assertIs(self.stored()[KEY], want)
                self.assertIs(BJ.tabs_leave_wood(self.shop), want)

    def test_the_text_false_written_through_it_is_off_everywhere(self):
        self.shop.set_cam_default(KEY, "false")
        self.assertIs(self.stored()[KEY], False)
        c = Cozy("Rowan", self.eng)
        jobs = c.drawer_bins("False REVIEW ONLY NOT FOR MACHINE", **ARGS)["jobs"]
        for j in jobs:
            for o in c.store.recipe(j)["ops"]:
                self.assertNotIn("tab_width_is_wood", o)

    def test_a_value_it_does_not_know_is_refused_with_nothing_written(self):
        self.shop.set_cam_default(KEY, True)
        before = open(self.path, "rb").read()
        for v in ("maybe", 2, 0.5, "3/8", [True], {"a": 1}, "y", "truee"):
            with self.subTest(value=v):
                with self.assertRaisesRegex(ValueError, "cut_out_tabs_leave_wood must be true or false"):
                    self.shop.set_cam_default(KEY, v)
                self.assertEqual(open(self.path, "rb").read(), before)

    def test_a_name_it_does_not_know_is_refused_with_nothing_written(self):
        for name in ("cut_out_tab_leave_wood", "CUT_OUT_TABS_LEAVE_WOOD", "tabs"):
            with self.subTest(name=name):
                with self.assertRaisesRegex(ValueError, "is not a CAM default .*cut_out_tabs_leave_wood"):
                    self.shop.set_cam_default(name, True)
                self.assertFalse(os.path.exists(self.path))

    def test_empty_takes_it_away(self):
        self.shop.set_cam_default(KEY, True)
        for v in (None, "", "  "):
            with self.subTest(value=v):
                self.shop.set_cam_default(KEY, True)
                self.shop.set_cam_default(KEY, v)
                self.assertNotIn(KEY, self.stored())
                self.assertIsNone(self.shop.cam_default(KEY))
                self.assertIs(BJ.tabs_leave_wood(self.shop), False)


class ReadStrictly(unittest.TestCase):
    BROKEN = (("not JSON", b"{cut_out_tabs_leave_wood: true", "cannot be read"),
              ("empty", b"", "is empty"),
              ("blank", b"  \r\n", "is empty"),
              ("a list", b"[true]", "must hold one {...} of settings"),
              ("null", b"null", "must hold one {...} of settings"),
              ("a text", b'"true"', "must hold one {...} of settings"),
              ("a byte-order mark", b'\xef\xbb\xbf{"cut_out_tabs_leave_wood": true}', "byte-order mark"))

    def write(self, raw):
        eng, d, root = shop_copy()
        self.addCleanup(cleanup, d)
        with open(os.path.join(root, FILE), "wb") as f:
            f.write(raw)
        return eng, root

    def test_a_broken_file_is_refused_in_words_that_name_it(self):
        for what, raw, words in self.BROKEN:
            with self.subTest(file=what):
                eng, root = self.write(raw)
                path = os.path.join(root, FILE)
                for call in (lambda: eng.shop.cam_default(KEY), lambda: BJ.tabs_leave_wood(eng.shop),
                             lambda: eng.shop.set_cam_default(KEY, True)):
                    with self.assertRaises(ValueError) as cm:
                        call()
                    msg = str(cm.exception)
                    self.assertIn("the shop's CAM defaults file", msg)
                    self.assertIn(path, msg)
                    self.assertIn(words, msg)
                    for raw_words in ("JSONDecodeError", "Expecting value", "has no attribute", "Unexpected UTF-8 BOM"):
                        self.assertNotIn(raw_words, msg)
                self.assertEqual(open(path, "rb").read(), raw)             # never written over

    def test_a_drawer_bins_with_a_broken_file_makes_nothing(self):
        eng, root = self.write(b"[true]")
        c = Cozy("Rowan", eng)
        with self.assertRaisesRegex(ValueError, "the shop's CAM defaults file"):
            c.drawer_bins("Broken REVIEW ONLY NOT FOR MACHINE", **ARGS)
        self.assertFalse(c.store.exists("Broken REVIEW ONLY NOT FOR MACHINE Bins"))

    def test_a_name_it_does_not_know_is_said_not_silently_off(self):
        for name in ("cut_out_tab_leave_wood", "CUT_OUT_TABS_LEAVE_WOOD", "cut_out_tabs_leave_wood "):
            with self.subTest(name=name):
                eng, root = self.write(json.dumps({name: True}).encode())
                with self.assertRaises(ValueError) as cm:
                    BJ.tabs_leave_wood(eng.shop)
                msg = str(cm.exception)
                self.assertIn("names a setting this engine does not know", msg)
                self.assertIn(repr(name), msg)
                self.assertIn("it knows cut_out_tabs_leave_wood", msg)
                c = Cozy("Rowan", eng)
                with self.assertRaisesRegex(ValueError, "does not know"):
                    c.drawer_bins("Typo REVIEW ONLY NOT FOR MACHINE", **ARGS)

    def test_a_good_file_still_reads(self):
        for raw, want in ((b"{}", False), (b'{"cut_out_tabs_leave_wood": true}', True), (b'{"cut_out_tabs_leave_wood": "false"}', False),
                          (b'{\r\n  "cut_out_tabs_leave_wood": false\r\n}\r\n', False)):
            with self.subTest(raw=raw):
                eng, root = self.write(raw)
                self.assertIs(BJ.tabs_leave_wood(eng.shop), want)


class TheTreeSaysWhy(unittest.TestCase):
    @needs_body_cli
    def test_a_send_the_shop_default_refused_says_so_in_the_cam_tree_and_a_good_send_clears_it(self):
        import body_route_design as D
        eng, d, root = shop_copy()
        self.addCleanup(cleanup, d)
        dd = tempfile.mkdtemp(prefix="t3b_body_")
        self.addCleanup(cleanup, dd)
        export = D.build(dd)
        with open(os.path.join(root, FILE), "w", encoding="utf-8") as f:
            json.dump({KEY: "maybe"}, f)
        c = Cozy("Rowan", eng)
        r = c.import_solidcraft("Stool", export, name="Stool")
        self.assertIn("cut_out_tabs_leave_wood must be true or false", r["body_jobs"]["error"])
        with self.assertRaises(RuntimeError) as cm:
            c.cam_tree("Stool")
        msg = str(cm.exception)
        self.assertIn("the SHOP'S CAM DEFAULT refused it", msg)
        self.assertIn("cut_out_tabs_leave_wood must be true or false (got 'maybe')", msg)
        self.assertNotIn("no body jobs yet", msg)
        with open(os.path.join(root, FILE), "w", encoding="utf-8") as f:
            json.dump({KEY: False}, f)
        r = c.import_solidcraft("Stool", export, name="Stool")
        self.assertNotIn("error", r["body_jobs"])
        t = c.cam_tree("Stool")
        self.assertTrue(t["setups"])


if __name__ == "__main__":
    unittest.main()
