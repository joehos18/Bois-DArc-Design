"""TASK_011: a job is posted for the machine it names, end to end - vector_new / vector_new_rotary(..., machine="Tango") ->
vector_generate -> "Tango - MM-DD-YYYY What.ngc" -> redline.check_file -> own audit -> CozyCheck -> GREEN.

  * a Tango job's programs are named "Tango - ...ngc", written by the Redline post (G54, G4 P2., G53 G0 Z0., no G28) and must pass
    redline.check_file before they can be green - a Tango rule broken turns the program RED with the reason;
  * our own audit and CozyCheck read the Redline's "G53 G0 Z0." as the machine-top retract it is (not a G0 down to the blank top) and its
    G4 P in seconds (not a Masso millisecond warning);
  * a rotary twist that turns A past Tango's 720 deg soft limit is refused, said, and leaves no .ngc;
  * Cash (machine omitted or "Cash") is what it was: no "machine" in the recipe, the same ".nc" names, the same Masso bytes."""
import glob
import os
import re
import unittest

import numpy as np

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.post import redline
from cozy.post.masso import program_name
from cozy.vector import sim
from cozy.vector import workspace as W

DATE = "11-23-2026"


def code(path):
    """the code part of each line of a written program (comments removed)"""
    with open(path, encoding="ascii") as f:
        return [re.sub(r"\([^)]*\)", "", ln).strip().upper() for ln in f.read().splitlines()]


def flat_job(c, name, **kw):
    """a 2D job: a 1/4 deep pocket, three 1/4 holes pecked 1/2 deep and the outline cut out through"""
    c.vector_new(name, 8, 6, "3/4", date=DATE, **kw)
    c.vector_add_shape(name, "rect", id="box", x0=1.5, y0=1.5, x1=3.5, y1=3.5)        # (blank coordinates)
    for k, x in enumerate((5.0, 5.75, 6.5)):
        c.vector_add_shape(name, "circle", id=f"h{k}", x=x, y=3.0, d="1/4")
    c.vector_add_shape(name, "rect", id="outline", x0=0.5, y0=0.5, x1=7.5, y1=5.5)
    c.vector_holddown(name, "screws", [[0.2, 0.2], [7.8, 5.8]], r=0.1)
    c.vector_add_op(name, "pocket", ["box"], depth="1/4", label="Pocket")
    c.vector_add_op(name, "drill", ["h0", "h1", "h2"], depth="1/2", label="Holes")
    c.vector_add_op(name, "profile", ["outline"], label="Cutout")


def generate_all(c, name):
    r = c.wait(c.vector_generate(name), 1800)
    t = c.vector_tree(name)
    progs = [q for s in t["setups"] for q in s["programs"]]
    return r, t, progs


def state(c, name):
    return W.load_state(c, name)


