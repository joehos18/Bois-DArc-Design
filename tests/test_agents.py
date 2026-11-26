"""Several AI agents at once (10-19): Claude, GPT and Dory each build their own design in one engine. The locks keep each design
to its own agent, the change logs say who did what, and their CAM jobs run side by side and give exactly the programs a run on its
own gives. Also over the HTTP door, where the agents really come in (the window and the MCP servers call it)."""
import glob
import hashlib
import json
import os
import threading
import unittest
import urllib.request

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.core.store import Locked

PLATES = {                      # agent -> (document, blank w x h, outline)
    "Claude": ("Claude Plate", 8, 5, [[1, 1], [7, 1], [7, 4], [1, 4]]),
    "GPT": ("GPT Sign", 9, 4, [[1, 1], [8, 1], [8, 3], [1, 3]]),
    "Dory": ("Dory Shelf", 10, 4, [[1, 1], [9, 1], [9, 3], [1, 3]]),
}


def make_job(c, doc, w, h, pts):
    c.mfg_setup(doc, w=w, h=h, t="3/4", x=2, y=2, holddown="screws")
    c.mfg_geometry(doc, "outline", [dict(closed=True, pts=pts)])
    c.mfg_op(doc, "profile", ["outline"], label="Cutout")


def programs(eng, doc):
    """the generated programs' G-code, each by its file name (the job's own date is in the name, so names match between engines)"""
    rec = eng.store.recipe(doc)
    out = {}
    for f in sorted(glob.glob(os.path.join(eng.store.dir(doc), "**", "*.nc"), recursive=True)):
        with open(f, "rb") as fh:
            out[os.path.basename(f)] = hashlib.sha256(fh.read()).hexdigest()
    return out, rec


def lights(c, doc):
    return [q["light"] for s in c.mfg_state(doc)["tree"]["setups"] for q in s["programs"]]


class Agents(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng, cls.d = temp_engine()
        cls.c = {a: Cozy(a, cls.eng) for a in PLATES}
        for a, (doc, w, h, pts) in PLATES.items():
            make_job(cls.c[a], doc, w, h, pts)

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.d)

    def test_1_each_design_is_its_agents(self):
        claude, gpt, dory = (self.c[a] for a in ("Claude", "GPT", "Dory"))
        self.assertEqual(self.eng.store.lock_info("Claude Plate")["owner"], "Claude")
        self.assertEqual(gpt.whoami(), dict(caller="GPT", holds=["GPT Sign"]))
        # GPT may READ Claude's design, never write it
        self.assertEqual(gpt.mfg_state("Claude Plate")["ops"][0]["label"], "Cutout")
        before = self.eng.store.recipe_hash("Claude Plate")
        with self.assertRaises(Locked) as e:
            gpt.mfg_op("Claude Plate", "pocket", ["outline"], label="GPT was here", params=dict(depth=0.125))
        self.assertIn("locked by Claude", str(e.exception))
        with self.assertRaises(Locked):
            dory.mfg_set("Claude Plate", "op1", "tabs", 2)
        with self.assertRaises(Locked):
            gpt.unlock("Claude Plate")                                         # only the owner unlocks
        with self.assertRaises(Locked):
            gpt.lock("Claude Plate")
        self.assertEqual(self.eng.store.recipe_hash("Claude Plate"), before)   # untouched
        # nor can an agent take a name another agent's design already has
        with self.assertRaises(Locked):
            dory.mfg_setup("GPT Sign", w=6, h=4, t="3/4")
        claude.mfg_set("Claude Plate", "op1", "tabs", 2)                        # the owner can

    def test_2_change_logs_say_who(self):
        log = {e["caller"] for e in self.c["Claude"].history("Claude Plate", last=100)}
        self.assertEqual(log, {"Claude"})
        rows = self.c["Dory"].changes(last=500)
        self.assertEqual({r["caller"] for r in rows}, {"Claude", "GPT", "Dory"})
        self.assertTrue(all(r["doc"] == "GPT Sign" for r in self.c["Dory"].changes(caller="GPT")))
        self.assertEqual([r["time"] for r in rows], sorted(r["time"] for r in rows))
        who = {r["caller"]: r for r in self.c["Claude"].agents()}
        self.assertEqual([h["doc"] for h in who["Dory"]["holds"]], ["Dory Shelf"])

    def test_3_jobs_run_side_by_side_and_match_a_run_alone(self):
        # all three at once: each agent's job is its own, they overlap in time, and each ends green
        ids = {a: self.c[a].vector_generate(PLATES[a][0]) for a in PLATES}
        jobs = {a: self.c[a].wait(j, timeout=900) for a, j in ids.items()}
        for a, j in jobs.items():
            self.assertEqual(j["status"], "done", f"{a}: {j.get('error')}")
            self.assertEqual(j["caller"], a)
            self.assertEqual(set(lights(self.c[a], PLATES[a][0])), {"green"}, a)
        spans = sorted((j["started"], j["ended"]) for j in jobs.values())
        self.assertLess(spans[1][0], spans[0][1], "the jobs did not overlap - they ran one after another")
        # the same jobs, one at a time, in an engine of their own: the same G-code, byte for byte
        eng2, d2 = temp_engine()
        try:
            for a, (doc, w, h, pts) in PLATES.items():
                c2 = Cozy(a, eng2)
                make_job(c2, doc, w, h, pts)
                if a == "Claude":
                    c2.mfg_set(doc, "op1", "tabs", 2)                           # as test_1 left it
                j = c2.wait(c2.vector_generate(doc), timeout=900)
                self.assertEqual(j["status"], "done", j.get("error"))
                together, _ = programs(self.eng, doc)
                alone, _ = programs(eng2, doc)
                self.assertTrue(together, doc)
                self.assertEqual(together, alone, doc)
        finally:
            cleanup(d2)
        self.assertTrue({j["caller"] for j in self.c["Claude"].job_list()} >= set(PLATES))


