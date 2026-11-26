"""CARD R2c-1 (rotary, 11-17-2026) - RED first: no made-up figure and no unjudged cut in the rotary check.

Found while making R2c (cards-rotary-2-1117, CARDS-REPORT-R2c.txt): routes by which a rotary program's bit reached the check with no
limit, or with a limit nobody set:
  1. a bit with no bit-load limit in any table - T4 and T6 (the 1/8 in flats: CozyCheck's tool_shape returns before the library is
     read, and no table has them), a library bit with none, a job's own table naming the bit with no value - was measured and only
     WARNED "measured, not judged": the program passed with its load unjudged;
  2. a program with more than one "T.. M6": the reader keeps only the LAST bit, so every move was judged with that bit's shape and
     limit;
  3. a bit with no plunge limit was judged against a silent 0.3 in; and T10's 0.0 in the library (the dovetail must never go straight
     down into wood: it cuts with its side) was never read;
  4. the flat check (run_job) wrote a job's own "load_limit" table into the shared table for the rest of the process, so a later job -
     a rotary one too - was judged by that job's figures.
What these tests ask: 1 refused in plain words ("T4: no bit-load limit on file for the rotary check - the load was not checked"), no
limit invented; 2 refused in words (one bit per program); 3 no silent 0.3 - "no plunge limit on file for T4, plunge depths reported,
not judged" - and T10 read as "no plunge into wood at all"; 4 each job's table is that job's only. Through Generate and Publish: a
rotary job whose Rest Rough is T4 is refused there with the words, and nothing is published. A job's own table still wins."""
import os
import unittest

import numpy as np

from common import cleanup, temp_engine
from cozy.cam import cozycheck_m4 as CC4
from cozy.core.api import Cozy
from cozy.vector import bits as VB
from cozy.vector import workspace as W

HEAD = ["G90 G94 G17", "G20", "G28 G91 Z0.", "G90", "T{t} M6", "S18000 M3", "G4 P2000", "G54"]
TAIL = ["M5", "G28 G91 Z0.", "G90", "M30"]
ROUND = dict(dia=3.0)
BLOCK = dict(dia=3.0, section=dict(rect=[2.0, 2.0], axis=[1.0, 1.0], up_deg=90.0))      # faces 1.0 from the line, level at A0
NOLIMIT = "no bit-load limit on file for the rotary check - the load was not checked"


def nc(d, name, tool, body, head=None):
    f = os.path.join(d, name + ".nc")
    with open(f, "w", encoding="ascii", newline="\n") as fh:
        fh.write("\n".join([f"(R2c-1 TEST - {name})"] + (head or [h.format(t=tool) for h in HEAD]) + body + TAIL) + "\n")
    return f


def along(a, tip, x0=-0.5, x1=4.0, up=2.5):
    return [f"G0 Z{up:.4f}", f"G93 G1 A{a:.4f} F1200.0", "G94", f"G0 X{x0:.4f}", f"G0 Z{tip:.4f}", f"G1 X{x1:.4f} F150", f"G0 Z{up:.4f}"]


def plunge(x, z, up=2.5):
    return [f"G0 Z{up:.4f}", "G93 G1 A0.0000 F1200.0", "G94", f"G0 X{x:.4f}", "G0 Z1.6000", f"G1 Z{z:.4f} F30", f"G0 Z{up:.4f}"]


def check(d, f, blank=ROUND, limit=None):
    job = dict(name="r2c", out=os.path.join(d, "out-" + os.path.basename(f)[:-3]),
               rotary=dict(dia=blank["dia"], x0=0.0, x1=6.0, res_x=0.02, res_a=1.0, core_r=0.1, section=blank.get("section")),
               programs=[dict(file=f)])
    if limit is not None:
        job["load_limit"] = limit
    return CC4.run_rotary(job)["programs"][0]


def text(p):
    return " | ".join(p["fails"] + list(p.get("warnings") or []))


