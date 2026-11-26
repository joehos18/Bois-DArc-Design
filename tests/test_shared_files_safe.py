"""T3d (11-18-2026): EVERY file more than one writer shares is saved safely - and the tests catch lost writes.

THE CAUSE (the checker on T3c): T3c made the shop library's saves safe, but the same shared ".tmp" pattern lived on in every other
writer: tool_controllers.json (2 engines x 40 saves: 38 of 80 failed with raw WinError 32/5, 13 and 15 controllers lost),
machines\\<machine>.json, tools_custom.json, the loose-tenon files, design_clock.json, the free library's index and caches, and a
design's own files (recipe.json, the CAM and vector states, the body-jobs index, the proof cache, a picture's sidecar).
THE RULES:
  * ONE safe save (cozy/safefile.py) is used by every writer of a shared file: a temp file of its own, one-step replace, a held file
    waited for then refused in words. A read - change - write holds the file for that writer alone.
  * The hold is the THREAD's: another thread of the same engine waits like another engine does.
  * A lock whose writer died is taken over at once; one older than LOCK_STALE_S whatever it says. A live writer's lock is not stolen.
  * Three engines writing and one reading at once: EVERY write is done (none refused), every read reads, nothing is lost.
  * No module writes a shared file through its own temp-and-replace (a source scan; downloads to a USB stick are the send path and
    are not touched)."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from common import cleanup, temp_engine
from cozy.libs import shop as S

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
RAW = ("PermissionError", "WinError", "Traceback", "Errno", "FileNotFoundError", "JSONDecodeError")


def shop_copy():
    eng, d = temp_engine()
    root = os.path.join(d, "_shopdata")
    shutil.copytree(eng.shop.root, root, ignore=shutil.ignore_patterns("freelib", "pictures"))
    for f in ("cam_defaults.json", "tool_controllers.json", "design_clock.json", "tools_custom.json"):
        if os.path.exists(os.path.join(root, f)):
            os.remove(os.path.join(root, f))
    return d, root


def leftovers(*dirs):
    return sorted(f for d in dirs if os.path.isdir(d) for f in os.listdir(d) if f.endswith((".tmp", ".lock", ".part")))


WORKER = r"""
import json, os, sys, time, tempfile
root, shopdata, who, n, out = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]), sys.argv[5]
os.environ["COZY_SHOPDATA"] = shopdata
sys.path.insert(0, root)
from cozy.core.api import Cozy, Engine
c = Cozy("Joe", Engine(projects=tempfile.mkdtemp(prefix="t3d_w_")))
res = []
while not os.path.exists(os.path.join(shopdata, "go")):
    time.sleep(0.005)
for i in range(n):
    try:
        if who == "reader":
            r = [c.shop.cam_default("cut_out_tabs_leave_wood"), len(c.shop.tools()), len(c.tool_controllers()),
                 c.shop.feed(5, "pine", "cutout")["feed"]]
            res.append(["read", repr(r)])
        else:
            c.shop.set_cam_default("cut_out_tabs_leave_wood", bool(i % 2))
            c.shop.set_tool(5, **{f"note_{who}_{i}": i})
            c.shop.set_feed(5, f"{who}{i}", "profile", feed=50 + i)
            c.tool_controller_save(f"{who} {i}", 5, 60 + i, 20)
            c.design_clock_add(f"Clock {who}", 1)
            res.append(["ok", who, i])
    except Exception as e:
        res.append(["refused", type(e).__name__, str(e)])