class AgentsOverHttp(unittest.TestCase):
    """the agents come in over the engine's HTTP door at the same moment, each under its own name"""

    @classmethod
    def setUpClass(cls):
        from cozy.server import serve
        cls.eng, cls.d = temp_engine()
        cls.srv = serve(port=0, engine=cls.eng)
        cls.port = cls.srv.server_port
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cleanup(cls.d)

    def call(self, caller, command, **args):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/call", method="POST",
                                     data=json.dumps(dict(caller=caller, command=command, args=args)).encode())
        with urllib.request.urlopen(req, timeout=300) as r:
            return json.loads(r.read())

    def test_three_callers_at_once(self):
        out, errs = {}, []

        def agent(a):
            try:
                doc, w, h, pts = PLATES[a]
                out[a] = [self.call(a, "mfg_setup", doc=doc, w=w, h=h, t="3/4", x=2, y=2),
                          self.call(a, "mfg_geometry", doc=doc, id="outline", vectors=[dict(closed=True, pts=pts)]),
                          self.call(a, "mfg_op", doc=doc, type="profile", objects=["outline"], label="Cutout"),
                          self.call(a, "whoami")]
            except Exception as e:                                             # noqa: BLE001 - reported below
                errs.append((a, e))

        ts = [threading.Thread(target=agent, args=(a,)) for a in PLATES]
        for t in ts:
            t.start()
        for t in ts:
            t.join(300)
        self.assertFalse(errs, errs)
        for a, rs in out.items():
            self.assertTrue(all(r["ok"] for r in rs), (a, [r.get("error") for r in rs]))
            self.assertEqual(rs[-1]["result"]["caller"], a)
        # a write to someone else's design is refused with the owner's name, over HTTP too
        r = self.call("GPT", "mfg_set", doc="Dory Shelf", op_id="op1", field="tabs", value=3)
        self.assertFalse(r["ok"])
        self.assertEqual(r["type"], "Locked")
        self.assertIn("Dory", r["error"])
        ag = {x["caller"]: x for x in self.call("Joe", "agents")["result"]}
        self.assertEqual(sorted(ag), ["Claude", "Dory", "GPT"])
        self.assertTrue(all(len(ag[a]["holds"]) == 1 for a in PLATES))


if __name__ == "__main__":
    unittest.main()
