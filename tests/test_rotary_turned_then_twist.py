"""TASK_004 (11-22, Cash TT14C): a Twist after a Turned Profile in one rotary job. The baluster was turned from a 2 in radius down to
1.30; the twist, typed with no base of its own, was laid out on the BLANK's 2 in radius - it cut air (load 0.0) - and its own audit
compared the turned wood with a 2 in cylinder: "GOUGE 0.693 in below the design surface", wood the twist never touched.

  * a twist typed with no base of its own is cut into the surface the Turned Profile before it leaves (it follows that profile);
  * a program's audit does not blame it for wood an EARLIER OP took - and still blames it for every cut of its own."""
import os
import tempfile
import unittest

import numpy as np

from common import cleanup, temp_engine
from cozy.cam import cozycheck_m4 as CC
from cozy.core.api import Cozy
from cozy.vector import rotary as RW

BALUSTER = [[0.5, 1.15], [4.0, 0.8], [7.5, 1.15]]             # a 2 1/2 in blank turned to a waist of 0.8 radius


def twist_job(c, name, **twist):
    c.vector_new_rotary(name, 2.5, 8.0)
    c.vector_add_op(name, "turned", [], label="Baluster", profile=BALUSTER)
    c.vector_add_op(name, "twist", [], label="Barley", x0=2.0, x1=6.0, starts=3, pitch=6.0, width="1/2", depth="3/16", tool=7, **twist)


def programs(c, name):
    from cozy.vector import workspace as W
    return [q for s in W.plan(c, name)["setups"] for q in s["programs"]]