json.dump(res, open(out, "w"))
"""


class ThreeEnginesAndAReader(unittest.TestCase):
    N = 25

    def test_every_write_is_done_and_nothing_is_lost(self):
        d, root = shop_copy()
        self.addCleanup(cleanup, d)
        S.Shop(root).seed_feeds()
        w = os.path.join(d, "worker.py")
        open(w, "w", encoding="utf-8").write(WORKER)
        outs, procs = {}, []
        for who in ("a", "b", "c", "reader"):
            outs[who] = os.path.join(d, f"out-{who}.json")
            procs.append(subprocess.Popen([PY, "-B", w, ROOT, root, who, str(self.N if who != "reader" else 4 * self.N), outs[who]],
                                          stdout=subprocess.PIPE, stderr=subprocess.PIPE))
        time.sleep(4.0)
        open(os.path.join(root, "go"), "w").close()
        for p in procs:
            o, e = p.communicate(timeout=900)
            self.assertEqual(p.returncode, 0, e.decode(errors="replace")[-2000:])
        os.remove(os.path.join(root, "go"))
        res = {who: json.load(open(outs[who])) for who in outs}
        for who in ("a", "b", "c"):
            self.assertEqual([r for r in res[who] if r[0] != "ok"], [], who)                 # EVERY write done
        self.assertEqual([r for r in res["reader"] if r[0] != "read"], [])                    # every read reads
        tool5 = next(t for t in json.load(open(os.path.join(root, "tools.json"), encoding="utf-8"))["tools"] if t.get("number") == 5)
        feeds = json.load(open(os.path.join(root, "feeds.json"), encoding="utf-8"))["feeds"]
        ctl = json.load(open(os.path.join(root, "tool_controllers.json"), encoding="utf-8"))
        clock = json.load(open(os.path.join(root, "design_clock.json"), encoding="utf-8"))["designs"]
        for who in ("a", "b", "c"):
            for i in range(self.N):
                self.assertEqual(tool5["joe"].get(f"note_{who}_{i}"), i, ("Joe's tool edit lost", who, i))
                self.assertEqual(feeds.get(f"T5|{who}{i}|profile", {}).get("feed"), 50 + i, ("feed lost", who, i))
                self.assertIn(f"{who} {i}", ctl, ("tool controller lost", who, i))
            self.assertEqual(clock[f"Clock {who}"]["total_min"], float(self.N), ("design minutes lost", who))
        self.assertEqual(leftovers(root), [])


class Threads(unittest.TestCase):
    """the hold is the thread's: four threads of ONE engine writing at once lose nothing"""
    def test_four_threads_of_one_engine(self):
        d, root = shop_copy()
        self.addCleanup(cleanup, d)
        sh = S.Shop(root)
        sh.seed_feeds()
        errors = []

        def work(k):
            try:
                for i in range(20):
                    sh.set_feed(5, f"t{k}x{i}", "profile", feed=40 + i)
                    sh.set_tool(5, **{f"t{k}_{i}": i})
            except Exception as e:                                     # noqa: BLE001
                errors.append(repr(e))
        ts = [threading.Thread(target=work, args=(k,)) for k in range(4)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(600)
        self.assertEqual(errors, [])
        feeds = sh._feeds()["feeds"]
        tool5 = sh.tool(5)
        for k in range(4):
            for i in range(20):
                self.assertEqual(feeds.get(f"T5|t{k}x{i}|profile", {}).get("feed"), 40 + i, (k, i))
                self.assertEqual(tool5["joe"].get(f"t{k}_{i}"), i, (k, i))
        self.assertEqual(leftovers(root), [])


class Locks(unittest.TestCase):
    def setUp(self):
        self.d, self.root = shop_copy()
        self.addCleanup(cleanup, self.d)
        self.shop = S.Shop(self.root)
        self.lock = self.shop.feeds_path + ".lock"

    def test_a_dead_writers_lock_is_taken_over_at_once(self):
        p = subprocess.run([PY, "-c", "import os; print(os.getpid())"], capture_output=True, text=True)
        dead = int(p.stdout.strip())                                   # that process has ended
        with open(self.lock, "w") as f:
            f.write(f"{dead} 1 {time.time():.3f}")
        t0 = time.monotonic()
        self.shop.set_feed(5, "oak", "profile", feed=70)
        self.assertLess(time.monotonic() - t0, 5.0)
        self.assertEqual(self.shop.feed(5, "oak", "profile")["feed"], 70)
        self.assertFalse(os.path.exists(self.lock))

    def test_an_old_lock_is_taken_over_whatever_it_says(self):
        with open(self.lock, "w") as f:
            f.write(f"{os.getpid()} 1 0")                              # says a live process, but it is old
        old = time.time() - 3600
        os.utime(self.lock, (old, old))
        self.shop.set_feed(5, "ash", "profile", feed=71)
        self.assertEqual(self.shop.feed(5, "ash", "profile")["feed"], 71)

    def test_a_live_writers_lock_is_waited_for_then_refused_in_words(self):
        release = threading.Event()

        def hold():
            with S._held(self.shop.feeds_path):
                release.wait(5)
        t = threading.Thread(target=hold)
        t.start()
        time.sleep(0.3)
        try:
            with mock.patch.object(S, "SAVE_WAIT_S", 0.5):
                with self.assertRaises(Exception) as cm:
                    self.shop.set_feed(5, "elm", "profile", feed=72)
        finally:
            release.set()
            t.join()
        msg = str(cm.exception)
        self.assertIn("could not be saved", msg)
        self.assertIn(self.shop.feeds_path, msg)
        for raw in RAW:
            self.assertNotIn(raw, msg)
        self.shop.set_feed(5, "elm", "profile", feed=72)               # let go: it saves
        self.assertEqual(self.shop.feed(5, "elm", "profile")["feed"], 72)


class EveryWriter(unittest.TestCase):
    """each listed writer saves while the old shared temp name is held open by another writer, and leaves nothing behind"""
    def test_each_writer_with_the_old_temp_name_held_open(self):
        d, root = shop_copy()
        self.addCleanup(cleanup, d)
        with mock.patch.dict(os.environ, {"COZY_SHOPDATA": root}), mock.patch.object(S, "SHOPDATA", root):
            from cozy.core.api import Cozy, Engine
            eng = Engine(projects=os.path.join(d, "store"))
            eng.shop = S.Shop(root)
            c = Cozy("Joe", eng)
            c.vector_new("Held REVIEW ONLY NOT FOR MACHINE", 8, 6, 0.75, date="11-18-2026")
            recipe = c.store.p("Held REVIEW ONLY NOT FOR MACHINE", "recipe.json")
            from cozy.addins import loose_tenons as LT
            cases = (("tool controllers", os.path.join(root, "tool_controllers.json"), lambda: c.tool_controller_save("Held", 5, 60, 20)),
                     ("the machine", os.path.join(root, "machines", "onefinity_elite_foreman_masso_g3.json"),
                      lambda: c.machine_set("accel_in_s2", 20)),
                     ("the bits Joe added", os.path.join(root, "tools_custom.json"), lambda: c.tool_add(41, "flat", 0.25, 1.0, "Held bit")),
                     ("the design clock", os.path.join(root, "design_clock.json"), lambda: c.design_clock_add("Held", 3)),
                     ("loose tenons", LT._path("loose_tenons.json"), lambda: LT._save("loose_tenons.json", LT.stock())),
                     ("a recipe", recipe, lambda: c.vector_add_shape("Held REVIEW ONLY NOT FOR MACHINE", "rect", id="b", x0=1, y0=1, x1=3, y1=3)),
                     ("a tool controller taken out", os.path.join(root, "tool_controllers.json"), lambda: c.tool_controller_remove("Held")),
                     ("the timing calibration", os.path.join(root, "timing.json"),
                      lambda: __import__("cozy.cam.timing", fromlist=["x"]).record_actual("flat", 10, 12, path=os.path.join(root, "timing.json"))))
            for what, path, call in cases:
                with self.subTest(what):
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    if not os.path.exists(path):
                        open(path, "w", encoding="utf-8").write("{}")
                    with open(path + ".tmp", "w", encoding="utf-8") as other:
                        other.write("{half written")
                        call()
                    json.load(open(path, encoding="utf-8"))
                    os.remove(path + ".tmp")
                    self.assertEqual([f for f in leftovers(os.path.dirname(path)) if not f.endswith(".part")], [])
            c.tool_remove(41)


class TheSearch(unittest.TestCase):
    """no module writes through its own temp-and-replace: the one safe save does it (the stick send is not touched)"""
    ALLOWED = {"safefile.py": "the one safe save", "masso_send.py": "the USB stick send path (Joe's click) - not touched"}

    def test_no_writer_of_its_own(self):
        found = []
        for dd, _, fs in os.walk(os.path.join(ROOT, "cozy")):
            for f in fs:
                if f.endswith(".py") and f not in self.ALLOWED:
                    for n, line in enumerate(open(os.path.join(dd, f), encoding="utf-8", errors="replace"), 1):
                        if re.search(r"os\.replace\(", line) and not line.lstrip().startswith("#"):
                            found.append(f"{os.path.relpath(os.path.join(dd, f), ROOT)}:{n}")
        self.assertEqual(found, [], f"{len(found)} writers of their own")


if __name__ == "__main__":
    unittest.main()
