"""The FREE LIBRARY (10-20): the licence rules (Joe sells what he carves), the polite network layer's refusals, the converters (SVG ->
vectors, mesh -> relief, displacement -> texture), the library on disk, and freelib_use putting art into a real vector job with its
credit on the notes the READ FIRST prints. Offline: a stub source stands in for the internet (the live sources are proven in the
proof script and the window)."""
import json
import os
import shutil
import tempfile
import unittest

import numpy as np

from common import cleanup, temp_engine
from cozy.core.api import Cozy
from cozy.freelib import convert as CV
from cozy.freelib import core, licences as L, net, sources as S, store

DATE = "10-20-2026"
STAR = """<svg xmlns="http://www.w3.org/2000/svg" width="4in" height="4in" viewBox="0 0 100 100">
<path d="M50 5 L61 39 L97 39 L68 60 L79 95 L50 74 L21 95 L32 60 L3 39 L39 39 Z" fill="black"/>
<circle cx="50" cy="50" r="8" fill="white"/></svg>"""


def bump_mesh(path):
    """a 4 x 2 slab with a dome on its face (glTF axes: +Y up, the face toward +Z)"""
    import trimesh
    slab = trimesh.creation.box(extents=[4.0, 2.0, 0.5])
    dome = trimesh.creation.icosphere(subdivisions=3, radius=0.8)
    dome.apply_translation([1.0, 0.0, 0.25])
    trimesh.util.concatenate([slab, dome]).export(path)
    return path


class Stub:
    """a source that answers from the test's own files (no network)"""
    key, kinds = "stub", ("vector", "relief", "texture")

    def __init__(self, files):
        self.files = files

    def search(self, query, page=0, limit=30, kind=None):
        out = []
        for rid, (k, lic, title, path) in self.files.items():
            if (not kind or kind == k) and query.lower() in title.lower():
                out.append(S._rec("stub", rid, k, title, licence=lic, author="Test Artist", url=f"https://example.test/{rid}",
                                  dims_mm=[254.0, 254.0] if k == "texture" else None))
        return out

    def fetch(self, rec, folder, name, src=None):
        k, _lic, _t, path = self.files[rec["remote_id"]]
        dst = os.path.join(folder if k == "vector" else (src or folder), name + os.path.splitext(path)[1])
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(path, dst)
        return {"vector": dict(svg=dst), "relief": dict(mesh=dst), "texture": dict(height=dst)}[k]


class Licences(unittest.TestCase):
    def test_sell_rules(self):
        j = L.judge
        for c in ("CC0", "cc0-1.0", "Public domain", "pd", "PD-old-100", "https://creativecommons.org/publicdomain/zero/1.0/"):
            self.assertEqual((j(c)["ok_to_sell"], j(c)["needs_credit"], j(c)["listed"]), (True, False, True), c)
        for c in ("CC BY 4.0", "by", "cc-by-3.0", "https://creativecommons.org/licenses/by/4.0/"):
            self.assertEqual((j(c)["ok_to_sell"], j(c)["needs_credit"]), (True, True), c)
        self.assertEqual((j("by-sa")["ok_to_sell"], j("by-sa")["listed"]), (False, True))       # share-alike: not called OK
        for c in ("by-nc", "CC BY-NC-SA 4.0", "by-nd", "cc-by-nc-nd-4.0", "", "GFDL", "all rights reserved"):
            self.assertFalse(j(c)["listed"], c)                                                # never listed, never downloaded
        self.assertFalse(j("CC0", "Texas state seal")["ok_to_sell"])                           # a seal / logo is never called OK
        self.assertFalse(j("pd", "NFL team logo")["ok_to_sell"])
        self.assertEqual(j("unverified")["cls"], "unverified")                                # fetched, but not OK until confirmed
        self.assertFalse(j("unverified")["ok_to_sell"])
        # GPT review 10-20: a source's own doubt is never public domain (Openclipart pd_issue, Commons PD-textlogo)
        for c in ("pd_issue (doubtful provenance)", "PD-textlogo", "PD-disputed"):
            self.assertFalse(j(c)["listed"], c)
        self.assertTrue(j("PD-old-70")["ok_to_sell"])

    def test_every_source_has_its_terms_and_a_page(self):
        for k, s in L.SOURCES.items():
            self.assertTrue(s["licence_url"].startswith("https://"), k)
            self.assertTrue(s["terms"] and s["status"], k)
        self.assertIn("not used", L.SOURCES["thingiverse"]["status"])                         # its API terms forbid storing content
        self.assertNotIn("thingiverse", S.PROVIDERS)
        self.assertIsInstance(S.PROVIDERS["freesvg"], S.BrowseOnly)                            # robots.txt: no automated download
        with self.assertRaises(PermissionError):
            S.PROVIDERS["freesvg"].fetch(dict(title="rose"), tempfile.gettempdir(), "x")

    def test_credit_line_names_author_source_licence_and_link(self):
        r = L.stamp(dict(id="sketchfab:1", source="sketchfab", remote_id="1", title="Oak Leaf", author="Ann", licence="CC-BY-4.0",
                         url="https://sketchfab.com/3d-models/x"))
        self.assertTrue(r["needs_credit"] and r["ok_to_sell"])
        for w in ("Oak Leaf", "Ann", "Sketchfab", "CC-BY-4.0", "https://sketchfab.com/3d-models/x"):
            self.assertIn(w, r["attribution"])
        self.assertIn("U.S. Geological Survey", L.credit(dict(source="usgs")))


