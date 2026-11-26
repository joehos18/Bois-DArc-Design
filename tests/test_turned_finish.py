"""Sawyer's L13 #159 (10-23): the Turned Profile finish (T29) on the turned table leg failed its own audit, "GOUGE 0.0063 in below the
design surface". A REAL gouge, not a misread: the finish's point-dropping (_simplify) checked each point only against the line to the
next one, so along the leg's long taper the dropped points drifted and one move sagged 0.0063 into the part (x 12.6, the taper's high
point 0.6173). The bit's drop was also sampled every 0.005 across it, missing a corner between samples (0.0025 low at the cone's edge).
Now the drop is exact, every finish move is proved exact against the part (dip), and the audit still catches a planted gouge."""
import math
import os
import tempfile
import time
import unittest

import numpy as np

from common import cleanup
from cozy.cam import cozycheck_m4 as CC4
from cozy.vector import rotary as RW
from cozy.vector import turned as TU
from cozy.vector import workspace as WS

# the leg's profile exactly as Area51's window read it off the picked body (cozy_mfg.rs turned_profile_of: the tessellation's rings,
# 1/2 in clear of the chuck) - Turned Table Leg.solidcraft, rotary "sq 2-1/2" x 29
LEG = [[0.5, 0.875], [0.75, 0.8757], [1.0, 0.875], [1.876, 0.8528], [2.752, 0.8078], [4.5, 0.7], [5.7461, 0.6465], [6.9921, 0.6172],
       [8.2362, 0.6058], [9.4843, 0.6061], [10.7323, 0.6119], [11.9843, 0.6169], [12.6122, 0.6173], [13.2402, 0.6151], [13.8701, 0.6096],
       [14.5, 0.6], [15.0098, 0.5945], [15.2638, 0.6012], [15.5177, 0.62], [15.7677, 0.6549], [16.0157, 0.7104], [16.2598, 0.7907],
       [16.5, 0.9], [16.752, 1.0345], [16.876, 1.0826], [16.939, 1.0959], [17.0, 1.1], [17.061, 1.0937], [17.124, 1.0782], [17.248, 1.0276],
       [17.5, 0.9], [17.6201, 0.8529], [17.7421, 0.8181], [17.9921, 0.777], [18.5, 0.75], [19.5138, 0.6766], [19.7638, 0.6695],
       [20.0138, 0.6763], [20.2579, 0.7016], [20.5, 0.75], [20.689, 0.8065], [20.874, 0.8752], [21.2461, 1.0281], [21.4311, 1.1019],
       [21.6181, 1.167], [21.8071, 1.2181], [22.0, 1.25], [22.124, 1.2585], [22.248, 1.2598], [22.5, 1.7678], [28.5, 1.7678]]
LEG_R = 3.546875 / 2
# the leg's taper alone (x 4.5 .. 14.5 moved to start at 0.5) on a 1-1/2 blank: the old finish sagged 0.0063 into it here too
TAPER = [[0.5, 0.7], [1.7461, 0.6465], [2.9921, 0.6172], [4.2362, 0.6058], [5.4843, 0.6061], [6.7323, 0.6119], [7.9843, 0.6169],
         [8.6122, 0.6173], [9.2402, 0.6151], [9.8701, 0.6096], [10.5, 0.6]]


def ball_floor(P, xs, rb, radius):
    """an independent closed form of the lowest ball tip over a polyline profile: arcs round its corners, its segments offset by the
    ball radius, the blank outside its ends"""
    V = np.array([(P[0, 0] - 50, radius), (P[0, 0], radius)] + [tuple(p) for p in P] + [(P[-1, 0], radius), (P[-1, 0] + 50, radius)])
    c = np.full(len(xs), -np.inf)
    for xi, ri in V:
        d = xs - xi
        m = np.abs(d) <= rb
        c[m] = np.maximum(c[m], ri + np.sqrt(rb * rb - d[m] ** 2))
    for (x1, r1), (x2, r2) in zip(V[:-1], V[1:]):
        L = math.hypot(x2 - x1, r2 - r1)
        if x2 - x1 < 1e-12:
            continue
        nx, nr = -(r2 - r1) / L, (x2 - x1) / L
        a, b = x1 + rb * nx, x2 + rb * nx
        m = (xs >= a) & (xs <= b)
        c[m] = np.maximum(c[m], r1 + rb * nr + (xs[m] - a) / (b - a) * (r2 - r1))
    return c - rb


