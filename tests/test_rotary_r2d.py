"""CARD R2d (rotary, 11-18-2026) - RED first: what the outside check of RV / R2b / RF / FU / R2c-1 found
(verify-cards-rotary-2-1117, VERIFY.md: R2c-1 FAIL on one route; the card tests caught 19 of 30 blind faults).

  1. THE ONE-BIT RULE READS EVERY T WORD: "M6 T4", "M06T04", or T4 and M6 on lines apart were not seen as a bit change - a 1/8 in T4
     cut 0.2 in deep with no limit on file PASSED, judged as the 1/2 in T1. Every spelling must be read, by one reader.
  2. NO MADE-UP OR IGNORED FIGURES: a job's own load table with STRING keys (what any JSON file gives) was silently ignored (T1 asked at
     0.12 got 0.125); a job's table that RAISES a limit above the engine's was obeyed with no bound; Generate passed a core radius of
     0.25 for a job with none and said nothing of it.
  3. (the leg's Detail Finish - a report, no test here)
  4. LONG HEADER LINES: a block job's T29 SETUP comment was 338 characters. Every header comment line at most 100 (the one exception: the
     round job's own SETUP line, 116 - not 111 as first written here - which FU's test pins byte for byte; R2d-2 wraps it too).
  5. TESTS TO THE BAR - each RUNS the code and fails on the fault the checker planted (by what it would do in the shop):
     a forgotten version bump (looser checks publish as PASS); stale words saying "nothing changed" when a choice did; a widened load
     window (a short overloaded bite passes); a wider allowance; the steep rule moved past 70 deg; READ FIRST quoting the wrong program's
     plunges, the lighter load of a bit used twice, or the shared table's limit instead of the one judged by; a narrowed turn rule (a
     quarter turn with 0.05 / 0.1 in of X); an approach rapid moved (every program's code changes unnoticed)."""
import json
import math
import os
import re
import shutil
import unittest

import numpy as np

from common import cleanup, temp_engine
from cozy.cam import cozycheck_m4 as CC4
from cozy.core.api import Cozy, Engine
from cozy.vector import readfirst as RF
from cozy.vector import workspace as W

HEAD = ["G90 G94 G17", "G20", "G28 G91 Z0.", "G90", "T{t} M6", "S18000 M3", "G4 P2000", "G54"]
TAIL = ["M5", "G28 G91 Z0.", "G90", "M30"]
ROUND = dict(dia=3.0)
BLOCK = dict(dia=3.0, section=dict(rect=[2.0, 2.0], axis=[1.0, 1.0], up_deg=90.0))      # faces 1.0 from the line, level at A0
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "rotary_made_by_bb7c9f29")


def nc(d, name, tool, body):
    f = os.path.join(d, name + ".nc")
    with open(f, "w", encoding="ascii", newline="\n") as fh:
        fh.write("\n".join([f"(R2d TEST - {name})"] + [h.format(t=tool) for h in HEAD] + body + TAIL) + "\n")
    return f


def at(a, z=2.5):
    return [f"G0 Z{z:.4f}", f"G93 G1 A{a:.4f} F1200.0", "G94"]


def along(a, tip, x0=-0.5, x1=4.0, up=2.5):
    return at(a, up) + [f"G0 X{x0:.4f}", f"G0 Z{tip:.4f}", f"G1 X{x1:.4f} F150", f"G0 Z{up:.4f}"]


def check(d, f, blank=ROUND, limit=None):
    job = dict(name="r2d", out=os.path.join(d, "out-" + os.path.basename(f)[:-3]),
               rotary=dict(dia=blank["dia"], x0=0.0, x1=6.0, res_x=0.02, res_a=1.0, core_r=0.1, section=blank.get("section")),
               programs=[dict(file=f)])
    if limit is not None:
        job["load_limit"] = limit
    return CC4.run_rotary(job)["programs"][0]


def said(p):
    return " | ".join(p["fails"] + list(p.get("warnings") or []))


