"""T3c (11-18-2026), cause 1: every save of the shop's files is safe against a second writer.

THE CAUSE: shop._save wrote through ONE shared temp name (<file>.tmp) and replaced the file in one try. Two engines saving at once
wrote into the same temp file and raced to rename it: the checker's 2 x 60 writes left cam_defaults.json reading {...}} and 116 of
the 120 writes failed with raw "PermissionError: [WinError 5] Access is denied". Every writer of the shop's files goes through that
one save, each as read - change - write:
    Shop.set_cam_default (cam_defaults.json), Shop.import_tools and Shop.set_tool (tools.json), Shop.seed_feeds and Shop.set_feed
    (feeds.json).
THE RULES:
  * A save writes its own temp file (a name no other save uses) and replaces the file in one step. A temp file another writer left
    open never stops it, and no temp file is left behind.
  * A file another program holds open for a moment is waited for (retried); one held open longer than the wait is REFUSED in words
    that name the file, with nothing changed - never a raw PermissionError / WinError.
  * The read - change - write of each writer holds the file for that writer alone, so two writers never lose each other's change.
  * Reading a shop file while another program replaces it waits for it the same way; it never fails with raw Python words.
  * Two processes writing at once: the file is readable after every write, and every write is done or refused in words."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from common import cleanup, temp_engine
from cozy.libs import shop as S

KEY = "cut_out_tabs_leave_wood"
RAW = ("PermissionError", "WinError", "Traceback", "Errno", "FileNotFoundError", "JSONDecodeError")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable


def shop_copy():
    eng, d = temp_engine()
    root = os.path.join(d, "_shopdata")
    import shutil
    shutil.copytree(eng.shop.root, root, ignore=shutil.ignore_patterns("freelib", "pictures"))
    for f in ("cam_defaults.json",):
        if os.path.exists(os.path.join(root, f)):
            os.remove(os.path.join(root, f))
    return d, root


def leftovers(root):
    return sorted(f for f in os.listdir(root) if f.endswith((".tmp", ".lock")))


class Base(unittest.TestCase):
    def setUp(self):
        self.d, self.root = shop_copy()
        self.addCleanup(cleanup, self.d)
        self.shop = S.Shop(self.root)

    def writers(self):
        """every writer of the shop's files, each with the file it writes"""
        sh = self.shop
        rows = [{k: v for k, v in t.items() if k not in ("number", "joe")} for t in json.load(open(sh.tools_path, encoding="utf-8"))["tools"]]
        return [("set_cam_default", sh.cam_defaults_path(), lambda: sh.set_cam_default(KEY, True)),
                ("import_tools", sh.tools_path, lambda: mock.patch.object(S.tool_import, "import_catalog", return_value=rows).start()
                 and sh.import_tools("catalog.csv")),
                ("set_tool", sh.tools_path, lambda: sh.set_tool(5, flute_in=1.0)),
                ("seed_feeds", sh.feeds_path, lambda: sh.seed_feeds()),
                ("set_feed", sh.feeds_path, lambda: sh.set_feed(5, "oak", "profile", feed=80))]


class OwnTempFile(Base):
    def tearDown(self):
        mock.patch.stopall()

    def test_a_temp_file_another_writer_holds_open_does_not_stop_a_save(self):
        """the old shared temp name, held open by a second writer that is part way through: every writer still saves"""
        for name, path, call in self.writers():
            with self.subTest(writer=name):
                if not os.path.exists(path):
                    with open(path, "w", encoding="utf-8") as f:
                        f.write("{}")
                with open(path + ".tmp", "w", encoding="utf-8") as other:
                    other.write("{half written")
                    call()
                    with open(path, encoding="utf-8") as f:
                        json.load(f)                                   # readable, and its own
                os.remove(path + ".tmp")
                self.assertEqual(leftovers(self.root), [])
        self.assertIs(self.shop.cam_default(KEY), True)
        self.assertEqual(self.shop.tool(5)["flute_in"], 1.0)
        self.assertEqual(self.shop.feed(5, "oak", "profile")["feed"], 80)


