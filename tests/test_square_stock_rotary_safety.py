"""TASK_007 (11-23-2026) - square-stock rotary safety. Joe turns SQUARE stock only, never a round blank.

A square S across its flats swings its corners on R_diag = S x sqrt(2) / 2 as A turns (a 4 in square 2.828, a 6 in square 4.243 - not
the 2 / 3 of its flats). What these tests hold the rotary engine to, on 4 x 4 and 6 x 6 blanks, for the Turned Profile, the Twist and
Rotary 3D:
  * every A turn in every program happens with the tip ABOVE R_diag (a turn below it would swing an uncut corner into the bit);
  * every program's safe height (its first and last rapid) is SAFE_ABOVE over the swing radius, never over the flats;
  * a block whose corners swing past the job's diameter is refused (every uncut-wood model stands at that diameter);
  * the turned / Rotary 3D work rounds a square with a 1/2 in flat (T1) FIRST - before any 1/4 rest or ball finish - and refuses a
    smaller rough bit there;
  * vector_new_rotary takes the square as a square (blank="square" or "sq <side>"), not only a round diameter.
The numbers are worked here from S itself (S x sqrt(2) / 2), never read back from the code under test."""
import math
import os
import re
import unittest

import numpy as np

from common import cleanup, temp_engine
from cozy.cam import cozycheck_m4 as CC4
from cozy.core.api import Cozy
from cozy.vector import bits as B
from cozy.vector import rotary as RW
from cozy.vector import rotary3d as R3
from cozy.vector import spiral as SP
from cozy.vector import workspace as W

SIDES = (4.0, 6.0)
KINDS = ("turned", "twist", "rotary3d")
L = 5.0


def r_diag(S):
    return S * math.sqrt(2.0) / 2.0


def cylinder_tris(r, x1=3.0, n=48):
    """a plain cylinder of radius r along X (0 .. x1): the Rotary 3D part"""
    th = np.linspace(0, 2 * np.pi, n, endpoint=False)
    P = lambda x, a: (x, r * np.sin(a), r * np.cos(a))
    tris = []
    for i in range(n):
        a, b = th[i], th[(i + 1) % n]
        tris += [*P(0, a), *P(x1, a), *P(x1, b), *P(0, a), *P(x1, b), *P(0, b)]
    return tris


def square_job(c, name, S, kind, section=False):
    """a rotary job on an S x S square blank (blank="square"), with one op of `kind`; section=True also gives it the TRUE square
    section centred on the turning line, so CozyCheck M4 simulates the corners themselves (not the round of their swing)"""
    c.vector_new_rotary(name, S, L, blank="square", date="11-23-2026")
    if section:
        rec = c.store.recipe(name)
        rec["rotary"]["section"] = dict(square=S, axis=[S / 2.0, S / 2.0], up_deg=45.0)
        c.store.save_recipe(name, rec)
    R = S / 2.0
    if kind == "turned":
        c.vector_add_op(name, "turned", [], label="Leg", profile=[[0.5, R - 0.1], [2.5, R - 0.6], [4.5, R - 0.1]])
    elif kind == "twist":
        c.vector_add_op(name, "twist", [], label="Barley", x0=1.0, x1=4.0, starts=2, pitch=4.0, width="1/2", depth="1/8", tool=7)
    else:
        c.cam_rotary_projection(name, tris=cylinder_tris(R - 0.3), strategy="rotary3d")
        c.mfg_set(name, "op1", "deep_rough_tool", 0)
    return W.plan(c, name)["setups"][0]


def a_turns(lines):
    """[(Z at the turn, line)] for every A-only move (an A turn between passes: an A word with no X and no Z on the line)"""
    z, out = None, []
    for ln in lines:
        if ln.startswith("(") or ln.startswith("G28"):                  # (G28 G91 Z0. is the machine-home return, not a height)
            continue
        m = re.search(r"\bZ(-?\d+\.?\d*)", ln)
        if m:
            z = float(m.group(1))
        if re.search(r"\bA-?\d", ln) and not re.search(r"\b[XZ]-?\d", ln):
            out.append((z, ln))
    return out