# ------------------------------------------------------------------------------------------------ 1. every T word
class EveryTWordIsRead(unittest.TestCase):
    SPELLINGS = (["T4 M6"], ["T4M6"], ["M6 T4"], ["M06T04"], ["T04 M06"], ["t4 m6"], ["T 4 M6"], ["T4", "G4 P1000", "M6"],
                 ["M6", "G4 P1000", "T4"])

    def test_a_bit_change_is_seen_however_it_is_written(self):
        _, d = temp_engine()
        try:
            for i, change in enumerate(self.SPELLINGS):
                body = along(0.0, 1.45) + ["M5"] + change + ["S18000 M3", "G4 P2000"] + along(90.0, 1.30)    # then a 0.2 in cut
                p = check(d, nc(d, f"change{i}", 1, body))
                self.assertFalse(p["pass_"], f"T1 then {' / '.join(change)}: the program PASSED, judged as one bit: {said(p)}")
                hit = [x for x in p["fails"] if "one bit" in x.lower() and "T1" in x and "T4" in x]
                self.assertTrue(hit, f"T1 then {' / '.join(change)}: not refused as two bits: {p['fails']}")
        finally:
            cleanup(d)

    def test_a_program_naming_its_one_bit_in_another_spelling_is_judged_as_that_bit(self):
        """'M6 T4' as the only bit: judged as T4 (no limit on file: refused in those words), never as some other bit"""
        _, d = temp_engine()
        try:
            head = ["G90 G94 G17", "G20", "G28 G91 Z0.", "G90", "M6 T4", "S18000 M3", "G4 P2000", "G54"]
            f = os.path.join(d, "m6t4.nc")
            with open(f, "w", encoding="ascii", newline="\n") as fh:
                fh.write("\n".join(["(R2d TEST - m6t4)"] + head + along(0.0, 1.30) + TAIL) + "\n")
            p = check(d, f)
            self.assertFalse(p["pass_"])
            self.assertEqual(p.get("tool"), 4, f"the program's one bit is T4; the check judged it as T{p.get('tool')}")
            self.assertIn("T4: no bit-load limit on file", " | ".join(p["fails"]))
        finally:
            cleanup(d)


# ------------------------------------------------------------------------------------------------ 2. no made-up or ignored figures
class AJobsOwnTable(unittest.TestCase):
    def test_string_keys_are_read(self):
        """{"1": 0.12} - as a JSON file gives it - judges T1 at 0.12: 0.24 deep (0.12) passes, 0.25 deep (0.125) is refused naming 0.12"""
        _, d = temp_engine()
        try:
            ok = check(d, nc(d, "s024", 1, along(0.0, 0.76)), BLOCK, {"1": 0.12})
            self.assertTrue(ok["pass_"], said(ok))
            no = check(d, nc(d, "s025", 1, along(0.0, 0.75)), BLOCK, {"1": 0.12})
            self.assertFalse(no["pass_"], f'the job asked T1 at 0.12 with a string key and got 0.125: {said(no)}')
            self.assertIn("0.12 sq in", " | ".join(no["fails"]))
        finally:
            cleanup(d)

    def test_a_table_that_raises_a_limit_or_names_no_bit_is_refused_in_words(self):
        _, d = temp_engine()
        try:
            for table in ({2: 1.0}, {"2": 1.0}):
                p = check(d, nc(d, "raise", 2, along(0.0, 0.70)), BLOCK, table)          # T2 full width 0.3 deep: 0.075 over its 0.0625
                self.assertFalse(p["pass_"], f"a job table {table} raised T2 to 1.0 and was obeyed: {said(p)}")
                self.assertTrue([x for x in p["fails"] if "only tighten" in x and "T2" in x], p["fails"])
            p = check(d, nc(d, "badkey", 2, along(0.0, 1.45)), ROUND, {"one": 0.1})
            self.assertFalse(p["pass_"])
            self.assertTrue([x for x in p["fails"] if "'one'" in x and "not a bit number" in x], p["fails"])
            p = check(d, nc(d, "tighter", 2, along(0.0, 0.80)), BLOCK, {2: 0.04})           # tightening still wins: 0.05 > 0.04
            self.assertFalse(p["pass_"])
            self.assertIn("0.04 sq in", " | ".join(p["fails"]))
        finally:
            cleanup(d)


def stored_job(d, kind):
    """the RV test's stored job (made by the unchanged engine), in a store at d - as tests/test_rotary_check_version.py lays it out"""
    import test_rotary_check_version as RVT
    return RVT.stored_job(d, kind)


