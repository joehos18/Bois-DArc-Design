"""The SLIDING DOVETAIL's programs (10-23, Joe: Esme Lesson 4 -> Cozy CAM): the COZY > JOINERY > Sliding Dovetail add-in's socket and
tail, read from its own features, cut the Bath Hutch way (cozy/vector/sliding_dovetail.py) and proved by the exact section check -
the written G-code's true bit profiles swept through the joint's section - besides the own audit and CozyCheck."""
import os
import shutil
import tempfile
import unittest

import numpy as np

from common import cleanup, temp_engine

from cozy.vector import sliding_dovetail as SD

TAN = np.tan(np.radians(14.0))
# Lesson 4's joint (the add-in's defaults on a 3/4 shelf): 3/8 deep, 3/16 shoulders, 0.005 fit a side
SOCKET = dict(depth=0.38, neck=0.385)
TAIL = dict(depth=0.375, neck=0.375)


def _write(segs, tool, d):
    from cozy.vector import program as PG
    f = os.path.join(d, f"T{tool}.nc")
    PG.write(f, segs, "TEST", "test", "test", tool, "test", "test", "test", "1 run")
    return f


def _program(half, part, line, stock, shift=(0.0, 0.0, 0.0), board=None):
    """one of the joint's programs as the vector workspace builds it (SD.build), optionally with every point moved by `shift`"""
    j = SOCKET if half == "socket" else TAIL
    neck, wide, depth = SD.section(j["depth"], j["neck"])
    eff = dict(half=half, depth=depth, neck=neck, wide=wide, feed=45.0, plunge=15.0, clear_feeds=dict(feed=100.0, plunge=15.0, depth_per_pass=0.125),
               passes=SD.socket_offsets(wide), board=board)
    p = dict(id=f"{half}/{part}", part=part, tool=SD.BIT if part == "main" else SD.CLEAR, eff=eff)
    segs, spec = SD.build(p, dict(stock=stock), None, [dict(closed=False, pts=line)])
    for s in segs:
        s["pts"] = np.asarray(s["pts"]) + np.array(shift)
    return segs, spec


