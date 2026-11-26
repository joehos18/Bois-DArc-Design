"""PICTURES (10-20): presets in our own words, the three ComfyUI graphs (every link points at a real node, the right models),
the picture store (record with prompt / model / licence / OK to sell, ids that cannot climb out of the folder, crop to the carving,
contact sheet), and the jobs (drafts keep their seeds, a final keeps its draft's prompt + seed, an edit uploads Joe's picture,
use -> Cozy Create / trace). Offline: the Area51 picture engine is replaced by a stand-in that paints a test picture (the live engine
is proven in scripts/pictures_proof.py and the window)."""
import io
import os
import shutil
import tempfile
import unittest
from unittest import mock

import numpy as np
from PIL import Image

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.pictures import comfy, core, presets, store, workflows as wf


def fake_png(w=640, h=360):
    """a gray backdrop with a darker 'carving' in the middle"""
    a = np.full((h, w, 3), 205, np.uint8)
    a[h // 4: 3 * h // 4, w // 3: 2 * w // 3] = 120
    b = io.BytesIO()
    Image.fromarray(a).save(b, "PNG")
    return b.getvalue()


class Presets(unittest.TestCase):
    def test_relief_words_follow_the_firefly_rules(self):
        p = presets.build("relief", "a rearing horse", "animal")
        for w in ("straight-on", "no wood grain", "no color", "plain", "rearing horse", "full relief"):
            self.assertIn(w, p)

    def test_refusals(self):
        with self.assertRaises(ValueError):
            presets.build("relief", "", "none")              # nothing to make
        with self.assertRaises(ValueError):
            presets.build("sign", "pine")                    # a sign needs words
        with self.assertRaises(KeyError):
            presets.build("banjo", "x")
        with self.assertRaises(KeyError):
            presets.build("relief", "x", "banjo")
        with self.assertRaises(ValueError):
            presets.build_edit("restyle", "")

    def test_motif_alone_is_enough(self):
        self.assertIn("acanthus", presets.build("relief", "", "acanthus").lower())

    def test_every_style_and_edit_builds(self):
        for s in presets.STYLES:
            self.assertTrue(presets.build(s, "a rose", "rose", text="Hoskins"))
        for e in presets.EDITS:
            self.assertTrue(presets.build_edit(e, "pencil sketch"))


def links_ok(g):
    for nid, node in g.items():
        for v in node["inputs"].values():
            if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str):
                assert v[0] in g, f"node {nid} links to missing node {v[0]}"
    return True


class Graphs(unittest.TestCase):
    def test_draft_and_final(self):
        for kind in ("draft", "final"):
            g = wf.text_to_image(kind, "a rose", 5, "16:9")
            self.assertTrue(links_ok(g))
            self.assertEqual(g["1"]["inputs"]["unet_name"], wf.MODELS[kind]["unet"])
            self.assertEqual(g["8"]["inputs"]["seed"], 5)
            self.assertEqual((g["7"]["inputs"]["width"], g["7"]["inputs"]["height"]), wf.ASPECTS["16:9"][kind])
            self.assertEqual(sum(n["class_type"] == "SaveImage" for n in g.values()), 1)
        self.assertEqual(wf.text_to_image("draft", "x", 1)["6"]["class_type"], "ConditioningZeroOut")   # turbo runs at cfg 1

    def test_edit(self):
        g = wf.edit("make it clay", ["a.png", "b.png"], 9)
        self.assertTrue(links_ok(g))
        self.assertEqual(g["6"]["inputs"]["image2"], ["32", 0])
        self.assertEqual(g["1"]["inputs"]["unet_name"], wf.MODELS["edit"]["unet"])
        with self.assertRaises(ValueError):
            wf.edit("x", [], 1)

    def test_every_model_is_ok_to_sell(self):
        for m in wf.MODELS.values():
            self.assertEqual(m["licence"], "Apache-2.0")
            self.assertTrue(m["ok_to_sell"])

    def test_sizes_are_multiples_of_16(self):
        for a in wf.ASPECTS.values():
            for w, h in a.values():
                self.assertEqual((w % 16, h % 16), (0, 0))


