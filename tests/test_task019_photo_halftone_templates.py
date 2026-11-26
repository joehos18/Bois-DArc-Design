"""TASK_019 (11-23-2026): the picture ops on both machines, and a Tango job stays Tango through a template or a vector edit.

  pictures   a small synthetic grayscale portrait (a dark face oval on a light ground) through photo_vcarve AND halftone, on Cash and on
             Tango: Cash posts "<date> ... .nc"; Tango posts "Tango - ... .ngc" that passes the Redline gate (redline.check_file),
             our own audit and CozyCheck GREEN
  templates  vector_template_apply onto a Tango job keeps recipe["machine"] (the ops added post as Tango .ngc, never a Cash .nc);
             applying a template SAVED on a Tango job to a Cash job does not make the Cash job Tango
  edit       vector_edit (offset / weld ...) on a Tango job keeps recipe["machine"]"""
import os
import unittest

import numpy as np
from PIL import Image

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.post import redline as RL
from cozy.vector import workspace as W

DATE = "11-23-2026"


def progs(c, name):
    return [q for s in c.vector_tree(name)["setups"] for q in s["programs"]]


def portrait(d, n=48):
    """a light ground with a dark face oval and two darker eyes - grays across the whole range"""
    yy, xx = np.mgrid[0:n, 0:n] / (n - 1.0)
    img = np.full((n, n), 230.0)
    face = ((xx - 0.5) / 0.32) ** 2 + ((yy - 0.5) / 0.42) ** 2 < 1.0
    img[face] = 90.0 + 100.0 * yy[face]                                     # a soft top-to-bottom shade inside the face
    for ex in (0.38, 0.62):
        img[((xx - ex) / 0.06) ** 2 + ((yy - 0.4) / 0.04) ** 2 < 1.0] = 15.0
    p = os.path.join(d, "portrait.png")
    Image.fromarray(img.astype(np.uint8), "L").save(p)
    return p


def picture_job(c, d, name, machine=None):
    c.vector_new(name, 6, 6, "3/4", material="maple", date=DATE, **({"machine": machine} if machine else {}))
    pic = portrait(d)
    c.vector_add_op(name, "photo_vcarve", [], label="Portrait", file=pic, x=1, y=1, width=4, max_depth="1/16")
    c.vector_add_halftone(name, pic, 1, 1, 4, label="Screen")


def generate_green(tc, c, name):
    r = c.wait(c.vector_generate(name), 3600)
    tc.assertEqual(r["status"], "done", r.get("error"))
    ps = progs(c, name)
    tc.assertTrue(ps)
    tc.assertTrue(all(q["light"] == "green" for q in ps), [(q["id"], q["status"]) for q in ps])
    return ps