def written(setup, q, folder):
    """the program for q as the workspace writes it (the same writer, the same swing radius)"""
    ro = setup["rotary"]
    segs, spec = W.build(q, setup)
    f = os.path.join(folder, q["id"].replace("/", "_") + ".nc")
    sw = RW.swing_radius(ro)
    sq = ro.get("square") if not ro.get("section") else None
    if spec.get("twist"):
        SP.write(f, spec["twist"], "TASK 007", q["label"], "square stock", q["tool"], ro["dia"] / 2.0, ro["length"], 100.0, 20.0,
                 swing=sw, square=sq)
    else:
        RW.write(f, segs, "TASK 007", q["label"], "square stock", q["tool"], ro["dia"] / 2.0, ro["length"], setup_note=spec.get("setup_note"),
                 section=ro.get("section"), swing=sw, square=sq)
    return open(f, encoding="ascii").read().splitlines()


class SquareSwing(unittest.TestCase):
    def test_the_swing_is_the_diagonal_rounded_up_to_a_64th(self):
        for S, want in ((2.5, "3-35/64"), (4.0, "5-43/64"), (6.0, "8-1/2")):
            d = RW.square_dia(S)
            self.assertGreaterEqual(d, S * math.sqrt(2.0), f"a {S:g} square posted at {d} - inside its own corners")
            self.assertLess(d - S * math.sqrt(2.0), 1.0 / 64.0 + 1e-9)
            self.assertAlmostEqual(d * 64, round(d * 64), places=9)
            from cozy.units import frac
            self.assertEqual(frac(d), want)

    def test_the_swing_radius_is_the_corner_not_the_flat(self):
        for S in SIDES:
            self.assertAlmostEqual(RW.swing_radius(dict(dia=S, square=S)), r_diag(S), places=9)        # a too-small dia: the corner wins
            self.assertAlmostEqual(RW.swing_radius(dict(dia=RW.square_dia(S), square=S)), RW.square_dia(S) / 2.0, places=9)
            sec = dict(square=S, axis=[S / 2.0, S / 2.0], up_deg=45.0)
            self.assertAlmostEqual(RW.corner_radius(sec), r_diag(S), places=9)
            self.assertAlmostEqual(RW.swing_radius(dict(dia=S, section=sec)), r_diag(S), places=9)
        off = dict(rect=[3.0, 2.0], axis=[1.0, 0.5])                    # an off-centre block: its far corner (2, 1.5) from the axis
        self.assertAlmostEqual(RW.corner_radius(off), math.hypot(2.0, 1.5), places=9)

    def test_a_block_swinging_past_the_job_diameter_is_refused(self):
        for S in SIDES:
            with self.assertRaises(ValueError) as e:
                RW.check_swing(dict(dia=S, section=dict(square=S, axis=[S / 2.0, S / 2.0])), "op1")
            self.assertIn("swing", str(e.exception))
            self.assertAlmostEqual(RW.check_swing(dict(dia=RW.square_dia(S), square=S)), RW.square_dia(S) / 2.0)

    def test_a_block_swinging_past_the_job_diameter_is_refused_by_the_ops(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            for kind in KINDS[:2]:
                name = f"Tight {kind}"
                c.vector_new_rotary(name, 4.0, L)                       # a 4 dia ROUND job ...
                rec = c.store.recipe(name)
                rec["rotary"]["section"] = dict(square=4.0, axis=[2.0, 2.0], up_deg=45.0)   # ... carrying a 4 in square (5.657 swing)
                c.store.save_recipe(name, rec)
                with self.assertRaises(ValueError) as e:
                    if kind == "turned":
                        c.vector_add_op(name, "turned", [], label="Leg", profile=[[0.5, 1.9], [4.5, 1.9]])
                    else:
                        c.vector_add_op(name, "twist", [], label="Barley", x0=1.0, x1=4.0, starts=2, pitch=4.0, width="1/2", depth="1/8",
                                        tool=7)
                self.assertIn("swing", str(e.exception))
        finally:
            cleanup(d)

    def test_the_writer_clears_a_block_corner_even_past_the_radius_it_was_given(self):
        eng, d = temp_engine()
        try:
            for S in SIDES:
                f = os.path.join(d, f"w{S:g}.nc")
                seg = dict(pts=np.array([[0.5, 0.0, -0.1], [2.0, 0.0, -0.1]]), feed=100.0, plunge=20.0)
                RW.write(f, [seg], "TASK 007", "w", "w", 1, S / 2.0, L, section=dict(square=S, axis=[S / 2.0, S / 2.0], up_deg=45.0))
                zs = [float(m) for m in re.findall(r"G0 Z(-?\d+\.\d+)", open(f, encoding="ascii").read())]
                self.assertGreaterEqual(max(zs), r_diag(S) + RW.SAFE_ABOVE - 1e-4)
                for z, ln in a_turns(open(f, encoding="ascii").read().splitlines()):
                    self.assertGreater(z, r_diag(S), f"{S:g} square: A turned at Z{z} under the corners' swing {r_diag(S):.4f}: {ln}")
        finally:
            cleanup(d)

    def test_rotary3d_reads_a_square_section_the_way_cozycheck_does(self):
        """a section typed without up_deg: the rough's blank and CozyCheck M4's wood must put the corners at the same angles"""
        for S in SIDES:
            sec = dict(square=S, axis=[S / 2.0, S / 2.0])
            br = R3.blank_radius(360, r_diag(S), sec)                   # row i: stock angle -i deg
            w = CC4.RotaryWood(2 * r_diag(S), 0.0, 2.0, 0.05, 1.0, section=sec)
            j = len(w.xs) // 2
            ck = np.array([w.R[(-i) % 360, j] for i in range(360)])
            self.assertLess(float(np.abs(br - ck).max()), 0.02, f"{S:g} square: the rough's corners and the check's are not at the same A")
            self.assertAlmostEqual(float(br.max()), r_diag(S), places=3)


class SquareJobsClearTheCorners(unittest.TestCase):
    def test_every_a_turn_is_above_the_diagonal_on_4_and_6_in_squares(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            for S in SIDES:
                for kind in KINDS:
                    name = f"Sq{S:g} {kind}"
                    setup = square_job(c, name, S, kind)
                    ro = setup["rotary"]
                    self.assertEqual(ro["square"], S)
                    self.assertGreaterEqual(ro["dia"] / 2.0, r_diag(S), f"{name}: the job's diameter is inside the square's corners")
                    self.assertTrue(setup["programs"], name)
                    for q in setup["programs"]:
                        lines = written(setup, q, d)
                        what = f"{name} {q['id']} (T{q['tool']})"
                        turns = a_turns(lines)
                        self.assertTrue(turns, f"{what}: no A turn")
                        low = [(z, ln) for z, ln in turns if z is None or z <= r_diag(S) + 0.1]
                        self.assertEqual(low, [], f"{what}: A turns at or under the corners' swing {r_diag(S):.4f} (+0.1): {low[:3]}")
                        code = [ln for ln in lines if not ln.startswith("(")]
                        rapids = [float(m.group(1)) for ln in code for m in [re.match(r"G0 Z(-?\d+\.?\d*)", ln)] if m]   # (G28 Z0. = home)
                        first_z, last_z = rapids[0], rapids[-1]
                        for z, where in ((first_z, "first"), (last_z, "last")):
                            self.assertGreaterEqual(z, r_diag(S) + RW.SAFE_ABOVE - 1e-4,
                                                    f"{what}: its {where} rapid Z{z} is not {RW.SAFE_ABOVE} over the swing {r_diag(S):.4f}")
                        head = "\n".join(ln for ln in lines if ln.startswith("("))
                        self.assertIn("SQUARE", head, f"{what}: the header does not say the blank is square")
        finally:
            cleanup(d)

    def test_a_half_inch_flat_rounds_the_square_before_any_quarter_inch_pass(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            for S in SIDES + (1.25,):                                     # 1-1/4: the swing radius is under 1 in (was a T2 rough)
                for kind in ("turned", "rotary3d"):
                    name = f"Round {S:g} {kind}"
                    if S < 2 and kind == "rotary3d":
                        continue
                    if S < 2:
                        c.vector_new_rotary(name, f"sq {S:g}", L)
                        c.vector_add_op(name, "turned", [], label="Leg", profile=[[0.5, 0.8], [2.5, 0.5], [4.5, 0.8]])
                        progs = W.plan(c, name)["setups"][0]["programs"]
                    else:
                        progs = square_job(c, name, S, kind)["programs"]
                    first = progs[0]
                    self.assertEqual(first["part"], "rough", f"{name}: the first program is {first['id']}, not the rounding rough")
                    self.assertEqual(first["tool"], 1, f"{name}: the rounding rough is T{first['tool']}, not the 1/2 in T1")
                    self.assertIn("SQUARE", first["why"]["rough_tool"])
                    small = [i for i, q in enumerate(progs) if B.bit(q["tool"])["dia"] < 0.5 - 1e-6 or B.bit(q["tool"])["shape"] != "flat"]
                    self.assertTrue(all(i > 0 for i in small), f"{name}: a 1/4 or ball pass comes before the 1/2 in rounding")
        finally:
            cleanup(d)

    def test_a_smaller_rough_bit_is_refused_on_square_stock_and_kept_on_a_round_blank(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new_rotary("Sq", 4.0, L, blank="square")
            with self.assertRaises(ValueError) as e:
                c.vector_add_op("Sq", "turned", [], label="Leg", profile=[[0.5, 1.9], [2.5, 1.4], [4.5, 1.9]], rough_tool=2)
            self.assertIn("1/2", str(e.exception))
            c.vector_new_rotary("Rnd", 1.5, L)                            # a ROUND 1-1/2 blank: as before, T2 roughs it
            c.vector_add_op("Rnd", "turned", [], label="Leg", profile=[[0.5, 0.7], [4.5, 0.6]])
            self.assertEqual(W.plan(c, "Rnd")["setups"][0]["programs"][0]["tool"], 2)
        finally:
            cleanup(d)


class NewRotaryTakesASquare(unittest.TestCase):
    def test_blank_square_and_sq_side_make_the_same_job(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            for S in SIDES:
                a = c.vector_new_rotary(f"A{S:g}", S, L, blank="square")
                b = c.vector_new_rotary(f"B{S:g}", f"sq {S:g}", L)
                for r_, nm in ((a, f"A{S:g}"), (b, f"B{S:g}")):
                    self.assertEqual(r_["blank"], "square")
                    self.assertEqual(r_["square"], S)
                    self.assertEqual(r_["swing_dia"], RW.square_dia(S))
                    ro = c.store.recipe(nm)["rotary"]
                    self.assertEqual((ro["dia"], ro["square"]), (RW.square_dia(S), S))
                    self.assertAlmostEqual(r_["development"][1], math.pi * RW.square_dia(S), places=6)
                    c.vector_add_op(nm, "twist", [], label="Barley", x0=1.0, x1=4.0, starts=2, pitch=4.0, width="1/2", depth="1/8",
                                    tool=7)                             # (a job's setup is planned with its first op)
                    s = W.plan(c, nm)["setups"][0]
                    self.assertIn("SQUARE", s["setup"])
                    self.assertNotIn("round blank", s["setup"])
            r = c.vector_new_rotary("Round", 3.0, L)                     # a plain number, no blank: a round blank as before
            self.assertNotIn("square", c.store.recipe("Round")["rotary"])
            self.assertNotIn("blank", r)
            with self.assertRaises(ValueError):
                c.vector_new_rotary("Bad", "sq 4", L, blank="round")
            with self.assertRaises(ValueError):
                c.vector_new_rotary("Bad2", 4.0, L, blank="hexagon")
            from cozy import m3_api
            doc = m3_api.vector_new_rotary.__doc__
            self.assertIn("SQUARE", doc)
            self.assertIn('blank="square"', doc)
        finally:
            cleanup(d)


class SquareJobsPassCozyCheck(unittest.TestCase):
    def test_the_first_program_of_each_kind_is_green_on_a_true_4_in_square(self):
        """end to end on a 4 x 4 with the TRUE square section: the workspace writes it and CozyCheck M4 simulates the corners themselves
        (rapids into wood, the A turns) - every kind's first program passes"""
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            for kind in KINDS:
                name = f"True {kind}"
                setup = square_job(c, name, 4.0, kind, section=True)
                pid = setup["programs"][0]["id"]
                r = W.generate(c, name, pid, log=lambda *a: None)
                st = W.load_state(c, name)[pid]
                self.assertTrue(st.get("pass"), f"{name} {pid}: {st.get('fails')}")
                lines = open(r["file"], encoding="ascii").read().splitlines()
                low = [(z, ln) for z, ln in a_turns(lines) if z is None or z <= r_diag(4.0) + 0.1]
                self.assertEqual(low, [], f"{name} {pid}: A turns under the corners' swing: {low[:3]}")
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