class Section(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="cozy_sdv_")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_the_add_ins_section_is_read_exactly(self):
        # the socket's sketch as the add-in writes it (mm): 1 mm of run-out above the face, the mouth, the floor
        pts = [(-1.0, -4.8895), (0.0, -4.8895), (9.652, -7.296013883442386), (9.652, 7.296013883442386), (0.0, 4.8895), (-1.0, 4.8895)]
        (neck, wide, depth, vc), why = SD.trapezoid(pts)
        self.assertIsNone(why)
        self.assertAlmostEqual(neck / 25.4, 0.385, 9)
        self.assertAlmostEqual(depth / 25.4, 0.38, 9)
        self.assertAlmostEqual(wide / 25.4, 0.385 + 2 * 0.38 * TAN, 9)
        self.assertAlmostEqual(vc, 0.0, 9)
        bad = [(0.0, -4.0), (9.0, -7.0), (9.0, 7.0), (0.0, 4.0)]              # 18 deg flanks: no bit of ours
        self.assertIsNone(SD.trapezoid(bad)[0])
        self.assertIn("not the T10's 14", SD.trapezoid(bad)[1])

    def test_the_loop_has_an_even_count_and_covers_the_floor(self):
        c = round((0.385 + 2 * 0.38 * TAN) / 2 - 0.25, 6)                       # Lesson 4: two passes, 0.0745 apart
        self.assertEqual(SD.socket_offsets(0.385 + 2 * 0.38 * TAN), [c, -c])
        self.assertAlmostEqual(c, 0.037245, 6)
        for wide in (0.5, 0.8, 1.2, 1.9):
            o = SD.socket_offsets(wide)
            self.assertEqual(len(o) % 2, 0, wide)                                # the last pass comes back: both flanks climb
            self.assertAlmostEqual(o[0] - o[-1], wide - 0.5, 9)                  # the outer passes' tips reach the floor's corners
            self.assertTrue(all(a - b <= 0.45 + 1e-9 for a, b in zip(o, o[1:])), o)   # the 1/2 tips overlap: no ridge on the floor

    def test_the_socket_programs_are_the_section_and_an_error_of_two_thou_is_caught(self):
        line, stock = [[8.125, 2.75], [8.125, 12.75]], (2.0, 2.0, 15.5, 13.5, 0.75)
        for part in ("clear", "main"):
            segs, spec = _program("socket", part, line, stock)
            r = SD.section_check(_write(segs, spec["tool"], self.d), spec["dovetail"], finishing=part == "main")
            self.assertTrue(r["pass_"], (part, r))
            self.assertLessEqual(r["over_in"], 1e-4)
            if part == "main":
                self.assertLessEqual(r["under_in"], 1e-4)                          # (4-place G-code: 0.03725 is written 0.0372 / 0.0373)
                self.assertEqual(len(r["passes"]), 2)
        segs, spec = _program("socket", "main", line, stock, shift=(0.002, 0.0, 0.0))     # the loop 0.002 to one side
        r = SD.section_check(_write(segs, 10, self.d), spec["dovetail"], finishing=True)
        self.assertFalse(r["pass_"])
        self.assertTrue(any("past the joint's section" in f for f in r["fails"]), r["fails"])
        segs, spec = _program("socket", "main", line, stock, shift=(0.0, 0.0, 0.002))     # 0.002 shallow
        r = SD.section_check(_write(segs, 10, self.d), spec["dovetail"], finishing=True)
        self.assertTrue(any("uncut" in f for f in r["fails"]), r["fails"])
        segs, spec = _program("socket", "main", line, stock, shift=(0.0, 0.5, 0.0))       # stops 0.19 short of the near edge
        r = SD.section_check(_write(segs, 10, self.d), spec["dovetail"], finishing=True)
        self.assertFalse(r["pass_"], r)

    def test_the_tail_programs_leave_the_tail_and_cut_the_shoulders_flat(self):
        line, stock = [[0.0, 0.375], [10.0, 0.375]], (1.0, 1.0, 11.0, 1.75, 0.625)
        for part in ("clear", "main"):
            segs, spec = _program("tail", part, [[x + 1.0, y + 1.0] for x, y in line], stock, board=[0.0, 0.75])
            r = SD.section_check(_write(segs, spec["tool"], self.d), spec["dovetail"], finishing=part == "main")
            self.assertTrue(r["pass_"], (part, r))
        self.assertEqual(r["passes"], [(0.4375, -0.375), (-0.4375, -0.375)])      # the T10 centre 1/4 outside the neck, its tip on the shoulder
        segs, spec = _program("tail", "main", [[x + 1.0, y + 1.0] for x, y in line], stock, shift=(0.0, 0.0, -0.002), board=[0.0, 0.75])
        r = SD.section_check(_write(segs, 10, self.d), spec["dovetail"], finishing=True)
        self.assertTrue(any("past the joint's section" in f for f in r["fails"]), r["fails"])   # 0.002 into the shoulder