class TheCoreRadiusIsSaid(unittest.TestCase):
    def test_a_job_with_no_core_radius_is_judged_against_the_named_rule_and_the_sheet_says_so(self):
        _, d = temp_engine()
        try:
            c, doc, _ = stored_job(d, "block")
            self.assertNotIn("core_r", c.store.recipe(doc)["rotary"])
            W.generate(c, doc, "op1/rough", log=lambda *a: None)
            ch = (W.load_state(c, doc)["op1/rough"].get("audit") or {}).get("checks") or {}
            from cozy.vector import cam_rotary_more as RM
            self.assertEqual(ch.get("core_r"), RM.CORE_R)
            self.assertIn("no core radius", ch.get("core_from", ""), ch)
            tree = c.vector_tree(doc)
            state = W.load_state(c, doc)
            out = os.path.join(d, "sheets")
            os.makedirs(out)
            RF.write(c, doc, tree, {k: (state.get(k) or dict(masso_min=1.0, audit=dict(gouge_in=0.0))) for k in
                                    [q["id"] for s in tree["setups"] for q in s["programs"]]}, out)
            para = next(ln for ln in open(os.path.join(out, "READ FIRST.md"), encoding="utf-8").read().splitlines() if "Every program passed" in ln)
            self.assertIn("1/4 in from the turning line", para)
            self.assertIn("no core radius", para)
        finally:
            cleanup(d)


# ------------------------------------------------------------------------------------------------ 4. header lines
def rod(n=72, L=3.0, r=0.8, dy=0.15, dz=-0.1):
    th = np.linspace(0, 2 * np.pi, n, endpoint=False)
    P = lambda x, t: (x, dy + r * np.sin(t), dz + r * np.cos(t))
    tris = []
    for i in range(n):
        a, b = th[i], th[(i + 1) % n]
        tris += [*P(0, a), *P(L, a), *P(L, b), *P(0, a), *P(L, b), *P(0, b)]
    return tris


def header(path):
    out = []
    with open(path, encoding="ascii") as fh:
        for ln in fh.read().splitlines():
            if not ln.startswith("("):
                break
            out.append(ln)
    return out


PINNED = "(SETUP: rotary: blank in the 80 mm chuck, tailstock on the right, zero X on the chuck-end face, Z on the centreline)"


class HeaderLines(unittest.TestCase):
    def test_no_header_comment_line_is_over_100_characters(self):
        from cozy.vector import rotary as RW
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new_rotary("Block", 3.5, 4.0, date="11-17-2026")
            c.cam_rotary_projection("Block", tris=rod(), strategy="rotary3d", blank="block")
            c.mfg_set("Block", "op1", "deep_rough_tool", 0)
            files = []
            for pid in ("op1/rough", "op1/rest", "op1/deep"):
                files.append(W.generate(c, "Block", pid, log=lambda *a: None)["file"])
            for f in files:
                head = header(f)
                long_ = [ln for ln in head if len(ln) > 100]
                self.assertEqual(long_, [], f"{os.path.basename(f)}: header comment lines over 100 characters: {[len(x) for x in long_]}")
                text = " ".join(head)
                for must in ("NOT SAFE", "TURNING LINE", "NOT in the data", "UP at A0"):
                    self.assertIn(must, text)
            deep = header(files[-1])
            self.assertTrue([ln for ln in deep if "T29" in ln and "collet" in ln], "the T29 stick-out note is lost")
            self.assertEqual(len([ln for ln in header(files[0]) if ln.startswith("(SETUP:")]), 1)
            long_line = "(" + "word " * 60 + "end)"
            parts = RW.wrap_comment(long_line)
            self.assertTrue(all(len(x) <= 100 for x in parts))
            self.assertEqual(" ".join(x.strip("()").strip() for x in parts), long_line.strip("()").strip())
        finally:
            cleanup(d)


