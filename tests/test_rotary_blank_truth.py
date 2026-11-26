"""CARD R1 (rotary, 11-17-2026) - RED first: a rotary job tells the operator to load the blank its checks were made for.

Found on Joe's Queen Anne R3 leg. The four programs' headers say "(WORK AREA: rotary blank 6.250 dia x 21.000 ...)", the READ FIRST
says "Blank: 21 x 19-41/64 x 3-1/8 pine, show face UP ... Hold-down: screws" and the CUT LIST "flat and planed ... cut out of it with
tabs" - while every check and every come-down height was made for a rectangular block 4.796 x 3.401 x 21 turning on a line that is
NOT its middle (2.553 from one face, 1.705 from another), a particular way round. An independent replay (verify-r3-leg-1117) found
that a round 6-1/4 blank takes 288 rapid moves into wood (the first move down of the first program stops 5/64 in inside it), the
block centred 12, the block half a turn round 49.

What these tests ask for, when the job's blank is a block (recipe rotary.section, the shape CozyCheck M4's RotaryWood starts from):
  * the program HEADER, the READ FIRST, the CUT LIST and the printable SETUP SHEET page each give the block's section and length
    (decimal inches with the fraction beside it), how far the turning line is from each face, and which face is up at A0 and at
    each quarter turn;
  * each says in plain words that another blank (a round one, the block centred, the block turned round) is not safe;
  * no flat-board words (show face up, fence, screws, tabs, flat and planed, the unrolled drawing as a board) on any rotary job;
  * a program made for one block is not "current" for another block (the block is part of what the program was made from).
A round rotary job keeps its "rotary blank <dia> dia x <length>" header. The exact wording is the engine owner's; the numbers are not:
they are read here from the check's own wood (RotaryWood), never from the code that writes the words.

Which face is up when: CozyCheck M4 (RotaryWood.cut / over) puts the stock direction -A straight up when the table is at A. So the
wood standing straight above the turning line at table angle A is RotaryWood.R[(-A) % 360] - that number names the face."""
import math
import os
import re
import unittest

import numpy as np

from common import cleanup, temp_engine
from cozy.cam import cozycheck_m4 as CC4
from cozy.core.api import Cozy
from cozy.units import frac
from cozy.vector import readfirst as RF
from cozy.vector import workspace as W

FLAT_WORDS = ("show face", "fence", "screws", "tabs", "flat and planed", "Hold-down")


def spindle_tris(n=72, L=4.0, flat_z=0.55, flat_y=-0.45):
    """a 1.6 spindle along X with two flats, so its block is not centred on the turning line in either direction"""
    th = np.linspace(0, 2 * np.pi, n, endpoint=False)
    P = lambda x, t: (x, max(0.8 * np.sin(t), flat_y), min(0.8 * np.cos(t), flat_z))
    tris = []
    for i in range(n):
        a, b = th[i], th[(i + 1) % n]
        tris += [*P(0, a), *P(L, a), *P(L, b), *P(0, a), *P(L, b), *P(0, b)]
    return tris


def job(c, name, block):
    c.vector_new_rotary(name, 3.0, 6.0, date="11-17-2026")
    c.cam_rotary_projection(name, tris=spindle_tris(), strategy="rotary3d", **(dict(blank="block") if block else {}))
    c.mfg_set(name, "op1", "deep_rough_tool", 0)
    return c.store.recipe(name)["rotary"]


def up_at(ro):
    """inches of the check's own blank standing straight above the turning line at each quarter turn of the table"""
    w = CC4.RotaryWood(ro["dia"], 0.0, ro["length"], 0.02, 1.0, section=ro["section"])
    j = len(w.xs) // 2
    return {A: float(w.R[int((-A) % 360), j]) for A in (0, 90, 180, 270)}


def header(path):
    out = []
    for ln in open(path, encoding="ascii").read().splitlines():
        if not ln.startswith("("):
            break
        out.append(ln)
    return out


def sheets(c, name, d):
    tree = c.vector_tree(name)
    state = {p["id"]: dict(masso_min=1.0, audit=dict(gouge_in=0.0, uncut_pct=None)) for s in tree["setups"] for p in s["programs"]}
    out = os.path.join(d, "sheets-" + name)
    os.makedirs(out)
    RF.write(c, name, tree, state, out)
    return (open(os.path.join(out, "READ FIRST.md"), encoding="utf-8").read(), open(os.path.join(out, "CUT LIST.md"), encoding="utf-8").read(), tree)


