import subprocess
import sys
import time
import unittest

import common  # noqa: F401
from cozy.core.jobs import JobManager


class Jobs(unittest.TestCase):
    def setUp(self):
        self.m = JobManager()

    def test_done_with_progress_and_log(self):
        def fn(ctx, n):
            for i in range(n):
                ctx.progress(100 * i / n, f"step {i}")
                ctx.log(f"did {i}")
            return {"n": n}
        j = self.m.submit(fn, 3, kind="t", caller="Rowan")
        st = self.m.wait(j, 10)
        self.assertEqual(st["status"], "done")
        self.assertEqual(st["result"], {"n": 3})
        self.assertEqual(st["progress"], 100.0)
        self.assertEqual(len(st["log"]), 3)
        self.assertEqual(st["caller"], "Rowan")

    def test_returns_at_once(self):
        t = time.time()
        j = self.m.submit(lambda ctx: time.sleep(1.0))
        self.assertLess(time.time() - t, 0.3)
        self.assertIn(self.m.status(j)["status"], ("queued", "running"))
        self.m.wait(j, 5)

    def test_failure_says_why(self):
        def bad(ctx):
            raise ValueError("pocket narrower than the bit")
        st = self.m.wait(self.m.submit(bad), 5)
        self.assertEqual(st["status"], "failed")
        self.assertIn("pocket narrower than the bit", st["error"])

    def test_a_refusal_for_people_reads_without_a_python_type(self):
        """Sawyer 10-23: the command line read "NotImplementedError: CAM for a door ..."; a bug still names its type"""
        def refuse(ctx):
            raise NotImplementedError("CAM for this door is not built yet")
        st = self.m.wait(self.m.submit(refuse), 5)
        self.assertEqual((st["status"], st["error"]), ("failed", "CAM for this door is not built yet"))
        def bug(ctx):
            return {}["missing"]
        st = self.m.wait(self.m.submit(bug), 5)
        self.assertTrue(st["error"].startswith("KeyError"), st["error"])

    def test_cancel_cooperative(self):
        def slow(ctx):
            for i in range(200):
                ctx.progress(i / 2)
                time.sleep(0.05)
        j = self.m.submit(slow)
        time.sleep(0.2)
        st = self.m.cancel(j)
        self.assertEqual(st["status"], "cancelled")

    def test_cancel_kills_worker_process(self):
        holder = {}

        def worker(ctx):
            p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], creationflags=0x08000000)
            holder["p"] = p
            ctx.attach(p)
            p.wait()
        j = self.m.submit(worker)
        time.sleep(0.5)
        t = time.time()
        st = self.m.cancel(j)
        self.assertEqual(st["status"], "cancelled")
        self.assertIsNotNone(holder["p"].poll(), "worker process still alive after cancel")
        self.assertLess(time.time() - t, 8)

    def test_time_limit(self):
        def slow(ctx):
            for _ in range(100):
                ctx.check()
                time.sleep(0.05)
        st = self.m.wait(self.m.submit(slow, time_limit=0.5), 10)
        self.assertEqual(st["status"], "timeout")


if __name__ == "__main__":
    unittest.main()
