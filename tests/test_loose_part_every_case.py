"""T1e widened (11-18-2026): EVERY through cut with no tabs and nothing holding the part fails - not only the depth-offset case.

THE CAUSE (the checker's runs on T1d): the hold of a part was asked only when tabs were asked for, or (T1e) only of an outside cut;
the not-cut-apart check (T1c) ran only when tabs were asked for; and the Why line decided "not a through cut-out" from the depth
TYPED. So these went green: Joe's own depth 0.785 on a cut typed 1/2 deep; a through cut ON THE LINE with no tabs typed (the piece
inside the line comes loose); parts 0.2 in apart with tabs set to 0 (they come off joined).
THE RULES (no program changes):
  * Every through cut (goes_through of the lowest pass) with no tabs - outside, or on the line (its inside piece) - fails unless a
    hold-down named in the setup holds each part: "this cut goes through the 3/4 in board with no tabs: the part will come loose".
  * Parts on one ring (closer than the bit) cut through fail "PARTS NOT CUT APART" whatever the tabs - held or not.
  * The Why line never says "not a through cut-out" of a cut that goes through; it reads goes_through too."""
import unittest

from test_tabs_hold_more import Jobs

LOOSE = "with no tabs: the part will come loose"
APART = "PARTS NOT CUT APART"


def fails_with(a, words):
    return [x for x in a["fails"] if words in x]


class EveryCase(Jobs):
    def plate(self, *vecs, label="Cut", **op):
        doc = self.name("Every")
        self.c.vector_new(doc, 12, 8, 0.75, date="11-18-2026")
        self.c.vector_add_shape(doc, "vectors", id="v", vectors=[dict(closed=True, pts=p) for p in vecs or ([[2, 2], [6, 2], [6, 4], [2, 4]],)])
        self.c.vector_add_op(doc, "profile", ["v"], label=label, **op)
        return doc

    def why(self, doc):
        return self.progs(doc)["Cut"]["why"]["tabs"]

    def test_joes_own_depth_past_the_board_on_a_cut_typed_half_deep(self):
        doc = self.plate(depth=0.5)
        self.c.vector_set(doc, "op1", "depth", 0.785)
        f, spec, p, s, a = self.written(doc)
        self.assertEqual(len(fails_with(a, LOOSE)), 1, a["fails"])
        self.assertNotIn("not a through cut-out", self.why(doc))
        self.assertIn("goes through", self.why(doc))

    def test_a_through_cut_on_the_line_with_no_tabs(self):
        doc = self.plate(side="on", tool=5)
        f, spec, p, s, a = self.written(doc)
        self.assertEqual(p["eff"]["tabs"], 0)
        self.assertEqual(len(fails_with(a, LOOSE)), 1, a["fails"])
        self.assertFalse(a["pass_"])
        self.assertNotIn("not a through cut-out", self.why(doc))
        self.assertIn("goes through", self.why(doc))

    def test_on_the_line_a_screw_into_the_inside_piece_holds_it(self):
        doc = self.plate(side="on", tool=5)
        self.c.vector_holddown(doc, "screws", points=[[4, 3]])
        f, spec, p, s, a = self.written(doc)
        self.assertFalse(fails_with(a, LOOSE), a["fails"])

    def test_parts_closer_than_the_bit_with_tabs_set_to_0(self):
        two = ([[1, 1], [4, 1], [4, 4], [1, 4]], [[4.2, 1], [7.2, 1], [7.2, 4], [4.2, 4]])
        doc = self.plate(*two, tabs=0)
        f, spec, p, s, a = self.written(doc)
        self.assertEqual(len(fails_with(a, APART)), 1, a["fails"])
        doc = self.plate(*two, tabs=0)
        self.c.vector_holddown(doc, "screws", points=[[2.5, 2.5], [5.7, 2.5]])          # each part held: still ONE piece
        f, spec, p, s, a = self.written(doc)
        self.assertEqual(len(fails_with(a, APART)), 1, a["fails"])
        self.assertFalse(fails_with(a, LOOSE), a["fails"])
        f, spec, p, s, a = self.written(self.plate(*two, tabs=0, depth=0.5))            # not through: not apart is not failed
        self.assertFalse(fails_with(a, APART), a["fails"])

    def test_still_not_this_rule(self):
        for what, kw in (("part depth, no tabs", dict(depth=0.5)), ("on the line, part depth", dict(side="on", tool=5, depth=0.25)),
                         ("a window", dict(side="inside", tabs=0)), ("the shop's cut-out", dict())):
            with self.subTest(what):
                f, spec, p, s, a = self.written(self.plate(**kw))
                self.assertFalse(fails_with(a, LOOSE) + fails_with(a, APART), a["fails"])
                self.assertTrue(a["pass_"], a["fails"])


if __name__ == "__main__":
    unittest.main()