class TwistFollowsTheTurnedProfile(unittest.TestCase):
    def test_a_twist_with_no_base_typed_is_cut_into_the_turned_surface(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            twist_job(c, "TT")
            turned = [q for q in programs(c, "TT") if q["kind"] == "turned"][0]
            tw = [q for q in programs(c, "TT") if q["kind"] == "twist"][0]
            self.assertEqual(tw["eff"]["profile"], turned["eff"]["profile"])
            self.assertIn("Baluster", tw["why"]["base"])        # said, where the woodworker reads why
            # its passes ride the baluster: at the waist (x 4) the tip is under 0.8, not near the blank's 1 1/4
            from cozy.vector import workspace as W
            setup = W.plan(c, "TT")["setups"][0]
            _, spec = W.build(tw, setup)
            waist = min(float(r[np.argmin(np.abs(x - 4.0))]) for _, _, _, x, _, r in spec["twist"])
            self.assertLess(waist, 0.8)
            self.assertGreater(waist, 0.8 - 0.1875 - 0.01)
        finally:
            cleanup(d)

    def test_a_twist_typed_with_its_own_base_keeps_it(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            twist_job(c, "R0", r0="1")
            tw = [q for q in programs(c, "R0") if q["kind"] == "twist"][0]
            self.assertIsNone(tw["eff"]["profile"])
            self.assertEqual(tw["eff"]["r0"], 1.0)
            c.vector_new_rotary("Own", 2.5, 8.0)
            c.vector_add_op("Own", "turned", [], label="Baluster", profile=BALUSTER)
            c.vector_add_op("Own", "twist", [], label="Barley", x0=2.0, x1=6.0, starts=3, pitch=6.0, width="1/2", depth="3/16", tool=7,
                            profile=[[0.5, 1.0], [7.5, 1.0]])
            tw = [q for q in programs(c, "Own") if q["kind"] == "twist"][0]
            self.assertEqual(tw["eff"]["profile"], [[0.5, 1.0], [7.5, 1.0]])
        finally:
            cleanup(d)

    def test_a_twist_alone_is_still_cut_into_the_round_blank(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.vector_new_rotary("Alone", 2.5, 8.0)
            c.vector_add_op("Alone", "twist", [], label="Barley", x0=2.0, x1=6.0, starts=3, pitch=6.0, width="1/2", depth="3/16", tool=7)
            tw = programs(c, "Alone")[0]
            self.assertIsNone(tw["eff"]["profile"])
            self.assertEqual(tw["eff"]["r0"], 1.25)
        finally:
            cleanup(d)


def _cut(d, name, x0, x1, y, depth, R=1.0):
    f = os.path.join(d, name)
    RW.write(f, [dict(pts=np.array([[x0, y, -depth], [x1, y, -depth]]), feed=100, plunge=20)], "T", name, name, 1, R, 4.0)
    return f


class NotBlamedForAnEarlierOpsWood(unittest.TestCase):
    """the rotary check itself (cozycheck_m4.run_rotary): job["met"] = the wood the ops BEFORE this one left"""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.ro = dict(dia=2.0, x0=0.0, x1=4.0, res_x=0.02, res_a=2.0, core_r=0.25)
        # the earlier op: a groove 0.3 deep along the top of a 1 in radius blank
        CC.run_rotary(dict(name="a", out=os.path.join(self.d, "a"), rotary=self.ro, programs=[dict(file=_cut(self.d, "a.nc", 1.0, 3.0, 0.0, 0.3))]))
        self.met = os.path.join(self.d, "a", "rotary_wood.npz")
        w = np.load(self.met)
        self.assertLess(float(w["R"].min()), 0.71)
        # this op's design: the round blank, untouched - it is to cut nothing
        self.design = dict(r=np.full(w["R"].shape, 1.0), xs=w["xs"], angs=w["angs"])

    def tearDown(self):
        cleanup(self.d)

    def check(self, name, f, **job):
        return CC.run_rotary(dict(dict(name=name, out=os.path.join(self.d, name), rotary=dict(self.ro, initial=self.met), design=self.design,
                                       tol=0.006, programs=[dict(file=f)]), **job))

    def test_wood_an_earlier_op_took_was_read_as_this_programs_gouge(self):
        """as it stood: an air pass over the groove, judged against the blank"""
        rep = self.check("air_old", _cut(self.d, "air.nc", 1.5, 2.5, 0.0, 0.05))
        self.assertFalse(rep["pass_all"])
        self.assertGreater(rep["design_gouge_in"], 0.29)

    def test_wood_an_earlier_op_took_is_not_this_programs_gouge(self):
        rep = self.check("air", _cut(self.d, "air.nc", 1.5, 2.5, 0.0, 0.05), met=self.met)
        self.assertTrue(rep["pass_all"], [p["fails"] for p in rep["programs"]])
        self.assertLessEqual(rep["design_gouge_in"], 0.006)

    def test_a_cut_of_its_own_into_wood_the_design_keeps_is_still_a_gouge(self):
        rep = self.check("own", _cut(self.d, "own.nc", 1.5, 2.5, 1.2, 0.2), met=self.met)      # away from the groove, 0.2 into the blank
        self.assertFalse(rep["pass_all"])
        self.assertAlmostEqual(rep["design_gouge_in"], 0.2, delta=0.01)

    def test_a_cut_deeper_into_the_earlier_groove_is_a_gouge_by_what_it_took(self):
        rep = self.check("deeper", _cut(self.d, "deeper.nc", 1.5, 2.5, 0.0, 0.4), met=self.met)   # the groove was 0.3: 0.1 more
        self.assertFalse(rep["pass_all"])
        self.assertAlmostEqual(rep["design_gouge_in"], 0.1, delta=0.01)

    def test_wood_on_another_grid_is_refused_not_ignored(self):
        other = os.path.join(self.d, "other.npz")
        np.savez_compressed(other, R=np.ones((7, 9), np.float32))
        with self.assertRaises(ValueError) as e:
            self.check("grid", _cut(self.d, "air.nc", 1.5, 2.5, 0.0, 0.05), met=other)
        self.assertIn("another grid", str(e.exception))


class TurnedThenTwistGoesGreen(unittest.TestCase):
    def test_the_whole_job_is_green_and_the_twist_cuts_wood(self):
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            twist_job(c, "Green")
            said = []
            W.generate_all(c, "Green", log=lambda *a: said.append(" ".join(str(x) for x in a)))
            t = W.tree(c, "Green")
            q = {x["id"]: x for s in t["setups"] for x in s["programs"]}
            self.assertTrue(t["all_green"], " || ".join(f"{k}: {v['light']} {v['status'][:300]}" for k, v in q.items()))
            st = W.load_state(c, "Green")
            tw = st["op2/main"]
            self.assertTrue(tw["pass"], tw["fails"])
            self.assertTrue(tw["cozycheck"]["pass_"])
            self.assertLessEqual(tw["audit"]["gouge_in"], 0.006)
            self.assertGreater(tw["audit"]["max_load_in2"], 0.001, "the twist cut no wood")
        finally:
            cleanup(d)

    def test_the_whole_job_is_green_on_a_square_blank(self):
        """TT14C was a SQUARE blank (the shop's rotary stock is square): 2 1/2 in square here, swinging 3 35/64 across its corners.
        The twist's base is the baluster the Turned Profile leaves, not the corners' swing radius, and not the square's flats.

        Set on the baluster, the twist's tip is 1 5/32 under the corners' swing: the 1/4 ball T7 (1 1/8 flute) is REFUSED by the
        engine's reach guard - laid out on the blank's radius it was let through, to cut air. The long 1/2 ball T29 cuts it."""
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            c.vector_new_rotary("Square", 3.546875, 8.0)
            rec = c.store.recipe("Square")
            rec["rotary"]["section"] = dict(square=2.5, axis=[1.25, 1.25], up_deg=45.0)
            c.store.save_recipe("Square", rec)
            c.vector_add_op("Square", "turned", [], label="Baluster", profile=BALUSTER)
            with self.assertRaises(ValueError) as short:
                c.vector_add_op("Square", "twist", [], label="Short ball", x0=2.0, x1=6.0, starts=3, pitch=6.0, width="1/2", depth="3/16", tool=7)
            self.assertIn("flute", str(short.exception))
            c.vector_add_op("Square", "twist", [], label="Barley", x0=2.0, x1=6.0, starts=3, pitch=6.0, width="1/2", depth="3/16", tool=29)
            turned = [q for q in programs(c, "Square") if q["kind"] == "turned"][0]
            tw = [q for q in programs(c, "Square") if q["kind"] == "twist"][0]
            self.assertEqual(tw["eff"]["profile"], turned["eff"]["profile"])
            W.generate_all(c, "Square", log=lambda *a: None)
            t = W.tree(c, "Square")
            q = {x["id"]: x for s in t["setups"] for x in s["programs"]}
            self.assertTrue(t["all_green"], " || ".join(f"{k}: {v['light']} {v['status'][:300]}" for k, v in q.items()))
            st = W.load_state(c, "Square")["op2/main"]
            self.assertLessEqual(st["audit"]["gouge_in"], 0.006)
            self.assertGreater(st["audit"]["max_load_in2"], 0.001, "the twist cut no wood")
        finally:
            cleanup(d)

    def test_a_twist_typed_at_the_blanks_radius_after_turning_is_not_blamed_for_the_turned_wood(self):
        """the shop may still type the base it wants (r0 = the blank's radius: TT14C as it was typed in effect). Its grooves pass over
        the baluster in air; the turned wood under them is the Turned Profile's, judged by ITS audit - not a gouge of the twist's."""
        from cozy.vector import workspace as W
        eng, d = temp_engine()
        try:
            c = Cozy("Joe", eng)
            twist_job(c, "Air", r0="1-1/4")
            W.generate_all(c, "Air", log=lambda *a: None)
            st = W.load_state(c, "Air")
            tw = st["op2/main"]
            self.assertFalse(any("GOUGE" in x for x in tw["fails"]), tw["fails"])
            self.assertLessEqual(tw["audit"]["gouge_in"], 0.006)
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