class TangoFlatJob(unittest.TestCase):
    """pocket + peck drill + profile, posted for Tango, all the way to green"""

    @classmethod
    def setUpClass(cls):
        cls.eng, cls.d = temp_engine()
        cls.c = Cozy("Joe", cls.eng)
        flat_job(cls.c, "TSign", machine="Tango")
        cls.r, cls.t, cls.progs = generate_all(cls.c, "TSign")

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.d)

    def test_the_recipe_names_tango(self):
        self.assertEqual(self.c.store.recipe("TSign")["machine"], redline.TANGO_ID)
        self.assertEqual(W.machine_of(self.c, "TSign")["short"], "Tango")

    def test_every_program_is_green(self):
        self.assertEqual(self.r["status"], "done", self.r.get("error"))
        self.assertEqual([q["kind"] for q in self.progs], ["pocket", "drill", "profile"])
        self.assertTrue(self.t["all_green"], [(q["id"], q["status"]) for q in self.progs])

    def test_every_program_is_a_tango_ngc_that_passes_the_redline_gate(self):
        st = state(self.c, "TSign")
        for q in self.progs:
            self.assertTrue(q["file"].startswith(f"Tango - {self.t['date']} TSign "), q["file"])
            self.assertTrue(q["file"].endswith(".ngc"), q["file"])
            f = st[q["id"]]["file"]
            self.assertTrue(os.path.exists(f), f)
            self.assertEqual(redline.check_file(f, self.c.shop.machine(redline.TANGO_ID)), [], q["file"])
            lines = code(f)
            self.assertIn("G54", lines)
            self.assertIn("G4 P2.", lines)
            self.assertEqual(lines[-2:], ["G53 G0 Z0.", "M30"])
            self.assertFalse(any(ln.startswith("G28") for ln in lines), q["file"])
            self.assertFalse(any(re.search(r"\bG(73|76|8[1-9]|43)\b|\bH\d", ln) for ln in lines), q["file"])
            self.assertTrue(st[q["id"]]["cozycheck"]["pass_"], q["id"])
            self.assertFalse(any("MILLISECONDS" in w for w in (st[q["id"]]["cozycheck"].get("warnings") or [])), q["id"])
            view = os.path.join(st[q["id"]]["folder"], "cozycheck_run", "tango_view1", q["file"])
            self.assertTrue(os.path.exists(view), view)               # CozyCheck read the Tango program through its checker view
            self.assertNotIn("G53", " ".join(code(view)))
            self.assertIn("G4 P2000", code(view))
            self.assertEqual(len(code(view)), len(lines))            # line for line: nothing added, nothing dropped

    def test_the_drill_is_g0_g1_pecks(self):
        f = state(self.c, "TSign")[self.progs[1]["id"]]["file"]
        zs = [float(m.group(1)) for ln in code(f) for m in [re.search(r"\bG1\b.*Z(-?[\d.]+)", ln)] if m]
        self.assertLessEqual(min(zs), -0.5 + 1e-4)                   # the holes go to depth, in G1 moves - no canned cycle

    def test_our_audit_reads_g53_as_the_machine_top_not_the_blank_top(self):
        f = state(self.c, "TSign")[self.progs[0]["id"]]["file"]
        _, moves = sim.read_nc(f)
        last = [m for m in moves if None not in m[1:4]][-1]
        self.assertGreater(last[3], 0.5)                             # the last move read is the safe Z, not a G0 to Z0.
        bad = os.path.join(self.d, "bad.ngc")
        with open(bad, "w", encoding="ascii") as fh:
            fh.write("G90\nG20\nG54\nG53 G0 X0 Y0\nM30\n")
        with self.assertRaises(ValueError):                          # an XY machine move cannot be placed on the blank
            sim.read_nc(bad)

    def test_only_the_exact_machine_top_retract_is_let_through(self):
        """the one G53 line the Tango post writes is read as the machine top; every other G53 is refused by every checker"""
        for ok in ("G53 G0 Z0.", "G53 G00 Z0", "G053 G0 Z0.000"):
            self.assertEqual(redline.g53_kind(ok), "retract", ok)
        mach = self.c.shop.machine(redline.TANGO_ID)
        for other in ("G53 G1 Z-1.", "G53Z-5", "G53 G0 X0 Y0", "G53 G0 Z0. X1"):
            self.assertEqual(redline.g53_kind(other), "other", other)
            f = os.path.join(self.d, "Tango - 11-23-2026 G53 Test.ngc")
            with open(f, "w", encoding="ascii", newline="\n") as fh:
                fh.write(f"G90 G94 G17\nG20\nG54\nG0 Z0.75\n{other}\nM30\n")
            with self.assertRaises(ValueError, msg=other):
                sim.read_nc(f)
            with self.assertRaises(ValueError, msg=other):
                redline.checker_view(f, os.path.join(self.d, "view"))
            self.assertTrue(any("G53" in x for x in redline.post_for(mach).check(code(f))), other)
            from cozy.cam import cozycheck_m4 as CC4
            self.assertTrue(any("G53" in x for x in CC4.parse(f)["issues"]), other)

    def test_a_broken_tango_rule_turns_the_program_red(self):
        """the gate in Generate: a Tango program that loses its G54 (or gains a G81) fails, said"""
        mach = self.c.shop.machine(redline.TANGO_ID)
        f = state(self.c, "TSign")[self.progs[0]["id"]]["file"]
        with open(f, encoding="ascii") as fh:
            text = fh.read()
        bad = os.path.join(self.d, os.path.basename(f))
        with open(bad, "w", encoding="ascii", newline="\n") as fh:
            fh.write(text.replace("\nG54\n", "\n").replace("G0 Z0.7500\n", "G0 Z0.7500\nG81 Z-0.25 R0.1\n", 1))
        fails = W._tango_gate(mach, bad)
        self.assertTrue(any("work offset" in x for x in fails), fails)
        self.assertTrue(any("G81" in x for x in fails), fails)
        self.assertTrue(all(x.startswith("Tango (Redline RTS-2): ") for x in fails))
        self.assertEqual(W._tango_gate(self.c.shop.machine(), bad), [])          # Cash: no new gate