class RotaryBlankTruth(unittest.TestCase):
    def says_the_block(self, text, ro, what):
        """text (a header's comment lines joined, or a sheet) states the block the checks used"""
        sec = ro["section"]
        sw, sh = sec["rect"]
        lines = text.splitlines()
        for v, name in ((sw, "section width"), (sh, "section height"), (ro["length"], "length")):
            self.assertIn(f"{v:.3f}", text, f"{what}: the block's {name} {v:.3f} in is not given")
            self.assertIn(frac(v), text, f"{what}: the block's {name} is not given as a fraction ({frac(v)})")
        for A, dist in up_at(ro).items():
            hit = [ln for ln in lines if re.search(rf"\bA{A}\b", ln) and f"{dist:.3f}" in ln and frac(dist) in ln]
            self.assertTrue(hit, f"{what}: no line says the face that is up at A{A} is {dist:.3f} in ({frac(dist)}) from the turning line")
        low = text.lower()
        self.assertIn("turning line", low, f"{what}: does not name the turning line")
        self.assertIn("not safe", low, f"{what}: does not say another blank is not safe")
        for w in ("round", "centred", "turned"):
            self.assertIn(w, low, f"{what}: the not-safe warning does not name a blank that is {w}")

    def test_the_program_header_names_the_block_the_checks_used(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            ro = job(c, "Block", True)
            r = W.generate(c, "Block", "op1/rough", log=lambda *a: None)
            head = header(r["file"])
            text = "\n".join(head)
            self.assertFalse([ln for ln in head if re.search(r"rotary blank \d+\.\d+ dia", ln)],
                             "the header of a block job says the blank is a round one of the job's diameter - every check and every "
                             "come-down height was made for the block: " + head[2])
            self.says_the_block(text, ro, "program header")
            self.assertNotIn("seam", text.lower(), "a block has no drawing seam to turn up: the header must say which FACE is up at A0")
            self.assertEqual([w for w in FLAT_WORDS if w.lower() in text.lower()], [], "flat-board words in a rotary program header")
        finally:
            cleanup(d)

    def test_the_read_first_and_the_cut_list_name_the_block(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            ro = job(c, "Block", True)
            rf, cl, tree = sheets(c, "Block", d)
            dev = frac(math.pi * ro["dia"])                               # the unrolled drawing's height, 9-27/64: not a board
            for sheet, name in ((rf, "READ FIRST"), (cl, "CUT LIST")):
                wrong = [w for w in FLAT_WORDS + (dev,) if w.lower() in sheet.lower()]
                self.assertEqual(wrong, [], f"{name} of a rotary job talks about a flat board: {wrong}")
                self.says_the_block(sheet, ro, name)
            self.assertNotIn("uncut area inside the limit", rf, "READ FIRST claims an uncut-area check the rotary audit does not make")
            self.assertNotIn("keep-outs", rf, "READ FIRST claims flat-bed checks (floor, keep-outs) a rotary job does not get")
            s = tree["setups"][0]
            self.assertNotIn("round blank", s["setup"], "the tree's setup line calls the block a round blank: " + s["setup"])
            self.assertNotIn("seam", s["zero"], "the tree's zero line turns a drawing seam up; a block has faces: " + s["zero"])
        finally:
            cleanup(d)

    def test_the_setup_sheet_page_names_the_block_too(self):
        """cam_setup_sheet: the one printable page for the machine - a third paper that names the blank"""
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            ro = job(c, "Block", True)
            page = open(c.cam_setup_sheet("Block", folder=os.path.join(d, "setup-sheet"))["sheet"], encoding="utf-8").read()
            text = re.sub(r"<[^>]+>", "\n", page[page.index("<body>"):])           # the words on the page, not its style rules
            wrong = [w for w in FLAT_WORDS + (frac(math.pi * ro["dia"]),) if w.lower() in text.lower()]
            self.assertEqual(wrong, [], f"the SETUP SHEET of a rotary job talks about a flat board: {wrong}")
            self.says_the_block(text, ro, "SETUP SHEET")
        finally:
            cleanup(d)

    def test_a_round_rotary_job_says_round_and_nothing_of_a_flat_board(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            ro = job(c, "Round", False)
            self.assertNotIn("section", ro)
            r = W.generate(c, "Round", "op1/rough", log=lambda *a: None)
            head = header(r["file"])
            self.assertIn("(WORK AREA: rotary blank 3.000 dia x 6.000 - Revolution, chuck LEFT)", head, "a round job's header changed")
            rf, cl, _ = sheets(c, "Round", d)
            dev = frac(math.pi * ro["dia"])
            for sheet, name in ((rf, "READ FIRST"), (cl, "CUT LIST")):
                wrong = [w for w in FLAT_WORDS + (dev,) if w.lower() in sheet.lower()]
                self.assertEqual(wrong, [], f"{name} of a rotary job talks about a flat board: {wrong}")
                self.assertIn("round", sheet.lower(), f"{name} does not say the blank is round")
                self.assertTrue(frac(ro["dia"]) in sheet and frac(ro["length"]) in sheet, f"{name} does not give {ro['dia']:g} dia x {ro['length']:g}")
        finally:
            cleanup(d)

    def test_a_program_made_for_one_block_is_not_current_for_another(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            job(c, "Block", True)
            before = {q["id"]: q["inputs_hash"] for s in c.vector_tree("Block")["setups"] for q in s["programs"]}
            rec = c.store.recipe("Block")
            au, av = rec["rotary"]["section"]["axis"]
            rec["rotary"]["section"]["axis"] = [round(au - 0.1, 3), av]       # the same block, the turning line 0.1 in nearer one face
            c.store.save_recipe("Block", rec)
            after = {q["id"]: q["inputs_hash"] for s in c.vector_tree("Block")["setups"] for q in s["programs"]}
            same = sorted(k for k in before if before[k] == after.get(k))
            self.assertEqual(same, [], "the turning line moved 0.1 in in the block and these programs still count as made for it "
                                       "(a green light, and Publish, would carry a header and heights for the old block)")
        finally:
            cleanup(d)


if __name__ == "__main__":
    unittest.main()