class Drop(unittest.TestCase):
    def test_a_profile_typed_as_a_fraction_stays_that_size(self):
        """a turned profile the shop types is inches. 3/4 and 1/2 stay those radii."""
        P = TU.profile([["3/4", "3/4"], ["4", "1/2"]], 1.0, 6.0)
        self.assertEqual([round(float(a), 6) for a in P[0]], [0.75, 0.75])
        self.assertEqual([round(float(a), 6) for a in P[1]], [4.0, 0.5])

    def test_the_drop_is_exact_at_corners(self):
        P = TU.profile(LEG, LEG_R, 29.0)
        xs = np.arange(0.8, 28.2, 0.0005)
        self.assertLess(float(np.abs(TU.drop(P, xs, 29, LEG_R) - ball_floor(P, xs, 0.25, LEG_R)).max()), 1e-9)
        # a step: the ball 0.0963 from its top corner (between the old 0.005 samples) stands on the corner, not below it
        S = TU.profile([[0.5, 0.5], [2.0, 0.5], [2.0, 0.9], [3.5, 0.9]], 1.0, 4.0)
        z = float(TU.drop(S, np.array([2.0 - 0.0963]), 29, 1.0)[0])
        self.assertAlmostEqual(z, 0.9 - (0.25 - math.sqrt(0.25 ** 2 - 0.0963 ** 2)), 12)
        # a flat end mill over the same step: its edge reaches the step's top as soon as it is within 1/4
        self.assertAlmostEqual(float(TU.drop(S, np.array([1.7501]), 1, 1.0)[0]), 0.9, 12)
        # any other bit shape (T8 tapered ball, by golden section): never below a fine sampling of the bit, and close to it
        from cozy.vector import bits as B
        f, rb = B.profile_fn(8)
        off = np.arange(-rb, rb + 1e-9, 0.0002)
        xs = np.arange(15.0, 18.0, 0.003)
        ref = np.max(TU.radius_at(P, xs[:, None] + off[None, :], LEG_R) - f(np.abs(off))[None, :], axis=1)
        d = TU.drop(P, xs, 8, LEG_R) - ref
        self.assertGreaterEqual(float(d.min()), -1e-12)
        self.assertLess(float(d.max()), 1e-4)

    def test_simplify_keeps_every_dropped_point_within_tol(self):
        x = np.arange(0.0, 6.0, 0.01)
        z = -0.4 + 0.003 * np.sin(x / 2.0)                       # a long gentle hump, like the leg's taper
        P = np.c_[x, np.zeros_like(x), z]
        Q = TU._simplify(P, 1e-4)
        self.assertLess(len(Q), len(P) / 5)
        self.assertLessEqual(float(np.abs(np.interp(x, Q[:, 0], Q[:, 2]) - z).max()), 1e-4 + 1e-12)


class Finish(unittest.TestCase):
    def test_the_l13_leg_finish_never_dips_into_the_leg(self):
        P = TU.profile(LEG, LEG_R, 29.0)
        segs, n = TU.finish(P, LEG_R, 29.0, 29, 0.04, 200, 30)
        self.assertEqual(n, 278)
        pts = segs[0]["pts"]
        # exact, every move: at least FIT - SAG (0.0001) off the leg (was 0.0063 INTO it at x 12.61)
        self.assertLessEqual(TU.pass_dip(P, LEG_R, 29, pts), TU.SAG - TU.FIT + 1e-9)
        # independently: the moves sampled every 0.0005 against the closed-form floor
        p = pts[np.argsort(pts[:, 0], kind="stable")]
        xs = np.arange(max(p[0, 0], 0.8), min(p[-1, 0], 28.2), 0.0005)
        self.assertLess(float((ball_floor(P, xs, 0.25, LEG_R) - (np.interp(xs, p[:, 0], p[:, 2]) + LEG_R)).max()), -0.9e-4)
        # and close to the part: the finish leaves no more than its fit + tol on the samples' floor at the taper
        m = (xs > 11.0) & (xs < 14.0)
        left = np.interp(xs[m], p[:, 0], p[:, 2]) + LEG_R - ball_floor(P, xs[m], 0.25, LEG_R)
        self.assertLess(float(left.max()), 0.0004)
        self.assertLess(len(pts), 400)                                                  # few points (the old 127, all moves exact now)
        for s in segs[1:]:                                                              # the same pass at every A
            self.assertEqual(len(s["pts"]), len(pts))

    def test_a_sagging_move_is_measured_exactly(self):
        P = TU.profile(TAPER, 0.75, 11.0)
        x0, x1 = 4.0, 9.6
        z0, z1 = TU.drop(P, np.array([x0, x1]), 29, 0.75)
        # one straight move across the taper's hump, on the floor at both ends (what the old point-dropping did): 0.0070 into it
        d = float(TU.dip(P, 0.75, 29, x0, z0, x1, z1)[0])
        xs = np.linspace(x0, x1, 20001)
        self.assertAlmostEqual(d, float((ball_floor(P, xs, 0.25, 0.75) - (z0 + (xs - x0) / (x1 - x0) * (z1 - z0))).max()), 6)
        self.assertGreater(d, 0.006)