class NoLoadLimitIsRefused(unittest.TestCase):
    def test_t4_and_t6_are_refused_in_words(self):
        _, d = temp_engine()
        try:
            for t in (4, 6):
                p = check(d, nc(d, f"t{t}", t, along(0.0, 1.45)))              # a light 0.05 in skim of the round blank
                self.assertFalse(p["pass_"], f"T{t} has no bit-load limit anywhere and the rotary check PASSED its program: {text(p)}")
                self.assertIn(f"T{t}: {NOLIMIT}", " | ".join(p["fails"]))
                self.assertNotIn("measured, not judged", text(p))
        finally:
            cleanup(d)

    def test_a_library_bit_with_no_limit_and_a_job_table_naming_a_bit_with_none_are_refused(self):
        _, d = temp_engine()
        try:
            kept_vb, kept_cc = VB.LOAD_LIMIT.pop(3, None), CC4.LOAD_LIMIT.pop(3, None)     # T3 as a library bit with no limit on file
            try:
                p = check(d, nc(d, "t3", 3, along(0.0, 1.45)))
            finally:
                if kept_vb is not None:
                    VB.LOAD_LIMIT[3] = kept_vb
                if kept_cc is not None:
                    CC4.LOAD_LIMIT[3] = kept_cc
            self.assertFalse(p["pass_"], text(p))
            self.assertIn(f"T3: {NOLIMIT}", " | ".join(p["fails"]))
            p = check(d, nc(d, "t2none", 2, along(0.0, 1.45)), limit={2: None})
            self.assertFalse(p["pass_"], f"a job table naming T2 with no value took its limit away and the program PASSED: {text(p)}")
            self.assertIn(f"T2: {NOLIMIT}", " | ".join(p["fails"]))
        finally:
            cleanup(d)

    def test_a_jobs_own_table_still_wins(self):
        """(a job that gives T4 a limit is judged by it: its light skim passes, a deep cut is refused for its load)"""
        _, d = temp_engine()
        try:
            p = check(d, nc(d, "t4ok", 4, along(0.0, 1.45)), limit={4: 0.02})
            self.assertTrue(p["pass_"], text(p))
            p = check(d, nc(d, "t4deep", 4, along(0.0, 1.2)), limit={4: 0.02})
            self.assertFalse(p["pass_"])
            self.assertIn("T4 OVERLOADED", " | ".join(p["fails"]))
            self.assertNotIn(NOLIMIT, " | ".join(p["fails"]))
        finally:
            cleanup(d)


class OneBitPerProgram(unittest.TestCase):
    def test_a_program_that_changes_bit_is_refused_in_words(self):
        _, d = temp_engine()
        try:
            body = along(0.0, 1.45) + ["M5", "T2 M6", "S18000 M3", "G4 P2000"] + along(90.0, 1.45)
            p = check(d, nc(d, "twobits", 1, body))
            self.assertFalse(p["pass_"], f"a program cutting with T1 then T2 was judged as if every move were T2's: {text(p)}")
            hit = [x for x in p["fails"] if "T1" in x and "T2" in x and "one bit" in x.lower()]
            self.assertTrue(hit, p["fails"])
            same = check(d, nc(d, "samebit", 1, along(0.0, 1.45) + ["M5", "T1 M6", "S18000 M3", "G4 P2000"] + along(90.0, 1.45)))
            self.assertFalse([x for x in same["fails"] if "one bit" in x.lower()], same["fails"])
        finally:
            cleanup(d)


