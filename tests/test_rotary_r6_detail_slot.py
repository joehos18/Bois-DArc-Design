"""CARD R6 (rotary, 11-18-2026) - RED first: THE ROTARY DETAIL FINISH MUST NOT CUT A FULL-WIDTH SLOT OVER THE BIT'S LIMIT.

Found on Joe's Queen Anne leg (the card writer's own measure, tools/leg_slot.py, cards-rotary-2-1117): the Detail Finish (T7, the 1/4 in
ball) follows the design into the narrow mortise the 1/2 in ball of the Deep Finish could not reach and cuts it in ONE pass - full width,
3/4 in deep - 0.1785 sq in of wood where T7's limit is 0.0625 (2.9 x). The rotary check (R2 / R2b) refuses it, so the job never goes green.

The contract (Rowan, as for GPT's R5 on the Rough): repair ONLY the passes over the limit; every pass already within it keeps its bytes;
every untouched program byte-identical; a changed finish program goes stale once, through a version, with plain words; nothing is
published that is over. The Rough generator is not touched.

The stored job (tests/data/rotary_r6_made_by_81bf436a7/slot/, made by tools/jobs_r6.py in the cards-rotary-2 lane with the engine before
R6, 81bf436a7): a round spindle in a 3 in x 4 in blank with a narrow groove along it that only the Detail Finish's rows reach down (the
Rest Rough's 1/4 in flat runs on rows beside its middle), and a wider one opposite for the Rest Rough. There the Rough, the Rest Rough
and the Deep Finish passed, and the Detail Finish was REFUSED by the rotary check: "T7 OVERLOADED: 1 pass(es) ... the most 0.1284 sq in
... where the wood stood 0.562 in" over the tip - 2.05 x T7's 0.0625, the leg's case in small. Its records' inputs hashes are stamped again for the test's folder with that engine's
OWN formula (frozen below, word for word), as it would have stamped them here; nothing else is changed.

The tests ask:
  * the finish programs made before R6 are STALE, with words that say the rotary finish changed (not the job, not the checks); the Rough
    is untouched (green); Publish refuses;
  * Generate makes the job green: the Rough is not regenerated, the Deep Finish comes out byte for byte as before, and the Detail Finish
    is the old program with ONLY raised copies added - each copy just before a pass the check measured over the limit (this test's own
    measure of the old program, every pass), every copy the pass itself lifted straight out by one amount (the same X, every Z the same
    amount higher, the same feeds), every old line still there and in order; measured again from the same wood, no pass is over;
  * the stepping is said where a person reads it (the tree's status, the program header, the READ FIRST), and Publish sends the stepped
    program and nothing over the limit (CALL 70: what turns green is tested through Publish)."""
import json
import math
import os
import shutil
import unittest

import numpy as np

from common import cleanup, temp_engine
from cozy.cam import cozycheck_m4 as CC4
from cozy.core.api import Cozy, Engine
from cozy.vector import workspace as W

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "rotary_r6_made_by_81bf436a7", "slot")


def before_r6_inputs_hash(setup, p):
    """cozy/vector/workspace.py _inputs_hash at 81bf436a7 (the engine before R6), word for word, for a ROUND rotary job: bb7c9f29's
    formula + the rotary check version (a round job has no block section).

    That engine's checks were rotary-check-7. This card is about the FINISH changing, not the checks: a later card that changes the
    rotary checks bumps their version (TASK_004, 11-22: rotary-check-8), and stamped with -7 every program here would then be stale
    for THAT reason - the Rough too - and nothing of R6 would be tested. So the job is stamped as that engine would have stamped it
    under the checks in force now: W.ROTARY_CHECK_VERSION, here and in each record (stored_slot)."""
    eff = {k: v for k, v in p["eff"].items() if not (k == "face" and v == "top")}
    zone = [setup["part_zone"]] if setup.get("part_zone") else []
    if (setup.get("rotary") or {}).get("section"):
        zone = zone + [["rotary block", setup["rotary"]["section"]]]
    if setup.get("rotary"):
        zone = zone + [["rotary check", W.ROTARY_CHECK_VERSION]]
    generation = ["cozy-vector-1", "plunge-safety-1"] if p.get('kind') in (*W._CO.KINDS3D, 'adaptive', 'merged') else "cozy-vector-1"
    return W._h([generation, setup["date"], setup["job"], setup["stock"], setup["keepouts"], p["id"], p["file"], p["tool"], eff, p["geo"], p["prov"]]
                + zone)