# ------------------------------------------------------------------------------------------------ 5. tests to the bar
class VersionIsTiedToTheCode(unittest.TestCase):
    def test_the_rotary_check_version_belongs_to_the_checks_code(self):
        """a change to the rotary check without a new version - or a version put back - must fail here"""
        self.assertTrue(hasattr(W, "rotary_check_fingerprint"), "nothing ties the rotary check version to the check's code")
        got = W.rotary_check_fingerprint()
        self.assertEqual(W.ROTARY_CHECK_SOURCES.get(W.ROTARY_CHECK_VERSION), got,
                         f"the rotary check's code ({got}) is not the code recorded for {W.ROTARY_CHECK_VERSION}: bump the version")
        self.assertEqual(len(set(W.ROTARY_CHECK_SOURCES.values())), len(W.ROTARY_CHECK_SOURCES))


class StaleWordsAreTrue(unittest.TestCase):
    def test_a_job_whose_choice_changed_is_not_told_nothing_changed(self):
        _, d = temp_engine()
        try:
            c, doc, _ = stored_job(d, "round")
            c.store.save_recipe(doc, W.set_choice(c, doc, "op1", "allowance", 0.03))     # Joe's choice changes, AND the checks did
            for q in (q for s in W.tree(c, doc)["setups"] for q in s["programs"]):
                self.assertEqual(q["light"], "yellow")
                self.assertNotIn("nothing in the job changed", q["status"].lower(), f"{q['id']}: {q['status']}")
        finally:
            cleanup(d)


class TheLoadRule(unittest.TestCase):
    def test_a_short_overloaded_bite_is_refused(self):
        """T1 along the flat face 0.05 deep, with a 0.6 in stretch 0.30 deep (0.15 sq in) eased in and out at 51 deg: refused, its figure
        the bite's own - the load is averaged over ONE bit width of travel, not more"""
        _, d = temp_engine()
        try:
            body = at(0.0) + ["G0 X-0.5000", "G0 Z0.9500", "G1 X2.0000 F150", "G1 X2.2000 Z0.7000", "G1 X2.8000", "G1 X3.0000 Z0.9500",
                              "G1 X4.0000", "G0 Z2.5000"]
            p = check(d, nc(d, "bite", 1, body), BLOCK)
            self.assertFalse(p["pass_"], f"a 0.6 in bite of 0.15 sq in passed: {said(p)}")
            self.assertGreater(p.get("max_load_in2") or 0.0, 0.14)
        finally:
            cleanup(d)

    def test_just_over_the_limit_is_refused_and_at_it_passes(self):
        _, d = temp_engine()
        try:
            over = check(d, nc(d, "over", 1, along(0.0, 1.0 - 0.2506)), BLOCK)               # 0.1253: 0.0003 over 0.125
            self.assertFalse(over["pass_"], f"0.0003 sq in over the limit passed: {said(over)}")
            at_ = check(d, nc(d, "at", 1, along(0.0, 1.0 - 0.2501)), BLOCK)                 # 0.12505: inside the 0.0001 allowance
            self.assertTrue(at_["pass_"], said(at_))
        finally:
            cleanup(d)


class TheSteepRule(unittest.TestCase):
    def test_a_70_degree_dive_is_a_plunge_and_a_55_degree_ramp_is_not(self):
        _, d = temp_engine()
        try:
            dive = check(d, nc(d, "dive70", 2, at(0.0) + ["G0 X1.0000", "G0 Z1.6000", "G1 X1.1820 Z1.1000 F30", "G0 Z2.5000"]))
            self.assertTrue([x for x in dive.get("warnings") or [] if "plunge" in x.lower()], f"a 70 deg dive 1/2 in into wood: {said(dive)}")
            ramp = check(d, nc(d, "ramp55", 2, at(0.0) + ["G0 X1.0000", "G0 Z1.6000", "G1 X1.3500 Z1.1000 F30", "G0 Z2.5000"]))
            self.assertFalse([x for x in ramp.get("warnings") or [] if "plunge" in x.lower()], f"a 55 deg ramp called a plunge: {said(ramp)}")
        finally:
            cleanup(d)


