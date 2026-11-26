"""DATE-1 (11-18-2026): ONE job date per run.

THE CAUSE: the job date is part of every program's inputs hash, and the engine read TODAY afresh at every step of a run. A Generate
that crossed midnight saw its own first programs go stale part way and refused the next ("one piece at a time: op1/rough, op1/main
must PASS before op2/rough" - the T3 Stool flake, and Raven's wide runs).
THE RULES:
  * A run - a Generate (one program, a setup, or all), a Publish, a Send, a background job - fixes its job date ONCE, at its start,
    and uses it to the end. Calls inside a run use the run's date; a background job started inside a run carries it.
  * Outside a run nothing changes: a program generated YESTERDAY and opened TODAY is STALE as before (the date in the hash still
    means what it meant), and Publish refuses it until it is generated again.
  * COZY_JOB_DATE, when set, still pins the date for everything.
The clock here is the test's: every cozy module's `datetime` is given a date.today() the test sets."""
import datetime as real_dt
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

from cozy.cam import workspace as CW
from cozy.vector import workspace as W
from test_body_route import needs_body_cli
from test_tabs_hold_more import Jobs

D17, D18 = real_dt.date(2026, 11, 17), real_dt.date(2026, 11, 18)


class Clock:
    day = D17


class _Date(real_dt.date):
    @classmethod
    def today(cls):
        return Clock.day


FAKE = types.ModuleType("datetime")
FAKE.__dict__.update({k: v for k, v in real_dt.__dict__.items() if not k.startswith("__")})
FAKE.date = _Date


def the_clock(test):
    """every cozy module that imported datetime reads the test's clock (restored after the test)"""
    Clock.day = D17
    for name, m in list(sys.modules.items()):
        if name.startswith("cozy") and getattr(m, "datetime", None) is real_dt:
            p = mock.patch.object(m, "datetime", FAKE)
            p.start()
            test.addCleanup(p.stop)
    p = mock.patch.dict(os.environ, {}, clear=False)
    p.start()
    test.addCleanup(p.stop)
    os.environ.pop("COZY_JOB_DATE", None)


def midnight_after(n):
    """W.generate wrapped: after its n-th program the clock turns over (what midnight does to a long run)"""
    real, seen = W.generate, []

    def gen(cozy, doc, program_id, log=print, planner=None):
        r = real(cozy, doc, program_id, log, planner)
        seen.append((doc, program_id, r["pass_"]))
        if len(seen) == n:
            Clock.day = D18
        return r
    return mock.patch.object(W, "generate", gen), seen