class Store(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="cozy_pics_")
        self.env = mock.patch.dict(os.environ, {"COZY_PICTURES_DIR": self.d})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        cleanup(self.d)

    def test_save_item_list(self):
        r = store.save(fake_png(), dict(kind="draft", prompt="a rose", subject="Rose", seed=3, model="m", licence="Apache-2.0", ok_to_sell=True))
        self.assertTrue(os.path.exists(r["path"]) and os.path.exists(r["path"][:-4] + ".json"))
        it = store.item(r["id"])
        self.assertEqual((it["seed"], it["licence"], it["ok_to_sell"]), (3, "Apache-2.0", True))
        r2 = store.save(fake_png(), dict(kind="draft", prompt="a rose", subject="Rose", seed=3))
        self.assertNotEqual(r["path"], r2["path"])                        # same name in the same second -> a new file
        self.assertEqual(len(store.listing()), 2)
        self.assertEqual(len(store.listing(kind="final")), 0)

    def test_ids_stay_in_the_folder(self):
        for bad in ("../x", "10-20-2026/../../x", "nope", "10-20-2026/", "10-20-2026/a/b", "10-20-2026/C:outside", r"10-20-2026/a\..\..\x"):
            with self.assertRaises(KeyError):
                store.item(bad)

    def test_crop_to_the_carving(self):
        r = store.save(fake_png(), dict(kind="final", prompt="p", seed=1))
        x0, y0, x1, y1 = store.subject_box(r["path"])
        self.assertTrue(190 <= x0 <= 214 and 70 <= y0 <= 90 and 426 <= x1 <= 450 and 270 <= y1 <= 290, (x0, y0, x1, y1))
        out, box = store.cropped(r)
        with Image.open(out) as im:
            self.assertEqual(im.size, (box[2] - box[0], box[3] - box[1]))
        out2, _ = store.cropped(r, [0, 0, 100, 100])
        self.assertNotEqual(out, out2)                                    # another box never overwrites a crop a job is reading

    def test_sheet(self):
        recs = [store.save(fake_png(), dict(kind="draft", prompt="p", seed=i, model="Z", licence="Apache-2.0", ok_to_sell=True)) for i in range(4)]
        out = store.sheet(recs, os.path.join(self.d, "s", "sheet.jpg"))
        self.assertTrue(os.path.getsize(out) > 1000)
        with self.assertRaises(ValueError):
            store.sheet([], out)


class Jobs(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="cozy_pics_")
        self.env = mock.patch.dict(os.environ, {"COZY_PICTURES_DIR": self.d})
        self.env.start()
        self.graphs, self.uploads = [], []
        self.patches = [mock.patch.object(comfy, "ensure", return_value={}),
                        mock.patch.object(comfy, "gpu_free_mib", return_value=dict(free_mib=23000, used_mib=500, util=0)),
                        mock.patch.object(comfy, "run", side_effect=lambda g, **kw: self.graphs.append(g) or [(fake_png(), "x.png")]),
                        mock.patch.object(comfy, "upload", side_effect=lambda p: self.uploads.append(p) or "up.png"),
                        mock.patch.object(core, "_idle_free")]
        for p in self.patches:
            p.start()
        self.eng, self.ed = temp_engine()
        self.c = Cozy("Rowan", self.eng)

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.env.stop()
        cleanup(self.d)
        cleanup(self.ed)

    def done(self, jid):
        st = self.c.wait(jid, 60)
        self.assertEqual(st["status"], "done", st.get("error"))
        return st["result"]

    def test_drafts_then_final(self):
        r = self.done(self.c.pictures_drafts(subject="a rose", motif="rose", n=3, seed=100))
        self.assertEqual([p["seed"] for p in r["pictures"]], [100, 101, 102])
        self.assertTrue(all(p["model"].startswith("Z-Image") and p["ok_to_sell"] and p["licence"] == "Apache-2.0" for p in r["pictures"]))
        pick = r["pictures"][1]
        f = self.done(self.c.pictures_final(from_id=pick["id"]))["picture"]
        self.assertEqual((f["seed"], f["prompt"], f["parent"], f["kind"]), (101, pick["prompt"], pick["id"], "final"))
        self.assertEqual(self.graphs[-1]["1"]["inputs"]["unet_name"], wf.MODELS["final"]["unet"])
        self.assertEqual(self.graphs[-1]["8"]["inputs"]["seed"], 101)

    def test_edit_marks_others_pictures_not_to_sell(self):
        src = os.path.join(self.d, "joe photo.png")
        with open(src, "wb") as fh:
            fh.write(fake_png())
        mine = self.done(self.c.pictures_edit(src, mode="to_relief"))["picture"]
        self.assertTrue(mine["ok_to_sell"])
        self.assertEqual(self.uploads, [src])
        other = self.done(self.c.pictures_edit(src, mode="remove_bg", mine=False))["picture"]
        self.assertFalse(other["ok_to_sell"])
        with self.assertRaises(KeyError):
            self.c.pictures_edit(os.path.join(self.d, "missing.png"))

    def test_use(self):
        r = self.done(self.c.pictures_drafts(subject="a star", n=1, seed=1))["pictures"][0]
        t = self.c.pictures_use(r["id"], to="trace")
        self.assertEqual((t["window"], t["picture"]), ("ui.trace", r["path"]))          # trace takes the whole picture
        with mock.patch.object(Cozy, "cozy_create", return_value="job-1", create=True) as cc:
            u = self.c.pictures_use(r["id"], to="relief", width_in="6", depth_in="1/4")
        self.assertEqual(u["job"], "job-1")
        args, kw = cc.call_args
        self.assertTrue(" crop " in os.path.basename(args[0]) and kw["engine"] == "marigold" and kw["width_in"] == 6.0 and kw["depth_in"] == 0.25)
        with self.assertRaises(KeyError):
            self.c.pictures_use(r["id"], to="banjo")

    def test_add_a_grok_picture(self):
        src = os.path.join(self.d, "grok.png")
        with open(src, "wb") as fh:
            fh.write(fake_png())
        r = self.c.pictures_add(src, source="grok")
        self.assertFalse(r["ok_to_sell"])
        self.assertIn("Joe to confirm", r["licence"])
        self.assertTrue(self.c.pictures_add(src, source="photo")["ok_to_sell"])


