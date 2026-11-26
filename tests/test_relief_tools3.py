import common  # noqa: F401

import math
import unittest

import numpy as np

from cozy.relief import tools3 as T


def relief(z, res=0.01, origin=(0.0, 0.0)):
    return {
        "z": np.array(z, dtype=float, copy=True),
        "res": res,
        "origin": list(origin),
    }


def at(r, x, y):
    """Nearest grid sample, with implicit zero outside the returned grid."""
    column = int(math.floor((x - r["origin"][0]) / r["res"] + 0.5))
    row = int(math.floor((y - r["origin"][1]) / r["res"] + 0.5))
    if not (0 <= row < r["z"].shape[0] and 0 <= column < r["z"].shape[1]):
        return 0.0
    return float(r["z"][row, column])


class TestReliefTools3(unittest.TestCase):
    def assert_metadata(self, result, source):
        self.assertEqual(set(result), {"z", "res", "origin"})
        self.assertEqual(result["z"].shape, source["z"].shape)
        self.assertEqual(result["res"], source["res"])
        self.assertEqual(result["origin"], source["origin"])
        self.assertTrue(np.issubdtype(result["z"].dtype, np.floating))
        self.assertFalse(np.shares_memory(result["z"], source["z"]))
        self.assertIsNot(result["origin"], source["origin"])

    def test_a_spin_typed_as_a_fraction_stays_that_size(self):
        """a spun profile, its centre, and the cell are inches. 1/4 high stays 1/4."""
        r = T.spin([["0", "1/4"], ["1/2", "0"]], center=["1/2", "1/4"], res="1/10")
        self.assertAlmostEqual(r["res"], 0.1, places=6)
        self.assertAlmostEqual(at(r, 0.5, 0.25), 0.25, places=4)

    def test_spin_flat_profile(self):
        r = T.spin([[0, 0.2], [1, 0.2]], res=0.01)
        self.assertAlmostEqual(at(r, 0, 0), 0.2)
        self.assertAlmostEqual(at(r, 0.5, 0), 0.2)
        # Radius 1.2 lies beyond this grid's required two-cell padding.
        self.assertEqual(at(r, 1.2, 0), 0.0)
        self.assertEqual(at(r, 1.02, 0), 0.0)
        self.assertTrue(np.all(r["z"][0] == 0))
        self.assertTrue(np.all(r["z"][-1] == 0))
        area = np.count_nonzero(r["z"] > 0) * r["res"] ** 2
        self.assertAlmostEqual(area, math.pi, delta=0.02 * math.pi)

    def test_spin_translated_center(self):
        r = T.spin([[0, 0.2], [0.5, 0]], center=(3, -2), res=0.01)
        self.assertAlmostEqual(at(r, 3, -2), 0.2)
        self.assertAlmostEqual(at(r, 3.25, -2), 0.1)

    def test_extrude_symmetric_half_round(self):
        u = np.linspace(0, 1, 101)
        heights = 0.25 * np.sqrt(np.maximum(0.0, 1 - ((u - 0.5) / 0.5) ** 2))
        profile = np.column_stack((u, heights))
        r = T.extrude([[0, 0], [4, 0]], profile, res=0.01)

        self.assertAlmostEqual(r["z"].max(), heights.max(), places=12)
        column = int(round((2 - r["origin"][0]) / r["res"]))
        ys = r["origin"][1] + np.arange(r["z"].shape[0]) * r["res"]
        expected = np.interp(ys + 0.5, u, heights, left=0, right=0)
        np.testing.assert_allclose(r["z"][:, column], expected, atol=1e-12)
        for distance in (0.1, 0.2, 0.3, 0.4):
            self.assertAlmostEqual(at(r, 2, distance), at(r, 2, -distance))
        self.assertEqual(at(r, -0.52, 0), 0.0)

    def test_extrude_left_side_and_reversal(self):
        profile = [[0, 0], [1, 0.25]]
        forward = T.extrude([[0, 0], [4, 0]], profile)
        reverse = T.extrude([[4, 0], [0, 0]], profile)
        self.assertAlmostEqual(at(forward, 2, 0.25), 0.1875)
        self.assertAlmostEqual(at(forward, 2, -0.25), 0.0625)
        self.assertAlmostEqual(at(reverse, 2, 0.25), 0.0625)
        self.assertAlmostEqual(at(reverse, 2, -0.25), 0.1875)

    def test_extrude_closed_detection(self):
        rail = [[0, 0], [1, 0], [1, 1], [0, 1]]
        profile = [[0, 0], [0.1, 0.2], [0.2, 0]]
        explicit = T.extrude(rail, profile, res=0.02, closed=True)
        detected = T.extrude(rail + [rail[0]], profile, res=0.02)
        opened = T.extrude(rail, profile, res=0.02, closed=False)
        np.testing.assert_allclose(explicit["z"], detected["z"])
        self.assertAlmostEqual(at(explicit, 0, 0.5), 0.2)
        self.assertEqual(at(opened, 0, 0.5), 0.0)

    def test_sweep2_parallel_rails(self):
        r = T.sweep2(
            [[0, 0], [2, 0]],
            [[0, 1], [2, 1]],
            [[0, 0], [1, 0.25]],
            res=0.02,
        )
        for y in (0.0, 0.2, 0.5, 0.8, 1.0):
            self.assertAlmostEqual(at(r, 1, y), 0.25 * y, places=12)
        self.assertEqual(at(r, 1, -0.02), 0)
        self.assertEqual(at(r, 1, 1.02), 0)
        self.assertEqual(at(r, -0.02, 0.5), 0)

    def test_sweep2_keeps_corners_when_sampling(self):
        a = [[0, 0], [1, 0.2], [2, 0]]
        b = [[0, 1], [1, 1.2], [2, 1]]
        profile = [[0, 0], [1, 0.25]]
        sparse = T.sweep2(a, b, profile, res=0.05, samples=2)
        dense = T.sweep2(a, b, profile, res=0.05, samples=30)
        # Compare points safely away from the polygon boundary.
        for x, y in ((0.5, 0.5), (1, 0.7), (1.5, 0.5)):
            self.assertAlmostEqual(at(sparse, x, y), at(dense, x, y), places=12)

    def test_a_weave_typed_as_a_fraction_stays_that_size(self):
        """a weave's width, strand, gap, depth, and cell are inches. The angle stays degrees."""
        typed = T.weave("1", "1", strand="1/2", gap="1/8", depth="1/10", res="1/50", angle=0)
        num = T.weave(1, 1, strand=0.5, gap=0.125, depth=0.1, res=0.02, angle=0)
        self.assertEqual(typed["z"].shape, num["z"].shape)
        self.assertAlmostEqual(float(typed["z"].max()), 0.1, places=6)
        np.testing.assert_allclose(typed["z"], num["z"], atol=1e-12)

    def test_weave_bounds_and_alternation(self):
        depth = 0.1
        r = T.weave(4, 4, depth=depth, res=0.005)
        self.assertLessEqual(r["z"].max(), depth + 1e-9)
        self.assertGreaterEqual(r["z"].min(), 0)

        pitch = 0.625
        first = (pitch, pitch)       # X strand on top.
        second = (2 * pitch, pitch)  # Y strand on top.
        self.assertAlmostEqual(at(r, *first), depth)
        self.assertAlmostEqual(at(r, *second), depth)

        # Both centers have height depth because the families are merged
        # with max. Nearby samples reveal which family passes over.
        delta = 0.125
        x1, y1 = first
        x2, y2 = second
        self.assertGreater(
            at(r, x1 + delta, y1),
            at(r, x1, y1 + delta),
        )
        self.assertLess(
            at(r, x2 + delta, y2),
            at(r, x2, y2 + delta),
        )
        self.assertEqual(at(r, pitch / 2, pitch / 2), 0)

    def test_weave_rotation(self):
        plain = T.weave(1, 1, res=0.02)
        rotated = T.weave(1, 1, res=0.02, angle=27)
        self.assertEqual(plain["z"].shape, rotated["z"].shape)
        self.assertFalse(np.allclose(plain["z"], rotated["z"]))
        self.assertGreaterEqual(rotated["z"].min(), 0)
        self.assertLessEqual(rotated["z"].max(), 0.1 + 1e-9)

    def test_an_offset_typed_as_a_fraction_stays_that_size(self):
        """growing a relief by 1/4 is a quarter inch, the same as 0.25."""
        z = np.zeros((41, 41))
        z[20, 20] = 0.2
        source = relief(z, res=0.05, origin=(-1.0, -1.0))
        typed = T.offset(source, "1/4")
        num = T.offset(source, 0.25)
        np.testing.assert_allclose(typed["z"], num["z"], atol=1e-12)

    def test_offset_spike_becomes_disc(self):
        z = np.zeros((101, 101))
        z[50, 50] = 0.5
        source = relief(z, origin=(-0.5, -0.5))
        grown = T.offset(source, 0.2)
        self.assert_metadata(grown, source)

        ys, xs = np.indices(z.shape)
        distances = np.hypot((xs - 50) * 0.01, (ys - 50) * 0.01)
        raised = grown["z"] > 0
        self.assertTrue(np.all(raised[distances < 0.19]))
        self.assertFalse(np.any(raised[distances > 0.21]))
        area = raised.sum() * 0.01 ** 2
        self.assertAlmostEqual(area, math.pi * 0.2 ** 2, delta=0.01)
        self.assertAlmostEqual(at(grown, 0, 0), 0.5)
        self.assertAlmostEqual(
            at(grown, 0.1, 0),
            0.5 + math.sqrt(0.2 ** 2 - 0.1 ** 2) - 0.2,
        )
        self.assertTrue(np.all(np.abs(T.offset(source, -0.2)["z"]) < 1e-3))   # Rowan: a rolling ball leaves ~0.0003 next to a 1-cell spike
        np.testing.assert_array_equal(source["z"], z)

    def test_offset_preserves_flat_surface(self):
        source = relief(np.full((11, 13), 0.3))
        for amount in (-0.04, 0.0, 0.04):
            result = T.offset(source, amount)
            np.testing.assert_allclose(result["z"], source["z"])
            self.assert_metadata(result, source)

    def test_a_smooth_a_fade_and_a_rail_typed_as_fractions_stay_those_sizes(self):
        source = relief(np.full((5, 5), 0.2), res=0.25)
        smoothed = T.smooth(source, "1/8")
        np.testing.assert_allclose(smoothed["z"], T.smooth(source, 0.125)["z"])
        faded = T.fade(source, 0, "1/4", "1/2")
        np.testing.assert_allclose(faded["z"], T.fade(source, 0, 0.25, 0.5)["z"])
        cut = T.zero_below(source, "1/8")
        np.testing.assert_allclose(cut["z"], T.zero_below(source, 0.125)["z"])
        swept = T.extrude([["0", "0"], ["1/2", "0"]], [["0", "0"], ["1/4", "1/8"]], res="1/10")
        numeric = T.extrude([[0, 0], [0.5, 0]], [[0, 0], [0.25, 0.125]], res=0.1)
        self.assertEqual(swept["res"], 0.1)
        np.testing.assert_allclose(swept["z"], numeric["z"])

    def test_smooth_preserves_volume_including_edges(self):
        z = np.zeros((51, 51))
        z[0, 0] = 0.7
        z[25, 25] = 1.0
        source = relief(z)
        result = T.smooth(source, 0.05)
        self.assertAlmostEqual(result["z"].sum(), z.sum(), delta=z.sum() * 0.01)
        self.assertLess(result["z"].max(), z.max())
        self.assert_metadata(result, source)

    def test_tilt(self):
        source = relief(np.full((5, 7), 0.4), res=0.1, origin=(10, -3))
        result = T.tilt(source, 10, -5)
        self.assertAlmostEqual(result["z"].min(), 0)
        np.testing.assert_allclose(
            np.diff(result["z"], axis=1),
            0.1 * math.tan(math.radians(10)),
        )
        np.testing.assert_allclose(
            np.diff(result["z"], axis=0),
            0.1 * math.tan(math.radians(-5)),
        )
        self.assert_metadata(result, source)

    def test_fade_uses_distance_from_origin(self):
        source = relief(np.full((5, 5), 0.2), res=0.25, origin=(10, -3))
        result = T.fade(source, 0, 0, 1)
        np.testing.assert_allclose(result["z"][2], [0.2, 0.15, 0.1, 0.05, 0])
        vertical = T.fade(source, 90, 0, 1)
        np.testing.assert_allclose(vertical["z"][:, 2], [0.2, 0.15, 0.1, 0.05, 0])
        self.assert_metadata(result, source)

    def test_scale_zero_below_and_multiply(self):
        source = relief([[0, 0.1, 0.2], [0.3, 0.4, 0.5]], res=0.1)
        np.testing.assert_allclose(
            T.scale_height(source, 2)["z"],
            source["z"] * 2,
        )
        np.testing.assert_allclose(
            T.zero_below(source, 0.2)["z"],
            [[0, 0, 0.2], [0.3, 0.4, 0.5]],
        )
        mask = relief([[0, 0.25, 0.5], [0.5, 0.25, 0]], res=0.1)
        multiplied = T.multiply(source, mask)
        np.testing.assert_allclose(
            multiplied["z"],
            [[0, 0.05, 0.2], [0.3, 0.2, 0]],
        )
        self.assert_metadata(multiplied, source)
        np.testing.assert_array_equal(
            T.multiply(source, np.zeros((2, 3)))["z"],
            np.zeros((2, 3)),
        )
        np.testing.assert_allclose(
            T.multiply(source, np.full((2, 3), 0.25))["z"],
            source["z"],
        )

    def test_combine_offset_squares(self):
        a = relief(np.full((3, 3), 2.0), res=0.5)
        b = relief(np.full((3, 3), 3.0), res=0.5, origin=(0.5, 0.5))
        added = T.combine_layers([(a, "add", 1), (b, "add", 1)])
        merged = T.combine_layers([(a, "add", 1), (b, "merge_high", 1)])
        self.assertEqual(added["origin"], [0, 0])
        self.assertEqual(added["z"].shape, (4, 4))
        self.assertAlmostEqual(at(added, 0.5, 0.5), 5)
        self.assertAlmostEqual(at(merged, 0.5, 0.5), 3)
        for result in (added, merged):
            self.assertAlmostEqual(at(result, 0, 0), 2)
            self.assertAlmostEqual(at(result, 1.5, 1.5), 3)
            self.assertEqual(at(result, 1.5, 0), 0)
        np.testing.assert_array_equal(a["z"], np.full((3, 3), 2.0))
        np.testing.assert_array_equal(b["z"], np.full((3, 3), 3.0))

    def test_combine_finest_resolution_linear_resampling(self):
        coarse = relief([[0, 1], [1, 2]], res=1)
        fine = relief(np.zeros((9, 9)), res=0.25)
        result = T.combine_layers([(coarse, "add", 1), (fine, "add", 1)])
        self.assertEqual(result["res"], 0.25)
        self.assertEqual(result["z"].shape, (9, 9))
        self.assertAlmostEqual(at(result, 0.25, 0.75), 1.0)
        self.assertAlmostEqual(at(result, 1, 1), 2.0)
        self.assertEqual(at(result, 1.25, 0.5), 0)

    def test_combine_fractional_origin(self):
        a = relief(np.zeros((5, 5)), res=0.25)
        b = relief([[0, 1], [1, 2]], res=1, origin=(0.125, 0.125))
        result = T.combine_layers([(a, "add", 1), (b, "add", 1)])
        self.assertEqual(result["origin"], [0, 0])
        self.assertEqual(result["z"].shape, (6, 6))
        self.assertAlmostEqual(at(result, 0.5, 0.5), 0.75)
        self.assertEqual(at(result, 0, 0.5), 0)
        self.assertEqual(at(result, 1.25, 0.5), 0)

    def test_combine_weights_modes_and_order(self):
        a = relief(np.full((3, 3), 2.0), res=0.5)
        b = relief(np.full((3, 3), 3.0), res=0.5)
        subtracted = T.combine_layers([(a, "add", 1), (b, "subtract", 0.5)])
        np.testing.assert_allclose(subtracted["z"], 0.5)
        lower = T.combine_layers([(a, "add", 1), (b, "merge_low", 0.5)])
        np.testing.assert_allclose(lower["z"], 1.5)
        reversed_order = T.combine_layers([(b, "merge_low", 0.5), (a, "add", 1)])
        np.testing.assert_allclose(reversed_order["z"], 2.0)
        negative = T.combine_layers([(a, "subtract", 1)])
        np.testing.assert_allclose(negative["z"], -2.0)

    def test_edit_results_do_not_alias_inputs(self):
        source = relief(np.full((5, 5), 0.2), res=0.1, origin=(2, 3))
        original = source["z"].copy()
        edits = [
            lambda: T.smooth(source, 0),
            lambda: T.fade(source, 0, 0, 1),
            lambda: T.tilt(source, 0, 0),
            lambda: T.offset(source, 0),
            lambda: T.scale_height(source, 1),
            lambda: T.zero_below(source, 0),
            lambda: T.multiply(source, np.ones((5, 5))),
        ]
        for edit in edits:
            result = edit()
            self.assert_metadata(result, source)
            result["z"][0, 0] = 99
            result["origin"][0] = 99
            np.testing.assert_array_equal(source["z"], original)
            self.assertEqual(source["origin"], [2, 3])

    def test_invalid_inputs(self):
        source = relief(np.ones((3, 3)))
        with self.assertRaises(ValueError):
            T.spin([[0, 0], [0, 1]])
        with self.assertRaises(ValueError):
            T.spin([[0, 0], [1, 1]], res=0)
        with self.assertRaises(ValueError):
            T.extrude([[0, 0], [0, 0]], [[0, 0], [1, 1]])
        with self.assertRaises(ValueError):
            T.sweep2(
                [[0, 0], [1, 0]],
                [[1, 1], [0, 1]],
                [[0, 0], [1, 1]],
            )
        with self.assertRaises(ValueError):
            T.smooth(source, -1)
        with self.assertRaises(ValueError):
            T.fade(source, 0, 1, 1)
        with self.assertRaises(ValueError):
            T.multiply(source, np.ones((2, 2)))
        with self.assertRaises(ValueError):
            T.combine_layers([])
        with self.assertRaises(ValueError):
            T.combine_layers([(source, "unknown", 1)])


if __name__ == "__main__":
    unittest.main()