def stored_slot(d):
    made = json.load(open(os.path.join(DATA, "made.json"), encoding="utf-8"))
    store = os.path.join(d, "store")
    shutil.copytree(os.path.join(DATA, "job"), os.path.join(store, made["doc"]))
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
            st[p["id"]]["inputs_hash"] = before_r6_inputs_hash(s, p)
    for rec in st.values():                                    # (the stored records say rotary-check-7: see before_r6_inputs_hash)
        if isinstance(rec, dict) and rec.get("rotary_check"):
            rec["rotary_check"] = W.ROTARY_CHECK_VERSION
    W._save_state(c, made["doc"], st)
    return c, made["doc"], made


def lines_of(path):
    with open(path, encoding="ascii") as fh:
        return fh.read().splitlines()


class _EveryPass(CC4.RotaryLoad):
    """this test's own record of every pass's load: the check's sections and window (RotaryLoad.close_pass), each pass kept"""
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.over_lines, self.loads = [], []

    def close_pass(self):
        pts = list(self.pts)
        if pts:
            X, A, Z = (np.array([q[i] for q in pts]) for i in (0, 1, 2))
            sect, _ = self.sec.sections(list(zip(X, A, Z)), self.prof, self.rmax)
            o = np.argsort(X, kind="stable")
            cs = np.r_[0.0, np.cumsum(sect[o])]
            i0, i1 = np.searchsorted(X[o], X[o] - self.rmax, "left"), np.searchsorted(X[o], X[o] + self.rmax, "right")
            load = np.empty(len(X))
            load[o] = (cs[i1] - cs[i0]) / np.maximum(i1 - i0, 1)
            self.loads.append(float(load.max()))
            if load.max() > self.lim + CC4.LOAD_TOL_IN2:
                self.over_lines.append((min(q[3] for q in pts), max(q[3] for q in pts)))
        super().close_pass()


def every_pass(path, npz, dia, length):
    """(the lines of each pass over the limit, the most load, the limit) - the program measured from the wood in npz, on its own"""
    rot = dict(dia=dia, x0=0.0, x1=length, res_x=0.02, res_a=1.0)
    wood = CC4.RotaryWood(dia, 0.0, length, 0.02, 1.0)
    wood.R = np.load(npz)["R"].astype(np.float64)
    sec = CC4.RotarySection(wood, rot, npz)
    P = CC4.parse(path)
    prof, rmax = CC4.tool_shape(P["tool"])
    LD = _EveryPass(sec, wood, P["tool"], prof, rmax)
    prev = None
    for (k, x, y, z, f, ln), (a, inv) in zip(P["moves"], P["amoves"]):
        if None in (x, z):
            prev = (x, z, a)
            continue
        if prev is not None and None not in prev:
            px, pz, pa = prev
            LD.feed(px, pa, pz, x, a, z, ln) if k == 1 else LD.close()
        prev = (x, z, a)
    LD.close()
    return LD.over_lines, max(LD.loads), LD.lim


def blocks(lines):
    """[(first line number, its lines)]: the program cut at every "G0 X" (a pass's start); a block runs to the next one"""
    cut = [i for i, s in enumerate(lines) if s.startswith("G0 X")]
    return [(0, lines[:cut[0]])] + [(a + 1, lines[a:b]) for a, b in zip(cut, cut[1:] + [len(lines)])]


def words_of(line):
    return {w[0]: w[1:] for w in line.split()[1:]}


