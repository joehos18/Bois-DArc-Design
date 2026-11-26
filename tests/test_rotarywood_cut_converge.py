"""RotaryWood.cut must leave NO wood standing over the bit where a feed move has just ended (Rowan 11-11, proposal).

The three fixtures are from Joe's Queen Anne leg on the rotary (job "Claude QA Leg rotary 11-11", Deep Finish, T29 1/2 ball): the wood
round the last feed move before each rapid CozyCheck M4 flagged as "RAPID INTO WOOD" (NC lines 32043, 39918, 43028), as it was just
before that move. With six fixed-point steps the cut left 0.0044 / 0.0042 / 0.0034 in standing over the bit at the very spot the bit
stopped; the rapid check's limit is 0.003, so a straight retract read as a crash. Solved to convergence nothing stands over the bit."""
import math
import os
import unittest

import numpy as np

from cozy.cam import cozycheck_m4 as CC4

FX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "rotary_cut")
CASES = (("leg_deep_line32042.npz", 0.00444), ("leg_deep_line39917.npz", 0.00421), ("leg_deep_line43027.npz", 0.00336))


def wood_of(d):
    w = CC4.RotaryWood.__new__(CC4.RotaryWood)
    w.res_x, w.res_a = float(d["res_x"][0]), float(d["res_a"][0])
    w.xs, w.angs = d["xs"].astype(float), d["angs"].astype(float)
    w.R = d["R"].astype(np.float64).copy()
    return w


def feed(w, move, prof, rmax):
    """one feed move, sampled exactly as cozycheck_m4.run_rotary samples it"""
    px, pz, pa, x, z, a = (float(v) for v in move)
    L = math.hypot(x - px, z - pz); da = abs(a - pa)
    n = max(1, int(max(L / (w.res_x * 0.5), da / (w.res_a * 0.5))))
    for s_ in np.linspace(0, 1, n + 1)[1:]:
        w.cut(px + (x - px) * s_, pa + (a - pa) * s_, pz + (z - pz) * s_, prof, rmax)
    return x, a, z


def cut_six_steps(w, x, a, z, prof, rmax):
    """the cut as it was (six fixed-point steps), kept here only as the reference the new one is compared with"""
    j0, j1 = np.searchsorted(w.xs, [x - rmax, x + rmax])
    if j1 <= j0:
        return
    dx = w.xs[j0:j1] - x
    phi = np.radians(((w.angs + a + 180.0) % 360.0) - 180.0)
    rows = np.nonzero(np.abs(phi) < math.radians(80))[0]
    if not len(rows):
        return
    c, sn = np.cos(phi[rows])[:, None], np.abs(np.sin(phi[rows]))[:, None]
    R = w.R[rows, j0:j1]
    r = R.copy()
    for _ in range(6):
        h = prof(np.sqrt(dx[None, :] ** 2 + (r * sn) ** 2))
        r_new = np.where(np.isfinite(h), (z + h) / c, np.inf)
        r = np.minimum(R, np.maximum(r_new, 0.0))
    w.R[rows, j0:j1] = np.minimum(R, r)


class CutConverges(unittest.TestCase):
    def test_no_wood_stands_over_the_bit_where_the_leg_feed_moves_ended(self):
        for name, was in CASES:
            d = np.load(os.path.join(FX, name))
            prof, rmax = CC4.tool_shape(int(d["tool"][0]))
            w = wood_of(d)
            x, a, z = feed(w, d["move"], prof, rmax)
            over = w.over(x, a, z, prof, rmax * 0.9)
            self.assertAlmostEqual(float(d["over_with_6_steps"][0]), was, places=4, msg=name)      # what the six-step cut left (recorded)
            self.assertLess(over, 1e-6, f"{name}: {over:.5f} in of wood still stands over the bit where it stopped (was {was})")

    def test_cutting_again_at_the_same_place_changes_nothing(self):
        d = np.load(os.path.join(FX, CASES[0][0]))
        prof, rmax = CC4.tool_shape(int(d["tool"][0]))
        w = wood_of(d)
        x, a, z = feed(w, d["move"], prof, rmax)
        before = w.R.copy()
        w.cut(x, a, z, prof, rmax)
        self.assertLess(float(np.abs(before - w.R).max()), 1e-9)

    def test_it_never_leaves_more_wood_than_the_six_step_cut_and_never_cuts_below_the_bit(self):
        for name, _ in CASES:
            d = np.load(os.path.join(FX, name))
            prof, rmax = CC4.tool_shape(int(d["tool"][0]))
            new, old = wood_of(d), wood_of(d)
            px, pz, pa, x, z, a = (float(v) for v in d["move"])
            for s_ in np.linspace(0, 1, 151)[1:]:
                xx = px + (x - px) * s_
                new.cut(xx, pa, pz, prof, rmax)
                cut_six_steps(old, xx, pa, pz, prof, rmax)
            self.assertLessEqual(float((new.R - old.R).max()), 1e-9, name)                 # the same or lower everywhere
            self.assertLess(float((old.R - new.R).max()), 0.05, name)                       # the six-step remainder (0.021 in at most here)
            # no wood stands over the bit anywhere along the move (the start itself was cut by the move before, with the old steps)
            for s_ in np.linspace(0, 1, 16)[1:]:
                self.assertLess(new.over(px + (x - px) * s_, pa, pz, prof, rmax), 1e-6)
            # and nothing is cut BELOW the bit: after one cut at one place, every cell that moved sits on the bit's surface or on its
            # side wall (the ray leaves the bit's footprint there), within rounding
            w = wood_of(d)
            before = w.R.copy()
            w.cut(x, pa, pz, prof, rmax)
            j0, j1 = np.searchsorted(w.xs, [x - rmax, x + rmax])
            phi = np.radians(((w.angs + pa + 180.0) % 360.0) - 180.0)
            moved = np.argwhere(before - w.R > 1e-9)
            self.assertGreater(len(moved), 0, name)
            for i, j in moved:
                r = w.R[i, j]
                dist = math.hypot(w.xs[j] - x, r * abs(math.sin(phi[i])))
                h = float(prof(np.array([dist]))[0])
                gap = (pz + h) - r * math.cos(phi[i]) if math.isfinite(h) else 0.0          # the bit's surface above the wood there
                self.assertTrue(abs(gap) < 1e-6 or dist > rmax - 1e-6, f"{name}: cell {i},{j} is {gap:.6f} in below the bit")

    def test_a_plain_plunge_into_a_round_blank_is_what_it_was(self):
        for tool in (1, 29, 7):
            prof, rmax = CC4.tool_shape(tool)
            for z in (0.6, 1.2, 2.0):
                new = CC4.RotaryWood(6.25, 0.0, 4.0, 0.02, 1.0)
                old = CC4.RotaryWood(6.25, 0.0, 4.0, 0.02, 1.0)
                new.cut(2.0, 0.0, z, prof, rmax)
                cut_six_steps(old, 2.0, 0.0, z, prof, rmax)
                self.assertLess(float(np.abs(new.R - old.R).max()), 1e-6, f"T{tool} z {z}")


if __name__ == "__main__":
    unittest.main()
