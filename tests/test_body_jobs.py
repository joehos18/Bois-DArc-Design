"""BODY JOBS pockets (cozy/cam/body_jobs.py), without SolidCraft: what the bit is given to cut."""
import unittest

from shapely.geometry import box


class OpenSides(unittest.TestCase):
    """10-23 (Esme Lesson 3): a dado through a 12 x 6 board was pocketed as a closed pocket - the 1/2 in bit stopped a radius short
    of each edge, the 1/4 rest pass still left a 1/8 in round in all four corners, and a square shelf would not have gone in."""

    def setUp(self):
        from cozy.cam import body_jobs as J
        self.J = J
        m = J.MARGIN
        self.part = box(m, m, m + 12, m + 6)                          # the board on its blank (inches)
        self.reach = 0.5 + 0.05

    def test_a_through_dado_runs_out_both_edges_square_with_one_bit(self):
        J, m = self.J, self.J.MARGIN
        dado = box(m + 4, m, m + 4.75, m + 6)
        cut = J._open_sides(dado, self.part, self.reach)
        self.assertTrue(cut.contains(box(m + 4, m - 0.5, m + 4.75, m + 6.5)), "past both edges by the bit")
        self.assertAlmostEqual(cut.bounds[0], m + 4, 4)                              # the run-out keeps the dado's own width:
        self.assertAlmostEqual(cut.bounds[2], m + 4.75, 4)                           # no waste cut for nothing
        self.assertLessEqual(cut.bounds[1], m - 0.5)
        self.assertGreaterEqual(cut.bounds[1], 0.0, "never past the blank")
        self.assertAlmostEqual(cut.intersection(self.part).area, dado.area, 9)       # inside the part: the dado, no more
        tool, rest, left = J._pocket_bits(cut, 0.25, within=self.part)
        self.assertEqual((tool, rest), (1, None))                                    # T1 1/2 alone - no rest pass, no tool change
        self.assertLess(left, 1e-6)                                                  # square corners: no hand work

    def test_a_closed_pocket_and_one_near_the_edge_keep_their_walls(self):
        J, m = self.J, self.J.MARGIN
        for p in (box(m + 4, m + 2, m + 6, m + 4), box(m + 4, m + 0.1, m + 6, m + 2)):
            self.assertTrue(J._open_sides(p, self.part, self.reach).equals(p))
        # the closed pocket's inside corners are still counted (hand work or a rest bit), only the waste's are not
        _, _, left = J._pocket_bits(box(m + 4, m + 2, m + 6, m + 4), 0.25, within=self.part)
        self.assertGreater(left, 1e-4)


