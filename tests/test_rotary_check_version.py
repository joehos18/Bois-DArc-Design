"""CARD RV (rotary, 11-17-2026) - RED first: a rotary program checked by an engine whose rotary checks were different is not current.

Found by the independent check of the rotary cards R1 to R4 (verify-cards-rotary-1117, "seven things", 1): R2 and R3 change what the
rotary check says, but not which stored results count. A program the old engine checked stays green, and Publish wrote the Queen Anne
leg's Detail Finish - the program R2 refuses for its mortise slot - stamped "own audit PASS, CozyCheck PASS". A ROUND rotary job made
before the cards stays green under all four. The engine already has the cure in another place: 3D programs carry CAM3D_SAFETY_VERSION
in what makes them current (workspace._inputs_hash). Rotary programs carried none. And where R1 did make a block job stale, the light
blamed "the vectors, the stock or a choice" - none of which changed: the engine did.

What these tests ask:
  * a stored round job and a stored block job whose programs the UNCHANGED engine (bb7c9f29) generated and checked - every one of them
    green there, and published there - are yellow (STALE) here, the reason says the engine's rotary checks changed and not that the
    vectors, the stock or a choice changed, and PUBLISH refuses the job: nothing is published;
  * a program generated now records the rotary check version that judged it, and goes stale the moment that version is not the
    engine's any more (the next card that changes a verdict bumps it);
  * a flat job's programs are not touched by any of this.

The stored jobs (tests/data/rotary_made_by_bb7c9f29/) are what the unchanged engine wrote, made by tools/jobs.py in the cards-rotary-2
lane with the engine of record bb7c9f29: the job, its development file, its four programs, its state with the unchanged engine's own
verdicts. Two things are done to them here so they can live in any folder, and nothing else: the folder they were made in is written
back as the test's folder, and - because that folder is part of what the engine hashes (the development file's path) - each record's
inputs hash is stamped again with the unchanged engine's OWN formula (bb7c9f29's workspace._inputs_hash, frozen below), as that engine
would have stamped it in this folder. made.json holds the hashes as that engine stored them in its own folder, and the sha256 of every
program."""
import json
import os
import shutil
import unittest

from common import cleanup, temp_engine
from cozy.core.api import Cozy, Engine
from cozy.vector import workspace as W

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "rotary_made_by_bb7c9f29")


def bb7c9f29_inputs_hash(setup, p):
    """cozy/vector/workspace.py _inputs_hash at the engine of record bb7c9f29, word for word, its two version strings as they were"""
    eff = {k: v for k, v in p["eff"].items() if not (k == "face" and v == "top")}
    zone = [setup["part_zone"]] if setup.get("part_zone") else []
    generation = ["cozy-vector-1", "plunge-safety-1"] if p.get('kind') in (*W._CO.KINDS3D, 'adaptive', 'merged') else "cozy-vector-1"
    return W._h([generation, setup["date"], setup["job"], setup["stock"], setup["keepouts"], p["id"], p["file"], p["tool"], eff, p["geo"], p["prov"]]
                + zone)


def stored_job(d, kind):
    """the job the unchanged engine made, in a store at d: (cozy, doc, made)"""
    src = os.path.join(DATA, kind)
    made = json.load(open(os.path.join(src, "made.json"), encoding="utf-8"))
    store = os.path.join(d, "store")
    shutil.copytree(os.path.join(src, "job"), os.path.join(store, made["doc"]))
    root = json.dumps(store.replace("\\", "/"))[1:-1]
    for rel in ("recipe.json", os.path.join("cam", "vector", "state.json")):
        f = os.path.join(store, made["doc"], rel)
        text = open(f, encoding="utf-8").read().replace("{STORE}", root)
        open(f, "w", encoding="utf-8").write(text)
    c = Cozy("Rowan", Engine(projects=store))
    pl = W.plan(c, made["doc"])
    st = W.load_state(c, made["doc"])
    for s in pl["setups"]:
        for p in s["programs"]:
            st[p["id"]]["inputs_hash"] = bb7c9f29_inputs_hash(s, p)
    W._save_state(c, made["doc"], st)
    return c, made["doc"], made


