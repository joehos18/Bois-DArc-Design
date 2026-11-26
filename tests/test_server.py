"""The HTTP door: same commands as the Python API, structured errors, self-describing, local only."""
import copy
import threading
import unittest

from common import DOOR, cleanup, temp_engine
from cozy import client as cz
from cozy import server


class Server(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng, cls.dir = temp_engine()
        cls.srv = server.serve(port=0, engine=cls.eng)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_port}"
        cls.joe, cls.gpt = cz.Client("Joe", url=cls.url), cz.Client("GPT", url=cls.url)
        cls.joe.create(doc="Door", recipe=copy.deepcopy(DOOR))

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cleanup(cls.dir)

    def test_wait_over_http(self):
        """a job waited on over the HTTP door: a finished one answers at once, a running one comes back when the timeout runs out,
        an unknown id says so, and a missing timeout is capped (no server thread is tied up for good)"""
        import time
        from cozy.core.api import Cozy
        from cozy.core.jobs import JobManager
        c = Cozy("Joe", self.eng)
        fast = c.submit(lambda ctx: "ok", kind="test")
        slow = c.submit(lambda ctx: time.sleep(3) or "late", kind="test")
        t = time.time()
        self.assertEqual(self.joe.wait(job_id=fast, timeout=30)["status"], "done")
        self.assertEqual(self.joe.wait(job_id=slow, timeout=0.3)["status"], "running")
        self.assertLess(time.time() - t, 2.5)
        self.assertEqual(self.joe.wait(job_id=slow)["status"], "done")
        with self.assertRaises(cz.CozyError) as cm:
            self.joe.wait(job_id="job-nope")
        self.assertIn("no job", str(cm.exception))
        self.assertEqual(JobManager.WAIT_MAX, 3600.0)

    def test_bound_to_localhost(self):
        self.assertEqual(self.srv.server_address[0], "127.0.0.1")

    def test_health_and_api(self):
        self.assertTrue(self.joe.health()["ok"])
        a = self.joe.api()
        self.assertIn("tree", a["commands"])
        self.assertIn("send to the Masso", a["never"])

    def test_parts_over_http(self):
        names = sorted(p["name"] for p in self.gpt.parts(doc="Door"))
        self.assertEqual(names, ["panel", "rail_bot", "rail_top", "stile_L", "stile_R"])

    def test_lock_error_is_structured(self):
        with self.assertRaises(cz.CozyError) as e:
            self.gpt.set_parameter(doc="Door", name="DoorWidth", value=11.0)
        self.assertEqual(e.exception.kind, "Locked")
        self.assertIn("locked by Joe since", str(e.exception))

    def test_unknown_command(self):
        with self.assertRaises(cz.CozyError):
            self.joe.call("send_to_masso", doc="Door")


if __name__ == "__main__":
    unittest.main()