class AVectorJob(Jobs):
    def setUp(self):
        the_clock(self)

    def job(self):
        doc = self.name("Midnight")
        self.c.vector_new(doc, 10, 8, 0.75, date="11-17-2026")
        self.c.vector_add_shape(doc, "rect", id="b", x0=2, y0=2, x1=7, y1=6)
        self.c.vector_add_shape(doc, "rect", id="p", x0=3, y0=3, x1=4, y1=4)
        self.c.vector_add_op(doc, "pocket", ["p"], depth=0.125, label="Pocket")
        self.c.vector_add_op(doc, "pocket", ["p"], depth=0.25, label="Deeper")
        self.c.vector_add_op(doc, "profile", ["b"], label="Cutout")
        return doc

    def lights(self, doc):
        return {k: (q["light"], q["status"]) for k, q in self.progs(doc).items()}

    def test_a_generate_that_crosses_midnight_keeps_its_own_programs_green(self):
        doc = self.job()
        patch, seen = midnight_after(1)
        with patch:
            r = self.c.wait(self.c.vector_generate(doc), 1800)              # the background job (vector_generate -> generate_all)
        self.assertEqual(r["status"], "done", r.get("error"))
        self.assertEqual([x[2] for x in seen], [True, True, True])
        self.assertEqual(Clock.day, D18)
        with mock.patch.dict(os.environ, {"COZY_JOB_DATE": "11-17-2026"}):
            self.assertEqual({k: v[0] for k, v in self.lights(doc).items()}, {"Pocket": "green", "Deeper": "green", "Cutout": "green"})

    def test_a_program_made_yesterday_and_opened_today_is_stale_as_before(self):
        doc = self.job()
        r = self.c.wait(self.c.vector_generate(doc), 1800)
        self.assertEqual(r["status"], "done", r.get("error"))
        self.assertEqual({v[0] for v in self.lights(doc).values()}, {"green"})
        Clock.day = D18
        lights = self.lights(doc)
        self.assertEqual({v[0] for v in lights.values()}, {"yellow"})
        self.assertTrue(all("STALE" in v[1] for v in lights.values()), lights)
        with self.assertRaisesRegex(RuntimeError, "not every program is green"):
            self.c.vector_publish(doc, os.path.join(tempfile.mkdtemp(prefix="date1_", dir=self.d), "NC"))
        r = self.c.wait(self.c.vector_generate(doc), 1800)                   # generated again today: green again
        self.assertEqual({v[0] for v in self.lights(doc).values()}, {"green"})

    def test_one_program_at_a_time_across_midnight(self):
        """Generate one program (the COZY tab's button), then the next after midnight: the first is STALE and the order guard says so
        - the run is one program, so this is the rule as before"""
        doc = self.job()
        first = [q["id"] for s in self.c.vector_tree(doc)["setups"] for q in s["programs"]][0]
        r = self.c.wait(self.c.vector_generate(doc, first), 1800)
        self.assertEqual(r["status"], "done", r.get("error"))
        Clock.day = D18
        self.assertEqual(self.lights(doc)["Pocket"][0], "yellow")


class TheDateItself(unittest.TestCase):
    def setUp(self):
        the_clock(self)

    def test_a_run_reads_one_date_and_outside_a_run_today(self):
        from cozy.core import rundate as RD
        self.assertEqual(RD.job_date(), "11-17-2026")
        with RD.one_date():
            Clock.day = D18
            self.assertEqual(RD.job_date(), "11-17-2026")
            with RD.one_date():                                                # a run inside a run keeps the outer date
                self.assertEqual(RD.job_date(), "11-17-2026")
        self.assertEqual(RD.job_date(), "11-18-2026")

    def test_the_pin_still_wins(self):
        from cozy.core import rundate as RD
        with mock.patch.dict(os.environ, {"COZY_JOB_DATE": "10-25-2026"}):
            with RD.one_date():
                self.assertEqual(RD.job_date(), "10-25-2026")


@needs_body_cli
class TheStool(unittest.TestCase):
    """the T3 Stool test's own path (default on, Send, CW.generate_all), the clock turned over after the Seat's op1/main"""
    def setUp(self):
        the_clock(self)

    def test_the_stool_across_midnight_generates_every_program(self):
        import body_route_design as D
        from test_cut_out_tabs_leave_wood import engine
        from common import cleanup
        from cozy.core.api import Cozy
        dd = tempfile.mkdtemp(prefix="date1_body_")
        self.addCleanup(cleanup, dd)
        eng, d = engine(True)
        self.addCleanup(cleanup, d)
        c = Cozy("Rowan", eng)
        c.import_solidcraft("Stool", D.build(dd), name="Stool")
        patch, seen = midnight_after(4)
        with patch:
            CW.generate_all(c, "Stool", lambda *a: None)                        # no "one piece at a time" refusal
        self.assertEqual(len(seen), 11)
        self.assertTrue(all(x[2] for x in seen), seen)
        with mock.patch.dict(os.environ, {"COZY_JOB_DATE": "11-17-2026"}):
            t = c.cam_tree("Stool")
            self.assertEqual([(s["label"], o["label"]) for s in t["setups"] for o in s["ops"] if o["light"] != "green"], [])
        t = c.cam_tree("Stool")                                                 # opened the next day: stale, as before
        self.assertTrue(all(o["light"] == "yellow" for s in t["setups"] for o in s["ops"]))


if __name__ == "__main__":
    unittest.main()