class PictureOpsOnBothMachines(unittest.TestCase):
    def test_cash_posts_nc(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            picture_job(c, d, "PicCash")
            self.assertNotIn("machine", c.store.recipe("PicCash"))
            ps = generate_green(self, c, "PicCash")
            self.assertEqual(sorted(q["label"] for q in ps), ["Portrait", "Screen"])
            st = W.load_state(c, "PicCash")
            for q in ps:
                self.assertTrue(q["file"].endswith(".nc") and not q["file"].startswith("Tango"), q["file"])
                rec = st[q["id"]]
                self.assertEqual(rec["fails"], [], q["id"])
                self.assertIs(rec["cozycheck"]["pass_"], True, (q["id"], rec["cozycheck"]))
                self.assertTrue(os.path.exists(rec["file"]), q["id"])
        finally:
            cleanup(d)

    def test_tango_posts_ngc_redline_clean_audit_and_cozycheck_green(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            picture_job(c, d, "PicTango", machine="Tango")
            self.assertEqual(c.store.recipe("PicTango")["machine"], RL.TANGO_ID)
            ps = generate_green(self, c, "PicTango")
            self.assertEqual(sorted(q["label"] for q in ps), ["Portrait", "Screen"])
            st = W.load_state(c, "PicTango")
            mach = c.shop.machine(RL.TANGO_ID)
            for q in ps:
                self.assertTrue(q["file"].startswith("Tango - ") and q["file"].endswith(".ngc"), q["file"])
                rec = st[q["id"]]
                self.assertEqual(rec["fails"], [], q["id"])
                self.assertTrue(rec["audit"].get("pass_", rec["pass"]), (q["id"], rec["audit"]))
                self.assertIs(rec["cozycheck"]["pass_"], True, (q["id"], rec["cozycheck"]))
                self.assertTrue(rec["file"].endswith(".ngc"), rec["file"])
                self.assertEqual(RL.check_file(rec["file"], mach), [], rec["file"])
                with open(rec["file"], encoding="utf-8") as f:
                    body = f.read()
                self.assertGreater(body.count("\n"), 50, q["id"])                # a real carve, not an empty program
        finally:
            cleanup(d)


# ------------------------------------------------------------------------------------------------------------ templates / edit
def square(s, x0, y0):
    return [dict(closed=True, pts=[[x0, y0], [x0 + s, y0], [x0 + s, y0 + s], [x0, y0 + s]])]


def sign_job(c, name, machine=None):
    c.vector_new(name, 8, 6, "3/4", material="pine", date=DATE, **({"machine": machine} if machine else {}))
    from cozy.vector import job as J
    r = J.add_object(c.store.recipe(name), dict(type="vectors", id="box", vectors=square(2, 2, 2)), c.store, name)
    r = J.add_object(r, dict(type="vectors", id="box2", vectors=square(1, 3, 3)), c.store, name)
    c.store.save_recipe(name, r)


class TangoSurvivesTemplatesAndEdits(unittest.TestCase):
    def setUp(self):
        self.eng, self.d = temp_engine()
        self.c = Cozy("Rowan", self.eng)
        import cozy.libs.shop as SH
        self._shopdata = SH.SHOPDATA
        SH.SHOPDATA = os.path.join(self.d, "shopdata")                  # templates go to a scratch library, never Joe's
        os.makedirs(SH.SHOPDATA, exist_ok=True)

    def tearDown(self):
        import cozy.libs.shop as SH
        SH.SHOPDATA = self._shopdata
        cleanup(self.d)

    def test_template_apply_keeps_tango(self):
        c = self.c
        sign_job(c, "Src")                                                      # a Cash job's toolpaths saved as a template
        c.vector_add_op("Src", "profile", ["box"], label="Cut out", depth="1/4", side="outside")
        c.vector_add_op("Src", "pocket", ["box2"], label="Recess", depth="1/8")
        c.vector_template_save("Src", "T19 sign")
        sign_job(c, "Dst", machine="Tango")
        c.vector_template_apply("Dst", "T19 sign", {"0": ["box"], "1": ["box2"]})
        r = c.store.recipe("Dst")
        self.assertEqual(r["machine"], RL.TANGO_ID)
        self.assertEqual([o["label"] for o in r["ops"]], ["Cut out", "Recess"])
        ps = progs(c, "Dst")
        self.assertTrue(ps)
        self.assertTrue(all(q["file"].startswith("Tango - ") and q["file"].endswith(".ngc") for q in ps), [q["file"] for q in ps])

    def test_a_template_saved_on_tango_does_not_make_a_cash_job_tango(self):
        c = self.c
        sign_job(c, "TSrc", machine="Tango")
        c.vector_add_op("TSrc", "profile", ["box"], label="Cut out", depth="1/4", side="outside")
        c.vector_template_save("TSrc", "T19 tango sign")
        sign_job(c, "CDst")
        c.vector_template_apply("CDst", "T19 tango sign", {"0": ["box"]})
        self.assertNotIn("machine", c.store.recipe("CDst"))
        self.assertTrue(all(q["file"].endswith(".nc") and not q["file"].startswith("Tango") for q in progs(c, "CDst")))

    def test_vector_edit_keeps_tango(self):
        c = self.c
        sign_job(c, "Ed", machine="Tango")
        c.vector_add_op("Ed", "profile", ["box"], label="Cut out", depth="1/4", side="outside")
        c.vector_edit("Ed", "offset", ["box"], "box_out", distance="1/4")
        self.assertEqual(c.store.recipe("Ed")["machine"], RL.TANGO_ID)
        c.vector_edit("Ed", "weld", ["box", "box2"], "welded")
        r = c.store.recipe("Ed")
        self.assertEqual(r["machine"], RL.TANGO_ID)
        self.assertIn("box_out", [o["id"] for o in r["objects"]])
        self.assertTrue(all(q["file"].startswith("Tango - ") and q["file"].endswith(".ngc") for q in progs(c, "Ed")))


if __name__ == "__main__":
    unittest.main()