def window_profile(n=441):
    """the leg as the window sends it (~441 rings): the turned section down to a 1.25 neck, then the square block at the blank's own
    corner radius, the join given as a vertical step (two points at the same x)"""
    src = np.asarray([p for p in LEG if p[0] <= 22.0 + 1e-9] + [[22.5, 1.25]], float)
    step = np.hypot(np.diff(src[:, 0]), np.diff(src[:, 1]))
    s = np.r_[0.0, np.cumsum(step)]
    ss = np.linspace(0.0, s[-1], n - 2)
    x = np.interp(ss, s, src[:, 0])
    r = np.interp(ss, s, src[:, 1])
    pts = []
    for i in range(len(x) - 1):
        xi = float(x[i])
        if pts and xi <= pts[-1][0]:
            xi = pts[-1][0] + 1e-6
        pts.append([xi, float(r[i])])
    pts.append([22.5, 1.25])
    pts.append([22.5, 1.7678])
    pts.append([28.5, 1.7678])
    return pts


class Dense(unittest.TestCase):
    """a window profile of ~441 points (the table leg, square block as a vertical step). Planning has to stay fast, and every guarantee
    still holds: the drop is exact, every finish move is at least 0.0001 off the part, and a planted gouge is still caught"""

    def test_the_dense_leg_finish_is_fast_clear_and_skips_the_square(self):
        D = window_profile(441)
        self.assertGreaterEqual(len(D), 430)
        self.assertLessEqual(len(D), 450)
        self.assertTrue(any(abs(D[i][0] - D[i + 1][0]) < 1e-12 and D[i + 1][1] > D[i][1] + 0.4 for i in range(len(D) - 1)))
        P = TU.profile(D, LEG_R, 29.0)
        grid = np.arange(0.8, 28.2, 0.002)
        self.assertLess(float(np.abs(TU.drop(P, grid, 29, LEG_R) - ball_floor(P, grid, 0.25, LEG_R)).max()), 1e-9)
        # the ball on the vertical step's top corner, between samples
        z = float(TU.drop(P, np.array([22.5 - 0.0963]), 29, LEG_R)[0])
        self.assertAlmostEqual(z, 1.7678 - (0.25 - math.sqrt(0.25 ** 2 - 0.0963 ** 2)), 12)
        t0 = time.perf_counter()
        segs, n = TU.finish(P, LEG_R, 29.0, 29, 0.04, 200, 30)
        self.assertLess(time.perf_counter() - t0, 20.0)
        self.assertEqual(n, 278)
        pts = segs[0]["pts"]
        self.assertLessEqual(TU.pass_dip(P, LEG_R, 29, pts), TU.SAG - TU.FIT + 1e-9)
        self.assertLess(len(pts), 400)
        for a, b in zip(pts[:-1], pts[1:]):                                  # no pass along the uncut square (that move is air)
            self.assertFalse(min(a[0], b[0]) > 22.5 + 0.02)
        p = pts[np.argsort(pts[:, 0], kind="stable")]
        xs = np.arange(max(p[0, 0], 0.8), min(p[-1, 0], 22.4), 0.0005)
        self.assertLess(float((ball_floor(P, xs, 0.25, LEG_R) - (np.interp(xs, p[:, 0], p[:, 2]) + LEG_R)).max()), -0.9e-4)
        # rough only where there is wood to take: not across the square block
        rough = TU.rough(P, LEG_R, 29.0, 1, 0.25, 0.02, 150, 30)
        rx = np.concatenate([g["pts"][:, 0] for g in rough])
        self.assertLess(float(rx.max()), 22.5)
        self.assertLess(float(np.concatenate([g["pts"][:, 2] for g in rough]).min()), -1.0)
        # a planted gouge is measured, and the rotary audit still fails it (a short stepover keeps the simulation small)
        m = (pts[:, 0] > 12.4) & (pts[:, 0] < 12.8)                 # the taper's high point, x 12.6
        self.assertTrue(m.any())
        bad = pts.copy()
        bad[m, 2] -= 0.02
        self.assertGreater(TU.pass_dip(P, LEG_R, 29, bad), 0.019)
        segs6, _ = TU.finish(P, LEG_R, 29.0, 29, 0.6, 200, 30)
        planted = [dict(s, pts=s["pts"].copy()) for s in segs6]
        q = planted[2]["pts"]
        hit = (q[:, 0] > 12.4) & (q[:, 0] < 12.8)
        self.assertTrue(hit.any())
        q[hit, 2] -= 0.02
        d = tempfile.mkdtemp()
        try:
            f = os.path.join(d, "planted.nc")
            RW.write(f, planted, "COZY CAD - TEST", "Finish", "planted", 29, LEG_R, 29.0)
            Z, x0, y0, res = TU.target(P, LEG_R, 29.0)
            design = WS.rotary_design(dict(target=(Z, x0, y0, res)), dict(dia=2 * LEG_R, length=29.0), LEG_R)
            rep = CC4.run_rotary(dict(name="planted", out=os.path.join(d, "planted"), design=design, tol=0.006,
                                       programs=[dict(file=f)],
                                       rotary=dict(dia=2 * LEG_R, x0=0.0, x1=29.0, res_x=0.02, res_a=1.0, core_r=0.25)))
        finally:
            cleanup(d)
        self.assertFalse(rep["pass_all"])
        self.assertGreater(rep["design_gouge_in"], 0.015)
        self.assertTrue(any("GOUGE" in x for x in rep["programs"][0]["fails"]))