def lifted(copy, orig):
    """the lift (> 0) when `copy` is `orig`'s pass raised straight out - its "G0 X" the same, then every feed line the same words with
    every Z the same amount higher - and ends with one move up (no table turn); else None"""
    cut_c = [s for s in copy if s.startswith("G1")]
    cut_o = [s for s in orig if s.startswith("G1")]
    if copy[0] != orig[0] or len(cut_c) != len(cut_o) or not cut_o:
        return None
    if [s for s in copy if not s.startswith(("G0 X", "G0 Z", "G1"))]:
        return None
    lifts = []
    for a, b in zip(cut_c, cut_o):
        wa, wb = words_of(a), words_of(b)
        if set(wa) != set(wb) or wa.get("X") != wb.get("X") or wa.get("F") != wb.get("F"):
            return None
        if "Z" in wa:
            lifts.append(float(wa["Z"]) - float(wb["Z"]))
    if not lifts or min(lifts) <= 0.001 or max(lifts) - min(lifts) > 0.00015:
        return None
    return float(np.mean(lifts))


class DetailFinishSlot(unittest.TestCase):
    def test_finish_programs_made_before_r6_are_stale_in_plain_words_and_publish_refuses(self):
        _, d = temp_engine()
        try:
            c, doc, made = stored_slot(d)
            self.assertEqual(made["before_r6"]["lights"]["op1/main"].split(" | ")[0], "red")
            self.assertIn("OVERLOADED", made["before_r6"]["lights"]["op1/main"])
            q = {x["id"]: x for s in W.tree(c, doc)["setups"] for x in s["programs"]}
            for pid in ("op1/rough", "op1/rest"):
                self.assertEqual(q[pid]["light"], "green", f"{pid} is not a finish - R6 must not touch it: {q[pid]['status']}")
            for pid in ("op1/deep", "op1/main"):
                self.assertEqual(q[pid]["light"], "yellow", f"{pid} made before R6 is still {q[pid]['light']}: {q[pid]['status']}")
                low = q[pid]["status"].lower()
                self.assertIn("rotary finish changed", low, f"{pid}: the light does not say the finish changed: {q[pid]['status']}")
                self.assertIn("steps", low, q[pid]["status"])
                self.assertNotIn("the vectors, the stock or a choice changed", low, q[pid]["status"])
                self.assertNotIn("rotary checks changed", low, f"{pid}: the checks did not change: {q[pid]['status']}")
            dest = os.path.join(d, "pub - REVIEW ONLY, NOT FOR MACHINE", "NC")
            with self.assertRaises(RuntimeError) as e:
                W.publish(c, doc, dest)
            self.assertIn("not every program is green", str(e.exception))
            self.assertFalse(os.path.exists(dest) and os.listdir(dest))
        finally:
            cleanup(d)

    def test_the_slot_is_cut_in_steps_within_the_limit_and_nothing_else_changes(self):
        _, d = temp_engine()
        try:
            c, doc, made = stored_slot(d)
            job = os.path.join(d, "store", doc)
            st0 = W.load_state(c, doc)
            old = {pid: os.path.join(job, made["programs"][pid]["file"]) for pid in made["programs"]}
            W.generate_all(c, doc, log=lambda *a: None)
            t = W.tree(c, doc)
            q = {x["id"]: x for s in t["setups"] for x in s["programs"]}
            self.assertTrue(t["all_green"], "the slot job is not green: " + " || ".join(f"{k}: {v['light']} {v['status'][:400]}" for k, v in q.items()))
            st = W.load_state(c, doc)
            # untouched: the Rough and the Rest Rough not regenerated; the Deep Finish (no pass over) regenerated byte for byte
            for pid in ("op1/rough", "op1/rest"):
                self.assertEqual(st[pid]["time"], st0[pid]["time"], f"{pid} was regenerated")
            # Deep Finish (post-TASK_016 shoulder-clear lift): passes green with zero stepping needed
            self.assertTrue(st["op1/deep"]["pass"] and not st["op1/deep"].get("fails"), st["op1/deep"].get("fails"))
            self.assertTrue(st["op1/deep"]["audit"]["pass_"] and st["op1/deep"]["cozycheck"]["pass_"])
            self.assertFalse(st["op1/deep"].get("stepped"), "Deep Finish should not need stepping")
            # the Detail Finish: measure the unstepped first_try (post-TASK_016 shoulder-clear) from the Deep Finish's wood,
            # then prove the stepper added ONLY lifted copies on overloaded passes and left every other pass byte-identical
            first_try = (st["op1/main"].get("stepped") or {}).get("first_try") or {}
            self.assertTrue(first_try.get("file", "").endswith(".refused") and os.path.exists(first_try["file"]))
            base_main = first_try["file"]
            npz = os.path.join(os.path.dirname(os.path.dirname(st["op1/deep"]["file"])), "own_rotary", "rotary_wood.npz")
            over, most_old, lim = every_pass(base_main, npz, 3.0, 4.0)
            self.assertTrue(over, "the unstepped Detail Finish has no pass over the limit - nothing to test")
            self.assertGreater(most_old, lim + CC4.LOAD_TOL_IN2)
            new_f = st["op1/main"]["file"]
            O, N = blocks(lines_of(base_main)), blocks(lines_of(new_f))
            head_o = [s for s in O[0][1] if not s.startswith("(")]
            head_n = [s for s in N[0][1] if not s.startswith("(")]
            self.assertEqual(head_n, head_o, "the program's code before the first pass changed")
            i, j, copies = 1, 1, []
            while j < len(N):
                if i < len(O) and N[j][1] == O[i][1]:
                    i, j = i + 1, j + 1
                    continue
                self.assertLess(i, len(O), f"lines added after the last pass of the old program (new line {N[j][0]})")
                lift = lifted(N[j][1], O[i][1])
                self.assertIsNotNone(lift, f"new line {N[j][0]}: {N[j][1][:4]} is neither the old pass at old line {O[i][0]} nor it raised "
                                           f"straight out - an old pass changed, or something else was added")
                first, last = O[i][0], O[i][0] + len(O[i][1]) - 1
                self.assertTrue(any(a <= last and b >= first for a, b in over),
                                f"a copy was added before the pass at old line {first}, which was NOT over the limit (over: {over[:10]})")
                copies.append((first, lift))
                j += 1
            self.assertEqual(i, len(O), "old passes are missing from the new program")
            stepped = {a for a, _ in copies}
            for a, b in over:                                   # every pass over the limit got its steps
                home = next(first for first, ls in O if first <= a <= first + len(ls) - 1)
                self.assertIn(home, stepped, f"the pass over the limit at old lines {a}-{b} was not stepped")
            # measured again from the same wood: nothing over; the record and the check say the same
            over_new, most_new, _ = every_pass(new_f, npz, 3.0, 4.0)
            self.assertEqual(over_new, [], f"passes still over the limit after stepping: {over_new[:5]}")
            self.assertLessEqual(most_new, lim + CC4.LOAD_TOL_IN2)
            ck = st["op1/main"]["audit"]["checks"]
            self.assertLessEqual(ck["max_load_in2"], lim + CC4.LOAD_TOL_IN2)
            # said where a person reads it
            self.assertIn("STEPPED", q["op1/main"]["status"], q["op1/main"]["status"])
            self.assertIn("STEPPED", " ".join(s for s in lines_of(new_f) if s.startswith("(")))
            self.assertTrue(all(len(s) <= 100 for s in lines_of(new_f) if s.startswith("(")))
            first_try = (st["op1/main"].get("stepped") or {}).get("first_try") or {}
            self.assertTrue(first_try.get("file", "").endswith(".refused") and os.path.exists(first_try["file"]))
            self.assertFalse(os.path.exists(first_try["file"][:-len(".refused")]), "the first try, over the limit, is still an .nc program")
            # Publish (CALL 70): the stepped program goes out, nothing over the limit
            dest = os.path.join(d, "pub - REVIEW ONLY, NOT FOR MACHINE", "NC")
            W.publish(c, doc, dest)
            pub = [os.path.join(dest, x) for x in os.listdir(dest) if x.endswith(".nc") and "Detail Finish" in x]
            self.assertEqual(len(pub), 1, os.listdir(dest))
            self.assertEqual(open(pub[0], "rb").read(), open(new_f, "rb").read())
            over_pub, _, _ = every_pass(pub[0], npz, 3.0, 4.0)
            self.assertEqual(over_pub, [])
            sheets = [os.path.join(r, x) for r, _, fs in os.walk(os.path.dirname(dest)) for x in fs if x == "READ FIRST.md"]
            self.assertTrue(sheets, "no READ FIRST was published")
            self.assertIn("Cut in steps", open(sheets[0], encoding="utf-8").read())
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