class HeldOpen(Base):
    def test_a_file_held_open_for_a_moment_is_waited_for(self):
        self.shop.set_cam_default(KEY, False)
        p = self.shop.cam_defaults_path()
        f = open(p, "rb")
        threading.Timer(0.4, f.close).start()
        with mock.patch.object(S, "SAVE_WAIT_S", 5.0, create=True):
            self.shop.set_cam_default(KEY, True)
        self.assertIs(self.shop.cam_default(KEY), True)
        self.assertEqual(leftovers(self.root), [])

    def test_a_file_held_open_too_long_is_refused_in_words_and_nothing_changes(self):
        self.shop.set_cam_default(KEY, False)
        p = self.shop.cam_defaults_path()
        before = open(p, "rb").read()
        with open(p, "rb"), mock.patch.object(S, "SAVE_WAIT_S", 0.5, create=True):
            with self.assertRaises(Exception) as cm:
                self.shop.set_cam_default(KEY, True)
        msg = str(cm.exception)
        self.assertIn(p, msg)
        self.assertIn("could not be saved", msg)
        self.assertIn("nothing was changed", msg)
        for raw in RAW:
            self.assertNotIn(raw, msg)
            self.assertNotIn(raw, type(cm.exception).__name__)
        self.assertEqual(open(p, "rb").read(), before)
        self.assertEqual(leftovers(self.root), [])
        self.assertIs(self.shop.cam_default(KEY), False)


WORKER = r"""
import json, os, sys, time
sys.path.insert(0, sys.argv[1])
from cozy.libs import shop as S
root, who, n, out = sys.argv[2], sys.argv[3], int(sys.argv[4]), sys.argv[5]
s = S.Shop(root)
res = []
while not os.path.exists(os.path.join(root, "go")):
    time.sleep(0.005)
for i in range(n):
    try:
        if who == "reader":
            res.append(["read", repr(s.cam_default("cut_out_tabs_leave_wood")), repr(s.feed(5, "pine", "cutout")["feed"])])
        else:
            s.set_cam_default("cut_out_tabs_leave_wood", "true" if (i + (who == "b")) % 2 else "false")
            s.set_feed(5, f"{who}{i}", "profile", feed=50 + i)
            res.append(["ok", who, i])
    except Exception as e:
        res.append(["refused", type(e).__name__, str(e)])
json.dump(res, open(out, "w"))
"""


class TwoProcesses(Base):
    N = 40

    def test_two_writers_and_a_reader_at_once(self):
        self.shop.seed_feeds()
        w = os.path.join(self.d, "worker.py")
        with open(w, "w", encoding="utf-8") as f:
            f.write(WORKER)
        outs, procs = {}, []
        for who in ("a", "b", "reader"):
            outs[who] = os.path.join(self.d, f"out-{who}.json")
            procs.append(subprocess.Popen([PY, "-B", w, ROOT, self.root, who, str(self.N if who != "reader" else 3 * self.N), outs[who]],
                                          stdout=subprocess.PIPE, stderr=subprocess.PIPE))
        time.sleep(1.5)                                                # every process imported and waiting
        open(os.path.join(self.root, "go"), "w").close()
        for p in procs:
            o, e = p.communicate(timeout=600)
            self.assertEqual(p.returncode, 0, e.decode(errors="replace")[-2000:])
        os.remove(os.path.join(self.root, "go"))
        res = {who: json.load(open(outs[who])) for who in outs}
        for who, rows in res.items():
            for r in rows:
                with self.subTest(who=who, row=r[:2]):
                    self.assertIn(r[0], ("ok", "read", "refused"))
                    text = " ".join(map(str, r))
                    for raw in RAW:
                        self.assertNotIn(raw, text)
                    if r[0] == "refused":
                        self.assertIn("could not be", r[2])
        reads = [r for r in res["reader"] if r[0] == "read"]
        self.assertEqual(len(reads), 3 * self.N, [r for r in res["reader"] if r[0] != "read"][:3])      # always readable
        self.assertEqual({r[1] for r in reads} - {"True", "False", "None"}, set())   # (None: read before the first write)
        self.assertEqual(len({r[2] for r in reads}), 1)                               # the feed nobody writes reads the same every time
        done = {(r[1], r[2]) for who in ("a", "b") for r in res[who] if r[0] == "ok"}
        self.assertGreaterEqual(len(done), self.N)                    # most writes are done (the rest refused in words)
        with open(self.shop.cam_defaults_path(), encoding="utf-8") as f:
            self.assertIn(json.load(f)[KEY], (True, False))           # the file reads after all of it
        feeds = json.load(open(self.shop.feeds_path, encoding="utf-8"))["feeds"]
        for who, i in done:                                           # no write lost another's
            self.assertEqual(feeds.get(f"T5|{who}{i}|profile", {}).get("feed"), 50 + i, (who, i))
        self.assertEqual(leftovers(self.root), [])


if __name__ == "__main__":
    unittest.main()