class NoSilentPlungeLimit(unittest.TestCase):
    def test_a_bit_with_no_plunge_limit_reports_its_plunges_not_judged(self):
        _, d = temp_engine()
        try:
            p = check(d, nc(d, "t4plunge", 4, plunge(2.0, 1.3)), limit={4: 0.02})         # 0.2 in down: under the old silent 0.3
            w = [x for x in p.get("warnings") or [] if "plunge" in x.lower()]
            self.assertTrue(w, f"T4 has no plunge limit on file and a 0.2 in plunge was judged against a silent 0.3: {text(p)}")
            self.assertIn("no plunge limit on file for T4, plunge depths reported, not judged", w[0])
            self.assertRegex(w[0], r"0\.2\d* in", w[0])
        finally:
            cleanup(d)

    def test_t10s_zero_means_no_plunge_into_wood(self):
        _, d = temp_engine()
        try:
            p = check(d, nc(d, "t10", 10, plunge(2.0, 1.4)))                                # the dovetail 0.1 in straight down into wood
            w = [x for x in p.get("warnings") or [] if "plunge" in x.lower()]
            self.assertTrue(w, f"T10's plunge limit 0.0 (no plunge into wood) was not read: {text(p)}")
            self.assertIn("T10", w[0])
            self.assertIn("0.0 in", w[0])
        finally:
            cleanup(d)


class EachJobsTableIsItsOwn(unittest.TestCase):
    def test_a_flat_jobs_own_table_does_not_stay_for_the_next_job(self):
        _, d = temp_engine()
        before = dict(CC4.LOAD_LIMIT)
        try:
            flat = os.path.join(d, "flat.nc")
            with open(flat, "w", encoding="ascii", newline="\n") as fh:
                fh.write("\n".join(["(R2c-1 TEST - flat)"] + [h.format(t=2) for h in HEAD] +
                                   ["G0 Z0.5000", "G0 X1.0000 Y1.0000", "G1 Z-0.0500 F30", "G1 X3.0000 F100", "G0 Z0.5000"] + TAIL) + "\n")
            CC4.run_job(dict(name="flat", out=os.path.join(d, "flat-out"), stock=dict(rect=[0, 0, 6, 4], top=0.0, bottom=-0.75),
                             programs=[dict(file=flat)], load_limit={"2": 0.5}))
            self.assertEqual(CC4.LOAD_LIMIT, before, "a flat job's own load_limit table was written into the shared table")
            p = check(d, nc(d, "t2deep", 2, along(0.0, 0.70)), BLOCK)                         # T2 full width 0.30 deep: 0.075 > 0.0625
            self.assertFalse(p["pass_"], f"the rotary job after the flat one was judged by the flat job's 0.5: {text(p)}")
            self.assertIn("0.0625", " | ".join(p["fails"]))
        finally:
            CC4.LOAD_LIMIT.clear()                                                         # (whatever happened, the next test starts clean)
            CC4.LOAD_LIMIT.update(before)
            cleanup(d)


def rod(n=72, L=3.0, r=0.8, dy=0.15, dz=-0.1):
    th = np.linspace(0, 2 * np.pi, n, endpoint=False)
    P = lambda x, t: (x, dy + r * np.sin(t), dz + r * np.cos(t))
    tris = []
    for i in range(n):
        a, b = th[i], th[(i + 1) % n]
        tris += [*P(0, a), *P(L, a), *P(L, b), *P(0, a), *P(L, b), *P(0, b)]
    return tris


class ThroughGenerateAndPublish(unittest.TestCase):
    def test_a_rest_rough_on_t4_is_refused_and_nothing_is_published(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new_rotary("Block", 3.5, 4.0, date="11-17-2026")
            c.cam_rotary_projection("Block", tris=rod(), strategy="rotary3d", blank="block")
            c.mfg_set("Block", "op1", "deep_rough_tool", 0)
            c.mfg_set("Block", "op1", "rest_tool", 4)
            W.generate_all(c, "Block", log=lambda *a: None)
            t = {q["id"]: q for s in W.tree(c, "Block")["setups"] for q in s["programs"]}
            self.assertIn("op1/rest", t, sorted(t))
            self.assertEqual(t["op1/rest"]["light"], "red", t["op1/rest"]["status"])
            self.assertIn(f"T4: {NOLIMIT}", t["op1/rest"]["status"])
            dest = os.path.join(d, "pub - REVIEW ONLY, NOT FOR MACHINE", "NC")
            with self.assertRaises(RuntimeError):
                W.publish(c, "Block", dest)
            self.assertFalse(os.path.exists(dest) and os.listdir(dest))
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