class Send(unittest.TestCase):
    """Lesson 4's side and shelf (tests/sliding_dovetail_design.py) sent to Cozy CAM: the socket on the side's flat blank, the tail on
    the leaf, no hand work, every program green, the G-code where the joint is"""

    @classmethod
    def setUpClass(cls):
        import sliding_dovetail_design as D
        from cozy.core.api import Cozy
        from cozy.sc.importer import ImportRefused
        cls.dir = tempfile.mkdtemp(prefix="cozy_sdv_send_")
        cls.eng, cls.pd = temp_engine()
        try:
            cls.export = D.build(cls.dir)
            cls.c = Cozy("Rowan", cls.eng)
            cls.r = cls.c.import_solidcraft("Shelf Test", cls.export, name="Shelf Test")
        except ImportRefused as e:
            cleanup(cls.dir)
            cleanup(cls.pd)
            raise unittest.SkipTest(f"needs a solidcraft-cli whose Sliding Dovetail fixes its sketches (window branch sliding-dovetail-cam): {e}")
        except Exception as e:
            cleanup(cls.dir)
            cleanup(cls.pd)
            if "sliding_dovetail" in str(e) or "unknown command" in str(e).lower():
                raise unittest.SkipTest(f"needs a solidcraft-cli with COZY > Sliding Dovetail: {e}")
            raise

    @classmethod
    def tearDownClass(cls):
        cleanup(cls.dir)
        cleanup(cls.pd)

    def test_send_reads_the_joint_and_leaves_no_hand_work(self):
        bj = self.r["body_jobs"]
        self.assertEqual(bj["jobs"], 3)
        self.assertEqual(bj["hand_work"], [])            # the undercut flanks were "hand work" before: the T10 cuts them now
        self.assertEqual(bj["blocked"], [])
        t = self.c.cam_tree("Shelf Test")
        ops = {s["label"]: [(o["label"], o["tool"]) for o in s["ops"]] for s in t["setups"]}
        self.assertEqual(ops["Side - Shelf Test Side blank"], [("Dovetail Socket Clear", 2), ("Dovetail Socket", 10), ("Cutout", 5)])
        self.assertEqual(ops["Shelf - Shelf Test Shelf blank"], [("Cutout", 5)])        # no ball relief over the tail's cheeks
        self.assertEqual(ops["Shelf - Shelf Test Shelf End A - board END UP"], [("Dovetail Tail Rough", 2), ("Dovetail Tail", 10)])

    def test_every_program_is_green_and_the_gcode_is_the_joint(self):
        from cozy.cam import workspace as W
        from cozy.vector import sim
        out = W.generate_all(self.c, "Shelf Test", lambda *a: None)
        t = self.c.cam_tree("Shelf Test")
        self.assertTrue(t["all_green"], out)
        dest = tempfile.mkdtemp(prefix="cozy_sdv_pub_")
        try:
            W.publish(self.c, "Shelf Test", dest)
            files = {f: os.path.join(r, f) for r, _, fs in os.walk(dest) for f in fs if f.endswith(".nc")}
            self.assertEqual(len(files), 6, sorted(files))
            sock = next(p for f, p in files.items() if f.endswith("Side Dovetail Socket.nc"))
            tool, mv = sim.read_nc(sock)
            cuts = [(x, y, z) for k, x, y, z, _ in mv if k == 1 and None not in (x, y, z)]
            self.assertEqual(tool, 10)
            self.assertEqual({round(z, 4) for _, _, z in cuts}, {-0.38})                          # one depth: the socket's
            # the side's face is the blank top; the socket 5-3/8 up the side = X 2 + 0.75 + 5.375; T10 0.03725 each side
            self.assertEqual(sorted({round(x, 4) for x, _, _ in cuts}), [8.0878, 8.1622])
            ys = [y for _, y, _ in cuts]
            self.assertLess(min(ys), 2.75 - 0.25)                                                 # air to air past both edges
            self.assertGreater(max(ys), 12.75 + 0.25)
            tail = next(p for f, p in files.items() if f.endswith("End A Dovetail Tail.nc"))
            tool, mv = sim.read_nc(tail)
            cuts = [(x, y, z) for k, x, y, z, _ in mv if k == 1 and None not in (x, y, z)]
            self.assertEqual({round(z, 4) for _, _, z in cuts}, {-0.375})
            self.assertEqual(sorted({round(y, 4) for _, y, _ in cuts}), [0.9375, 1.8125])          # 1 + 3/8 -+ (3/16 + 1/4)
            for st in self.c.cam_tree("Shelf Test")["setups"]:
                for o in st["ops"]:
                    self.assertEqual(o["light"], "green", (st["label"], o["label"]))
        finally:
            shutil.rmtree(dest, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