class Network(unittest.TestCase):
    def test_offline_mode_never_touches_the_network_and_robots_are_obeyed(self):
        old = net.OFFLINE
        try:
            net.OFFLINE = True
            with self.assertRaises(ConnectionError):
                net._get_raw("https://example.test/x", 5)
        finally:
            net.OFFLINE = old
        rp = __import__("urllib.robotparser").robotparser.RobotFileParser()
        rp.parse(["User-agent: *", "Disallow: /download/"])
        net._robots["robots.test"] = rp
        with self.assertRaises(net.Refused):
            net._get_raw("https://robots.test/download/rose.svg", 5)
        self.assertNotIn("python-urllib", net.UA.lower())                                    # Wikimedia: no generic agents

    def test_zip_entries_and_includes_stay_inside_their_folder(self):
        root = os.path.join(tempfile.gettempdir(), "freelib_in", "model")
        self.assertIsNotNone(S.inside(root, "textures/a.bin"))
        for bad in ("../model-other/evil.obj", "..\\x.obj", "C:\\evil.obj", "/etc/x", "a/../../b.bin", ""):
            self.assertIsNone(S.inside(root, bad), bad)

    def test_sketchfab_takes_the_models_own_licence(self):
        old = net.get_json
        try:
            net.get_json = lambda *a, **k: {"results": [{"uid": "u1", "name": "Leaf", "license": {"slug": "by-nc", "label": "CC BY-NC"}},
                                                        {"uid": "u2", "name": "Oak", "license": {"slug": "cc0", "label": "CC0"}}]}
            r = S.PROVIDERS["sketchfab"].search("leaf", 0, 10)
        finally:
            net.get_json = old
        self.assertEqual({x["remote_id"] for x in r}, {"u2"})                                   # the NC one never shows