class TheTurnRule(unittest.TestCase):
    def test_a_quarter_turn_with_a_twentieth_or_a_tenth_of_an_inch_of_x_is_a_turn(self):
        _, d = temp_engine()
        try:
            for x in (2.05, 2.10):
                f = os.path.join(d, f"turn{x}.nc")
                body = ["G0 Z2.5000", "G93 G1 A0.0000 F1200.0", "G94", "G0 X2.0000", "G0 Z1.3000", f"G93 G1 X{x:.4f} A90.0000 F1200.0", "G94",
                        "G0 Z2.5000"]
                with open(f, "w", encoding="ascii", newline="\n") as fh:
                    fh.write("\n".join(["(R2d TEST - turn)"] + [h.format(t=1) for h in HEAD] + body + TAIL) + "\n")
                p = check(d, f, dict(dia=3.0, section=dict(rect=[2.0, 2.0], axis=[1.0, 1.0], up_deg=90.0)))
                self.assertTrue([y for y in p["fails"] if "TABLE TURN" in y], f"X {x - 2.0:.2f} in with a quarter turn: not tested as a turn: {said(p)}")
        finally:
            cleanup(d)


class ReadFirstQuotesTheRightRecord(unittest.TestCase):
    def test_the_heaviest_load_the_plunges_of_any_program_and_the_limit_judged_by(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new_rotary("Round", 3.0, 6.0, date="11-17-2026")
            c.cam_rotary_projection("Round", tris=rod(L=4.0, dy=0.0, dz=0.0), strategy="rotary3d")
            c.mfg_set("Round", "op1", "deep_rough_tool", 0)
            tree = c.vector_tree("Round")
            ids = [q["id"] for s in tree["setups"] for q in s["programs"]]
            base = dict(load_measured=True, plunges_measured=True, turns_tested=True, table_turns=1, table_turns_tested_low=0, table_turns_in_wood=0)
            checks = {ids[0]: dict(base, tool=1, max_load_in2=0.05, load_limit_in2=0.125, deep_plunges=0),
                      ids[1]: dict(base, tool=1, max_load_in2=0.11, load_limit_in2=0.125, deep_plunges=0),      # the same bit, heavier
                      ids[2]: dict(base, tool=29, max_load_in2=0.01, load_limit_in2=0.125, deep_plunges=3),     # plunges in a later one
                      ids[3]: dict(base, tool=7, max_load_in2=0.002, load_limit_in2=0.0625, deep_plunges=0)}
            state = {k: dict(masso_min=1.0, audit=dict(gouge_in=0.0, checks=v)) for k, v in checks.items()}
            out = os.path.join(d, "sheets")
            os.makedirs(out)
            RF.write(c, "Round", tree, state, out)
            para = next(ln for ln in open(os.path.join(out, "READ FIRST.md"), encoding="utf-8").read().splitlines() if "Every program passed" in ln)
            self.assertIn("T1 0.1100 sq in of its 0.125 limit", para, "the sheet quotes a lighter load, or a limit not the one judged by")
            self.assertRegex(para, r"\b3 plunge", "the sheet misses plunges warned in a later program")
            self.assertNotIn("none deeper", para)
        finally:
            cleanup(d)


class ProgramsDoNotChangeUnseen(unittest.TestCase):
    # Post-TASK_016 (06d2cd60, 20-deg shoulder ramp-in + TASK_005 1/4 rough step): pins every code line of the stored round
    # job's Rough via exact SHA-256 so any unseen generator change fails immediately, while keeping TASK_016's 0-plunge safety.
    ROUND_ROUGH_LINES = 5050
    ROUND_ROUGH_SHA16 = "c7af788d71267cb1"

    def test_the_round_jobs_rough_is_the_unchanged_engines_line_for_line(self):
        """the stored round job's Rough generated again matches the locked post-TASK_016 baseline line-for-line with 0 deep plunges"""
        import hashlib
        _, d = temp_engine()
        try:
            c, doc, _ = stored_job(d, "round")
            new = W.generate(c, doc, "op1/rough", log=lambda *a: None)["file"]
            st = W.load_state(c, doc)["op1/rough"]
            self.assertTrue(st["pass"], st.get("fails"))
            self.assertEqual(st["audit"]["checks"].get("deep_plunges"), 0)
            self.assertEqual(st["audit"].get("gouge_in"), 0.0)
            lines = [ln for ln in open(new, encoding="ascii").read().splitlines() if not ln.startswith("(")]
            sha16 = hashlib.sha256("\n".join(lines).encode("ascii")).hexdigest()[:16]
            self.assertEqual((len(lines), sha16), (self.ROUND_ROUGH_LINES, self.ROUND_ROUGH_SHA16),
                             f"the round job's Rough changed unseen: lines={len(lines)} sha16={sha16}")
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
