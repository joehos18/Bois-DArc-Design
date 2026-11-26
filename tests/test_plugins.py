"""Plugins: one folder + manifest, own worker process, permissions enforced, crash/hang cannot hurt the engine, never the Masso."""
import json
import os
import shutil
import tempfile
import time
import unittest

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.plugins import loader

REAL = loader.PLUGIN_DIRS[0]


def make_plugin(root, name, code, perms=("read_model", "write_files"), api="1", **extra):
    d = os.path.join(root, name)
    os.makedirs(d)
    man = dict(name=name, version="0.1", author="test", api=api, adds=["command"], entry="plugin:run", permissions=list(perms), **extra)
    with open(os.path.join(d, "manifest.json"), "w") as f:
        json.dump(man, f)
    with open(os.path.join(d, "plugin.py"), "w") as f:
        f.write(code)
    return d


class RealPlugins(unittest.TestCase):
    def test_first_plugins_load(self):
        reg = loader.discover()
        for n in ("relief_nc", "joinery", "rotary", "cozycheck"):
            self.assertIn(n, reg)
            self.assertTrue(reg[n]["ok"], reg[n]["errors"])
            self.assertEqual(reg[n]["warnings"], [])


class Sandbox(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng, cls.dir = temp_engine()
        cls.c = Cozy("Rowan", cls.eng)
        cls.pdir = tempfile.mkdtemp(prefix="cozy_plugins_")
        loader.PLUGIN_DIRS[:] = [cls.pdir]
        cls.old_state = loader.STATE
        loader.STATE = os.path.join(cls.pdir, "_state.json")
        cls.outside = os.path.join(tempfile.gettempdir(), "..", "cozy_should_not_exist.txt")
        make_plugin(cls.pdir, "good", "def run(ctx):\n    ctx.progress(50, 'half')\n    open(ctx.path('out.txt'), 'w').write('ok')\n    return {'n': ctx.inputs['n'] * 2}\n")
        make_plugin(cls.pdir, "escapes", "def run(ctx):\n    open(r'C:\\\\Users\\\\Public\\\\cozy_escape.txt', 'w').write('x')\n")
        make_plugin(cls.pdir, "phones_home", "import socket\ndef run(ctx):\n    socket.create_connection(('example.com', 80), 2)\n")
        make_plugin(cls.pdir, "engine_peek", "def run(ctx):\n    import cozy.core.api\n")
        make_plugin(cls.pdir, "crashes", "def run(ctx):\n    raise RuntimeError('boom from plugin')\n")
        make_plugin(cls.pdir, "hangs", "import time\ndef run(ctx):\n    while True: time.sleep(0.1)\n")
        make_plugin(cls.pdir, "spawns", "import subprocess\ndef run(ctx):\n    subprocess.run(['cmd', '/c', 'echo hi'])\n")
        make_plugin(cls.pdir, "wants_masso", "def run(ctx):\n    pass\n", perms=("read_model", "masso_send"))
        make_plugin(cls.pdir, "old_api", "def run(ctx):\n    return 1\n", api="0")

    @classmethod
    def tearDownClass(cls):
        loader.PLUGIN_DIRS[:] = [REAL]
        loader.STATE = cls.old_state
        shutil.rmtree(cls.pdir, ignore_errors=True)
        cleanup(cls.dir)

    def run_plugin(self, name, inputs=None, **kw):
        return self.c.wait(loader.run(self.c, name, inputs or {}, **kw), 60)

    def test_good_plugin(self):
        st = self.run_plugin("good", {"n": 21})
        self.assertEqual(st["status"], "done", st.get("error"))
        self.assertEqual(st["result"]["result"], {"n": 42})
        self.assertTrue(os.path.exists(os.path.join(st["result"]["out_dir"], "out.txt")))

    def test_write_outside_job_folder_refused(self):
        st = self.run_plugin("escapes")
        self.assertEqual(st["status"], "failed")
        self.assertIn("job folder", st["error"])
        self.assertFalse(os.path.exists(r"C:\Users\Public\cozy_escape.txt"))

    def test_no_network_without_permission(self):
        st = self.run_plugin("phones_home")
        self.assertEqual(st["status"], "failed")
        self.assertIn("internet", st["error"])

    def test_engine_internals_hidden(self):
        st = self.run_plugin("engine_peek")
        self.assertEqual(st["status"], "failed")
        self.assertIn("public API", st["error"])

    def test_no_programs_without_permission(self):
        st = self.run_plugin("spawns")
        self.assertEqual(st["status"], "failed")
        self.assertIn("run_programs", st["error"])

    def test_crash_is_reported_engine_fine(self):
        st = self.run_plugin("crashes")
        self.assertEqual(st["status"], "failed")
        self.assertIn("boom from plugin", st["error"])
        self.assertTrue(self.c.health()["ok"])

    def test_hang_cancel_kills_worker(self):
        j = loader.run(self.c, "hangs", {})
        time.sleep(1.5)
        st = self.c.cancel(j)
        self.assertEqual(st["status"], "cancelled")
        self.assertTrue(all(p.poll() is not None for p in self.eng.jobs.jobs[j]._procs))

    def test_time_limit(self):
        st = self.run_plugin("hangs", time_limit=2)
        self.assertEqual(st["status"], "timeout")

    def test_masso_never(self):
        reg = loader.discover()
        self.assertFalse(reg["wants_masso"]["ok"])
        self.assertTrue(any("Masso" in e or "permissions" in e for e in reg["wants_masso"]["errors"]))
        with self.assertRaises(loader.PluginError):
            loader.run(self.c, "wants_masso", {})

    def test_old_api_warns(self):
        reg = loader.discover()
        self.assertTrue(reg["old_api"]["ok"])
        self.assertTrue(reg["old_api"]["warnings"])

    def test_disable(self):
        loader.set_enabled("good", False)
        try:
            with self.assertRaises(loader.PluginError):
                loader.run(self.c, "good", {"n": 1})
        finally:
            loader.set_enabled("good", True)


if __name__ == "__main__":
    unittest.main()


class Template(unittest.TestCase):
    def test_starter_plugin_runs_and_passes(self):
        pd = tempfile.mkdtemp(prefix="cozy_tpl_")
        shutil.copytree(os.path.join(REAL, "_template"), os.path.join(pd, "board_cutout"))
        with open(os.path.join(pd, "board_cutout", "manifest.template.json")) as f:
            m = json.load(f)
        m["name"] = "board_cutout"
        with open(os.path.join(pd, "board_cutout", "manifest.json"), "w") as f:
            json.dump(m, f)
        old, old_state = list(loader.PLUGIN_DIRS), loader.STATE
        loader.PLUGIN_DIRS[:] = [pd]; loader.STATE = os.path.join(pd, "_s.json")
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            st = c.wait(loader.run(c, "board_cutout", {"width": 10, "length": 6, "date": "10-17-2026"}), 120)
            self.assertEqual(st["status"], "done", st.get("error"))
            self.assertTrue(st["result"]["result"]["audit"]["pass"])
            self.assertEqual(st["result"]["result"]["file"], "10-17-2026 Template Board Cutout.nc")
        finally:
            loader.PLUGIN_DIRS[:] = old; loader.STATE = old_state
            cleanup(d); shutil.rmtree(pd, ignore_errors=True)

    def test_template_is_not_loaded_as_a_plugin(self):
        self.assertNotIn("_template", loader.discover())