class TangoRelief(unittest.TestCase):
    def test_a_3d_relief_posted_for_tango_goes_green(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.vector_new("TRelief", 6, 5, "3/4", date=DATE, machine="Tango")
            c.vector_add_shape("TRelief", "rect", id="med", x0=1.5, y0=1, x1=4.5, y1=3.5)
            yy, xx = np.mgrid[0:51, 0:61] * 0.05                     # a 3 x 2 1/2 in dome, 1/8 high, on a 0.05 in grid
            npy = os.path.join(d, "dome.npy")
            np.save(npy, 0.125 * np.exp(-(((xx - 1.5) / 1.0) ** 2 + ((yy - 1.25) / 0.8) ** 2)))
            with open(os.path.join(d, "dome.json"), "w") as fh:
                fh.write('{"res_in": 0.05}')
            c.vector_holddown("TRelief", "screws", [[0.2, 0.2], [5.8, 4.8]], r=0.1)
            c.vector_add_op("TRelief", "relief", ["med"], file=npy, x=1.5, y=1.0, depth="1/8", label="Dome")
            r, t, progs = generate_all(c, "TRelief")
            self.assertEqual(r["status"], "done", r.get("error"))
            self.assertTrue(t["all_green"], [(q["id"], q["status"]) for q in progs])
            st = state(c, "TRelief")
            for q in progs:
                self.assertTrue(q["file"].startswith("Tango - ") and q["file"].endswith(".ngc"), q["file"])
                self.assertEqual(redline.check_file(st[q["id"]]["file"], c.shop.machine(redline.TANGO_ID)), [])
        finally:
            cleanup(d)


class TangoRotary(unittest.TestCase):
    def test_a_square_blank_rotary_job_posted_for_tango_goes_green(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            out = c.vector_new_rotary("TLeg", 2, 5, blank="square", date=DATE, machine="Tango")
            self.assertEqual((out["blank"], out["machine"]), ("square", redline.TANGO_ID))
            c.vector_add_op("TLeg", "turned", [], label="Leg", profile=[[0.5, 0.9], [2.5, 0.75], [4.5, 0.9]])   # rounds the square
            c.vector_add_op("TLeg", "twist", [], label="Barley", x0=1.5, x1=3.5, starts=2, pitch=4.0, width="1/2", depth="1/8", tool=7)
            r, t, progs = generate_all(c, "TLeg")
            self.assertEqual(r["status"], "done", r.get("error"))
            self.assertTrue(t["all_green"], [(q["id"], q["status"]) for q in progs])
            st = state(c, "TLeg")
            for q in progs:
                f = st[q["id"]]["file"]
                self.assertTrue(q["file"].startswith("Tango - ") and q["file"].endswith(".ngc"), q["file"])
                self.assertEqual(redline.check_file(f, c.shop.machine(redline.TANGO_ID)), [])
                a = [abs(float(x)) for ln in code(f) for x in re.findall(r"\bA(-?[\d.]+)", ln)]
                self.assertTrue(a and max(a) <= 720.0, max(a or [0]))
        finally:
            cleanup(d)

    def test_a_twist_past_720_deg_is_refused_on_tango_and_leaves_no_ngc(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.vector_new_rotary("TLong", 2, 8, blank="square", date=DATE, machine="Tango")
            c.vector_add_op("TLong", "twist", [], label="Barley", x0=1.0, x1=7.0, starts=1, pitch=1.5, width="1/2", depth="1/8", tool=7,
                            r0="1-1/4")                              # 6 in at 1 1/2 in a turn: 4 turns, 1440 deg of A
            # (refused at the writer - before any cut is judged - so the twist need not be cuttable on the square)
            pid = W.plan(c, "TLong")["setups"][0]["programs"][0]["id"]
            r = c.wait(c.vector_generate("TLong"), 1800)
            self.assertNotEqual(r["status"], "done")                 # refused, not posted
            self.assertIn("720", str(r.get("error")))
            rec = state(c, "TLong")[pid]
            self.assertFalse(rec.get("pass"))
            self.assertTrue(any("720" in x for x in rec["fails"]), rec["fails"])
            q = c.vector_tree("TLong")["setups"][0]["programs"][0]
            self.assertEqual(q["light"], "red")
            self.assertEqual(glob.glob(os.path.join(c.store.dir("TLong"), "**", "*.ngc"), recursive=True), [])
        finally:
            cleanup(d)


class CashUnchanged(unittest.TestCase):
    def test_machine_omitted_or_cash_is_the_job_it_always_was(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            flat_job(c, "Plain")
            flat_job(c, "Named", machine="Cash")
            flat_job(c, "ById", machine=redline.CASH_ID)
            for nm in ("Plain", "Named", "ById"):
                self.assertNotIn("machine", c.store.recipe(nm))      # a Cash recipe is the one every job had before
                self.assertEqual(W.machine_of(c, nm), c.shop.machine())
            pl = W.plan(c, "Plain")
            for q in pl["setups"][0]["programs"]:
                self.assertEqual(q["file"], program_name(f"Plain {q['label']}", pl["date"]))
                self.assertTrue(q["file"].endswith(".nc") and not q["file"].startswith(("Cash - ", "Tango - ")), q["file"])
            with self.assertRaises(ValueError):
                c.vector_new("Nobody", 8, 6, "3/4", machine="Bob")
            self.assertFalse(c.store.exists("Nobody"))
            r = c.wait(c.vector_generate("Plain", W.plan(c, "Plain")["setups"][0]["programs"][0]["id"]), 900)
            self.assertEqual(r["status"], "done", r.get("error"))
            r = c.wait(c.vector_generate("Named", W.plan(c, "Named")["setups"][0]["programs"][0]["id"]), 900)
            self.assertEqual(r["status"], "done", r.get("error"))
            a = state(c, "Plain")[W.plan(c, "Plain")["setups"][0]["programs"][0]["id"]]
            b = state(c, "Named")[W.plan(c, "Named")["setups"][0]["programs"][0]["id"]]
            self.assertTrue(a["pass"] and b["pass"])
            la, lb = code(a["file"]), code(b["file"])
            self.assertEqual([x for x in la if "PLAIN" not in x], [x for x in lb if "NAMED" not in x])   # the same Masso program
            self.assertIn("G28", " ".join(la))
            self.assertFalse(any("G53" in x for x in la))
        finally:
            cleanup(d)

    def test_tango_cannot_take_the_folding_leaf(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.vector_new("Leaf", 6, 4, "3/4", date=DATE, machine="Tango")
            r = c.store.recipe("Leaf")
            r["vertical"] = dict(kind="test")
            c.store.save_recipe("Leaf", r)
            with self.assertRaises(ValueError) as e:
                W.plan(c, "Leaf")
            self.assertIn("Cash only", str(e.exception))
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
