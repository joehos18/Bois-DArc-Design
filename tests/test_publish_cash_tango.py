"""TASK_013: Publish (vector_publish) makes the shop packet for the machine the job names - Cash (Gen 1, Masso G3, .nc) or Tango
(Gen 2, Redline RTS-2, .ngc) - and a two-sided flip job registers its pins across the flip on both.

  publish    a Cash multi-op job ships every ".nc" and says CASH; a Tango multi-op job ships every "Tango - ... .ngc" (nothing is
             globbed by extension - the checked programs go by name) and says TANGO, in READ FIRST and PUBLISHED.json; the blank's
             place and the hold-down points are fractions; every bit is listed with its shop label
  refused    a RED program, a record that is not a verified PASS (CozyCheck not PASS), a program for the other machine, a Tango
             program that fails the Redline gate on the staged copy - nothing published, the destination not even made
  flip       top + bottom (face="bottom") pin holes drilled from both sides land mirrored EXACTLY about the blank's centre line (X),
             same Y; no program cuts below the floor; the top-side pins do not go through; the one tabbed cut-out holds; all green,
             published with the FLIP setup; Tango's .ngc flip programs simulate to the same wood as Cash's .nc"""
import glob
import json
import os
import re
import shutil
import unittest

import numpy as np

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.vector import two_sided as TS
from cozy.vector import workspace as W

DATE = "11-23-2026"
W_, H_, T_ = 8.0, 6.0, 0.75
PINS = ((1.0, 1.0), (6.5, 4.5))                                  # blank coordinates, deliberately NOT symmetric


def flat_job(c, name, **kw):
    """pocket + three pecked 1/4 holes + the outline cut out: a multi-op job"""
    c.vector_new(name, W_, H_, "3/4", date=DATE, **kw)
    c.vector_add_shape(name, "rect", id="box", x0=1.5, y0=1.5, x1=3.5, y1=3.5)
    for k, x in enumerate((5.0, 5.75, 6.5)):
        c.vector_add_shape(name, "circle", id=f"h{k}", x=x, y=3.0, d="1/4")
    c.vector_add_shape(name, "rect", id="outline", x0=0.5, y0=0.5, x1=7.5, y1=5.5)
    c.vector_holddown(name, "screws", [[0.25, 0.25], [7.75, 5.75]], r=0.1)
    c.vector_add_op(name, "pocket", ["box"], depth="1/4", label="Pocket")
    c.vector_add_op(name, "drill", ["h0", "h1", "h2"], depth="1/2", label="Holes")
    c.vector_add_op(name, "profile", ["outline"], label="Cutout")


def flip_job(c, name, **kw):
    """side A: registration pins + a pocket; FLIP; side B: the same pins from below + the tabbed cut-out"""
    c.vector_new(name, W_, H_, "3/4", date=DATE, **kw)
    for k, (x, y) in enumerate(PINS):
        c.vector_add_shape(name, "circle", id=f"p{k}", x=x, y=y, d="1/4")
    c.vector_add_shape(name, "rect", id="boxA", x0=2.5, y0=2.0, x1=4.0, y1=3.5)
    c.vector_add_shape(name, "rect", id="outline", x0=0.5, y0=0.5, x1=7.5, y1=5.5)
    c.vector_holddown(name, "screws", [[0.2, 0.2], [7.8, 5.8]], r=0.1)
    c.vector_add_op(name, "drill", ["p0", "p1"], depth="1/2", label="Pins A")
    c.vector_add_op(name, "pocket", ["boxA"], depth="1/8", label="Pocket A")
    c.vector_add_op(name, "drill", ["p0", "p1"], depth="1/2", label="Pins B", face="bottom")
    c.vector_add_op(name, "profile", ["outline"], label="Cutout B", face="bottom", tabs=True)


def code(path):
    with open(path, encoding="ascii") as f:
        return [re.sub(r"\([^)]*\)", "", ln).strip().upper() for ln in f.read().splitlines()]


