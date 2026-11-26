"""T1f (11-18-2026, Rowan's ruling): the own audit judges EVERY through cut, always - hold-downs not handed over are NO hold-down.

THE CAUSE: T1e judged a part's hold only when the caller handed over the setup's hold-downs - a route that did not pass them was never
judged (the trust gap the sliding dovetail card failed on four times).
THE RULES:
  * Every through cut with no tabs fails unless a hold-down handed over holds each part; none handed over = none (test_tabs_hold.py's
    test_zero_tabs_through_with_no_hold_down_fails).
  * The one route that makes an audit spec (workspace.build -> sim.audit / cam_ops.audit / sliding_dovetail.audit) hands over the
    setup's hold-downs (its keep-outs) on EVERY program's spec, whatever its kind."""
import unittest

from cozy.vector import workspace as W
from test_tabs_hold_more import Jobs


class EverySpecCarriesTheHoldDowns(Jobs):
    def test_every_program_of_a_job_is_handed_the_setups_hold_downs(self):
        doc = self.name("Held")
        self.c.vector_new(doc, 12, 8, 0.75, date="11-18-2026")
        self.c.vector_add_shape(doc, "rect", id="a", x0=1, y0=1, x1=4, y1=4)
        self.c.vector_add_shape(doc, "rect", id="b", x0=6, y0=1, x1=9, y1=4)
        self.c.vector_add_shape(doc, "circle", id="h", x=7.5, y=6, d=0.25)
        self.c.vector_holddown(doc, "screws", points=[[2.5, 2.5], [0.5, 7.5]])
        for kw in (dict(type="pocket", objects=["a"], depth=0.25, label="Pocket"),
                   dict(type="profile", objects=["b"], side="inside", tabs=0, label="Window"),
                   dict(type="profile", objects=["b"], side="on", depth=0.25, label="Line"),
                   dict(type="drill", objects=["h"], depth=0.5, label="Hole"),
                   dict(type="profile", objects=["a"], label="Cut-out"),
                   dict(type="profile", objects=["b"], tabs=0, label="Bare")):
            t = kw.pop("type")
            self.c.vector_add_op(doc, t, kw.pop("objects"), **kw)
        n = 0
        for s in W.plan(self.c, doc)["setups"]:
            self.assertEqual(len(s["keepouts"]), 2)
            for p in s["programs"]:
                with self.subTest(program=p["label"]):
                    segs, spec = W.build(p, s)
                    self.assertEqual(spec.get("keepouts"), s["keepouts"])
                    n += 1
        self.assertEqual(n, 6)

    def test_a_bare_cut_out_held_by_a_screw_in_the_part_passes_and_one_in_the_waste_fails(self):
        for pts, held in (([[2.5, 2.5]], True), ([[0.5, 0.5]], False), ([], False)):
            with self.subTest(screws=pts):
                doc = self.name("Bare")
                self.c.vector_new(doc, 8, 6, 0.75, date="11-18-2026")
                self.c.vector_add_shape(doc, "rect", id="a", x0=1, y0=1, x1=4, y1=4)
                self.c.vector_holddown(doc, "screws", points=pts)
                self.c.vector_add_op(doc, "profile", ["a"], tabs=0, label="Cut")
                f, spec, p, s, a = self.written(doc)
                self.assertEqual(not [x for x in a["fails"] if "the part will come loose" in x], held, a["fails"])


if __name__ == "__main__":
    unittest.main()