class Audit(unittest.TestCase):
    """the rotary audit (CozyCheck M4's simulation vs the wrapped design) passes the finish and still catches a planted gouge"""

    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        cleanup(self.d)

    def audit(self, name, segs, P, R, L):
        f = os.path.join(self.d, name + ".nc")
        RW.write(f, segs, "COZY CAD - TEST", "Finish", name, 29, R, L)
        Z, x0, y0, res = TU.target(P, R, L)
        design = WS.rotary_design(dict(target=(Z, x0, y0, res)), dict(dia=2 * R, length=L), R)
        return CC4.run_rotary(dict(name=name, out=os.path.join(self.d, name), design=design, tol=0.006, programs=[dict(file=f)],
                                   rotary=dict(dia=2 * R, x0=0.0, x1=L, res_x=0.02, res_a=1.0, core_r=0.25)))

    def test_the_taper_finish_passes_and_a_planted_gouge_fails(self):
        P = TU.profile(TAPER, 0.75, 11.0)
        segs, n = TU.finish(P, 0.75, 11.0, 29, 0.6, 200, 30)                            # 8 passes keep the simulation short
        rep = self.audit("ok", segs, P, 0.75, 11.0)
        self.assertTrue(rep["pass_all"], rep["programs"][0]["fails"])
        self.assertLessEqual(rep["design_gouge_in"], 0.0005)
        # plant a real gouge: one pass 0.02 lower over x 8.4 .. 8.8 (the taper's high point)
        bad = [dict(s, pts=s["pts"].copy()) for s in segs]
        p = bad[2]["pts"]
        m = (p[:, 0] > 8.4) & (p[:, 0] < 8.8)
        self.assertTrue(m.any())
        p[m, 2] -= 0.02
        self.assertGreater(TU.pass_dip(P, 0.75, 29, p), 0.019)
        rep = self.audit("planted", bad, P, 0.75, 11.0)
        self.assertFalse(rep["pass_all"])
        self.assertGreater(rep["design_gouge_in"], 0.015)
        self.assertTrue(any("GOUGE" in x for x in rep["programs"][0]["fails"]))


if __name__ == "__main__":
    unittest.main()