class Create(unittest.TestCase):
    """CREATE's Piper side with a stand-in Piper: picture -> 3D (a GLB box comes back -> STL in mm, Z up, sized), upscale (a new
    picture whose OK to sell follows its source), the gallery (never video), relief through Cozy Create."""

    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="cozy_create_")
        self.env = mock.patch.dict(os.environ, {"COZY_PICTURES_DIR": self.d, "COZY_SHOPDATA": self.d})
        self.env.start()
        import trimesh
        self.glb = os.path.join(self.d, "box.glb")
        trimesh.creation.box(extents=[2.0, 1.0, 0.5]).export(self.glb)       # glTF: Y up -> after the turn Z = 1.0 tall
        self.sent = []

        def run_job(kind, path, **kw):
            self.sent.append((kind, path, kw))
            return dict(id="a" * 32, status="completed", seconds=3.0, engine=dict(
                licence="MIT" if kind == "mesh" else "Apache-2.0", ok_to_sell=True if kind == "upscale" else "Joe to confirm"))

        def download(path, dest, timeout=300):
            if "output" in path and self.sent and self.sent[-1][0] == "mesh":
                shutil.copy(self.glb, dest)
            else:
                with open(dest, "wb") as fh:
                    fh.write(fake_png(1280, 720))
            return dest

        from cozy.pictures import piper
        self.patches = [mock.patch.object(piper, "run_job", side_effect=run_job), mock.patch.object(piper, "download", side_effect=download)]
        for x in self.patches:
            x.start()
        self.eng, self.ed = temp_engine()
        self.c = Cozy("Rowan", self.eng)

    def tearDown(self):
        for x in self.patches:
            x.stop()
        self.env.stop()
        cleanup(self.d)
        cleanup(self.ed)

    def done(self, jid):
        st = self.c.wait(jid, 60)
        self.assertEqual(st["status"], "done", st.get("error"))
        return st["result"]

    def test_mesh_is_cut_out_scaled_and_z_up(self):
        src = store.save(fake_png(), dict(kind="final", prompt="p", subject="Crest", seed=1, ok_to_sell=True))
        r = self.done(self.c.create_mesh(src["id"], size="12", axis="x"))
        kind, sent_path, _ = self.sent[-1]
        self.assertEqual(kind, "mesh")
        with Image.open(sent_path) as im:                                      # the cut-out square goes to Piper, not the picture
            self.assertEqual(im.size[0], im.size[1])
        self.assertAlmostEqual(r["size_mm"][0], 12 * 25.4, places=1)
        self.assertAlmostEqual(r["size_mm"][2], 12 * 25.4 * 0.5, places=1)     # the box's Y (up in glTF) became Z
        self.assertTrue(os.path.exists(r["stl"]) and os.path.exists(r["glb"]))
        self.assertEqual(r["ok_to_sell"], "Joe to confirm")
        with self.assertRaises(ValueError):
            self.c.create_mesh(src["id"], size="100")

    def test_upscale_follows_its_source(self):
        mine = store.save(fake_png(), dict(kind="final", prompt="p", subject="Mine", seed=1, ok_to_sell=True))
        r = self.done(self.c.create_upscale(mine["id"], short_side=1441))["picture"]
        self.assertEqual((r["kind"], r["short_side"], r["ok_to_sell"]), ("upscale", 1440, True))
        other = store.save(fake_png(), dict(kind="added", prompt="", subject="Grok", ok_to_sell=False))
        self.assertFalse(self.done(self.c.create_upscale(other["id"]))["picture"]["ok_to_sell"])
        with self.assertRaises(ValueError):
            self.c.create_upscale(mine["id"], short_side=100)

    def test_gallery_never_video_and_ids_checked(self):
        with self.assertRaises(ValueError):
            self.c.create_gallery(type="video")
        with self.assertRaises(KeyError):
            self.c.create_gallery_get("../../x")

    def test_relief_goes_through_cozy_create(self):
        src = store.save(fake_png(), dict(kind="final", prompt="p", subject="Rose", seed=1, ok_to_sell=True))
        with mock.patch.object(Cozy, "cozy_create", return_value="job-9", create=True) as cc:
            r = self.c.create_relief(src["id"], engine="marigold", width_in="10", depth_in="3/8")
        self.assertEqual(r["job"], "job-9")
        self.assertEqual((cc.call_args.kwargs["engine"], cc.call_args.kwargs["width_in"], cc.call_args.kwargs["depth_in"]), ("marigold", 10.0, 0.375))
        with self.assertRaises(KeyError):
            self.c.create_relief(src["id"], engine="banjo")


if __name__ == "__main__":
    unittest.main()