def xy_points(path):
    """every X Y position a program moves to (both words on the line)"""
    pts = set()
    for ln in code(path):
        mx, my = re.search(r"X(-?[\d.]+)", ln), re.search(r"Y(-?[\d.]+)", ln)
        if mx and my:
            pts.add((round(float(mx.group(1)), 4), round(float(my.group(1)), 4)))
    return pts


def min_z(path):
    zs = [float(m.group(1)) for ln in code(path) if not ln.startswith("G53") for m in [re.search(r"Z(-?[\d.]+)", ln)] if m]
    return min(zs)


class PublishCashTango(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng, cls.d = temp_engine()
        cls.c = Cozy("Joe", cls.eng)
        cls.jobs = {"Sign": None, "TSign": "Tango", "Flip": None, "TFlip": "Tango"}
        for n, m in cls.jobs.items():
            (flip_job if "Flip" in n else flat_job)(cls.c, n, machine=m)
            r = cls.c.wait(cls.c.vector_generate(n), 1800)
            assert r["status"] == "done", (n, r.get("error"))

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.d)

    def progs(self, n):
        return [q for s in self.c.vector_tree(n)["setups"] for q in s["programs"]]

    def dest(self, tag):
        return os.path.join(self.d, "out-" + tag, "NC")

    def publish(self, n, tag):
        dest = self.dest(tag)
        man = self.c.vector_publish(n, dest)
        with open(os.path.join(os.path.dirname(dest), "READ FIRST.md"), encoding="utf-8") as f:
            rf = f.read()
        with open(os.path.join(os.path.dirname(dest), "PUBLISHED.json")) as f:
            pj = json.load(f)
        return dest, man, rf, pj

    # ---------------------------------------------------------------- publish, both machines
    def test_cash_multi_op_publishes_every_nc_and_says_cash(self):
        progs = self.progs("Sign")
        self.assertEqual([q["kind"] for q in progs], ["pocket", "drill", "profile"])
        self.assertTrue(all(q["light"] == "green" for q in progs))
        dest, man, rf, pj = self.publish("Sign", "cash")
        shipped = sorted(os.listdir(dest))
        self.assertEqual(shipped, sorted(q["file"] for q in progs))
        self.assertTrue(all(f.endswith(".nc") and not f.startswith("Tango - ") for f in shipped), shipped)
        self.assertEqual(man["machine"], "Cash")
        self.assertEqual(pj["machine"], "Cash")
        self.assertIn("**Machine: CASH**", rf)
        self.assertIn("Do NOT load these on Tango", rf)
        self.assertIn("READ FIRST (Cash,", rf)
        self.assertIn("| Masso min |", rf)

    def test_tango_multi_op_publishes_every_ngc_and_says_tango(self):
        progs = self.progs("TSign")
        self.assertEqual(len(progs), 3)
        self.assertTrue(all(q["light"] == "green" for q in progs))
        dest, man, rf, pj = self.publish("TSign", "tango")
        shipped = sorted(os.listdir(dest))
        self.assertEqual(shipped, sorted(q["file"] for q in progs))     # every .ngc - none missed by a *.nc glob
        self.assertEqual(len(shipped), 3)
        self.assertTrue(all(f.startswith("Tango - ") and f.endswith(".ngc") for f in shipped), shipped)
        self.assertEqual([p["file"] for p in pj["programs"]], shipped)
        self.assertEqual(man["machine"], "Tango")
        self.assertEqual(pj["machine"], "Tango")
        self.assertIn("**Machine: TANGO**", rf)
        self.assertIn("Do NOT load these on Cash", rf)
        self.assertIn("READ FIRST (Tango,", rf)
        self.assertIn("the Redline gate", rf)
        self.assertNotIn("Masso min", rf)
        for f in shipped:
            self.assertIn(f, rf)

    def test_read_first_is_in_fractions_and_lists_every_bit_by_its_shop_label(self):
        from cozy.vector import bits as B
        for n, tag in (("Sign", "frac-cash"), ("TSign", "frac-tango")):
            _, _, rf, _ = self.publish(n, tag)
            self.assertIn("front-left corner 2 in off the LEFT fence and 2 in off the FRONT fence", rf)
            self.assertIn("(1/4, 1/4), (7-3/4, 5-3/4)", rf)
            self.assertIn("8 x 6 x 3/4", rf)
            self.assertNotRegex(rf.split("## Programs")[0], r"\b\d+\.\d+ in off")
            bits = rf.split("## Bits to have at the machine")[1].split("##")[0]
            for t in sorted({q["tool"] for q in self.progs(n)}):
                self.assertIn(f"T{t} {B.bit(t)['label']}", bits)

    # ---------------------------------------------------------------- refused: nothing published
    def _with_state(self, n, pid, change):
        st = W.load_state(self.c, n)
        keep = json.loads(json.dumps(st))
        change(st[pid])
        W._save_state(self.c, n, st)
        return keep

    def test_a_red_program_blocks_publish(self):
        for n in ("Sign", "TSign"):
            pid = self.progs(n)[1]["id"]
            keep = self._with_state(n, pid, lambda r: r.update({"pass": False, "pass_": False, "fails": ["CozyCheck: rapid into wood"]}))
            try:
                self.assertEqual(self.progs(n)[1]["light"], "red")
                dest = self.dest("red-" + n)
                with self.assertRaisesRegex(RuntimeError, "not every program is green"):
                    self.c.vector_publish(n, dest)
                self.assertFalse(os.path.exists(os.path.dirname(dest)))
            finally:
                W._save_state(self.c, n, keep)
            self.assertEqual(self.progs(n)[1]["light"], "green")

    def test_an_unverified_cozycheck_blocks_publish_even_when_the_light_says_green(self):
        for n in ("Sign", "TSign"):
            pid = self.progs(n)[2]["id"]
            keep = self._with_state(n, pid, lambda r: r["cozycheck"].update(pass_=False))
            try:
                dest = self.dest("unverified-" + n)
                with self.assertRaisesRegex(RuntimeError, "not a verified PASS"):
                    self.c.vector_publish(n, dest)
                self.assertFalse(os.path.exists(dest))
            finally:
                W._save_state(self.c, n, keep)

    def test_a_program_for_the_other_machine_is_refused(self):
        st = W.load_state(self.c, "Sign")
        q = self.progs("Sign")[0]
        rec = st[q["id"]]
        with self.assertRaisesRegex(RuntimeError, "Cash .*\\.nc programs only"):
            W._refuse_unpublishable(self.c, "Sign", dict(q, file="Tango - " + q["file"][:-3] + ".ngc"), rec, rec["file"])
        W._refuse_unpublishable(self.c, "Sign", q, rec, rec["file"])          # its own file: fine
        # a Cash program dressed up as a Tango one: the Redline gate on the staged copy says no
        tq = self.progs("TSign")[0]
        trec = W.load_state(self.c, "TSign")[tq["id"]]
        fake = os.path.join(self.d, tq["file"])
        shutil.copy2(rec["file"], fake)
        with self.assertRaisesRegex(RuntimeError, "Tango \\(Redline RTS-2\\) refuses it"):
            W._refuse_unpublishable(self.c, "TSign", tq, trec, fake)
        W._refuse_unpublishable(self.c, "TSign", tq, trec, trec["file"])      # the real .ngc passes

    # ---------------------------------------------------------------- two-sided flip, both machines
    def test_flip_pins_mirror_exactly_across_the_blank_centre(self):
        for n in ("Flip", "TFlip"):
            t = self.c.vector_tree(n)
            self.assertTrue(t["all_green"], [(q["id"], q["status"]) for s in t["setups"] for q in s["programs"]])
            self.assertEqual([s["id"] for s in t["setups"]], ["S-blank", "S-bottom"])
            self.assertIn("FLIP the blank LEFT-RIGHT", t["setups"][1]["setup"])
            st = W.load_state(self.c, n)
            pa = [q for q in t["setups"][0]["programs"] if q["kind"] == "drill"][0]
            pb = [q for q in t["setups"][1]["programs"] if q["kind"] == "drill"][0]
            r = self.c.store.recipe(n)["stock"]
            x0, y0 = float(r["x"]), float(r["y"])
            inside = lambda p: x0 < p[0] < x0 + W_ and y0 < p[1] < y0 + H_
            a = {p for p in xy_points(st[pa["id"]]["file"]) if inside(p)}
            b = {p for p in xy_points(st[pb["id"]]["file"]) if inside(p)}
            self.assertEqual(a, {(x0 + x, y0 + y) for x, y in PINS}, n)
            xs = 2 * x0 + W_                                       # the flip line: the blank's centre, twice
            self.assertEqual(b, {(round(xs - x, 4), y) for x, y in a}, n)

    def test_flip_stays_in_the_stock_and_cuts_its_tabs_once(self):
        for n in ("Flip", "TFlip"):
            t = self.c.vector_tree(n)
            st = W.load_state(self.c, n)
            for s in t["setups"]:
                for q in s["programs"]:
                    z = min_z(st[q["id"]]["file"])
                    self.assertGreaterEqual(z, -(T_ + 0.035) - 1e-4, (n, q["file"], z))        # never below the floor
                    if q["kind"] == "drill":
                        self.assertGreater(z, -T_, (n, q["file"], z))                           # a pin side does not go through
            tabbed = [q for s in t["setups"] for q in s["programs"] if q["kind"] == "profile"]
            self.assertEqual(len(tabbed), 1)                                                     # one cut-out, from side B only
            self.assertIn("1 of 1 hold", tabbed[0]["status"])

    def test_flip_publishes_with_the_flip_setup_on_both_machines(self):
        for n, ext in (("Flip", ".nc"), ("TFlip", ".ngc")):
            dest, man, rf, _ = self.publish(n, "flip-" + n)
            shipped = sorted(os.listdir(dest))
            self.assertEqual(len(shipped), 4)
            self.assertTrue(all(f.endswith(ext) for f in shipped), shipped)
            self.assertIn("then: Flip blank - BOTTOM face" if n == "Flip" else "then: TFlip blank - BOTTOM face", rf)
            self.assertIn("FLIP the blank LEFT-RIGHT", rf)
            self.assertIn("2x3x4 block 2 in off the left fence", rf)

    def test_tango_flip_programs_simulate_to_the_same_wood_as_cash(self):
        woods = []
        for n in ("Flip", "TFlip"):
            t = self.c.vector_tree(n)
            st = W.load_state(self.c, n)
            fa = [st[q["id"]]["file"] for q in t["setups"][0]["programs"]]
            fb = [st[q["id"]]["file"] for q in t["setups"][1]["programs"]]
            r = self.c.store.recipe(n)["stock"]
            rect = (float(r["x"]), float(r["y"]), float(r["x"]) + W_, float(r["y"]) + H_)
            _, top_w, bot_w = TS.simulate(fa, fb, rect, T_, 0.02)
            woods.append((np.asarray(top_w), np.asarray(bot_w)))
        self.assertLess(np.nanmin(woods[0][0]), -0.1)                    # side A really cut (the pocket, the pins)
        self.assertGreater(np.nanmax(woods[0][1]), -T_ + 0.1)           # side B really cut (the pins, the cut-out)
        np.testing.assert_allclose(woods[0][0], woods[1][0], atol=1e-6, equal_nan=True)
        np.testing.assert_allclose(woods[0][1], woods[1][1], atol=1e-6, equal_nan=True)


if __name__ == "__main__":
    unittest.main()