class Convert(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="freelib_conv_")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_svg_reads_as_closed_vcarve_ready_shapes(self):
        p = os.path.join(self.d, "star.svg")
        with open(p, "w") as f:
            f.write(STAR)
        info = CV.vector_item(p, os.path.join(self.d, "star.png"))
        self.assertEqual(info["closed"], 2)
        self.assertEqual(info["cnc"], "ready")
        self.assertAlmostEqual(info["size_in"][0], 3.76, delta=0.05)                       # 94 of 100 units on a 4 in drawing
        self.assertTrue(os.path.exists(info["picture"]))

    def test_mesh_becomes_a_front_view_relief_at_the_asked_size(self):
        m = bump_mesh(os.path.join(self.d, "bump.glb"))
        r = CV.mesh_relief(m, os.path.join(self.d, "bump"), dict(name="bump"), width_in=6.0, depth_in=0.25, px=300)
        self.assertAlmostEqual(r["w_in"], 6.0)
        self.assertAlmostEqual(r["h_in"], 6.0 * 2.0 / 4.0, delta=0.15)                     # the dome adds a little height
        from PIL import Image
        h = np.asarray(Image.open(r["heightmap"]), float) / 65535
        row = h[h.shape[0] // 2]
        self.assertGreater(row[int(len(row) * 0.75)], row[int(len(row) * 0.1)] + 0.3)      # the dome (right of centre) stands up
        for k in ("stl", "picture"):
            self.assertTrue(os.path.getsize(r[k]) > 1000, k)
        with open(os.path.join(self.d, "bump_relief.json")) as f:
            self.assertAlmostEqual(json.load(f)["depth_mm"], 0.25 * 25.4, places=3)

    def test_zbuffer_takes_the_nearest_surface(self):
        V = np.array([[0, 0, 0], [9, 0, 0], [0, 9, 0], [0, 0, 5], [9, 0, 5], [0, 9, 5.0]])
        H = CV.zbuffer(V, np.array([[0, 1, 2], [3, 4, 5]]), 10, 10)
        self.assertEqual(H[1, 1], 5.0)
        self.assertTrue(np.isinf(H[9, 9]))

    def test_texture_tile_keeps_its_real_size(self):
        from PIL import Image
        p = os.path.join(self.d, "disp.png")
        y, x = np.mgrid[0:128, 0:128]
        Image.fromarray(((np.sin(x / 6.0) * 0.5 + 0.5) * 65535).astype(np.uint16)).save(p)
        r = CV.texture_map(p, os.path.join(self.d, "tex"), dict(name="waves"), tile_mm=[500, 500], depth_in=0.0625)
        self.assertAlmostEqual(r["w_in"], 500 / 25.4, places=3)
        self.assertNotIn("stl", r)                                                          # a tile, not a solid

    def test_terrain_box_grows_to_the_board_shape(self):
        (x0, y0, x1, y1), k = CV.terrain_box(30.30, -97.95, 30.38, -97.85, 12, 9)
        self.assertAlmostEqual((x1 - x0) / (y1 - y0), 12 / 9, places=6)
        self.assertAlmostEqual(k, np.cos(np.radians(30.34)), places=6)
        with self.assertRaises(ValueError):
            CV.terrain_box(30, -97, 30, -96, 12, 9)


class Library(unittest.TestCase):
    """search -> download -> the record on disk -> use in a job, through a stub source"""

    @classmethod
    def setUpClass(cls):
        cls.d = tempfile.mkdtemp(prefix="freelib_lib_")
        cls.root = os.path.join(cls.d, "Free Library")
        svg = os.path.join(cls.d, "star.svg")
        with open(svg, "w") as f:
            f.write(STAR)
        mesh = bump_mesh(os.path.join(cls.d, "bump.glb"))
        from PIL import Image
        tex = os.path.join(cls.d, "disp.png")
        Image.fromarray((np.indices((64, 64)).sum(0) % 16 * 4096).astype(np.uint16)).save(tex)
        cls.stub = Stub({"1": ("vector", "CC0", "Lone Star", svg), "2": ("vector", "CC-BY-4.0", "Credit Star", svg),
                         "3": ("vector", "by-nc", "Banned Star", svg), "4": ("relief", "CC0", "Dome Slab", mesh),
                         "5": ("texture", "CC0", "Ridges", tex), "6": ("vector", "CC0", "Texas State Seal", svg)})
        S.PROVIDERS["stub"] = cls.stub
        L.SOURCES["stub"] = dict(name="Stub Source", kind="vector relief texture", licence="per item", licence_url="https://example.test",
                                 site="https://example.test", terms="test", status="test")
        os.environ["COZY_FREELIB"] = cls.root

    @classmethod
    def tearDownClass(cls):
        S.PROVIDERS.pop("stub", None)
        L.SOURCES.pop("stub", None)
        os.environ.pop("COZY_FREELIB", None)
        shutil.rmtree(cls.d, ignore_errors=True)

    def test_search_hides_nc_and_filters_ok_to_sell(self):
        r = core.search("star", "vector", "stub", True, True, thumbs=False, root=self.root)
        titles = {x["title"] for x in r["online"]}
        self.assertEqual(titles, {"Lone Star", "Credit Star"})                               # NC never shows
        self.assertEqual(core.search("", "vector", "stub", True, True, thumbs=False, root=self.root)["browse"], [])

    def test_download_writes_open_files_and_the_record(self):
        core.search("star", "vector", "stub", True, True, thumbs=False, root=self.root)
        rec = core.download("stub:1", root=self.root)
        self.assertTrue(rec["downloaded"] and rec["ok_to_sell"])
        self.assertTrue(os.path.exists(rec["files"]["svg"]) and os.path.exists(os.path.join(rec["folder"], rec["name"] + "_item.json")))
        self.assertEqual(store.get("stub:1", self.root)["licence"], "CC0")
        self.assertIn(rec["id"], {x["id"] for x in store.search("lone", "vector", root=self.root)})
        with self.assertRaises(PermissionError):
            core.download("stub:3", S._rec("stub", "3", "vector", "Banned Star", licence="by-nc"), root=self.root)
        core.search("slab", "relief", "stub", True, True, thumbs=False, root=self.root)
        rel = core.download("stub:4", root=self.root, width_in=6.0, depth_in=0.25)
        self.assertEqual([round(v, 3) for v in rel["size_in"]][0], 6.0)
        self.assertFalse(any(os.path.exists(os.path.join(rel["folder"], "source", f)) for f in ("bump.glb",)))   # big source files: cache
        with open(rel["files"]["relief"]) as f:
            side = json.load(f)
        self.assertEqual((side["licence"], side["ok_to_sell"]), ("CC0", True))           # the relief library sees the licence

    def test_use_puts_art_and_its_credit_into_a_job(self):
        eng, d = temp_engine()
        try:
            c = Cozy("Rowan", eng)
            c.vector_new("Free Sign", 14, 10, 0.75, "pine", date=DATE)
            core.search("star", "vector", "stub", True, True, thumbs=False, root=self.root)
            u = c.freelib_use("Free Sign", "stub:2", width=5)
            self.assertAlmostEqual(u["size_in"][0], 5.0, places=3)
            self.assertAlmostEqual(u["at"][0], (14 - 5) / 2, places=3)                       # centred on the blank
            r = c.store.recipe("Free Sign")
            op = next(o for o in r["ops"] if o["id"] == u["op"])
            self.assertEqual(op["type"], "vcarve")
            self.assertTrue(any(n.startswith("CREDIT (CC-BY") and "Test Artist" in n for n in r["notes"]))   # READ FIRST prints notes
            cr = c.freelib_credits("Free Sign")
            self.assertEqual([x["id"] for x in cr["must"]], ["stub:2"])
            core.search("slab", "relief", "stub", True, True, thumbs=False, root=self.root)
            core.search("ridges", "texture", "stub", True, True, thumbs=False, root=self.root)
            rr = c.freelib_use("Free Sign", "stub:4", width=4, depth=0.2, x=1.5, y=1.5)
            z = np.load(rr["map"])
            self.assertAlmostEqual(float(z.max() - z.min()), 0.2, places=3)
            self.assertAlmostEqual(rr["size_in"][0], 4.0, places=3)
            t = c.freelib_use("Free Sign", "stub:5", region_w=4, region_h=3, x=8, y=1.5, depth=0.05)
            self.assertEqual(t["size_in"], [4.0, 3.0])
            self.assertLessEqual(t["depth"], 0.05 + 1e-6)
            self.assertGreater(t["depth"], 0.04)                                                # every row of the tile is sampled
            with self.assertRaises(ValueError):
                c.freelib_use("Free Sign", "stub:4", width=30)                              # bigger than the blank
            with self.assertRaises(ValueError):
                c.freelib_use("Free Sign", "stub:1", margin=8)                              # no room left: never a negative scale
            self.assertEqual(len(c.freelib_credits("Free Sign")["credits"]), 3)
            # art that is NOT OK to sell goes in only as a personal piece, and the note says NOT FOR SALE
            core.search("seal", "vector", "stub", False, True, thumbs=False, root=self.root)
            with self.assertRaises(PermissionError):
                c.freelib_use("Free Sign", "stub:6", width=2, x=11, y=7)
            p = c.freelib_use("Free Sign", "stub:6", width=2, x=11, y=7, personal=True)
            self.assertTrue(p["credit"].startswith("NOT FOR SALE"))
        finally:
            cleanup(d)

    def test_sheet_writes_pictures_and_the_licence_table(self):
        core.search("star", "vector", "stub", True, True, thumbs=False, root=self.root)
        core.download("stub:1", root=self.root)
        out = os.path.join(self.d, "sheet")
        r = __import__("cozy.freelib.sheet", fromlist=["write"]).write(out, root=self.root)
        self.assertTrue(r["sheets"] and all(os.path.exists(p) for p in r["sheets"]))
        with open(r["table"], encoding="utf-8") as f:
            t = f.read()
        self.assertIn("Lone Star", t)
        self.assertIn("Openclipart", t)                                                      # the sources' own terms on top


class Bulk(unittest.TestCase):
    """the expansive library: work list -> master files + thumbnails -> the Drive index -> search -> fetched into the working set"""

    def setUp(self):
        from cozy.freelib import bulk, index
        self.bulk, self.index = bulk, index
        self.d = tempfile.mkdtemp(prefix="freelib_bulk_")
        self.old = (bulk.MASTER, bulk.INDEX, net.fetch)
        bulk.MASTER, bulk.INDEX = os.path.join(self.d, "master"), os.path.join(self.d, "index")
        self.svg = os.path.join(self.d, "star.svg")
        with open(self.svg, "w") as f:
            f.write(STAR)

        def fake_fetch(url, dest, timeout=300, headers=None):           # the "internet": local files
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy2(url, dest)
            return dest
        net.fetch = fake_fetch
        index._checked.clear()

    def tearDown(self):
        self.bulk.MASTER, self.bulk.INDEX, net.fetch = self.old
        shutil.rmtree(self.d, ignore_errors=True)

    def test_list_run_export_search_fetch(self):
        b = self.bulk
        c = b.connect("openclipart")
        recs = [S._rec("openclipart", str(i), "vector", f"Lone Star {i}", file_url=self.svg, licence="https://creativecommons.org/publicdomain/zero/1.0/",
                       url=f"https://openclipart.org/detail/{i}/x") for i in range(3)]
        recs.append(S._rec("openclipart", "9", "vector", "Doubtful", file_url=self.svg, licence="pd_issue"))
        self.assertEqual(b.add(c, recs), 3)                                                  # the doubtful one is never listed
        self.assertEqual(b.add(c, recs), 0)                                                  # deduped: listing again adds nothing
        c.close()
        self.assertEqual(b.run("openclipart", limit=2), dict(done=2, failed=0))
        self.assertEqual(b.run("openclipart"), dict(done=1, failed=0))                     # resumes where it stopped
        st = b.status()["openclipart"]
        self.assertEqual((st["done"], st["waiting"], st["ok_to_sell"]), (3, 0, 3))
        self.assertTrue(os.path.exists(os.path.join(b.INDEX, "openclipart.sqlite")))
        r = self.index.search("star", "vector", "", True, 10)
        self.assertEqual(len(r["items"]), 3)
        self.assertTrue(all(x["thumb"] and os.path.exists(x["thumb"]) for x in r["items"]))
        self.assertEqual(r["items"][0]["cnc"], "ready")
        root = os.path.join(self.d, "lib")
        got = self.index.materialize(r["items"][0], root)
        self.assertEqual(got["fetched_from"], "master (this machine)")
        self.assertTrue(os.path.exists(got["files"]["svg"]) and got["ok_to_sell"])
        self.assertEqual(store.get(got["id"], root)["id"], got["id"])

    def test_stop_file_stops_a_run(self):
        b = self.bulk
        c = b.connect("openclipart")
        b.add(c, [S._rec("openclipart", "1", "vector", "Star", file_url=self.svg, licence="CC0")])
        c.close()
        open(os.path.join(b.MASTER, "_db", "STOP"), "w").close()
        self.assertEqual(b.run("openclipart"), dict(done=0, failed=0))


if __name__ == "__main__":
    unittest.main()