class RotaryCheckVersion(unittest.TestCase):
    def stale_and_refused(self, kind):
        _, d = temp_engine()
        try:
            c, doc, made = stored_job(d, kind)
            self.assertTrue(made["unchanged_engine"]["all_green"], "the stored job was not green on the unchanged engine")
            t = W.tree(c, doc)
            progs = [q for s in t["setups"] for q in s["programs"]]
            self.assertEqual(sorted(q["id"] for q in progs), sorted(made["unchanged_engine"]["lights"]))
            green = [q["id"] for q in progs if q["light"] == "green"]
            self.assertEqual(green, [], f"a {kind} job whose programs the unchanged engine checked is still green here: {green} - the new "
                                        f"rotary checks never looked at them, and Publish would send them out stamped PASS")
            for q in progs:
                self.assertEqual(q["light"], "yellow", f"{q['id']}: {q['light']} {q['status']}")
                low = q["status"].lower()
                self.assertNotIn("the vectors, the stock or a choice changed", low,
                                 f"{q['id']}: the light blames the job, which did not change - the engine's checks did: {q['status']}")
                self.assertIn("check", low, f"{q['id']}: the light does not say the checks changed: {q['status']}")
                self.assertIn("engine", low, f"{q['id']}: the light does not say it is the engine that changed: {q['status']}")
            dest = os.path.join(d, "pub - REVIEW ONLY, NOT FOR MACHINE", "NC")
            with self.assertRaises(RuntimeError) as e:
                W.publish(c, doc, dest)
            self.assertIn("not every program is green", str(e.exception))
            self.assertFalse(os.path.exists(dest) and os.listdir(dest), "Publish refused the job but wrote programs anyway")
        finally:
            cleanup(d)

    def test_a_round_job_checked_by_the_unchanged_engine_is_stale_and_publish_refuses_it(self):
        self.stale_and_refused("round")

    def test_a_block_job_checked_by_the_unchanged_engine_is_stale_and_publish_refuses_it(self):
        self.stale_and_refused("block")

    def test_a_program_checked_now_carries_the_check_version_that_judged_it(self):
        self.assertTrue(hasattr(W, "ROTARY_CHECK_VERSION"), "the engine has no rotary check version: nothing can tell a program checked "
                                                            "by older rotary checks from one checked by these")
        _, d = temp_engine()
        try:
            c, doc, _ = stored_job(d, "block")
            W.generate(c, doc, "op1/rough", log=lambda *a: None)
            rec = W.load_state(c, doc)["op1/rough"]
            self.assertEqual(rec.get("rotary_check"), W.ROTARY_CHECK_VERSION, "the record does not say which rotary checks judged it")
            q = next(q for s in W.tree(c, doc)["setups"] for q in s["programs"] if q["id"] == "op1/rough")
            self.assertIn("own audit", q["status"] + " " + json.dumps(q.get("audit") or {}))     # (judged now, green or red)
            was = W.ROTARY_CHECK_VERSION
            try:
                W.ROTARY_CHECK_VERSION = was + "-next"                                         # the next card that changes a verdict
                q = next(q for s in W.tree(c, doc)["setups"] for q in s["programs"] if q["id"] == "op1/rough")
            finally:
                W.ROTARY_CHECK_VERSION = was
            self.assertEqual(q["light"], "yellow", f"a program judged by the old rotary checks is still {q['light']} under new ones")
            self.assertIn(was, q["status"], f"the light does not name the checks that judged it: {q['status']}")
            self.assertNotIn("the vectors, the stock or a choice changed", q["status"].lower())
        finally:
            cleanup(d)

    def test_a_flat_job_is_not_touched(self):
        """(passes before and after: the rotary check version is no part of a flat job)"""
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new("Flat", 8, 6, "3/4", date="11-17-2026")
            c.vector_add_shape("Flat", "rect", id="box", x0=1, y0=1, x1=5, y1=4)
            c.vector_add_op("Flat", "profile", ["box"])
            c.vector_add_op("Flat", "pocket", ["box"], depth=0.25)
            before = {q["id"]: q["inputs_hash"] for s in c.vector_tree("Flat")["setups"] for q in s["programs"]}
            was = getattr(W, "ROTARY_CHECK_VERSION", None)
            try:
                W.ROTARY_CHECK_VERSION = "anything else"
                after = {q["id"]: q["inputs_hash"] for s in c.vector_tree("Flat")["setups"] for q in s["programs"]}
            finally:
                if was is None:
                    del W.ROTARY_CHECK_VERSION
                else:
                    W.ROTARY_CHECK_VERSION = was
            self.assertTrue(before)
            self.assertEqual(before, after)
            pl = W.plan(c, "Flat")
            # Non-tabbed flat pocket (op2/main) still hashes identically to bb7c9f29;
            # tabbed profile (op1/main) includes TABS_CHECK_VERSION but never ROTARY_CHECK_VERSION.
            p_pocket = next(p for s in pl["setups"] for p in s["programs"] if p["id"] == "op2/main")
            s_pocket = next(s for s in pl["setups"] if any(p["id"] == "op2/main" for p in s["programs"]))
            self.assertEqual(before["op2/main"], bb7c9f29_inputs_hash(s_pocket, p_pocket),
                             "a flat pocket no longer hashes as the unchanged engine hashed it")
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