class MixedDoor(unittest.TestCase):
    """10-23 #142 (Sawyer's arched L11 door, the panel and the top rail exact bodies): the pieces mixed_door.py and the body jobs use to
    cut it - without SolidCraft. The whole door is tests/test_mixed_door.py."""

    def test_the_machine_frame_of_an_arched_rail(self):
        from cozy.cam import mixed_door as MD
        # rail_top of L11: grain along x, machine Y = 30 - z (the arched edge at Y 4), machine Z = y - 0.75 (the back face on top)
        body = dict(origin_in=[1.125, 0.0, 26.0], axes=["+x", "-z", "+y"], shift_mm=[-28.575, 762.0, -19.05])
        p = MD.to_machine(body, [0.0, 0.75, 4.0])                       # the rail's top-left corner, back face
        for got, want in zip(p, [0.0, 0.0, 0.0]):
            self.assertAlmostEqual(got, want, 9)
        x0, y0, x1, y1, z0, z1 = MD.machine_box(body, [0.0, 0.0, 2.0], [0.875, 0.75, 2.0])   # the left tenon end's slab
        for got, want in zip((x0, y0, x1, y1, z0, z1), (0.0, 0.0, 0.875, 2.0, -0.75, 0.0)):
            self.assertAlmostEqual(got, want, 9)

    def test_tenon_ends_are_left_full_for_the_leaf(self):
        from cozy.cam import mixed_door as MD
        from cozy.cam.body_jobs import _region
        sq = lambda x0, y0, x1, y1: [[[x0 * 25.4, y0 * 25.4], [x1 * 25.4, y0 * 25.4], [x1 * 25.4, y1 * 25.4], [x0 * 25.4, y1 * 25.4]]]
        # a 10 in rail, its left tenon 0.875 long and 1.25 wide in a 2 in end: the cheek floor 0.219 deep, the outline the tenon only
        side = dict(outline=sq(0.875, 0, 10, 2) + sq(0, 0.375, 0.875 + 1e-9, 1.625),
                    floors=[dict(depth_mm=0.0, area_mm2=0.0, rings=sq(0.875, 0, 10, 2)), dict(depth_mm=5.556, area_mm2=0.0, rings=sq(0, 0.375, 0.875, 1.625))],
                    curved=[], curved_area_mm2=0.0)
        a = dict(top=side, bottom=dict(side))
        b = MD._fill_ends(a, [(0.0, 0.0, 0.875, 2.0)])
        for face in ("top", "bottom"):
            v = b[face]
            self.assertEqual([round(f["depth_mm"], 3) for f in v["floors"]], [0.0], "no cheek is cut from the face")
            self.assertAlmostEqual(_region(v["outline"]).area, 20.0, 6)                    # the end strip is the rail's own 2 in
            self.assertAlmostEqual(_region(v["floors"][0]["rings"]).area, 20.0, 6)
        self.assertEqual(len(a["top"]["floors"]), 2, "the analysis itself is never changed")

    def test_grid_noise_is_not_hand_work_but_a_real_leftover_is(self):
        from cozy.cam import body_jobs as J
        a = dict(grid_mm=0.5)
        cell = dict(min=[630.0, 55.5, -12.6], max=[630.5, 56.0, -6.35], volume_mm3=1.5)            # one cell along the arch's wall
        two = dict(min=[652.5, 240.5, -10.7], max=[653.0, 241.5, -6.35], volume_mm3=2.0)           # one cell thin, two long
        sliver = dict(min=[10.0, 10.0, -12.0], max=[10.5, 30.0, 0.0], volume_mm3=0.015 * 25.4 ** 3)  # thin but real wood (L10)
        block = dict(min=[22.0, 61.5, -12.7], max=[81.5, 101.5, -6.35], volume_mm3=4196.0)        # the groove's hidden end
        self.assertTrue(J._grid_noise(cell, a))
        self.assertTrue(J._grid_noise(two, a))
        self.assertFalse(J._grid_noise(sliver, a))
        self.assertFalse(J._grid_noise(block, a))

    def test_floor_pieces_a_hair_apart_are_one_pocket(self):
        """the arched panel's 0.25 floor came in 5 pieces 0.00005-0.0001 in apart: pocketed apart, each piece's narrow end stayed uncut"""
        from cozy.cam import body_jobs as J
        mm = lambda x0, y0, x1, y1: [[[x0 * 25.4, y0 * 25.4], [x1 * 25.4, y0 * 25.4], [x1 * 25.4, y1 * 25.4], [x0 * 25.4, y1 * 25.4]]]
        floors = [dict(depth_mm=6.3493, rings=mm(0, 0, 5, 2)), dict(depth_mm=6.3500, rings=mm(5.00007, 0, 6, 2))]
        (_, g), = J._levels(floors)
        self.assertEqual(g.geom_type, "Polygon", "one region")
        self.assertAlmostEqual(g.area, 12.0, 3)
        far = [dict(depth_mm=6.35, rings=mm(0, 0, 5, 2)), dict(depth_mm=6.35, rings=mm(5.01, 0, 6, 2))]
        (_, g2), = J._levels(far)
        self.assertEqual(g2.geom_type, "MultiPolygon", "a real gap (0.01 in) stays a gap")

    def test_a_slot_in_a_curved_edge_is_one_blocked_cut_with_its_size(self):
        """the arched top rail's panel groove: closed by both faces, opening only onto the arch - not a 2.438 in edge pocket plus
        leftovers, one blocked cut that says how deep it really is"""
        import math
        from shapely.geometry import Polygon
        from cozy.cam import body_jobs as J
        L, W, T, m = 15.75, 4.0, 0.75, J.MARGIN
        xs = [0.875 + 14.0 * k / 60 for k in range(61)]
        arch = [(x, 30.0 - (14.75 + math.sqrt(13.25 ** 2 - (x + 1.125 - 9.0) ** 2))) for x in xs]   # machine Y of the arch (Y = 30 - z)
        rail = Polygon([(0 + m, 0 + m), (L + m, 0 + m), (L + m, 2 + m), (14.875 + m, 2 + m)] + [(x + m, y + m) for x, y in reversed(arch)]
                       + [(0.875 + m, 2 + m), (0 + m, 2 + m)])
        sp = dict(view="+y", depth_mm=2.4375 * 25.4, gap_mm3=0.514 * 25.4 ** 3,
                  rings=[[[0.875 * 25.4, -0.5 * 25.4], [14.875 * 25.4, -0.5 * 25.4], [14.875 * 25.4, -0.25 * 25.4], [0.875 * 25.4, -0.25 * 25.4]]])
        hidden = [dict(min=[0.866 * 25.4, 2.42 * 25.4, -0.5 * 25.4], max=[3.21 * 25.4, 4.0 * 25.4, -0.25 * 25.4], volume_mm3=0.256 * 25.4 ** 3),
                  dict(min=[12.54 * 25.4, 2.42 * 25.4, -0.5 * 25.4], max=[14.88 * 25.4, 4.0 * 25.4, -0.25 * 25.4], volume_mm3=0.256 * 25.4 ** 3)]
        elsewhere = dict(min=[5 * 25.4, 0.1 * 25.4, -0.7 * 25.4], max=[6 * 25.4, 0.9 * 25.4, -0.6 * 25.4], volume_mm3=1.0)
        left = hidden + [elsewhere]
        b = J._curved_edge_slot("rail_top", sp, rail, L, W, T, left)
        self.assertIsNotNone(b)
        self.assertEqual(left, [elsewhere], "the slot's hidden ends join it; other leftovers stay")
        self.assertIn("1.026 cu in, 14.01 long", b["op"])              # the pocket and its hidden ends: the whole groove
        # the exact analysis (window #157) sees only the straight middle as the edge pocket, the curved ends as leftovers: the same
        # one slot, as long, as big
        mid = dict(sp, gap_mm3=0.2325 * 25.4 ** 3, rings=[[[4.498 * 25.4, -0.5 * 25.4], [11.252 * 25.4, -0.5 * 25.4],
                                                          [11.252 * 25.4, -0.25 * 25.4], [4.498 * 25.4, -0.25 * 25.4]]])
        ends = [dict(min=[0.87 * 25.4, 2.01 * 25.4, -0.5 * 25.4], max=[4.51 * 25.4, 4.0 * 25.4, -0.25 * 25.4], volume_mm3=0.398 * 25.4 ** 3),
                dict(min=[11.26 * 25.4, 2.01 * 25.4, -0.5 * 25.4], max=[14.88 * 25.4, 4.0 * 25.4, -0.25 * 25.4], volume_mm3=0.3956 * 25.4 ** 3)]
        b2 = J._curved_edge_slot("rail_top", mid, rail, L, W, T, ends)
        self.assertIsNotNone(b2)
        self.assertEqual(ends, [])
        self.assertIn("1.026 cu in, 14.01 long", b2["op"])
        self.assertIn("runs 0.4375 into that edge, up to 2.4375 below", b["why"])
        import re
        self.assertAlmostEqual(float(re.search(r"drops ([0-9.]+)", b["why"]).group(1)), 2.0, delta=0.01)   # the arch's rise
        straight = Polygon([(m, m), (L + m, m), (L + m, W + m), (m, W + m)])
        self.assertIsNone(J._curved_edge_slot("rail", sp, straight, L, W, T, list(hidden)), "a straight edge: an ordinary edge pocket")
        # a FLAT-bottomed slot in the same curved edge (a Domino slot under the arch's crown, 1 in long, 1/2 in into the wood): the
        # edge job's flat pocket cuts air down to the arch, then the slot - still the edge job's (test_body_route's stool leg)
        mm = 25.4
        dom = dict(view="+y", depth_mm=2.5 * mm, gap_mm3=1.0 * 0.25 * 0.5 * mm ** 3,
                   rings=[[[7.5 * mm, -0.5 * mm], [8.5 * mm, -0.5 * mm], [8.5 * mm, -0.25 * mm], [7.5 * mm, -0.25 * mm]]])
        self.assertIsNone(J._curved_edge_slot("rail_top", dom, rail, L, W, T, []))


if __name__ == "__main__":
    unittest.main()
